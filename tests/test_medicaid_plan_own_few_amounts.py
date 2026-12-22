"""
A Medicaid plan's own agreeing amounts for a code, too few for a rate of its own, size its denial (archive rule 8).

The judge's reads of 11 Dec 2026: a Medicaid plan's missing-referral denial of a new patient's visit was listed at the
whole charge, though the plan's own allowed amount for the visit was on file. A rate of the payer's own needs five clean
lines. With fewer that agree (at least two at one amount, more than half of them), the Detector sizes a denial by them
(usual_rate, "too few for a rate of its own"), but archive rule 8 took only a rate record for a Medicaid plan, so that
figure was thrown out as if it were another payer's and the item kept the charge.

Now the plan's own agreeing amounts count as its own (Detector.own_amounts): the plan's missing-referral denial is worth
them. Medicare's fee schedule and other plans' typical amounts still never size a Medicaid plan's line. One to four lines of
the year that do not agree size nothing (another year's agreeing amounts, else the charge); five or more are worth their
middle, as they are for the plan's other denials (the gate review of the branch, r1left-1: the item was listed at the whole
charge). Invented data only (the X12 builders of tests/test_features.py, detection over them), on the server's store file
and on the compact image.
"""
from __future__ import annotations

import json

import pytest

from tests.test_features import claim, clean_visits, svc
from tests.test_payer_windows import _run

DOS = "20260302"
OLD = "20250303"            # the year before
PAY = "20260410"
TODAY = "2026-05-01"


def _item(tmp_path, compact: bool, amounts: list[str], old: list[str] = (), cfi: str = "MC", code: str = "99203",
          mods: str = "", pos: str = "11") -> tuple:
    """The plan (filed MC, unless `cfi` says otherwise): 25 clean visits of another code, the new-patient visits it allowed at
    `amounts` (and in the year before at `old`), and the denied one (PR-288, the $210.00 charge put on the member). `code`,
    `mods` and `pos`: another service, a part of it or another setting, for the plan's lines and the denied one alike."""
    book = clean_visits(1, 25, "99214", "223.65", "117.60", cfi=cfi, plan="", dos=DOS)
    paid = [claim(100 + i, svc(code, "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=DOS, mods=mods), cfi=cfi, plan="",
                  dos=DOS, pos=pos) for i, a in enumerate(amounts)]
    paid += [claim(200 + i, svc(code, "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=OLD, mods=mods), cfi=cfi, plan="",
                   dos=OLD, pos=pos) for i, a in enumerate(old)]
    denied = claim(300, svc(code, "210.00", "0.00", None, "CAS*PR*288*210.00~", dos=DOS, mods=mods or ("25" if code == "99203" else "")),
                   cfi=cfi, plan="", dos=DOS, pos=pos)
    got = _run(tmp_path, compact, book + paid + [denied], PAY, "BIGCO HEALTH", "BIG01", today=TODAY)
    return got.pop("_store"), got["DENIED_REFERRAL"]


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_the_plans_own_few_agreeing_amounts_size_its_missing_referral(tmp_path, compact):
    from remitwatch import story
    store, f = _item(tmp_path, compact, ["61.40", "61.40", "61.40"])
    try:
        ev = json.loads(f["evidence"])
        assert ev["payer_rate_cents"] == 6140, ev.get("payer_rate_cents")
        assert "own" in ev["payer_rate_basis"] and "too few for a rate of its own" in ev["payer_rate_basis"], ev["payer_rate_basis"]
        assert (f["expected_cents"], f["shortfall_cents"]) == (6140, 6140), (f["expected_cents"], f["shortfall_cents"])
        assert story.next_step(store.conn, f["finding_id"], today=TODAY)["expected_cents"] == 6140
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_amounts_of_its_own_that_do_not_agree_size_nothing(tmp_path, compact):
    store, f = _item(tmp_path, compact, ["61.40", "61.40", "58.10", "58.10"])
    try:
        assert "payer_rate_cents" not in json.loads(f["evidence"])
        assert f["shortfall_cents"] == 21000, f["shortfall_cents"]
    finally:
        store.close()


# the year's own lines of the code that agree on no amount, fewer than a rate needs: one, two (too few for a middle,
# _own_median), three or four (a middle of their own). Five or more: FIVE_OR_MORE, below
SPLIT_YEARS = [["61.40"], ["61.40", "58.10"], ["61.40", "58.10", "60.00"], ["61.40", "61.40", "58.10", "58.10"]]


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("amounts", SPLIT_YEARS, ids=["one", "two", "three", "four"])
def test_amounts_of_the_year_that_do_not_agree_leave_it_to_another_years_that_agree(tmp_path, compact, amounts):
    """The reviews of 14 Dec 2026 (M2, then its residual): the year's own few amounts do not agree and the year before's do.
    For a Medicaid plan the few amounts that do not agree size nothing, so the year before's agreeing amounts, the plan's own
    money, size the denial. With three or more the Detector read their middle (_own_median) first and the gate
    (Detector.own_amounts) then refused it, so the item kept the whole charge, about 3.5 times the plan's own amounts of
    either year, while with one or two the year before's sized it. Before that, the gate said yes on the year before's lines
    while the year's middle sized the item."""
    from remitwatch import story
    store, f = _item(tmp_path, compact, amounts, old=["59.00", "59.00"])
    try:
        ev = json.loads(f["evidence"])
        assert ev.get("payer_rate_cents") == 5900, ev.get("payer_rate_basis")
        assert "own 2025 amount" in ev["payer_rate_basis"], ev["payer_rate_basis"]
        assert "none of its own for 2026" not in ev["payer_rate_basis"], ev["payer_rate_basis"]
        assert (f["expected_cents"], f["shortfall_cents"]) == (5900, 5900), (f["expected_cents"], f["shortfall_cents"])
        assert story.next_step(store.conn, f["finding_id"], today=TODAY)["expected_cents"] == 5900
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("amounts", SPLIT_YEARS, ids=["one", "two", "three", "four"])
def test_amounts_of_the_year_that_do_not_agree_and_no_other_year_size_nothing(tmp_path, compact, amounts):
    """With no other year's lines, one to four of the year's lines that do not agree size nothing: the charge (whether their
    middle should size it is the owner's question, amounts-1 of the release review)."""
    store, f = _item(tmp_path, compact, amounts)
    try:
        assert "payer_rate_cents" not in json.loads(f["evidence"]), json.loads(f["evidence"]).get("payer_rate_basis")
        assert f["shortfall_cents"] == 21000, f["shortfall_cents"]
    finally:
        store.close()


# five or more of the plan's own lines of the year, no amount on more than half of them: five amounts, or a fee change in the
# middle of the year with as many lines at the old amount as at the new. (the amounts, the item's worth in cents, the words)
FIVE_OR_MORE = {
    "five apart": (["61.40", "58.10", "60.00", "62.00", "57.50"], 6000, "the middle of its 5 lines that year"),
    "3 and 3": (["61.40"] * 3 + ["64.00"] * 3, 6140, "the middle of its 6 lines that year (the lower of the two middle amounts)"),
    "5 and 5": (["61.40"] * 5 + ["64.00"] * 5, 6140, "the middle of its 10 lines that year (the lower of the two middle amounts)"),
    "10 and 10": (["61.40"] * 10 + ["64.00"] * 10, 6140,
                  "the middle of its 20 lines that year (the lower of the two middle amounts)"),
}


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("old", [[], ["59.00", "59.00"]], ids=["no_other_year", "other_year"])
@pytest.mark.parametrize("case", FIVE_OR_MORE, ids=str)
def test_five_or_more_of_the_years_own_lines_size_its_missing_referral_by_their_middle(tmp_path, compact, old, case):
    """The gate review of the branch (r1left-1): the plan allowed the visit on five or more lines of the year, no amount on
    more than half of them. The missing referral was listed at the whole $210.00 charge, more than three times anything the
    plan ever paid, and the item said no rate of the plan's own was on file. It is worth the middle of those lines, as the
    plan's other denials are: never the charge, never the highest of the tied amounts (the release review's amounts-3), and
    never another year's two lines before the year's own five. The item says which lines it is read from."""
    from remitwatch import story
    amounts, cents, words = FIVE_OR_MORE[case]
    store, f = _item(tmp_path, compact, amounts, old=old)
    try:
        ev = json.loads(f["evidence"])
        assert ev.get("payer_rate_cents") == cents, (ev.get("payer_rate_cents"), ev.get("payer_rate_basis"))
        assert (f["expected_cents"], f["shortfall_cents"]) == (cents, cents), (f["expected_cents"], f["shortfall_cents"])
        nxt = story.next_step(store.conn, f["finding_id"], today=TODAY)
        assert nxt["expected_cents"] == cents, (nxt["expected_cents"], nxt["expected_basis"])
        for basis in (ev["payer_rate_basis"], nxt["expected_basis"]):
            assert f"own 2026 median for 99203 (unknown): {words}, too far apart for a rate of its own" in basis, basis
        assert "no rate of the plan's own" not in nxt["expected_basis"] and "usual rate" not in nxt["expected_basis"], nxt["expected_basis"]
    finally:
        store.close()


APART = FIVE_OR_MORE["five apart"][0]
OWN_LINES = {
    # the review's case with last year's usual rate on file: the year's own five first, as for every denial (r1left-2)
    "last year's usual rate": (dict(amounts=APART, old=["59.00"] * 25), 6000, "own 2026 median for 99203"),
    "the 26 part": (dict(amounts=APART, code="88305", mods="26"), 6000, "own 2026 median for 88305-26"),
    "a facility": (dict(amounts=APART, pos="22"), 6000, "own 2026 median for 99203 (unknown, facility setting)"),
    # five lines of the year before, at five amounts, and too few of the year's own to say more
    "last year's five": (dict(amounts=[], old=APART), 6000, "own 2025 median for 99203"),
    "last year's five, one now": (dict(amounts=["64.00"], old=APART), 6000, "its one line of 2026 is too few on its own"),
    "last year's five, three now": (dict(amounts=["64.00", "66.00", "68.00"], old=APART), 6000, "its 3 lines of 2026 agree on no amount"),
    "last year's five, two alike now": (dict(amounts=["64.00", "64.00"], old=APART), 6400, "own 2026 amount for 99203"),
    "last year's five at a facility": (dict(amounts=[], old=APART, pos="22"), 6000, "own 2025 median for 99203 (unknown, facility setting)"),
}


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("case", OWN_LINES, ids=str)
def test_the_plans_own_lines_size_it_in_every_shape_never_the_charge(tmp_path, compact, case):
    """The same plan's five lines in the shapes the rule reads for its other denials (tests/test_years_own_lines_first.py):
    beside last year's usual rate, a pathology read's 26 part, a hospital's visit, and five lines of the year before with
    none, one or three that differ this year. The missing referral is worth what those lines show, and two lines that agree
    this year still come first. Each was the $210.00 charge (or, beside last year's usual rate, that year's $59.00)."""
    from remitwatch import story
    kw, cents, words = OWN_LINES[case]
    store, f = _item(tmp_path, compact, **kw)
    try:
        ev = json.loads(f["evidence"])
        assert (ev.get("payer_rate_cents"), f["shortfall_cents"]) == (cents, cents), (f["shortfall_cents"], ev.get("payer_rate_basis"))
        assert words in ev["payer_rate_basis"], ev["payer_rate_basis"]
        assert story.next_step(store.conn, f["finding_id"], today=TODAY)["expected_cents"] == cents
    finally:
        store.close()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_list_the_drawer_the_export_and_ask_show_the_middle(host, tmp_path, monkeypatch):
    from tests.test_expected_amounts import World, one_amount
    w = World(tmp_path, "file" if host == "server" else "compact")
    amounts, cents, _words = FIVE_OR_MORE["five apart"]
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60", cfi="MC", plan="", dos=DOS)
            + [claim(100 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=DOS), cfi="MC", plan="", dos=DOS)
               for i, a in enumerate(amounts)]
            + [claim(300, svc("99203", "210.00", "0.00", None, "CAS*PR*288*210.00~", dos=DOS, mods="25"), cfi="MC", plan="", dos=DOS)],
            PAY, payer="BIGCO HEALTH", payer_id="BIG01")
    w.run(today=TODAY)
    f, = w.rows("signal='DENIED_REFERRAL'")
    got = one_amount(w, host, tmp_path, monkeypatch, f["finding_id"], today=TODAY)
    assert got == {"list": cents, "drawer": cents, "export": cents, "ask": cents}, got


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_plan_that_is_not_medicaid_keeps_the_years_own_middle_before_another_years_amounts(tmp_path, compact):
    """The check of 11 Dec 2026 stands for every other plan: the middle of the year's own lines (_own_median) sizes a line
    before another year's agreeing amounts (a Medicare Advantage plan's 2026 denial was sized by 2025 lines below what it
    pays in 2026). Only what archive rule 8 raises for what a Medicaid plan put on the patient (its missing referral), whose
    amounts that do not agree size nothing at the rule's gate, leaves it to the other year's (its other denials:
    test_a_medicaid_plans_other_denial_keeps_the_years_own_middle_first; rule 8's CO-147 line:
    tests/test_medicaid_co147_keeps_the_years_middle.py)."""
    store, f = _item(tmp_path, compact, ["61.40", "58.10", "60.00"], old=["59.00", "59.00"], cfi="CI")
    try:
        ev = json.loads(f["evidence"])
        assert ev.get("payer_rate_cents") == 6000, ev.get("payer_rate_basis")
        assert "own 2026 median" in ev["payer_rate_basis"], ev["payer_rate_basis"]
    finally:
        store.close()


def _detect(tmp_path, compact: bool, sets: list[tuple]) -> tuple:
    """Detection over each (payer, payer id, claims) of `sets` in one store: (store, the Detector after its run)."""
    from remitwatch.detect import Detector, ensure_schema
    from remitwatch.store import Store
    from tests.test_remitwatch import remit
    store = Store(":memory:", compact=True) if compact else Store(str(tmp_path / "two.sqlite"))
    paths, n = [], 0
    for payer, pid, claims in sets:
        for i in range(0, len(claims), 20):
            n += 1
            p = tmp_path / f"{pid}{int(compact)}{n:03d}.RMT"
            p.write_bytes(remit("".join(claims[i:i + 20]), "100.00", payer=payer, payer_id=pid, seg_count=99,
                                isa_ctrl=f"{n:09d}", pay_date=PAY))
            paths.append(str(p))
    store.ingest_835_paths(paths)
    ensure_schema(store.conn)
    det = Detector(store, run_id="t", today=TODAY)
    det.run()
    return store, det


def _two_denials(tmp_path, compact: bool, old: list[str], plan: str = "") -> tuple:
    """One store: traditional Medicare's own new-patient visits (a fee of $75.00 on 12 lines), and the plan filed MC (its
    contract class `plan`, none for a plain Medicaid plan) with 25 clean visits of another code, its 2026 new-patient visits
    at 61.40, 58.10 and 60.00 (a middle of 60.00, no amount agreed), its 2025 ones at `old`, and two denials of the code: a
    missing referral (PR-288, archive rule 8, the gated item) and a missing authorization (CO-197, which detection sizes)."""
    book = clean_visits(1, 25, "99214", "223.65", "117.60", cfi="MC", plan=plan, dos=DOS)
    paid = [claim(100 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=DOS), cfi="MC", plan=plan, dos=DOS)
            for i, a in enumerate(["61.40", "58.10", "60.00"])]
    paid += [claim(200 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=OLD), cfi="MC", plan=plan, dos=OLD)
             for i, a in enumerate(old)]
    denied = [claim(300, svc("99203", "210.00", "0.00", None, "CAS*PR*288*210.00~", dos=DOS, mods="25"), cfi="MC", plan=plan, dos=DOS),
              claim(301, svc("99203", "210.00", "0.00", None, "CAS*CO*197*210.00~", dos=DOS), cfi="MC", plan=plan, dos=DOS)]
    store, det = _detect(tmp_path, compact, [
        ("BIGCO HEALTH", "BIG01", book + paid + denied),
        ("KY MEDICARE", "15102", clean_visits(500, 12, "99203", "210.00", "75.00", cfi="MB", plan="", dos=DOS))])
    got = {r["signal"]: dict(r) for r in store.query(
        "SELECT * FROM findings WHERE procedure_code = '99203' AND payer_group LIKE 'Bigco%' AND COALESCE(stale, 0) = 0")}
    got["_det"] = det
    return store, got


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("old", [["59.00", "59.00"], []], ids=["other_year", "no_other_year"])
def test_a_medicaid_plans_other_denial_keeps_the_years_own_middle_first(tmp_path, compact, old):
    """The merge review of 14 Dec 2026 (B): only what archive rule 8 raises and gates as a denial the plan put on the patient
    (here the missing referral: amounts that do not agree size nothing there; never its CO-147 line, L1) reads another
    year's agreeing amounts before the year's own middle. Every other
    denial of the same Medicaid plan has no such gate, so the check of 11 Dec 2026 stands for it: the year's own middle
    sizes it, whether or not another year's lines agree. The reorder had sat in _yardstick, so a missing authorization in
    the same store was sized by 2025's amounts where they agreed and by the 2026 middle where there were none."""
    store, got = _two_denials(tmp_path, compact, old)
    try:
        auth, ref = got["DENIED_AUTH"], got["DENIED_REFERRAL"]
        assert auth["payer_kind"] == "medicaid"
        assert auth["expected_cents"] == 6000, (auth["expected_cents"], json.loads(auth["evidence"]).get("basis"))
        assert "own 2026 median" in json.loads(auth["evidence"]).get("basis", ""), json.loads(auth["evidence"]).get("basis")
        # the gated item beside it in the same store: another year's agreeing amounts, else the charge
        ev = json.loads(ref["evidence"])
        if old:
            assert ev.get("payer_rate_cents") == 5900 and "own 2025 amount" in ev["payer_rate_basis"], ev.get("payer_rate_basis")
            assert "its 3 lines of 2026 agree on no amount" in ev["payer_rate_basis"], ev["payer_rate_basis"]
            assert ref["shortfall_cents"] == 5900, ref["shortfall_cents"]
        else:
            assert "payer_rate_cents" not in ev, ev.get("payer_rate_basis")
            assert ref["shortfall_cents"] == 21000, ref["shortfall_cents"]
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_medicare_advantage_priced_plan_filed_mc_keeps_its_own_middle_before_medicares_fee(tmp_path, compact):
    """The merge review of 14 Dec 2026 (A): a plan filed MC whose contract class names Medicare Advantage (its rate kind
    is Medicare Advantage, so Medicare's fee is its next figure after its own, and own_amounts is always no for it). Its own
    2026 middle (60.00) sizes its missing authorization before Medicare's fee (75.00, above anything it paid that year), as
    the check of 11 Dec 2026 ordered for a Medicare Advantage plan; the Medicaid order had dropped the middle for it."""
    from remitwatch import archive_rules as ar
    store, got = _two_denials(tmp_path, compact, ["40.00", "40.00"], plan="MEDICARE ADVANTAGE HMO")
    try:
        auth = got["DENIED_AUTH"]
        assert auth["payer_kind"] == "medicaid"
        assert auth["expected_cents"] == 6000, (auth["expected_cents"], json.loads(auth["evidence"]).get("basis"))
        assert "own 2026 median" in json.loads(auth["evidence"]).get("basis", ""), json.loads(auth["evidence"]).get("basis")
        # its missing referral, through the gate: never the other year's amounts before its middle either (its own amounts
        # are never the gate's for a plan priced as Medicare prices, so the item keeps the charge, as before), and the
        # gate's words name the figure detection sizes the plan's lines by, not Medicare's fee
        ref = got["DENIED_REFERRAL"]
        assert "payer_rate_cents" not in json.loads(ref["evidence"]) and ref["shortfall_cents"] == 21000, ref["shortfall_cents"]
        det = got["_det"]
        line = next(x for x in det.lines if x.get("procedure_code") == "99203" and "25" in (x.get("modifiers_list") or []))
        cents, why, _units = ar._det_rate(det).by_line(line["claim_key"], line["line_key"], "99203")
        assert cents is None and "own 2026 median" in why and "Medicare 2026 rate" not in why, why
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_the_gated_lines_rank_is_read_against_the_figure_that_sizes_it(tmp_path, compact):
    """A denied procedure is ranked among the day's by its own rate (Detector._unpaid_rank, kept per line and code). The gated
    copy of a Medicaid line can be sized by another figure than the line itself (the other year's 40.00 before the year's
    middle of 80.00), so its rank is kept apart: a biopsy worth 80.00 beside a 60.00 destruction is the day's first, the
    same biopsy at 40.00 the second, at half. Detection, or any other caller, reading the line first must not leave the
    gate the rank of the other figure."""
    from remitwatch import archive_rules as ar
    book = clean_visits(1, 25, "99214", "223.65", "117.60", cfi="MC", plan="", dos=DOS)
    paid = [claim(100 + i, svc("11102", "200.00", a, a, f"CAS*CO*45*{200 - float(a):.2f}~", dos=DOS), cfi="MC", plan="", dos=DOS)
            for i, a in enumerate(["90.00", "70.00", "80.00"])]
    paid += [claim(200 + i, svc("11102", "200.00", "40.00", "40.00", "CAS*CO*45*160.00~", dos=OLD), cfi="MC", plan="", dos=OLD)
             for i in range(2)]
    paid += [claim(150 + i, svc("17000", "150.00", "60.00", "60.00", "CAS*CO*45*90.00~", dos=DOS), cfi="MC", plan="", dos=DOS)
             for i in range(6)]
    denied = claim(300, svc("11102", "200.00", "0.00", None, "CAS*PR*288*200.00~", dos=DOS)
                   + svc("17000", "150.00", "60.00", "60.00", "CAS*CO*45*90.00~", dos=DOS), cfi="MC", plan="", dos=DOS)
    store, det = _detect(tmp_path, compact, [("BIGCO HEALTH", "BIG01", book + paid + [denied])])
    try:
        line = next(x for x in det.lines if x.get("procedure_code") == "11102" and (x.get("charge_cents") or 0) == 20000
                    and not (x.get("allowed_cents") or 0) and x.get("service_date", "").replace("-", "") == DOS)
        # the line itself, as detection and every other caller reads it: the year's middle, the day's first
        exp, basis = det.expected_allowed(line, "11102")
        assert exp == 8000 and "own 2026 median" in basis and "rank" not in basis, (exp, basis)
        # then the gate: the other year's amount, the day's second
        cents, why, _units = ar._det_rate(det).by_line(line["claim_key"], line["line_key"], "11102")
        assert cents == 2000 and "own 2025 amount" in why and "rank 2" in why, (cents, why)
        # and the line itself again, unchanged by the gate's read
        assert det.expected_allowed(line, "11102") == (exp, basis)
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_with_no_amounts_of_its_own_that_year_the_year_befores_agreeing_amounts_size_it(tmp_path, compact):
    """No line of the code that year; the year before's agree: they are the plan's own money, and size its denial."""
    store, f = _item(tmp_path, compact, [], old=["59.00", "59.00"])
    try:
        ev = json.loads(f["evidence"])
        assert ev.get("payer_rate_cents") == 5900, ev.get("payer_rate_basis")
        assert "own 2025 amount" in ev["payer_rate_basis"], ev["payer_rate_basis"]
        assert f["shortfall_cents"] == 5900, f["shortfall_cents"]
    finally:
        store.close()


def test_a_medicaid_line_is_still_never_sized_from_medicares_fee_schedule():
    """The fake Detector of tests/test_archive_rules.py, with own_amounts: a fallback that is not the plan's own stays out."""
    from remitwatch import archive_rules as ar
    from tests.test_archive_rules import _RateDet

    class _Det(_RateDet):
        def __init__(self, line, own_few: bool, **kw):
            super().__init__(line, **kw)
            self.own_few = own_few

        def own_amounts(self, l, code):
            return self.own_few
    line = {"claim_key": "C1", "line_key": "L1", "payer_group": "Bigco Health Medicaid", "payer_kind": "medicaid", "year": "2026",
            "provider_tier": "physician", "pos_class": "office"}
    assert ar._det_rate(_Det(line, False, fallback=11760)).by_line("C1", "L1", "99214")[0] is None
    assert ar._det_rate(_Det(line, True, fallback=6140)).by_line("C1", "L1", "99214")[0] == 6140
