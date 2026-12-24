"""
What a Work now item is worth when the question is the payer's rate (the check of 11 Dec 2026: a judge read sampled Work
now items against every raw row of a copy of the practice's data, and a skeptic read each wrong one again). Each group is
a rate the rules got wrong, with the rule that now gives the judge's answer, and cases where the same rule must leave a
real shortfall listed:

  R1  a PA or NP a Medicare Advantage plan paid its full rate, then the PA/NP 85 percent on every line from a date on, on
      more than one remittance: the plan's own pricing for the clinician now (Medicare's rule for PAs and NPs), never a
      short payment on each line since. Guards: the same lines on a commercial plan, a clinician the plan paid in full
      again since, one remittance's batch of visits at 85 percent, and 85 percent here and there among full payments (the
      owner's rule of 24 Nov 2026: short) stay listed.
  R2  a PA or NP a plan pays one share of its rate on every line of every code (here 80 percent, a share the plan pays
      another of its NPs too: probably its second PA/NP rate), though for one code the plan's commonest PA/NP amount is
      its 85 percent one: a line at the clinician's share is no biller's appeal against that amount. By the owner's rule
      of 24 Nov 2026 it joins the clinician's one review for the payer (the owner's question, with its dollars), whose
      note names the other clinicians paid the same share. Guard: a line at another share than the clinician's stays a
      one-off.
  R0  a guard for both: a payer that pays PAs and NPs by the office's state (in full in one state, 85 percent in the
      other) still lists a PA of the full-rate state paid 85 percent (the skeptic's reading of the disputed item: the
      state rule holds, and 85 percent there is short), on a commercial and on a Medicare Advantage plan.
  R3  a line paid short once on a claim whose other line is in the owner's review of the payer's routine lower amount,
      where something shows the payer priced it on that lower schedule (its share of its own rate is the review's, the
      same amount for its code on the review's other claims, or the sequestration the payer takes on its standard claims
      missing from its claim as from the review's): the line is no appeal of its own but the owner's question beside the
      claim's review, which its title and step name, with its own dollars. Guards: a line the schedule did not touch (its
      code paid in full on the review's other claims, its amount and share the line's own) stays a one-off; a review at
      the PA/NP 85 percent (a line's own cut) leaves the line an appeal; a one-off a person worked keeps its item; one
      listed before leaves by its rule, its line on the new review.

Every clinician, member number, claim, amount and date here is invented (tests/test_sizes_and_rates.World and its
builders). Each test runs on the server's store file and on the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_sizes_and_rates import DOC, World, clean, medicare_em  # noqa: E402

PA = "1666666664"               # an invented physician assistant
PA_PROV = "1*ASSISTANT*PHYS"
NP2, NP2_PROV = "1666666665", "1*NURSE*TWO"         # invented nurse practitioners
NP3, NP3_PROV = "1666666667", "1*NURSE*THREE"
MCR = dict(payer="KY MEDICARE", payer_id="15102")
PLAN = dict(payer="AETNA", payer_id="60054")         # filed 16: a Medicare Advantage plan; filed 12: commercial
RATE = {"99213": ("160.00", "90.00"), "99214": ("230.00", "130.00"), "99205": ("260.00", "150.00"), "99212": ("150.00", "70.00")}


def _cents(code: str, share: float) -> str:
    """The amount of `code` at `share` of the plan's full rate, in dollars, rounded to the cent."""
    return f"{round(float(RATE[code][1]) * share, 2):.2f}"


def _typed(w: World, *clinicians: tuple) -> None:
    """Medicare's payments that type the physician and each PA or NP (a PA or NP is paid 85 percent of a physician)."""
    lines = medicare_em(1, 25, DOC, "127.80", "1*DOCTOR*ONE")
    for k, (npi, prov) in enumerate(clinicians):
        lines += medicare_em(40 + 30 * k, 25, npi, "108.63", prov)
    w.remit(lines, "20260301", **MCR)


def _physicians(w: World, cfi: str, codes=("99213", "99214", "99205")) -> None:
    """The plan's full rate: 25 physician visits of each code, early in the year."""
    lines = []
    for k, code in enumerate(codes):
        lines += clean(1000 + 100 * k, 25, code, RATE[code][0], RATE[code][1], cfi=cfi, dos="20260105")
    w.remit(lines, "20260201", **PLAN)


def _pa(start: int, n: int, code: str, share: float, dos: str, cfi: str, npi: str = PA, prov: str = PA_PROV) -> list[str]:
    return clean(start, n, code, RATE[code][0], _cents(code, share), npi=npi, prov=prov, cfi=cfi, dos=dos)


def _short(w: World) -> dict[str, int]:
    """The listed short payments of the plan, by claim: {claim id: shortfall}."""
    return {r["patient_control_number"]: r["shortfall_cents"] for r in
            w.rows("signal='UNDERPAID_VS_OWN_RATE' AND payer_group LIKE 'Aetna%'")}


# ============================================================================================================ R1
MOVED = ["CB0003001C017", "CB0003002C017", "CB0003011C017", "CB0003012C017", "CB0003021C017"]


def _moved_world(tmp_path, kind: str, cfi: str = "16", back_in_full: bool = False, grouped: bool = False) -> World:
    """The plan paid the PA its full rate on 24 visits through spring, then 85 percent on every visit from June 1, on two
    remittances: two 99213, two 99214 and a 99205 (each code's 85 percent amount on too few lines to be a routine amount of
    the plan's).
    With `back_in_full`, a 99213 of June 20 is paid in full again: the plan's pricing of the PA did not stay at 85.
    With `grouped`, an NP the plan pays 85 percent on every visit (ten 99213) makes the PA's 99213 amount one the plan
    pays routinely, and physicians' visits paid in full in July leave the PA's two no reason of their own: they reach the
    routine-rate pass as a short group, whose lines are one-offs there."""
    w = World(tmp_path, kind)
    _typed(w, (PA, PA_PROV), *([(NP3, NP3_PROV)] if grouped else []))
    _physicians(w, cfi)
    w.remit(_pa(2000, 12, "99213", 1, "20260302", cfi) + _pa(2100, 12, "99214", 1, "20260303", cfi), "20260401", **PLAN)
    if grouped:
        w.remit(_pa(2200, 10, "99213", 0.85, "20260304", cfi, NP3, NP3_PROV)
                + clean(1900, 5, "99213", RATE["99213"][0], RATE["99213"][1], cfi=cfi, dos="20260701"), "20260715", **PLAN)
    w.remit(_pa(3001, 2, "99213", 0.85, "20260601", cfi) + _pa(3011, 2, "99214", 0.85, "20260603", cfi), "20260620", **PLAN)
    later = _pa(3021, 1, "99205", 0.85, "20260605", cfi)
    if back_in_full:
        later += _pa(3031, 1, "99213", 1, "20260620", cfi)
    w.remit(later, "20260705", **PLAN)
    return w


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("grouped", [False, True])
def test_r1_a_pa_a_medicare_advantage_plan_moved_to_85_percent_is_paid_the_plans_pa_rate(tmp_path, kind, grouped):
    """Every line of the PA's since June 1 is the PA/NP 85 percent of the plan's rate: no line of them is short, whether
    the line is a one-off of its own or of a short group of the routine-rate pass."""
    w = _moved_world(tmp_path, kind, grouped=grouped)
    w.run(today="2026-08-01")
    assert not any(k.startswith("CB00030") for k in _short(w)), _short(w)
    assert not w.rows("signal IN ('SECOND_RATE','PROVIDER_RATE_GAP')"), [r["title"] for r in w.rows("signal IN ('SECOND_RATE','PROVIDER_RATE_GAP')")]
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r1_the_same_lines_on_a_commercial_plan_are_its_price_for_pas_too(tmp_path, kind):
    """A commercial plan can bring the 85 percent in from one month to the next as well (24 Dec 2026, the hand read,
    remitwatch/plan_price.py): its newest five lines are counted by that name, not listed."""
    w = _moved_world(tmp_path, kind, cfi="12")
    det = w.run(today="2026-08-01")
    assert _short(w) == {} or not _short(w), _short(w)
    assert det.ema_counts.get("short_at_class_price") == len(MOVED), dict(det.ema_counts)
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r1_control_a_pa_paid_in_full_again_since_stays_listed(tmp_path, kind):
    """The plan paid the PA in full again on June 20: the 85 percent lines before it are short, as before."""
    w = _moved_world(tmp_path, kind, back_in_full=True)
    w.run(today="2026-08-01")
    assert sorted(_short(w)) == MOVED, _short(w)
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r1_control_one_remittances_batch_at_85_percent_stays_listed(tmp_path, kind):
    """The plan paid the PA in full on 24 visits, then one remittance paid five visits of one day at 85 percent: the newest
    run of lines, but one batch, no sign the plan kept paying her so. The owner's rule of 24 Nov 2026 holds: a clinician
    paid in full is short when paid 85 percent, so all five stay listed (the review of 11 Dec 2026: they left the list with
    no item until a later full payment broke the run)."""
    w = World(tmp_path, kind)
    _typed(w, (PA, PA_PROV))
    _physicians(w, "16")
    w.remit(_pa(2000, 12, "99213", 1, "20260302", "16") + _pa(2100, 12, "99214", 1, "20260303", "16"), "20260401", **PLAN)
    w.remit(_pa(3001, 3, "99213", 0.85, "20260601", "16") + _pa(3011, 2, "99214", 0.85, "20260601", "16"), "20260705", **PLAN)
    w.run(today="2026-08-01")
    assert sorted(_short(w)) == ["CB0003001C017", "CB0003002C017", "CB0003003C017", "CB0003011C017", "CB0003012C017"], _short(w)
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r1_control_85_percent_here_and_there_among_full_payments_stays_listed(tmp_path, kind):
    """The owner's rule of 24 Nov 2026: a clinician paid in full is short when paid 85 percent. Two such lines between
    full payments (and full payments after them) stay listed."""
    w = World(tmp_path, kind)
    _typed(w, (PA, PA_PROV))
    _physicians(w, "16")
    w.remit(_pa(2000, 12, "99213", 1, "20260302", "16") + _pa(3001, 1, "99213", 0.85, "20260601", "16")
            + _pa(3011, 1, "99214", 0.85, "20260603", "16") + _pa(2100, 12, "99214", 1, "20260610", "16"), "20260705", **PLAN)
    w.run(today="2026-08-01")
    assert sorted(_short(w)) == ["CB0003001C017", "CB0003011C017"], _short(w)
    w.store.close()


# ============================================================================================================ R2
ITEM = "CB0005001C017"


def _two_levels(tmp_path, kind: str, item_share: float = 0.80, item_dos: str = "20260403") -> World:
    """A Medicare Advantage plan that pays its PAs and NPs at two levels: 85 percent of its rate, and 80 percent. On the
    short visit (99212) the other NPs' commonest amount is the 85 percent one (eight lines, three at 80); on the
    99213, 80 percent (fifteen lines, five at 85). The PA is paid 80 percent on six 99213 and three 99214, and
    `item_share` on one 99212 of `item_dos`."""
    w = World(tmp_path, kind)
    _typed(w, (PA, PA_PROV), (NP2, NP2_PROV), (NP3, NP3_PROV))
    _physicians(w, "16", codes=("99213", "99214", "99212"))
    w.remit(_pa(4000, 8, "99212", 0.85, "20260210", "16", NP2, NP2_PROV) + _pa(4010, 3, "99212", 0.80, "20260211", "16", NP3, NP3_PROV)
            + _pa(4100, 15, "99213", 0.80, "20260212", "16", NP3, NP3_PROV) + _pa(4120, 5, "99213", 0.85, "20260213", "16", NP2, NP2_PROV),
            "20260320", **PLAN)
    w.remit(_pa(5100, 6, "99213", 0.80, "20260401", "16") + _pa(5110, 3, "99214", 0.80, "20260402", "16")
            + _pa(5001, 1, "99212", item_share, item_dos, "16"), "20260501", **PLAN)
    return w


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r2_a_pa_paid_her_own_level_on_every_code_is_the_owners_question_not_an_appeal(tmp_path, kind):
    """The PA's 99212 at 80 percent is her level on every code, though the plan's commonest PA/NP amount for a 99212 is
    the 85 percent one. It is no biller's appeal (nor are her 99214s at 80 percent): they are her review for the plan, the
    owner's one question about her level (the owner's rule of 24 Nov 2026), with their dollars ($3.50 and three of $26.00),
    so no money leaves the lists."""
    w = _two_levels(tmp_path, kind)
    w.run(today="2026-06-15")
    got = _short(w)
    assert ITEM not in got and not any(k.startswith("CB000511") for k in got), got
    gap = w.one(f"signal='PROVIDER_RATE_GAP' AND rendering_provider_npi='{PA}'")
    assert gap["category"] == "contract" and gap["ev"]["lines"] == 4, (gap["category"], gap["ev"]["lines"])
    assert gap["shortfall_cents"] == (5950 - 5600) + 3 * (13000 - 10400), gap["shortfall_cents"]
    assert ITEM in [c[0] for c in gap["ev"]["claims"]], gap["ev"]["claims"]
    # the review says the plan pays another of its NPs the same share: probably its second PA/NP rate. Its title gives the
    # same share, and the drawer the same dollars as the list
    assert "80% of its full rate on every line since 2026-04-01" in gap["ev"]["note"] and "second PA/NP rate" in gap["ev"]["note"], \
        gap["ev"]["note"]
    assert "80% of its full rate on 4 claims" in gap["title"], gap["title"]
    from remitwatch import story
    step = story.next_step(w.store.conn, gap["finding_id"], today="2026-06-15")
    assert (step["route"], step["who"], step["expected_cents"]) == ("contract", "Owner", gap["shortfall_cents"]), step
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("item_share,item_dos", [(0.75, "20260330"),     # before her lines at 80: another share than hers
                                                 (0.75, "20260403")])    # her newest line, at another share: no level now
def test_r2_control_a_line_at_another_share_than_the_clinicians_level_stays_listed(tmp_path, kind, item_share, item_dos):
    """The PA's 99212 at 75 percent is no level of hers (her other lines are at 80): it is short against the plan's PA/NP
    amount for it, a one-off as before ($59.50 less $52.50)."""
    w = _two_levels(tmp_path, kind, item_share, item_dos)
    w.run(today="2026-06-15")
    assert _short(w).get(ITEM) == 5950 - 5250, _short(w)
    w.store.close()


# ============================================================================================================ R0
@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("cfi", ["12", "16"])                 # a commercial plan, and a Medicare Advantage plan
def test_r0_a_payer_that_pays_pas_by_the_offices_state_still_lists_a_pa_of_the_full_rate_state_paid_85(tmp_path, kind, cfi):
    """A payer pays a PA in full in Kentucky and 85 percent at the Indiana office (the world of tests/test_office_state_837,
    filed `cfi`). The PA's two newest Kentucky visits are paid 85 percent, while another Kentucky PA is paid in full in the
    same weeks. Her own lines from her Indiana visits on are all at 85 percent, a level across her codes, but the state's
    rate decides: the two Kentucky visits stay short ($15.00 each), a one-off each (the skeptic's reading of the disputed
    item), on a Medicare Advantage plan too."""
    from tests.test_office_state_837 import DOC_KY, IN_FACILITY, PA_IN, PA_KY, clm837, pcns, send
    from tests.test_office_state_837 import PA as KY_PA, PA_PROV as KY_PA_PROV
    pa2, pa2_prov = "1666666668", "1*ASSISTANT*TWO"       # another invented PA
    w = World(tmp_path, kind)
    w.remit(medicare_em(1, 25, DOC, "127.80", "1*DOCTOR*ONE") + medicare_em(40, 25, KY_PA, "108.63", KY_PA_PROV)
            + medicare_em(600, 25, pa2, "108.63", pa2_prov), "20260301", **MCR)
    w.remit(clean(DOC_KY[0], DOC_KY[1], "99213", "156.66", "100.00", dos=DOC_KY[2], cfi=cfi)
            + clean(PA_KY[0], PA_KY[1], "99213", "156.66", "100.00", npi=KY_PA, prov=KY_PA_PROV, dos=PA_KY[2], cfi=cfi)
            + clean(PA_IN[0], PA_IN[1], "99213", "156.66", "85.00", npi=KY_PA, prov=KY_PA_PROV, dos=PA_IN[2], cfi=cfi)
            + clean(400, 2, "99213", "156.66", "85.00", npi=KY_PA, prov=KY_PA_PROV, dos="20260601", cfi=cfi)
            + clean(410, 5, "99213", "156.66", "100.00", npi=pa2, prov=pa2_prov, dos="20260610", cfi=cfi), "20260701", **PLAN)
    send(w, [clm837(p, DOC_KY[2], facility=None, npi=DOC, hl=2 + k) for k, p in enumerate(pcns(DOC_KY[0], DOC_KY[1]))]
         + [clm837(p, PA_KY[2], facility=None, npi=KY_PA, hl=40 + k) for k, p in enumerate(pcns(PA_KY[0], PA_KY[1]))]
         + [clm837(p, PA_IN[2], facility=IN_FACILITY, npi=KY_PA, hl=70 + k) for k, p in enumerate(pcns(PA_IN[0], PA_IN[1]))]
         + [clm837(p, "20260601", facility=None, npi=KY_PA, hl=100 + k) for k, p in enumerate(pcns(400, 2))]
         + [clm837(p, "20260610", facility=None, npi=pa2, hl=110 + k) for k, p in enumerate(pcns(410, 5))], 1)
    w.run(today="2026-08-01")
    got = {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")}
    assert got == {"CB0000400C017": 1500, "CB0000401C017": 1500}, got
    w.store.close()


# ============================================================================================================ R3
CIGNA = dict(payer="CIGNA", payer_id="62308")
LOW, ONE_OFF = "96910", "96920"          # two codes of one claim: the payer's routine lower amount, and the line paid short once
SECOND = "CB0007003C017"


def _two_codes(i: int, low: str, other: str, dos: str, cfi: str = "12", seq: bool = False) -> str:
    """A claim with a 96910 allowed `low` and a 96920 allowed `other` (each paid what was allowed, the rest CO-45; with
    `seq`, less the 2 percent sequestration, CO-253)."""
    from tests.test_sizes_and_rates import clm, sv

    def line(code: str, charge: float, allowed: str) -> tuple[str, float]:
        cut = round(float(allowed) * 0.02, 2) if seq else 0.0
        paid = round(float(allowed) - cut, 2)
        cas = f"CAS*CO*45*{charge - float(allowed):.2f}~" + (f"CAS*CO*253*{cut:.2f}~" if seq else "")
        return sv(code, f"{charge:.2f}", f"{paid:.2f}", allowed, "1", cas, dos), paid
    a, pa = line(LOW, 150, low)
    b, pb = line(ONE_OFF, 300, other)
    return clm(f"CB{i:07d}C017", "1", "450.00", f"{pa + pb:.2f}", a + b, i=i, dos=dos, cfi=cfi)


def _second_schedule(tmp_path, kind: str, low: str = "40.00", other: str = "80.00", at: tuple = (3,), cfi: str = "12",
                     seq: bool = False, seq_low: bool = False) -> World:
    """A payer's standard schedule (25 claims: 96910 at $100.00, 96920 at $200.00) and six later claims it priced on a lower
    schedule: 96910 at `low` on each (a routine lower amount: the owner's review), and on the claims `at` the 96920 at
    `other` (by default $80.00, the review's 40 percent of the rate), on the others at its full $200.00. `cfi`: the plan's
    filing (16, a Medicare Advantage plan); `seq`: the standard claims carry the 2 percent sequestration (CO-253), and with
    `seq_low` the six lower claims too."""
    w = World(tmp_path, kind)
    w.remit([_two_codes(6000 + k, "100.00", "200.00", "20260302", cfi, seq) for k in range(25)], "20260401", **CIGNA)
    w.remit([_two_codes(7000 + k, low, other if k in at else "200.00", "20260601", cfi, seq_low) for k in range(6)], "20260701", **CIGNA)
    return w


def _review_of(w: World, code: str) -> dict:
    return w.one(f"signal='SECOND_RATE' AND procedure_code='{code}'")


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r3_a_line_paid_short_on_a_claim_the_payer_priced_on_its_lower_schedule_is_the_owners_question(tmp_path, kind):
    """The 96920 of a claim whose 96910 is in the owner's review of the payer's lower amount, paid the review's own share of
    its rate (40 percent), is no appeal of its own: the payer priced the claim on that schedule. It is the owner's question
    beside the claim's review, which its note and the drawer's step name with what shows the schedule, with its own
    $120.00, so one request asks about every line of those claims."""
    w = _second_schedule(tmp_path, kind)
    w.run(today="2026-08-01")
    assert not w.rows("signal='UNDERPAID_VS_OWN_RATE'"), [(r["procedure_code"], r["shortfall_cents"]) for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")]
    low, other = _review_of(w, LOW), _review_of(w, ONE_OFF)
    assert low["ev"]["lines"] == 6 and low["shortfall_cents"] == 6 * 6000, (low["ev"]["lines"], low["shortfall_cents"])
    assert other["ev"]["lines"] == 1 and other["shortfall_cents"] == 12000 and [c[0] for c in other["ev"]["claims"]] == [SECOND]
    assert other["ev"]["with_review"] == low["finding_id"] and LOW in other["ev"]["note"], other["ev"]
    assert other["ev"]["schedule_mark"] == "share" and "the same share of its own rate" in other["ev"]["note"], other["ev"]
    from remitwatch import story
    step = story.next_step(w.store.conn, other["finding_id"], today="2026-08-01")
    assert step["route"] == "contract" and step["who"] == "Owner", step
    assert any(low["title"] in s and "the same share of its own rate" in s for s in step.get("steps") or []), step.get("steps")
    assert step["expected_cents"] == other["shortfall_cents"], (step["expected_cents"], other["shortfall_cents"])
    back = story.next_step(w.store.conn, low["finding_id"], today="2026-08-01")
    assert any(f"{ONE_OFF} ($120.00)" in s for s in back.get("steps") or []), back.get("steps")
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r3_a_line_whose_code_the_schedule_did_not_touch_stays_a_one_off(tmp_path, kind):
    """The payer paid the 96920 in full on five of the review's six claims, and $150.00 on the sixth, an amount it pays
    nowhere else and another share of the rate than the review's: nothing shows the lower schedule priced it. It stays a
    one-off appeal of its own ($50.00), on the billers' list, never the owner's question beside the review (the review of 11
    Dec 2026)."""
    w = _second_schedule(tmp_path, kind, other="150.00")
    w.run(today="2026-08-01")
    got = {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")}
    assert got == {SECOND: 5000}, got
    assert not w.rows(f"signal='SECOND_RATE' AND procedure_code='{ONE_OFF}'")
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r3_the_same_amount_on_the_reviews_other_claims_shows_the_schedule(tmp_path, kind):
    """The 96920 paid $150.00 on two of the review's claims (too few for a routine amount of its own): the same amount for the
    code on the review's other claims shows the schedule priced it. Both lines join one review beside the claims' review
    ($50.00 each)."""
    w = _second_schedule(tmp_path, kind, other="150.00", at=(2, 3))
    w.run(today="2026-08-01")
    assert not w.rows("signal='UNDERPAID_VS_OWN_RATE'"), [(r["procedure_code"], r["shortfall_cents"]) for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")]
    other = _review_of(w, ONE_OFF)
    assert (other["ev"]["lines"], other["shortfall_cents"], other["ev"]["schedule_mark"]) == (2, 10000, "amount"), other["ev"]
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("seq_low", [False, True])
def test_r3_a_claim_missing_the_sequestration_the_payer_takes_shows_the_schedule(tmp_path, kind, seq_low):
    """A Medicare Advantage plan takes the 2 percent sequestration (CO-253) on its standard claims; its six lower-schedule
    claims carry none (the judge's mark of the payer's second schedule). The 96920 at $150.00 on one of them, though at
    another share and an amount the plan pays nowhere else, was priced with its claim: the owner's question beside the
    claims' review. Guard: where the lower claims carry the sequestration too, nothing marks the line: a one-off."""
    w = _second_schedule(tmp_path, kind, other="150.00", cfi="16", seq=True, seq_low=seq_low)
    w.run(today="2026-08-01")
    got = {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")}
    if seq_low:
        assert got == {SECOND: 5000}, got
        assert not w.rows(f"signal='SECOND_RATE' AND procedure_code='{ONE_OFF}'")
    else:
        assert not got, got
        other = _review_of(w, ONE_OFF)
        assert (other["ev"]["lines"], other["shortfall_cents"], other["ev"]["schedule_mark"]) == (1, 5000, "no_sequestration"), other["ev"]
        assert "sequestration" in other["ev"]["note"], other["ev"]["note"]
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r3_control_a_line_beside_a_review_at_the_pa_np_85_percent_stays_a_one_off(tmp_path, kind):
    """A review of the claim's other line at 85 percent of the rate is a PA's or NP's rate, a line's own, not the claim's
    schedule: the 96920 paid short at the same 85 percent stays a one-off appeal of its own ($30.00), as before."""
    w = _second_schedule(tmp_path, kind, low="85.00", other="170.00")
    w.run(today="2026-08-01")
    got = {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")}
    assert got == {SECOND: 3000}, got
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r3_control_a_one_off_a_person_worked_keeps_its_item(tmp_path, kind):
    """The claim came first on its own (its 96920 a one-off of $120.00) and a person worked that item. The payer's other
    claims on the lower schedule came after: the person's item stays the line's, with its work, never moved."""
    w = World(tmp_path, kind)
    w.remit([_two_codes(6000 + k, "100.00", "200.00", "20260302") for k in range(25)], "20260401", **CIGNA)
    w.remit([_two_codes(7003, "40.00", "80.00", "20260601")], "20260610", **CIGNA)
    w.run(today="2026-07-01")
    w.store.conn.execute("UPDATE findings SET notes='asked the payer' WHERE patient_control_number=? AND procedure_code=? "
                         "AND COALESCE(stale,0)=0", (SECOND, ONE_OFF))
    w.store.conn.commit()
    w.remit([_two_codes(7000 + k, "40.00", "200.00", "20260601") for k in (0, 1, 2, 4, 5)], "20260701", **CIGNA)
    w.run(today="2026-08-01")
    item = w.one(f"patient_control_number='{SECOND}' AND procedure_code='{ONE_OFF}'")
    assert (item["signal"], item["shortfall_cents"], item["notes"]) == ("UNDERPAID_VS_OWN_RATE", 12000, "asked the payer"), \
        (item["signal"], item["shortfall_cents"], item["notes"])
    assert _review_of(w, LOW)["ev"]["lines"] == 6 and not w.rows(f"signal='SECOND_RATE' AND procedure_code='{ONE_OFF}'")
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r3_a_one_off_listed_before_leaves_by_its_rule_with_its_line_on_the_new_review(tmp_path, kind):
    """The claim came first on its own (its 96920 listed as a one-off nobody worked); the payer's other claims on the lower
    schedule came after. The one-off leaves the list by its rule (the self-check finds no item vanished and keeps none),
    and its line and dollars are on the owner's review of the 96920."""
    w = World(tmp_path, kind)
    w.remit([_two_codes(6000 + k, "100.00", "200.00", "20260302") for k in range(25)], "20260401", **CIGNA)
    w.remit([_two_codes(7003, "40.00", "80.00", "20260601")], "20260610", **CIGNA)
    w.run(today="2026-07-01")
    old = w.one(f"patient_control_number='{SECOND}' AND procedure_code='{ONE_OFF}'")
    assert old["signal"] == "UNDERPAID_VS_OWN_RATE" and old["work_state"] == "work_now", (old["signal"], old["work_state"])
    w.remit([_two_codes(7000 + k, "40.00", "200.00", "20260601") for k in (0, 1, 2, 4, 5)], "20260701", **CIGNA)
    det = w.run(today="2026-08-01")
    assert det.retired.get(old["finding_id"]) == "claim_on_second_schedule", det.retired.get(old["finding_id"])
    vanished = next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")
    assert det.selfcheck["kept"] == 0 and vanished["n"] == 0, (det.selfcheck["kept"], vanished)
    review = _review_of(w, ONE_OFF)
    assert old["line_key"] in review["ev"]["line_keys"] and review["shortfall_cents"] == 12000
    assert not w.rows(f"finding_id='{old['finding_id']}' AND work_state='work_now'")
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_r3_the_owners_review_of_such_a_line_keeps_naming_the_claims_review_once_worked(tmp_path, kind):
    """The owner marked the 96920's review in progress: the next run keeps it with its line and dollars, still naming the
    review of the claim's 96910 (its evidence, its title and the drawer's step)."""
    w = _second_schedule(tmp_path, kind)
    w.run(today="2026-08-01")
    fid = _review_of(w, ONE_OFF)["finding_id"]
    w.store.conn.execute("UPDATE findings SET notes='asked the payer about both' WHERE finding_id=?", (fid,))
    w.store.conn.commit()
    w.run(today="2026-08-02")
    other, low = _review_of(w, ONE_OFF), _review_of(w, LOW)
    assert (other["finding_id"], other["shortfall_cents"], other["notes"]) == (fid, 12000, "asked the payer about both")
    assert other["ev"]["with_review"] == low["finding_id"] and "lower schedule of the 96910 review" in other["title"], other["title"]
    from remitwatch import story
    step = story.next_step(w.store.conn, fid, today="2026-08-02")
    assert any(low["title"] in s for s in step.get("steps") or []), step.get("steps")
    w.store.close()
