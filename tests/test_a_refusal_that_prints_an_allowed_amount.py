"""One insurer prints an "allowed" amount beside a service it refuses, most often the whole charge (30 Dec 2026, invented data). A service refused
as a duplicate was then on no list, whatever became of it: the second of two lesions, a service never paid at all. And that amount took the first
place among the claim's surgeries, so a short payment of the surgery it did pay read as the half price of a second one. The answer reads the same
whichever amount it prints, or none. Both kinds of store."""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from remitwatch import archive_rules, codes, detect, part_cut, plan_price, story
from tests import test_the_group_an_answer_is_filed_under as G
from tests.m1_ledger_helpers import World, brief
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import usual, who

PCN, NEW, OTHER = "CB0000300C017", "CB0000300C024", "CB0000301C017"
SCAN, CHARGE = "77280", "180.00"                    # a service the insurer pays more than once a day
D1, D2, D3 = "20260420", "20260520", "20260620"
TODAY = "2026-07-20"
PRINTS = {"no amount": None, "its price": "60.00", "the whole charge": CHARGE}


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    got = World(tmp_path, request.param)
    got.remit(usual(SCAN, CHARGE, "60.00", 100), "20260320")
    got.remit([_answer(PAID(), PAID(":76"), pcn=f"CB00009{i:02d}C017", who=who(900 + i)) for i in range(8)], "20260321")
    return got


def _answer(*lines, pcn: str = PCN, status: str = "1", code: str = SCAN, **kw) -> str:
    """A claim's answer: each line (paid, reasons, allowed, modifiers) or (paid, reasons, allowed, modifiers, code)."""
    paid = sum(float(l[0]) for l in lines)
    return clm(pcn, status, f"{float(CHARGE) * len(lines):.2f}", f"{paid:.2f}",
               "".join(sv(l[4] if len(l) > 4 else code, CHARGE, l[0], 1, l[1], allowed=l[2], mods=l[3]) for l in lines), payer_ctl="PC300", **kw)


def PAID(mods: str = "") -> tuple:
    return "60.00", "CAS*CO*45*120.00~", "60.00", mods


def LEFT(mods: str = "") -> tuple:
    """Allowed, and all of it on the patient's deductible."""
    return "0.00", "CAS*CO*45*120.00~CAS*PR*1*60.00~", "60.00", mods


def NO(why: str, mods: str = "") -> tuple:
    return "0.00", f"CAS*{why}*{CHARGE}~", "?", mods


COPY, CLOSED = "OA*18", ("DENIED_DUPLICATE_UNPAID", "done", "applied_to_patient_share")
OPEN = ("DENIED_DUPLICATE_UNPAID", "work_now", "open")
# what the insurer sent, day by day -> the claim's items (signal, state, rule), and whether the refused line is another lesion of its own claim
STORIES = {
    "a copy of a claim it paid": ({D1: [_answer(PAID())], D2: [_answer(NO(COPY), pcn=NEW)]}, [], False),
    "a copy of a claim it left on the deductible": ({D1: [_answer(LEFT())], D2: [_answer(NO(COPY), pcn=NEW)]}, [CLOSED], False),
    "two lesions, one paid": ({D1: [_answer(PAID(), NO(COPY, ":59"))]}, [OPEN], True),
    "two lesions, one paid, refused as CO-18": ({D1: [_answer(PAID(), NO("CO*18", ":59"))]}, [OPEN], True),
    "two lesions, one on the deductible": ({D1: [_answer(LEFT(), NO(COPY, ":59"))]}, [OPEN], True),
    "two lesions, the first one refused": ({D1: [_answer(NO(COPY), LEFT(":59"))]}, [OPEN], True),
    "two lesions, one on the deductible, then the other too": (
        {D1: [_answer(LEFT(), NO(COPY, ":59"))], D2: [_answer(LEFT(), LEFT(":59"), pcn=NEW)]}, [("DENIED_DUPLICATE_UNPAID", "done", "auto_closed")], True),
    "two lesions, both paid when sent again": ({D1: [_answer(PAID(), NO(COPY, ":59"))], D2: [_answer(NO(COPY), PAID(":76"), pcn=NEW)]}, [], False),
    "a copy of a claim of two lesions it paid": ({D1: [_answer(PAID(), PAID(":59"))], D2: [_answer(NO(COPY), NO(COPY, ":59"), pcn=NEW)]}, [], False),
    "a copy of a claim of two lesions on the deductible": (
        {D1: [_answer(LEFT(), LEFT(":59"))], D2: [_answer(NO(COPY), NO(COPY, ":59"), pcn=NEW)]}, [CLOSED, CLOSED], False),
    "never paid": ({D1: [_answer(NO(COPY))]}, [OPEN], False),
    "refused, then refused as a copy": ({D1: [_answer(NO("CO*50"))], D2: [_answer(NO(COPY), pcn=NEW)]}, [("DENIED_MEDICAL_NECESSITY", "work_now", "open")], False),
}


def _send(w: World, days: dict, allowed: str | None) -> None:
    said = f"AMT*B6*{allowed}~" if allowed else ""
    for day, claims in days.items():
        w.remit([c.replace("AMT*B6*?~", said) for c in claims], day)


@pytest.mark.parametrize("prints", PRINTS)
@pytest.mark.parametrize("name", STORIES)
def test_a_refusal_as_a_duplicate_reads_the_same_whatever_amount_it_prints(w, name, prints):
    days, want, twin = STORIES[name]
    _send(w, days, PRINTS[prints])
    w.run("r1", today=TODAY)
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["patient_control_number"][:9] == PCN[:9]]
    assert sorted((r["signal"], r["work_state"], r["state_rule"]) for r in mine) == sorted(want), brief(mine)
    assert all(r["shortfall_cents"] == 6000 for r in mine), brief(mine)
    assert [bool(json.loads(r["evidence"]).get("twin")) for r in mine] == [twin] * len(want), [r["evidence"] for r in mine]


@pytest.mark.parametrize("prints", PRINTS)
def test_the_second_lesion_beside_one_on_the_deductible_is_told_apart(w, prints):
    """Its page named the first lesion's answer as this one's: "a copy of the claim, so nothing is owed by the payer"."""
    _send(w, STORIES["two lesions, one on the deductible"][0], PRINTS[prints])
    w.run("r1", today=TODAY)
    (f,) = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["patient_control_number"] == PCN]
    out = story.explain(w.store.conn, f["finding_id"], today=TODAY)
    out = out.get("explain", out)
    assert "another line of its own claim" in f["title"], f["title"]
    said = " ".join([out["verdict"]["sentence"], out["next_step"]["action"], *out["next_step"]["steps"]])
    assert "all of it the patient's share" in said and "copy of the claim" not in said, said


@pytest.mark.parametrize("prints", ["no amount", "the whole charge"])
@pytest.mark.parametrize("pays, short", [("30.00", 3000), ("60.00", None)])
def test_a_whole_charge_printed_beside_a_refusal_is_no_price_to_rank_by(w, prints, pays, short):
    """A biopsy ($60.00) beside a removal the insurer refused: paid $30.00, it is $30.00 short, for no other surgery was paid that day."""
    for i, (code, start) in enumerate({"11102": 300, "17110": 500}.items()):
        w.remit(usual(code, CHARGE, "60.00", start, n=60), f"2026032{i + 2}")
    cut = f"CAS*CO*45*{float(CHARGE) - float(pays):.2f}~"
    days = {D1: [_answer((pays, cut, pays, "", "11102"), (*NO("CO*50"), "17110"), pcn=OTHER)]}
    _send(w, days, PRINTS[prints])
    w.run("r1", today=TODAY)
    mine = {r["procedure_code"]: r for r in w.rows("COALESCE(stale, 0) = 0") if r["patient_control_number"] == OTHER}
    got = mine.get("11102")
    assert (got and got["shortfall_cents"]) == short, brief(list(mine.values()))
    assert mine["17110"]["shortfall_cents"] == 3000, brief(list(mine.values()))          # (a second surgery beside it is paid at half)


# ------------------------------------------------------------------------------------------------ one place for all: the store
def _lines(w: World) -> dict:
    return {(r[0], r[1]): (r[2], json.loads(r[3] or "{}")) for r in w.store.conn.execute(
        "SELECT procedure_code, charge_cents, allowed_cents, other_amounts FROM lines WHERE patient_control_number = ?", (OTHER,))}


def _printed(w: World) -> None:
    """A removal refused with the whole charge printed as allowed, one refused with its price printed, a biopsy paid, and a visit left on the
    deductible at its whole charge."""
    w.remit([_answer(("0.00", f"CAS*PR*204*{CHARGE}~", CHARGE, "", "17110"), ("0.00", f"CAS*CO*50*{CHARGE}~", "60.00", "", "17000"),
                     (*PAID(), "11102"), ("0.00", f"CAS*PR*1*{CHARGE}~", CHARGE, "", "99213"), pcn=OTHER)], D1)


KEPT = {("17110", 18000): (None, {"B6": 18000}), ("17000", 18000): (6000, {}), ("11102", 18000): (6000, {}), ("99213", 18000): (18000, {})}


def test_the_store_keeps_no_price_for_a_refusal_that_prints_the_whole_charge(w):
    """Every rule, page and figure reads the store. The amount as the insurer printed it stays beside the line."""
    _printed(w)
    assert _lines(w) == KEPT


def test_a_store_from_before_reads_its_lines_again_once(w):
    from remitwatch.store import ALLOWED_META, recheck_allowed
    _printed(w)
    c = w.store.conn
    c.execute("UPDATE lines SET allowed_cents = 18000, other_amounts = NULL WHERE procedure_code = '17110' AND patient_control_number = ?", (OTHER,))
    c.execute("DELETE FROM meta WHERE key = ?", (ALLOWED_META,))
    c.commit()
    w.run("r1", today=TODAY)                                # (the analysis starts with it)
    assert _lines(w) == KEPT
    assert recheck_allowed(c) == 0
    c.execute("UPDATE lines SET allowed_cents = 18000 WHERE procedure_code = '17110' AND patient_control_number = ?", (OTHER,))
    assert recheck_allowed(c) == 0, "read once: a store read by this rule is not read again"
    c.execute("UPDATE meta SET value = 'an older rule' WHERE key = ?", (ALLOWED_META,))
    assert recheck_allowed(c) == 1 and _lines(w) == KEPT


def test_reasons_that_stand_on_the_claim_alone_count_for_its_lines(w):
    """Some insurers refuse the whole claim in one entry of the claim itself, none on the line."""
    w.remit([_answer(("0.00", "", CHARGE, "", "17110"), pcn=OTHER, status="4", claim_cas=f"CAS*CO*27*{CHARGE}~")], D1)
    assert _lines(w) == {("17110", 18000): (None, {"B6": 18000})}
    c = w.store.conn
    c.execute("UPDATE lines SET allowed_cents = 18000 WHERE patient_control_number = ?", (OTHER,))
    c.execute("DELETE FROM meta WHERE key = 'allowed:rule'")
    w.run("r1", today=TODAY)
    assert _lines(w)["17110", 18000][0] is None


@pytest.mark.parametrize("prints", ["no amount", "the whole charge"])
def test_the_page_of_a_half_paid_surgery_ranks_it_by_no_printed_charge(w, prints):
    """A biopsy paid at half beside a removal the insurer refused as the patient's to pay: its page said that the removal "is valued higher (allowed
    $180.00)", which would explain the half. Nothing was allowed for it, so the biopsy was the day's first and only surgery."""
    for i, (code, start) in enumerate({"11102": 300, "17110": 500}.items()):
        w.remit(usual(code, CHARGE, "60.00", start, n=60), f"2026032{i + 2}")
    _send(w, {D1: [_answer(("30.00", "CAS*CO*45*150.00~", "30.00", "", "11102"), (*NO("PR*50"), "17110"), pcn=OTHER)]}, PRINTS[prints])
    w.run("r1", today=TODAY)
    (f,) = [r for r in w.rows("COALESCE(stale, 0) = 0 AND work_state = 'work_now'") if r["patient_control_number"] == OTHER]
    assert (f["procedure_code"], f["shortfall_cents"]) == ("11102", 3000), brief([f])
    out = story.explain(w.store.conn, f["finding_id"], today=TODAY)
    out = out.get("explain", out)
    said = " ".join([out["verdict"]["sentence"], out["next_step"]["action"], *out["next_step"]["steps"]])
    assert "valued higher" not in said and "17110 (refused)" in said, said


# ------------------------------------------------------------------------------------------------ a short payment the insurer's next answer explains
def _priced(cents: str, code: str) -> tuple:
    return cents, f"CAS*CO*45*{float(CHARGE) - float(cents):.2f}~", cents, "", code


REFUSED = (*NO("PR*50"), "17110")
# the insurer's usual prices of the removal and of the biopsy, and what it pays the biopsy as the day's second surgery
PRICES = {"the removal is dearer": ("60.00", "40.00", "20.00"), "the biopsy is dearer": ("56.00", "60.00", "30.00")}
# its answers after the first one, which refused the removal and paid the biopsy at half -> whether the other half is still asked for
BOTH, ALONE, WHOLE = "both paid", "the removal refused, the biopsy at half", "the removal refused, the biopsy in full"
LATER_ANSWERS = {(BOTH,): False, (ALONE,): True, (WHOLE,): False, (ALONE, BOTH): False, (BOTH, ALONE): True, (BOTH, ALONE, BOTH): False}


@pytest.mark.parametrize("prints", ["no amount", "the whole charge"])
@pytest.mark.parametrize("prices", PRICES)
@pytest.mark.parametrize("name", LATER_ANSWERS, ids=[", then ".join(k) for k in LATER_ANSWERS])
def test_a_half_price_ends_when_the_insurers_next_answer_explains_it(w, name, prices, prints):
    """A biopsy paid at half as the day's second surgery beside a removal refused as the patient's to pay is asked for in full. Where the insurer
    then takes the answer back and pays the removal too, the half was right: the item went on asking for the other half (30 Dec 2026)."""
    removal, biopsy, half = PRICES[prices]
    w.remit(usual("11102", CHARGE, biopsy, 300, n=60), "20260322")
    w.remit(usual("17110", CHARGE, removal, 500, n=60), "20260323")
    says = {BOTH: (_priced(removal, "17110"), _priced(half, "11102")), ALONE: (REFUSED, _priced(half, "11102")), WHOLE: (REFUSED, _priced(biopsy, "11102"))}
    short, was = round(100 * (float(biopsy) - float(half))), says[ALONE]
    _send(w, {D1: [_answer(*was, pcn=OTHER)]}, PRINTS[prints])
    w.run("r1", today="2026-04-25")
    mine = lambda: [r for r in w.rows("COALESCE(stale, 0) = 0 AND work_state = 'work_now'") if r["patient_control_number"] == OTHER]     # noqa: E731
    assert [(r["procedure_code"], r["shortfall_cents"]) for r in mine()] == [("11102", short)], brief(mine())
    for i, now in enumerate(name):
        said = f"AMT*B6*{PRINTS[prints]}~" if PRINTS[prints] else ""
        w.remit([c.replace("AMT*B6*?~", said) for c in (_back(*was), _answer(*says[now], pcn=OTHER))], f"20260{5 + i}20")
        was = says[now]
        w.run(f"r{i + 2}", today=f"2026-0{5 + i}-25")
    assert [(r["procedure_code"], r["shortfall_cents"]) for r in mine()] == ([("11102", short)] if LATER_ANSWERS[name] else []), brief(mine())


def test_only_a_reason_that_says_the_payment_was_right_closes_the_item():
    """What the line rules set a payment aside for says that it was right, or it says nothing: no price to compare it with, or another item that
    holds the money (GitHub's run of 30 Dec 2026: units paid short again were read as right, because the item a biller worked holds them)."""
    x = SimpleNamespace(line_key="L9")
    for sig in ("UNDERPAID_VS_OWN_RATE", "MPPR_EXCESS"):
        for why in archive_rules.FOUND_RIGHT:
            assert archive_rules._found_right(x, {detect._fid(sig, "L9"): why})
        for why in ("on_patient_carried_by_worked", "on_patient_reversed", "later_year_rate", "after_other_payer_not_rated", "em25_policy",
                    "physician_at_np_price_routine", "short_no_plan_price", "plan_price_unknown", "small_short_other_day", "part_cut_no_price"):
            assert not archive_rules._found_right(x, {detect._fid(sig, "L9"): why}), why
    assert not archive_rules._found_right(x, {}) and not archive_rules._found_right(x, {detect._fid("UNDERPAID_VS_OWN_RATE", "L8"): "mppr_paid_its_share"})


def test_each_of_those_reasons_is_one_the_line_rules_give():
    """A reason renamed in the rules would drop out of the list without a word."""
    said = "".join(Path(m.__file__).read_text(encoding="utf-8") for m in (detect, plan_price, part_cut))
    assert not [why for why in archive_rules.FOUND_RIGHT if f'"{why}"' not in said]


def _back(*lines) -> str:
    """The reversal of an answer: every amount turned round."""
    turn = lambda s: re.sub(r"(\*)(\d+\.\d\d)", r"\1-\2", s)      # noqa: E731
    paid = sum(float(l[0]) for l in lines)
    return clm(OTHER, "22", f"-{float(CHARGE) * len(lines):.2f}", f"-{paid:.2f}",
               "".join(sv(l[4], f"-{CHARGE}", f"-{l[0]}" if float(l[0]) else "0.00", 1, turn(l[1]), allowed=l[2] if l[2] == "?" else f"-{l[2]}", mods=l[3])
                       for l in lines), payer_ctl="PC300")


# ------------------------------------------------------------------------------------------------ every situation of the comparison of the groups
@pytest.mark.parametrize("why, remark, kind", [("CO*50", "", "file"), ("OA*18", "", "compact"), ("CO*22", "", "compact"), ("PR*204", "", "file")],
                         ids=["not needed", "a duplicate", "another insurer first", "not covered"])
@pytest.mark.parametrize("name", [n for n in G.SITUATIONS if "allowed amount" not in n])
def test_every_refusal_reads_the_same_with_the_whole_charge_printed(tmp_path, monkeypatch, name, why, remark, kind):
    """The stories of tests/test_the_group_an_answer_is_filed_under.py (paid later, taken back, a second insurer, a corrected claim...): the same
    items, amounts, steps, money report and weekly check, whether each refused line prints the whole charge as allowed or no amount."""
    got, answer = {}, G._answer
    for prints in ("", "charge"):
        monkeypatch.setattr(G, "_answer", lambda *a, _p=prints, **kw: answer(*a, **{**kw, "allows": kw.get("allows") or _p}))
        (tmp_path / (prints or "none")).mkdir()
        w = G.World(tmp_path / (prints or "none"), kind)
        w.remit(usual("99214", "210.00", "130.00", 1) + usual("17110", "140.00", "90.00", 200), "20260301")
        G.SITUATIONS[name](w, lambda **kw: G._answer(why, remark, **kw))  # noqa: B023
        w.run("r9", G.TODAY)
        got[prints] = G._pages(w), G._account(w), G._audit(w), G._unlisted(w)
        w.store.close()
    # (an item's own number differs with its file)
    pages = {prints: {k: (v[0], [re.sub(r"\b[0-9a-f]{24}\b", "<item>", x) for x in v[1]]) for k, v in g[0].items()} for prints, g in got.items()}
    assert pages["charge"] == pages[""]
    assert got["charge"][1:] == got[""][1:]


@pytest.mark.parametrize("charge, paid, allowed, adj, nothing", [
    (18000, 0, 18000, [("OA", "18", 18000)], True), (-18000, 0, -18000, [("OA", "18", -18000)], True),        # refused, and that refusal taken back
    (18000, None, 18000, [("CO", "45", 100), ("CO", "97", 17900)], True),
    (18000, 6000, 18000, [("CO", "16", 12000)], False),              # it paid part: what it prints is what it allowed
    (18000, 0, 9000, [("OA", "18", 18000)], False),                  # a price of its own, though it refuses this claim
    (18000, 0, None, [("OA", "18", 18000)], False), (0, 0, 0, [("OA", "18", 0)], False), (None, 0, None, [], False),
    (18000, 0, 18000, [], False), (18000, 0, 18000, [("OA", "23", 18000)], False),         # no reason of its own: the first payer had paid it all
    (18000, 0, 18000, [("CO", "97", 0)], False),                     # a reason that takes nothing
    (18000, 0, 18000, [("PR", "1", 18000)], False), (18000, 0, 18000, [("PR", "2", 5000), ("CO", "16", 13000)], False),      # allowed, and the patient's to pay
    (18000, 0, 18000, [("PR", "204", 18000)], True)])
def test_when_a_printed_charge_is_no_price(charge, paid, allowed, adj, nothing):
    assert codes.nothing_allowed(charge, paid, allowed, adj) is nothing
