"""
A Medicaid plan's CO-147 line (the clinician's contracted rate not on file) keeps the year's own middle first.

Archive rule 8 (pr_group_denials) raises two kinds of line. A patient-group denial (PR-288 no referral, PR-204 not covered,
and the rest) is sized as a denial: a Medicaid plan's own agreeing amounts of another year come before the middle of the
year's own few lines (Detector._medicaid_other_year_first, read on the copy of the line the rule marks `own_only`), and
without them that middle sizes it (Detector._few_middle, the owner's decision of 22 Dec 2026). A CO-147 line is often a line the plan paid, priced without the contract: its
size is the gap between the plan's usual rate and what it allowed. The merge review of 14 Dec 2026 (L1) found that the
mark reached the CO-147 line too, so another year's agreeing amounts called a paid line short where the year's own lines
showed the plan pays less: $90.00 expected and $50.00 short, where the plan allowed 58.10 to 61.40 that year. The lead's
decision (14 Dec 2026, option b): the other-year order covers only the patient-group denials; a CO-147 line keeps the
year's middle first, as it did before the order was added, and with three or more of the year's lines that agree on no
amount its size is not known (the plan's amounts that do not agree call no paid line short). The older path stays as it is: with one
or two of the year's lines (too few for a middle) another year's agreeing amounts size a CO-147 line, as they did before.

Invented data only (the X12 builders of tests/test_features.py, detection over them), on the server's store file and on
the compact image.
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
THREE = ["61.40", "58.10", "60.00"]         # the year's own lines of the code: a middle of 60.00, no amount agreed
OTHER = ["90.00", "90.00"]                  # the year before's, agreeing


def _store(tmp_path, compact: bool, year: list[str], old: list[str], whole: bool = False, older: list[str] = ()) -> tuple:
    """The plan (filed MC, BIGCO HEALTH): 25 clean visits of another code, its new-patient visits of the year allowed at
    `year` and of the year before at `old`, and three answers of the code in the same store: a line paid 40.00 on its
    $210.00 charge with CO-147 for the rest (priced without the clinician's contract), and a missing referral (PR-288) and
    a service the plan does not cover (PR-204), each with the $210.00 charge put on the member; with `whole`, a line it
    denied in full CO-147 too, nothing paid or priced. `older`: its lines of the year before that. (store, {signal: the item})."""
    book = clean_visits(1, 25, "99214", "223.65", "117.60", cfi="MC", plan="", dos=DOS)
    paid = [claim(100 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=DOS), cfi="MC", plan="", dos=DOS)
            for i, a in enumerate(year)]
    paid += [claim(200 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=OLD), cfi="MC", plan="", dos=OLD)
             for i, a in enumerate(old)]
    paid += [claim(250 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos="20240304"), cfi="MC", plan="", dos="20240304")
             for i, a in enumerate(older)]
    answers = [claim(300, svc("99203", "210.00", "40.00", "40.00", "CAS*CO*147*170.00~", dos=DOS), cfi="MC", plan="", dos=DOS),
               claim(301, svc("99203", "210.00", "0.00", None, "CAS*PR*288*210.00~", dos=DOS, mods="25"), cfi="MC", plan="", dos=DOS),
               claim(302, svc("99203", "210.00", "0.00", None, "CAS*PR*204*210.00~", dos=DOS), cfi="MC", plan="", dos=DOS)]
    if whole:
        answers.append(claim(303, svc("99203", "210.00", "0.00", None, "CAS*CO*147*210.00~", dos=DOS), cfi="MC", plan="", dos=DOS))
    got = _run(tmp_path, compact, book + paid + answers, PAY, "BIGCO HEALTH", "BIG01", today=TODAY)
    store = got.pop("_store")
    return store, {k: v for k, v in got.items() if v.get("procedure_code") == "99203"}


def _basis(f: dict) -> str:
    ev = json.loads(f["evidence"])
    return ev.get("payer_rate_basis") or ev.get("basis") or ""


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("old", [OTHER, []], ids=["other_year", "no_other_year"])
def test_a_medicaid_plans_co147_line_keeps_the_years_middle_first(tmp_path, compact, old):
    """Three of the year's lines that agree on no amount: the CO-147 line is not sized by the year before's 90.00 (it would
    call the paid line $50.00 short where the plan allowed 58.10 to 61.40 that year). It keeps the year's middle first, and
    the plan's amounts that do not agree size nothing, so its size is not known, in the list and in the drawer, whether or
    not another year's lines agree (as before the other-year order was added)."""
    from remitwatch import story
    store, got = _store(tmp_path, compact, THREE, old)
    try:
        f = got["DENIED_CONTRACT_RATE"]
        assert f["payer_kind"] == "medicaid"
        assert (f["expected_cents"], f["shortfall_cents"]) == (None, None), (f["expected_cents"], f["shortfall_cents"], _basis(f))
        assert "own 2026 median" in _basis(f) and "no rate of" in _basis(f), _basis(f)
        assert "own 2025 amount" not in _basis(f), _basis(f)
        assert not story.next_step(store.conn, f["finding_id"], today=TODAY).get("expected_cents")
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_five_of_the_years_lines_size_what_the_plan_put_on_the_member_and_never_the_co147_line(tmp_path, compact):
    """Five of the year's lines at five amounts (the gate review of the branch, r1left-1): their middle, $60.00, is the
    missing referral's worth and the plan's rate beside the service not covered. The CO-147 line, paid 40.00, still has no
    size: the plan's amounts that do not agree call no paid line short (L1), however many there are."""
    from remitwatch import story
    store, got = _store(tmp_path, compact, THREE + ["62.00", "57.50"], [])
    try:
        ref, exc, f = got["DENIED_REFERRAL"], got["DENIED_PLAN_EXCLUSION"], got["DENIED_CONTRACT_RATE"]
        for x in (ref, exc):
            assert json.loads(x["evidence"]).get("payer_rate_cents") == 6000, (x["signal"], _basis(x))
        assert (ref["expected_cents"], ref["shortfall_cents"]) == (6000, 6000), (ref["expected_cents"], ref["shortfall_cents"])
        assert (exc["expected_cents"], exc["shortfall_cents"]) == (21000, 21000), (exc["expected_cents"], exc["shortfall_cents"])
        assert (f["expected_cents"], f["shortfall_cents"]) == (None, None), (f["expected_cents"], f["shortfall_cents"], _basis(f))
        assert "own 2026 median" in _basis(f) and "no rate of" in _basis(f), _basis(f)
        assert not story.next_step(store.conn, f["finding_id"], today=TODAY).get("expected_cents")
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("old", [OTHER, []], ids=["other_year", "no_other_year"])
def test_the_plans_patient_group_denials_beside_it_keep_another_years_amounts_first(tmp_path, compact, old):
    """In the same store, what the plan put on the member keeps the other-year order: its missing referral is worth the year
    before's agreeing 90.00 (the plan's own money, before the year's amounts that do not agree), and its service not
    covered names that figure as the plan's rate beside the share it put on the member. With no other year's lines both read
    the middle of the year's three, 60.00 (the owner's decision of 22 Dec 2026; until then the referral kept the charge)."""
    from remitwatch import story
    store, got = _store(tmp_path, compact, THREE, old)
    try:
        ref, exc = got["DENIED_REFERRAL"], got["DENIED_PLAN_EXCLUSION"]
        if old:
            for f in (ref, exc):
                ev = json.loads(f["evidence"])
                assert ev.get("payer_rate_cents") == 9000, (f["signal"], ev.get("payer_rate_basis"))
                assert "own 2025 amount" in ev["payer_rate_basis"], ev["payer_rate_basis"]
                assert "its 3 lines of 2026 agree on no amount" in ev["payer_rate_basis"], ev["payer_rate_basis"]
            assert (ref["expected_cents"], ref["shortfall_cents"]) == (9000, 9000), (ref["expected_cents"], ref["shortfall_cents"])
            assert story.next_step(store.conn, ref["finding_id"], today=TODAY)["expected_cents"] == 9000
        else:
            for f in (ref, exc):
                ev = json.loads(f["evidence"])
                assert ev.get("payer_rate_cents") == 6000 and "the middle of its 3 lines that year" in ev["payer_rate_basis"], (
                    f["signal"], ev.get("payer_rate_basis"))
            assert (ref["expected_cents"], ref["shortfall_cents"]) == (6000, 6000), (ref["expected_cents"], ref["shortfall_cents"])
        assert (exc["expected_cents"], exc["shortfall_cents"]) == (21000, 21000), (exc["expected_cents"], exc["shortfall_cents"])
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("old", [OTHER, []], ids=["other_year", "no_other_year"])
@pytest.mark.parametrize("year,words", [(["61.40"], "its one line of 2026 is too few on its own"),
                                        (["61.40", "58.10"], "its 2 lines of 2026 agree on no amount")], ids=["one", "two"])
def test_a_co147_line_with_one_or_two_lines_of_the_year_keeps_the_older_path(tmp_path, compact, old, year, words):
    """One or two of the year's lines that agree on no amount (too few for a middle): another year's agreeing amounts size
    the CO-147 line, as they did before the other-year order was added (Detector.own_amounts takes the nearest other year's
    where the year has no middle), and call the line paid 40.00 short by $50.00. This pins that older path as it is (the
    lead's decision of 14 Dec 2026 leaves it; the operations guide and the architecture say so); with no other year's lines
    the size is not known."""
    from remitwatch import story
    store, got = _store(tmp_path, compact, year, old)
    try:
        f = got["DENIED_CONTRACT_RATE"]
        nx = story.next_step(store.conn, f["finding_id"], today=TODAY)
        if old:
            assert (f["expected_cents"], f["shortfall_cents"]) == (9000, 5000), (f["expected_cents"], f["shortfall_cents"], _basis(f))
            assert "own 2025 amount" in _basis(f) and words in _basis(f), _basis(f)
            assert nx["expected_cents"] == 5000, (nx["expected_cents"], nx.get("expected_basis"))
        else:
            assert (f["expected_cents"], f["shortfall_cents"]) == (None, None), (f["expected_cents"], f["shortfall_cents"], _basis(f))
            assert not nx.get("expected_cents")
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("year", [[], ["61.40", "58.10"]], ids=["none", "two"])
@pytest.mark.parametrize("older", [False, True], ids=["no_older_year", "an_older_year_agrees"])
def test_the_middle_of_the_year_beside_it_sizes_a_co147_line_whose_year_has_none(tmp_path, compact, year, older):
    """The year before holds five of the plan's lines that agree on no amount, and the service's own year too few for a middle:
    their middle, $60.00, is the plan's own money and the next figure for the CO-147 line, as for the plan's other denials. The gate
    refused it, so the line paid 40.00 had no size, in a store where two agreeing lines of an older year had sized it before."""
    from remitwatch import story
    store, got = _store(tmp_path, compact, year, THREE + ["62.00", "57.50"], older=["59.00", "59.00"] if older else [])
    try:
        f, ref = got["DENIED_CONTRACT_RATE"], got["DENIED_REFERRAL"]
        assert (f["expected_cents"], f["shortfall_cents"]) == (6000, 2000), (f["expected_cents"], f["shortfall_cents"], _basis(f))
        assert "own 2025 median" in _basis(f) and "no rate of" not in _basis(f), _basis(f)
        assert ref["shortfall_cents"] == 6000, (ref["shortfall_cents"], _basis(ref))
        assert story.next_step(store.conn, f["finding_id"], today=TODAY)["expected_cents"] == 2000
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_co147_line_the_plan_denied_in_full_is_a_credentialing_denial_sized_by_the_years_middle(tmp_path, compact):
    """The merge review's L3 (docs/OPERATIONS.md, 'Every day' step 3): the CO-147 sentences hold for the line the plan paid
    or priced (archive rule 8's DENIED_CONTRACT_RATE, whose size is not known with three of the year's lines that do not
    agree). A CO-147 line the plan denied in full is detection's credentialing denial (DENIED_PROVIDER), sized like the
    plan's other denials by the middle of the year's own lines ($60.00), in the list and the drawer alike."""
    from remitwatch import story
    store, got = _store(tmp_path, compact, THREE, OTHER, whole=True)
    try:
        f = got["DENIED_PROVIDER"]
        assert f["payer_kind"] == "medicaid" and f["carc"] == "147", (f["payer_kind"], f["carc"])
        assert (f["expected_cents"], f["shortfall_cents"]) == (6000, 6000), (f["expected_cents"], f["shortfall_cents"], _basis(f))
        assert "own 2026 median" in _basis(f), _basis(f)
        assert story.next_step(store.conn, f["finding_id"], today=TODAY)["expected_cents"] == 6000
        assert got["DENIED_CONTRACT_RATE"]["shortfall_cents"] is None       # the paid line beside it: its size not known
    finally:
        store.close()
