"""
What a Work now item is worth (the check of 11 Dec 2026: a judge read sampled Work now items against every raw row of a
copy of the practice's data, and a skeptic read each wrong one again). Each group here is an amount the rules got wrong,
with the rule that now gives the judge's answer, and a case where the same rule must leave a real amount as it was:

  P1   a line the payer priced on its own answer and then denied (the charge less its contractual reduction, CO-45, and
       the rest denied: an authorization, a coding reason): it is worth the price the payer put on it there, never the
       payer group's usual rate or a typical amount of other plans. The drawer already said so; the list did not.
  P2   a lesion billed twice that Medicare split across two claims (MA15), one line denied as the other's duplicate and
       the other paid in full on the other claim: reopened, the denied lesion is the day's second procedure, paid at
       Medicare's share for it (half), never the first's full rate. The day's ranking read the claim's own lines and the
       patient's other bills, never the other half of a split claim.
  T1   the same lesions in EMA, where both units are one line: EMA's posting of the paid lesion's remittance (its payment
       with its own CO-45 and CO-253, the same day) is that answer, never anyone's work on the denied one. The trace read
       the CO-253 as a contractual adjustment someone posted, held the item 30 days and brought it back as a follow-up.
       The same when the denial carried the payer's own CO-45 too: EMA keeps one row of the reason for the line, over the
       two days it posted the two answers, and that row is what the answers carry.
  Y1   a denial of a service of this year, by a payer whose lines of the code this year agree on no one rate: sized by the
       middle of the payer's own lines of this year in the line's own schedule, never by the few agreeing amounts of an
       older year, and never by the lines of an employer plan the payer pays on a schedule of its own.
  S1   a visit denied as bundled whose payer allowed the same visit (code and modifiers) on the same patient's claim a week
       later, under the same plan and clinician, in the same setting: where the payer's usual rate for the code rests on too
       few lines to back it, that allowed amount is what the payer pays this member's plan for the visit at that time, and
       sizes the item. Never a visit billed from a hospital department, nor, where the payer pays PAs and NPs by the
       office's state, a PA's visit at an office in the other state.
  E1   a priced line denied for a coding reason that EMA closed with two contractual adjustments: the answer's own CO-45
       the day it posted, and the rest of the line taken off as CO-45 months later. The line closed later, by the second:
       EMA's outcome is "taken off as contractual later", dated that day, and the step says to reverse that adjustment
       (it read "taken as contractual the day the remittance posted", from the first). The same when the claim was
       answered again after that day and the item rests on the later answer; and a later answer's own CO-45, posted with
       it, is no person's closing of the line.

Every claim, member number, amount and date here is invented (tests/test_remitwatch.remit, tests/test_features.svc).
Each test runs on the server's store file and on the compact in-memory store the serverless cycle builds and analyses.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec, ema_ledger as el, ema_reports as er, hindsight, story  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.test_features import NPI, claim, svc  # noqa: E402
from remitwatch.x12_837 import DDL as DDL_837  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_ema_wiring import D, SALT_HEX, adj, charge, items, load, pay, remit, run  # noqa: E402
from tests.test_listed_once import CIGNA, KINDS, MEDICARE_KY, _add, _store  # noqa: E402

# ============================================================================================================ P1
# A line the payer priced and denied on one answer: CO-45 takes the charge down to the payer's price, and a denial reason
# (CO-197 no authorization, CO-236 or OA-4 a coding reason) takes the rest. Reversing the denial pays that price. The list
# sized it by the payer group's usual rate (or another plan's typical amount), above what the payer itself priced.
PRICED = "CB0000711C017"
BIOPSY, B_CHARGE, B_RATE = "11104", "210.00", "120.00"


def _biopsies(start: int = 1) -> list[str]:
    """25 biopsies the payer paid at its usual rate a week before the visit below: the rate a denial is sized by."""
    co = f"{float(B_CHARGE) - float(B_RATE):.2f}"
    return [claim(start + i, svc(BIOPSY, B_CHARGE, B_RATE, B_RATE, f"CAS*CO*45*{co}~", dos="20260907"), dos="20260907")
            for i in range(25)]


def _priced_visit(tmp_path, kind: str, cas: str):
    """The payer's baseline for the biopsy, then one visit: the biopsy answered with nothing paid and `cas`."""
    s = _store(tmp_path, kind)
    _add(s, tmp_path, _biopsies(), pay_date="20260910", **CIGNA)
    line = svc(BIOPSY, B_CHARGE, "0.00", None, cas, dos="20260914")
    _add(s, tmp_path, [f"CLP*{PRICED}*1*{B_CHARGE}*0.00*0.00*12*PCN71101*11~NM1*QC*1*SAMPLE*PAT****MI*M00000711~"
                       f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~DTM*232*20260914~{line}"], pay_date="20260928", **CIGNA)
    return s


def _priced_item(s) -> dict:
    got = s.query("SELECT finding_id, signal, status, expected_cents, shortfall_cents FROM findings WHERE patient_control_number=? "
                  "AND procedure_code=? AND COALESCE(stale,0)=0", (PRICED, BIOPSY))
    assert len(got) == 1, got
    return got[0]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cas,signal", [("CAS*CO*45*114.60~CAS*CO*197*95.40~", "DENIED_AUTH"),
                                        ("CAS*CO*45*114.60~CAS*OA*4*95.40~", "DENIED_CODING"),
                                        ("CAS*CO*45*114.60~CAS*CO*236*95.40~", "PROCEDURE_BUNDLED")])
def test_p1_a_denial_the_payer_priced_on_its_answer_is_worth_that_price(tmp_path, kind, cas, signal):
    """The payer priced the biopsy at $95.40 ($210.00 less CO-45 $114.60) and denied $95.40: the item is $95.40 in the
    list and in the drawer, though the payer's usual rate for the code is $120.00."""
    s = _priced_visit(tmp_path, kind, cas)
    Detector(s, run_id="t", today="2026-11-24").run()
    got = _priced_item(s)
    assert (got["signal"], got["status"], got["expected_cents"], got["shortfall_cents"]) == (signal, "open", 9540, 9540)
    nxt = story.explain(s.conn, got["finding_id"], today="2026-11-24")["next_step"]
    assert nxt["expected_cents"] == 9540 and "CO-45" in (nxt.get("expected_basis") or ""), nxt.get("expected_basis")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("cas", ["CAS*CO*197*210.00~",                          # no price on the answer: the whole charge denied
                                 "CAS*CO*45*114.60~CAS*CO*197*50.00~"])         # the answer does not account for the charge
def test_p1_control_a_denial_with_no_price_of_the_payers_keeps_the_usual_rate(tmp_path, kind, cas):
    """Guards: a denial of the whole charge (no CO-45: the answer prices nothing), and an answer whose amounts do not add up
    to the charge, are sized by the payer's usual rate, as before."""
    s = _priced_visit(tmp_path, kind, cas)
    Detector(s, run_id="t", today="2026-11-24").run()
    got = _priced_item(s)
    assert (got["signal"], got["expected_cents"], got["shortfall_cents"]) == ("DENIED_AUTH", 12000, 12000)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_p1_a_price_above_the_usual_rate_on_this_very_answer_is_what_the_item_is_worth(tmp_path, kind):
    """The payer priced the biopsy above its usual rate on this answer ($150.00): its own word on this very line comes before what
    it usually allows, on the list and in the drawer (the hand read of 24 Dec 2026: the usual price was read on other plans)."""
    s = _priced_visit(tmp_path, kind, "CAS*CO*45*60.00~CAS*CO*197*150.00~")
    Detector(s, run_id="t", today="2026-11-24").run()
    got = _priced_item(s)
    assert (got["signal"], got["expected_cents"], got["shortfall_cents"]) == ("DENIED_AUTH", 15000, 15000)
    nxt = story.explain(s.conn, got["finding_id"], today="2026-11-24")["next_step"]
    assert nxt["expected_cents"] == 15000, nxt["expected_cents"]
    s.close()


# ============================================================================================================ P2
# Medicare's baseline for a destruction code: 25 days it paid once at its rate, 20 days it paid twice, the second line cut
# to half (CO-59), so its share for a later procedure (50%) is learned. Then one bill: the claim file sends the code on two
# lines; Medicare splits the claim (MA15), denies one line as an exact duplicate (OA-18) on one remittance and pays the
# other in full, with no cut, on the next.
SPLIT = "CB0000720C017"
LESION, L_CHARGE, L_RATE, L_DOS = "17272", "290.00", "150.00", "20260810"


def _l_day(days: int, iso: bool = False) -> str:
    d = dt.date(2026, 8, 10) + dt.timedelta(days=days)
    return d.isoformat() if iso else d.strftime("%Y%m%d")


def _lesion(dos: str, cut: bool = False, mods: str = "") -> str:
    co = f"{float(L_CHARGE) - float(L_RATE):.2f}"
    if cut:
        return svc(LESION, L_CHARGE, "58.80", "75.00", f"CAS*CO*45*{co}~CAS*CO*59*75.00~CAS*CO*253*1.20~CAS*PR*2*15.00~", dos=dos, mods=mods)
    return svc(LESION, L_CHARGE, "117.60", L_RATE, f"CAS*CO*45*{co}~CAS*CO*253*2.40~CAS*PR*2*30.00~", dos=dos, mods=mods)


def _medicare_days() -> list[str]:
    before = _l_day(-9)
    return ([claim(300 + i, _lesion(before), cfi="MB", dos=before) for i in range(25)]
            + [claim(400 + i, _lesion(before) + _lesion(before, cut=True), cfi="MB", dos=before) for i in range(20)])


def _send_twice(s, mods: str = "", codes: tuple = (LESION, LESION)) -> None:
    """The bill's claim file: the lesion code on two lines of one send (two lesions), or the `codes` given, a line each."""
    s.conn.executescript(DDL_837)
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id, "
                   "total_charge_cents, service_date, line_count) VALUES (?,?,?,?,?,?,?,?,?)",
                   ("s720", SPLIT, _l_day(3, iso=True), "1", "KY MEDICARE", "MCRKY", 58000, _l_day(0, iso=True), 2))
    s.conn.executemany("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, "
                       "charge_cents, units, service_date) VALUES (?,?,?,?,?,?,?,?,?)",
                       [(f"s720-{i}", "s720", SPLIT, i + 1, c, mods, 29000, 1, _l_day(0, iso=True)) for i, c in enumerate(codes)])
    s.conn.commit()


def _half(lines: str, paid: str, n: int, split: bool = True, status: str = "1") -> str:
    """One claim the payer made of the bill (MA15 when it split it)."""
    return (f"CLP*{SPLIT}*{status}*{L_CHARGE}*{paid}*0.00*MB*PCN7200{n}*11~NM1*QC*1*SAMPLE*PAT****MI*M00000720~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~{'MOA***MA15~' if split else ''}DTM*232*{L_DOS}~{lines}")


def _split_visit(tmp_path, kind: str, *, mods: str = "", other: str | None = None, split: bool = True, codes: tuple = (LESION, LESION)):
    """The baseline, the claim file (`codes`, a line each), Medicare's duplicate denial of one line on one half (day 12) and
    its payment of the other line on the other half (day 20; `other` replaces that half's lines)."""
    s = _store(tmp_path, kind)
    _add(s, tmp_path, _medicare_days(), pay_date=_l_day(-2), **MEDICARE_KY)
    _send_twice(s, mods, codes)
    denied = svc(LESION, L_CHARGE, "0.00", None, f"CAS*OA*18*{L_CHARGE}~", dos=L_DOS, mods=mods)
    _add(s, tmp_path, [_half(denied, "0.00", 1, split)], pay_date=_l_day(12), **MEDICARE_KY)
    _add(s, tmp_path, [_half(other if other is not None else _lesion(L_DOS, mods=mods), "117.60", 2, split)], pay_date=_l_day(20),
         **MEDICARE_KY)
    return s


def _dup(s) -> dict:
    got = s.query("SELECT finding_id, signal, status, work_state, expected_cents, shortfall_cents, evidence FROM findings "
                  "WHERE patient_control_number=? AND signal='DENIED_DUPLICATE_UNPAID' AND COALESCE(stale,0)=0", (SPLIT,))
    assert len(got) == 1, got
    return got[0]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("mods", ["", "59"])
def test_p2_the_lesion_denied_on_one_half_of_a_split_claim_is_the_days_second_procedure(tmp_path, kind, mods):
    """Medicare paid one lesion in full on the other half of the claim: the denied lesion, reopened, is the day's second
    procedure, worth Medicare's half of the $150.00 rate ($75.00), in the list, in the drawer and in the units rule's
    words. (With modifier 59 on both lines too.)"""
    s = _split_visit(tmp_path, kind, mods=mods)
    Detector(s, run_id="t", today=_l_day(60, iso=True)).run()
    got = _dup(s)
    assert (got["status"], got["expected_cents"], got["shortfall_cents"]) == ("open", 7500, 7500)
    ev = json.loads(got["evidence"])
    assert "rank 2" in ev["basis"] and "the other part of this claim" in ev["basis"], ev["basis"]
    assert "$75.00" in (ev.get("archive_rule") or {}).get("hint", ""), ev.get("archive_rule")
    assert story.explain(s.conn, got["finding_id"], today=_l_day(60, iso=True))["next_step"]["expected_cents"] == 7500
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("codes, worth", [((LESION, "11300"), 12000), ((LESION, LESION, "11300"), 7500)], ids=["one lesion", "two lesions"])
def test_p2_control_a_cheaper_procedure_on_the_other_half_leaves_the_lesion_first(tmp_path, kind, codes, worth):
    """The other half paid a cheaper procedure (a $60.00 shave, in full): the denied lesion is still the day's first
    procedure, at the full rate, $150.00, less the $30.00 Medicare then takes off the shave it paid as the first. Where the
    claim as sent bills the lesion on two lines and no answer to the other one is on file, the denied one is counted as the
    second of the two (24 Dec 2026: the other answer is still to come, or is an item of its own): $75.00."""
    shave = svc("11300", "120.00", "47.04", "60.00", "CAS*CO*45*60.00~CAS*CO*253*0.96~CAS*PR*2*12.00~", dos=L_DOS)
    s = _split_visit(tmp_path, kind, other=shave, codes=codes)
    Detector(s, run_id="t", today=_l_day(60, iso=True)).run()
    got = _dup(s)
    assert (got["expected_cents"], got["shortfall_cents"]) == (worth, worth), json.loads(got["evidence"])["basis"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_p2_two_answers_of_one_claim_with_no_split_are_two_lesions_only_where_the_claim_billed_two(tmp_path, kind):
    """The same two answers with no MA15 (no split on either claim). The claim as sent bills the lesion on two lines: the
    one paid in full is the day's first and the one denied its second, $75.00 (24 Dec 2026: before, a line of the same
    claim answered on another remittance was not part of the day, and the denied one was sized at the full rate)."""
    s = _split_visit(tmp_path, kind, split=False)
    Detector(s, run_id="t", today=_l_day(60, iso=True)).run()
    got = _dup(s)
    assert (got["expected_cents"], got["shortfall_cents"]) == (7500, 7500)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_p2_control_a_payers_second_answer_of_the_only_line_is_no_other_procedure(tmp_path, kind):
    """Guard: the claim as sent bills the lesion once. The two answers are about the one line: the duplicate denial repeats a
    payment that stands, and no item is left."""
    s = _split_visit(tmp_path, kind, split=False, codes=(LESION,))
    Detector(s, run_id="t", today=_l_day(60, iso=True)).run()
    got = s.query("SELECT signal, status FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0 AND status='open'", (SPLIT,))
    assert got == [], got
    s.close()


# ============================================================================================================ T1
# Blue Cross answers a bill that billed one lesion code on two lines (two lesions): one line denied as the other's exact
# duplicate on Mar 14, the other paid on Mar 22 with its contractual reduction (CO-45) and sequestration (CO-253). EMA holds
# both lesions as one line of two units: it posted the Mar 14 answer on Mar 16 and the Mar 22 payment, with its CO-45 and
# CO-253, on Mar 24.
T_SVC = D(2026, 3, 2)
T_CODE = "17272"


@pytest.fixture
def ema_world(kind, tmp_path, monkeypatch):
    """A store of the kind asked for, read as each host reads EMA's reports, and its posting ledger."""
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    if kind == "compact":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
        s = Store(":memory:", compact=True)
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "server")
        s = Store(str(tmp_path / "store.sqlite"))
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / f"ledger_{kind}.sqlite"))
    yield s, lg
    lg.close()
    s.close()


@pytest.fixture(params=KINDS)
def kind(request):
    return request.param


def _two_lesions(store, ledger, tmp_path, *, extra=(), with_pay: bool = True, visit_too: bool = False, priced: bool = False) -> None:
    """The claim file, the two answers and EMA's postings (above); `extra` adds EMA rows. `visit_too`: the Mar 22 check
    also pays the day's visit on the same claim, with a CO-45 and a CO-253 of its own (EMA posts it on its own line).
    `priced`: the Mar 14 denial carries the payer's pricing too (CO-45 $140.00, the duplicate OA-18 $150.00), and EMA posts
    that CO-45 with it on Mar 16: EMA's one CO-45 row of the line then holds two days' postings, $280.00."""
    cid, svc = F.claim_id(1), T_SVC.isoformat()
    store.conn.executescript(DDL_837)
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id, "
                       "total_charge_cents, service_date, line_count) VALUES (?,?,?,?,?,?,?,?,?)",
                       ("t1", cid, "2026-03-04", "1", "BLUE CROSS TEST", "BCTST", 58000, svc, 2))
    store.conn.executemany("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, "
                           "modifiers, charge_cents, units, service_date) VALUES (?,?,?,?,?,?,?,?,?)",
                           [(f"t1-{i}", "t1", cid, i + 1, T_CODE, "", 29000, 1, svc) for i in range(2)])
    store.conn.commit()
    remit(store, trace=F.check_no(1), paid_on="2026-03-14",
          claims=[{"pcn": cid, "lines": [(svc, T_CODE, 290, 0, [("CO", "45", 140), ("OA", "18", 150)] if priced else [("OA", "18", 290)])]}])
    visit = [(svc, "99213", 156, 61.47, [("CO", "45", 80), ("CO", "253", 1.25), ("PR", "2", 13.28)], {"allowed_cents": 7600})]
    remit(store, trace=F.check_no(2), paid_on="2026-03-22",
          claims=[{"pcn": cid, "lines": [(svc, T_CODE, 290, 117.60, [("CO", "45", 140), ("CO", "253", 2.40), ("PR", "2", 30)],
                                          {"allowed_cents": 15000})] + (visit if visit_too else [])}])
    rows = [charge(F.link_no(1), cpt=T_CODE, amount=580, svc=T_SVC, units=2),
            pay(F.link_no(1), F.check_no(1), 0, cpt=T_CODE, svc=T_SVC, posted=D(2026, 3, 16)),
            charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=D(2026, 5, 20), status="Payment Pending")]
    if priced:
        rows.append(adj(F.link_no(1), "CO-45", 140, cpt=T_CODE, svc=T_SVC, posted=D(2026, 3, 16), contractual=True))
    if with_pay:
        rows += [pay(F.link_no(1), F.check_no(2), 117.60, cpt=T_CODE, svc=T_SVC, posted=D(2026, 3, 24)),
                 adj(F.link_no(1), "CO-45", 140, cpt=T_CODE, svc=T_SVC, posted=D(2026, 3, 24), contractual=True),
                 adj(F.link_no(1), "CO-253", 2.40, cpt=T_CODE, svc=T_SVC, posted=D(2026, 3, 24), contractual=True)]
    ar = [F.ar_row(claim=cid, link=F.link_no(1), status="Denied", denial=290, current=290, aging=D(2026, 5, 15), svc=T_SVC, cpt=T_CODE)]
    load(store, ledger, tmp_path, rows + list(extra), ar)


def _lesion_item(store) -> dict:
    got = [i for i in items(store, "signal = 'DENIED_DUPLICATE_UNPAID'") if i["status"] == "open" and not i["stale"]]
    assert len(got) == 1, [(i["signal"], i["status"], i["work_state"], i["state_rule"]) for i in items(store)]
    return got[0]


@pytest.mark.parametrize("today", ["2026-04-10", "2026-05-25"])
@pytest.mark.parametrize("visit_too", [False, True])
def test_t1_emas_posting_of_the_other_lesions_payment_is_no_work_on_the_denied_one(ema_world, tmp_path, today, visit_too):
    """EMA's CO-45 and CO-253 of Mar 24 are its posting of the Mar 22 payment of the other lesion (the same check, the
    same amounts, the same service): the denied lesion is Work now, neither held as worked (Apr 10) nor brought back as a
    follow-up on work done (May 25). The same when that check paid the day's visit too (its own amounts are its line's)."""
    store, lg = ema_world
    _two_lesions(store, lg, tmp_path, visit_too=visit_too)
    run(store, today=today)
    it = _lesion_item(store)
    assert it["work_state"] == "work_now" and it["state_rule"] not in hindsight.RULES, (it["work_state"], it["state_rule"],
                                                                                       it["state_basis"])


@pytest.mark.parametrize("today", ["2026-04-10", "2026-05-25"])
def test_t1_the_denials_own_pricing_and_the_other_lesions_in_one_row_of_emas_are_no_work(ema_world, tmp_path, today):
    """The denial carries the payer's own CO-45 ($140.00), which EMA posted with it on Mar 16, and EMA posted the paid
    lesion's CO-45 ($140.00) on Mar 24: EMA keeps one CO-45 row for the line, $280.00 from Mar 16 to Mar 24. Each day is a
    day EMA posted an answer on file, and the row is what those answers carry: no work on the denied lesion, which stays on
    Work now (it was read as a contractual adjustment of $280.00 someone posted on Mar 24, and held)."""
    store, lg = ema_world
    _two_lesions(store, lg, tmp_path, priced=True)
    run(store, today=today)
    it = _lesion_item(store)
    assert it["work_state"] == "work_now" and it["state_rule"] not in hindsight.RULES, (it["work_state"], it["state_rule"],
                                                                                       it["state_basis"])


def test_t1_control_a_row_holding_more_than_the_answers_carry_still_holds_the_item(ema_world, tmp_path):
    """Guard: the same two answers' CO-45, and a person's CO-45 of $50.00 on Mar 30 beside them (one row of $330.00 from Mar
    16 to Mar 30, more than the answers carry, and its last posting on a day EMA posted no answer): work on file, the item
    waits for its answer, as before."""
    store, lg = ema_world
    _two_lesions(store, lg, tmp_path, priced=True,
                 extra=[adj(F.link_no(1), "CO-45", 50, cpt=T_CODE, svc=T_SVC, posted=D(2026, 3, 30), contractual=True)])
    run(store, today="2026-04-10")
    it = _lesion_item(store)
    assert (it["work_state"], it["state_rule"]) == ("waiting", hindsight.RULE), (it["work_state"], it["state_rule"])


def test_t1_control_a_contractual_adjustment_beside_no_payment_still_holds_the_item(ema_world, tmp_path):
    """Guard: a CO-45 of an amount no answer on file carries, posted on a day EMA posted no payment of one (a person adjusting the line), is still
    work on file: the item waits for its answer, as before. (One equal to the cent to an answer's own pricing is that answer's, whatever day EMA
    posted it: tests/test_trace_net.py, since 29 Dec 2026.)"""
    store, lg = ema_world
    _two_lesions(store, lg, tmp_path, with_pay=False,
                 extra=[adj(F.link_no(1), "CO-45", 95, cpt=T_CODE, svc=T_SVC, posted=D(2026, 3, 30), contractual=True)])
    run(store, today="2026-04-10")
    it = _lesion_item(store)
    assert (it["work_state"], it["state_rule"]) == ("waiting", hindsight.RULE), (it["work_state"], it["state_rule"])


# ============================================================================================================ Y1
# A Medicare Advantage plan family: one large employer plan pays a schedule of its own (read apart), the others the
# network's. Its excision code: three lines of last year in the network at one amount; this year, three network lines and
# three of the large plan, at amounts that agree on no rate. So the network has no rate of its own for the code this year,
# and last year's three agreeing lines were what sized a denial. Then one visit in a network plan: a repair worth more
# paid, and the excision denied as not covered under the member's plan (CO-204, the whole charge): the day's second
# procedure, worth half of the payer's own figure.
from tests.test_plan_rates import DR, many, pcn, types  # noqa: E402
from tests.test_plan_rates import claim as p_claim  # noqa: E402
from tests.test_sizes_and_rates import DOC, World as SWorld, sv as s_sv  # noqa: E402

EXCISION, REPAIR = "11404", "12034"
PLAN_MA = {"payer": "CIGNA", "payer_id": "CIGMA"}
NET_THIS_YEAR, BIG_THIS_YEAR = ("133.10", "134.50", "139.80"), ("136.00", "136.00", "137.20")


def _repair_world(tmp_path, kind: str, big_this_year=BIG_THIS_YEAR, net_this_year=NET_THIS_YEAR) -> SWorld:
    w = SWorld(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    ma = {"cfi": "16"}
    lines = []
    for k in range(6):          # six small employer plans paying the network's schedule
        lines += many(100 + 10 * k, 4, "11102", "150.00", "112.74", group=f"NET{k:03d}", **ma)
        lines += many(1000 + 10 * k, 5, "99213", "156.66", "76.15", group=f"NET{k:03d}", **ma)
    lines += many(300, 12, "11102", "150.00", "91.72", group="BIG001", **ma) + many(330, 12, "99213", "156.66", "94.00", group="BIG001", **ma)
    lines += many(500, 3, EXCISION, "250.00", "130.00", group="NET000", dos="20250310", **ma)
    for i, amount in enumerate(net_this_year):
        lines += many(520 + i, 1, EXCISION, "250.00", amount, group=f"NET00{i}", dos="20260310", **ma)
    for i, amount in enumerate(big_this_year):
        lines += many(530 + i, 1, EXCISION, "250.00", amount, group="BIG001", dos="20260310", **ma)
    w.remit(lines, "20260320", **PLAN_MA)
    visit = (s_sv(REPAIR, "480.00", "310.00", "310.00", "1", "CAS*CO*45*170.00~", "20260401")
             + s_sv(EXCISION, "250.00", "0.00", None, "1", "CAS*CO*204*250.00~", "20260401"))
    w.remit([p_claim(730, visit, "730.00", "310.00", group="NET003", **ma)], "20260415", **PLAN_MA)
    return w


def _repair_item(w: SWorld) -> list[tuple]:
    return [(r["signal"], r["shortfall_cents"], r["ev"].get("basis")) for r in w.rows(f"patient_control_number='{pcn(730)}' "
                                                                                       f"AND procedure_code='{EXCISION}'")]


@pytest.mark.parametrize("kind", KINDS)
def test_y1_a_denial_of_this_year_is_sized_by_the_payers_own_median_of_this_year(tmp_path, kind):
    """The network's three lines of this year agree on no rate (their middle is $134.50): the denied excision, the day's
    second procedure, is worth half of it ($67.25), never half of last year's agreeing $130.00 ($65.00)."""
    w = _repair_world(tmp_path, kind)
    w.run(today="2026-06-15")
    got = _repair_item(w)
    assert [g[:2] for g in got] == [("DENIED_NONCOVERED", 6725)], got
    assert f"own 2026 median for {EXCISION}" in got[0][2] and "its 3 lines" in got[0][2] and "rank 2" in got[0][2], got[0][2]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_y1_the_lines_of_a_plan_read_apart_never_size_another_plans_denial(tmp_path, kind):
    """The large employer plan, read apart on a schedule of its own, paid the excision $100.00 on four lines this year: more
    lines than the network's three, and far below them. The network plan's denial is still sized by the network's own
    middle ($134.50, so $67.25), never by the payer's rate book, whose middle across both plans is the large plan's $100.00
    ($50.00)."""
    w = _repair_world(tmp_path, kind, big_this_year=("100.00",) * 4)
    w.run(today="2026-06-15")
    got = _repair_item(w)
    assert [g[:2] for g in got] == [("DENIED_NONCOVERED", 6725)], got
    assert "its 3 lines" in got[0][2], got[0][2]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_y1_control_too_few_lines_this_year_keep_the_older_years_agreeing_amount(tmp_path, kind):
    """Guard: two network lines of this year (too few for a middle; the large plan's three never count toward them): last
    year's three agreeing lines still size it, as before."""
    w = _repair_world(tmp_path, kind, net_this_year=NET_THIS_YEAR[:2])
    w.run(today="2026-06-15")
    got = _repair_item(w)
    assert [g[:2] for g in got] == [("DENIED_NONCOVERED", 6500)], got
    assert f"own 2025 amount for {EXCISION}" in got[0][2], got[0][2]
    w.store.close()


# ============================================================================================================ S1
# A commercial plan whose usual rate for a short office visit rests on five lines ($64.20). One patient: a visit with a
# minor procedure, the visit (99212-25) denied as bundled (CO-97, M15); the same patient's visit with the same clinician
# a week later, under the same plan, allowed at $58.35 (paid $49.60, $8.75 coinsurance).
from tests.test_expected_amounts import World as EWorld, usual as e_usual, who as e_who  # noqa: E402
from tests.review3.r3helpers import NPI as R_NPI, clm as r_clm, sv as r_sv  # noqa: E402

PLAN_C = {"payer": "CIGNA", "payer_id": "CIGTST"}
VISIT1, VISIT2 = "CB0000740C017", "CB0000741C017"
SHORT_VISIT = "99212"


def _sibling_world(tmp_path, kind: str, *, usual_n: int = 5, sibling_who: str | None = None, sibling_mods: str = "25",
                   sibling_dos: str = "20260511", sibling_npi: str | None = None, sibling_pos: str = "11",
                   sibling_allowed: str = "58.35") -> EWorld:
    w = EWorld(tmp_path, kind)
    w.remit(e_usual(SHORT_VISIT, "120.00", "64.20", 900, n=usual_n, dos="20260610", mods="25")
            + e_usual("17000", "90.00", "60.00", 960, n=25, dos="20260610"), "20260620", **PLAN_C)
    me = e_who(740)
    first = (r_sv(SHORT_VISIT, "120.00", "0.00", 1, "CAS*CO*97*120.00~LQ*HE*M15~", "20260504", mods="25")
             + r_sv("17000", "90.00", "60.00", 1, "CAS*CO*45*30.00~", "20260504", allowed="60.00"))
    pr = round(float(sibling_allowed) * 0.15, 2)
    paid = f"{float(sibling_allowed) - pr:.2f}"
    second = r_sv(SHORT_VISIT, "120.00", paid, 1, f"CAS*CO*45*{120 - float(sibling_allowed):.2f}~CAS*PR*2*{pr:.2f}~", sibling_dos,
                  allowed=sibling_allowed, mods=sibling_mods)
    w.remit([r_clm(VISIT1, "1", "210.00", "60.00", first, who=me, payer_ctl="CG740", dos="20260504")], "20260520", **PLAN_C)
    later = r_clm(VISIT2, "1", "120.00", paid, second, who=sibling_who or me, payer_ctl="CG741", dos=sibling_dos)
    later = later.replace("*CG741*11~", f"*CG741*{sibling_pos}~")
    if sibling_npi:
        later = later.replace(f"XX*{R_NPI}~", f"XX*{sibling_npi}~")
    w.remit([later], "20260525", **PLAN_C)
    return w


def _visit_item(w: EWorld) -> list[tuple]:
    return [(r["signal"], r["shortfall_cents"], ev(r).get("basis")) for r in w.rows(f"patient_control_number='{VISIT1}' "
                                                                                    f"AND procedure_code='{SHORT_VISIT}'")]


def ev(r: dict) -> dict:
    return json.loads(r["evidence"]) if r.get("evidence") else {}


@pytest.mark.parametrize("kind", KINDS)
def test_s1_a_denied_visit_is_worth_what_the_plan_allowed_the_same_patients_same_visit(tmp_path, kind):
    """The plan's usual rate for the visit rests on five lines ($64.20); the same patient's same visit a week later, same plan
    and clinician, was allowed $58.35: the denied visit is worth $58.35, and the basis says why."""
    w = _sibling_world(tmp_path, kind)
    w.run()
    got = _visit_item(w)
    assert [g[:2] for g in got] == [("EM_BUNDLED_MOD25", 5835)], got
    assert "the same patient's" in got[0][2] and "$58.35" in got[0][2], got[0][2]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["backed", "other_patient", "other_modifiers", "two_months_later", "other_clinician"])
def test_s1_control_no_same_visit_of_the_same_patient_or_a_backed_rate_keeps_the_usual_rate(tmp_path, kind, case):
    """Guards: a usual rate backed by 25 lines stands; another patient's visit, the same patient's visit without modifier
    25, one more than 60 days away, or one with another clinician is no price of this visit's: the usual rate ($64.20)
    sizes it, as before."""
    kw = {"backed": {"usual_n": 25}, "other_patient": {"sibling_who": e_who(745)}, "other_modifiers": {"sibling_mods": ""},
          "two_months_later": {"sibling_dos": "20260710"}, "other_clinician": {"sibling_npi": "1999999991"}}[case]
    w = _sibling_world(tmp_path, kind, **kw)
    w.run()
    got = _visit_item(w)
    assert [g[:2] for g in got] == [("EM_BUNDLED_MOD25", 6420)], got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_s1_control_the_same_visit_in_another_setting_is_no_price_of_this_one(tmp_path, kind):
    """Guard: the same patient's same visit a week later was billed from a hospital outpatient department (CLP08 22) and
    allowed the plan's facility amount ($41.50): a facility's visit is paid less by design, so it is no price of this
    office visit, which keeps the usual rate ($64.20)."""
    w = _sibling_world(tmp_path, kind, sibling_pos="22", sibling_allowed="41.50")
    w.run()
    got = _visit_item(w)
    assert [g[:2] for g in got] == [("EM_BUNDLED_MOD25", 6420)], got
    w.store.close()


# A payer that pays PAs and NPs by the office's state: a PA's visits at the Kentucky office (the billing address) paid in
# full, at the Indiana office 85 percent, as the 837s place them. Its rate for a longer visit (99214) rests on five
# physicians' lines ($140.00). The PA's visit at the Kentucky office: the 99214-25 denied as bundled beside a destruction;
# the same patient's 99214-25 with her a week later at the Indiana office, allowed $119.00 (that state's 85 percent).
from tests.test_office_state_837 import IN_FACILITY, PA as S_PA, PA_PROV as S_PA_PROV, clm837, send  # noqa: E402
from tests.test_sizes_and_rates import clean as s_clean, medicare_em  # noqa: E402

STATE_VISITS = ("CB0000801C017", "CB0000802C017")


def _visit837(pcn: str, dos: str, lines: list[tuple[str, str, str]], *, facility: tuple | None, hl: int) -> str:
    """One claim of the 837 for the PA's visit: (code, modifiers, charge) lines, at `facility` or at the billing address."""
    total = f"{sum(float(c) for _x, _m, c in lines):.2f}"
    out = (f"HL*{hl}*1*22*0~SBR*P*18*G0000001******CI~NM1*IL*1*TESTSUB*PAT****MI*M{pcn[2:9]}~NM1*PR*2*CIGNA*****PI*CIGTST~"
           f"CLM*{pcn}*{total}***11:B:1*Y*A*Y*Y~NM1*82*1*TEST*CLINICIAN****XX*{S_PA}~")
    if facility:
        name, fnpi, state, zip9 = facility
        out += f"NM1*77*2*{name}*****XX*{fnpi}~N3*1 TEST ROAD~N4*TESTTOWN*{state}*{zip9}~"
    for k, (code, mods, charge) in enumerate(lines, 1):
        out += f"LX*{k}~SV1*HC:{code}{':' + mods if mods else ''}*{charge}*UN*1***1~DTP*472*D8*{dos}~"
    return out


def _state_world(tmp_path, kind: str, sibling_facility: tuple | None) -> SWorld:
    w = SWorld(tmp_path, kind)
    w.remit(medicare_em(1, 25, DOC, "127.80", "1*DOCTOR*ONE") + medicare_em(40, 25, S_PA, "108.63", S_PA_PROV),
            "20260301", payer="KY MEDICARE", payer_id="15102")
    ky, ind = list(range(200, 212)), list(range(300, 312))
    w.remit(s_clean(100, 25, "99213", "156.66", "100.00", dos="20260410")
            + [x for i in ky for x in s_clean(i, 1, "99213", "156.66", "100.00", npi=S_PA, prov=S_PA_PROV, dos="20260411")]
            + [x for i in ind for x in s_clean(i, 1, "99213", "156.66", "85.00", npi=S_PA, prov=S_PA_PROV, dos="20260412")]
            + s_clean(400, 5, "99214", "230.00", "140.00", dos="20260413"), "20260501", **PLAN_C)
    denied = (s_sv("99214", "230.00", "0.00", None, "1", "CAS*CO*97*230.00~LQ*HE*M15~", "20260504", mods="25")
              + s_sv("17000", "90.00", "60.00", "60.00", "1", "CAS*CO*45*30.00~", "20260504"))
    sibling = s_sv("99214", "230.00", "101.15", "119.00", "1", "CAS*CO*45*111.00~CAS*PR*2*17.85~", "20260511", mods="25")
    w.remit([p_claim(801, denied, "320.00", "60.00", pat=801, npi=S_PA, prov=S_PA_PROV, dos="20260504")], "20260520", **PLAN_C)
    w.remit([p_claim(802, sibling, "230.00", "101.15", pat=801, npi=S_PA, prov=S_PA_PROV, dos="20260511")], "20260525", **PLAN_C)
    to = lambda c: c.replace("NM1*PR*2*AETNA*****PI*60054", "NM1*PR*2*CIGNA*****PI*CIGTST")  # noqa: E731
    send(w, [to(clm837(f"CB{i:07d}C017", "20260411", facility=None, npi=S_PA, hl=2 + k)) for k, i in enumerate(ky)]
         + [to(clm837(f"CB{i:07d}C017", "20260412", facility=IN_FACILITY, npi=S_PA, hl=20 + k)) for k, i in enumerate(ind)]
         + [_visit837(STATE_VISITS[0], "20260504", [("99214", "25", "230.00"), ("17000", "", "90.00")], facility=None, hl=40),
            _visit837(STATE_VISITS[1], "20260511", [("99214", "25", "230.00")], facility=sibling_facility, hl=41)], 1)
    return w


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("where", ["IN", "KY"])
def test_s1_a_pas_visit_is_sized_only_by_her_visit_at_an_office_of_the_same_state(tmp_path, kind, where):
    """The payer pays this PA in full in Kentucky and 85 percent in Indiana, and its rate for the visit is thin. Her denied
    Kentucky visit is worth the Kentucky rate ($140.00), never what the payer allowed the same patient's visit at the
    Indiana office ($119.00, that state's 85 percent). The same visit at a Kentucky office ($119.00 there) is still its
    price."""
    w = _state_world(tmp_path, kind, IN_FACILITY if where == "IN" else None)
    w.run()
    got = [(r["signal"], r["shortfall_cents"], r["ev"].get("basis")) for r in
           w.rows(f"patient_control_number='{STATE_VISITS[0]}' AND procedure_code='99214'")]
    assert [g[:2] for g in got] == [("EM_BUNDLED_MOD25", 14000 if where == "IN" else 11900)], got
    if where == "KY":
        assert "at an office in the same state" in got[0][2], got[0][2]
    w.store.close()


# ============================================================================================================ E1
# Blue Cross priced a procedure at $117.60 and denied it for its modifier (CO-45 $72.40, OA-4 $117.60). EMA posted the
# answer on Mar 16 with its CO-45, then on Jul 20 took the other $117.60 off as CO-45 too, closing the line.
E_CODE = "17000"


def _closed_later(store, ledger, tmp_path, *, answered_again: bool = False, rest_on=D(2026, 7, 20), rest_with: str | None = None,
                  ends=None) -> None:
    """The world above. answered_again: the claim was sent again and denied again on Jul 25 (CO-45 $72.40, CO-236
    $117.60), and EMA posted that $0 answer on Aug 5: the item rests on it, though the line closed before. rest_on: the day
    EMA took the rest off. rest_with: what EMA posted that day too: 'answer', another payer's answer on file that carries
    CO-45 (a supplement taking the rest as contractual, $0 paid); 'check', a $0 check no 835 on file carries. ends: the day
    EMA's Production report runs to."""
    cid, svc = F.claim_id(1), T_SVC.isoformat()
    remit(store, trace=F.check_no(1), paid_on="2026-03-14",
          claims=[{"pcn": cid, "lines": [(svc, E_CODE, 190, 0, [("CO", "45", 72.40), ("OA", "4", 117.60)])]}])
    rows = [charge(F.link_no(1), cpt=E_CODE, amount=190, svc=T_SVC),
            pay(F.link_no(1), F.check_no(1), 0, cpt=E_CODE, svc=T_SVC, posted=D(2026, 3, 16)),
            adj(F.link_no(1), "CO-45", 72.40, cpt=E_CODE, svc=T_SVC, posted=D(2026, 3, 16), contractual=True),
            adj(F.link_no(1), "CO-45", 117.60, cpt=E_CODE, svc=T_SVC, posted=rest_on, contractual=True),
            charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 7, 28), posted=ends or D(2026, 8, 10 if answered_again else 1),
                   status="Payment Pending")]
    if answered_again:
        remit(store, trace=F.check_no(2), paid_on="2026-07-25",
              claims=[{"pcn": cid, "lines": [(svc, E_CODE, 190, 0, [("CO", "45", 72.40), ("CO", "236", 117.60)])]}])
        rows.append(pay(F.link_no(1), F.check_no(2), 0, cpt=E_CODE, svc=T_SVC, posted=D(2026, 8, 5)))
    if rest_with == "answer":
        remit(store, trace=F.check_no(3), paid_on=(rest_on - dt.timedelta(days=2)).isoformat(), payer="TESTGAP SUPPLEMENT",
              claims=[{"pcn": cid, "status": "2", "lines": [(svc, E_CODE, 190, 0, [("CO", "45", 117.60), ("OA", "23", 72.40)])]}])
    if rest_with:
        rows.append(pay(F.link_no(1), F.check_no(3), 0, cpt=E_CODE, svc=T_SVC, posted=rest_on))
    load(store, ledger, tmp_path, rows, None)


def test_e1_a_line_emas_later_contractual_adjustment_closed_is_closed_later(ema_world, tmp_path):
    """The line closed on Jul 20, by the CO-45 taken off then, never the day the remittance posted: its outcome is the
    later contractual adjustment, on its day. Once the item is back on Work now, the step names that $117.60 to reverse
    when the corrected claim goes, and the verdict dates it Jul 20 (not the day the remittance posted)."""
    store, lg = ema_world
    _closed_later(store, lg, tmp_path, ends=D(2026, 8, 28))
    run(store, today="2026-07-25")
    run(store, today="2026-08-30")
    got = [i for i in items(store, "procedure_code = ?", E_CODE) if not i["stale"]]
    assert [(i["signal"], i["status"], i["work_state"], i["ema_outcome"], i["ema_outcome_on"]) for i in got] == [
        ("DENIED_CODING", "open", "work_now", "contractual_later", "2026-07-20")], [
        (i["signal"], i["work_state"], i["ema_outcome"], i["ema_outcome_on"]) for i in got]
    x = story.explain(store.conn, got[0]["finding_id"], today="2026-08-30")
    assert any("reverse EMA's write-off of $117.60" in s for s in x["next_step"].get("steps") or []), x["next_step"].get("steps")
    assert "Jul 20, 2026" in x["verdict"]["sentence"] and "the day the remittance posted" not in x["verdict"]["sentence"], x["verdict"]


def test_e1_a_line_closed_before_the_answer_the_item_rests_on_is_closed_later_on_that_day(ema_world, tmp_path):
    """The rest of the line was taken off as CO-45 on Jul 20, by itself (no remittance posted that day); the claim was then
    sent again and denied again (Jul 25, posted Aug 5), and the item rests on that answer. Every CO-45 falls before the day
    EMA posted the item's own answer, yet the Jul 20 one is no answer's posting: EMA closed the line later, on Jul 20, and
    the verdict says so (it read "taken as contractual the day the remittance posted", dated by the first CO-45)."""
    store, lg = ema_world
    _closed_later(store, lg, tmp_path, answered_again=True)
    run(store, today="2026-08-30")
    got = [i for i in items(store, "procedure_code = ?", E_CODE) if not i["stale"]]
    assert [(i["signal"], i["payment_date"], i["ema_outcome"], i["ema_outcome_on"]) for i in got] == [
        ("PROCEDURE_BUNDLED", "2026-07-25", "contractual_later", "2026-07-20")], [
        (i["signal"], i["payment_date"], i["ema_outcome"], i["ema_outcome_on"]) for i in got]
    x = story.explain(store.conn, got[0]["finding_id"], today="2026-08-30")
    assert "Jul 20, 2026" in x["verdict"]["sentence"] and "the day the remittance posted" not in x["verdict"]["sentence"], x["verdict"]
    assert any("reverse EMA's write-off of $117.60" in s for s in x["next_step"].get("steps") or []), x["next_step"].get("steps")


@pytest.mark.parametrize("rest_with,outcome", [("answer", ("contractual_at_posting", "2026-03-16")),
                                               ("check", ("contractual_later", "2026-06-03"))])
def test_e1_a_later_answers_own_contractual_adjustment_is_no_persons(ema_world, tmp_path, rest_with, outcome):
    """The rest of the line was taken off as CO-45 on Jun 3, the day EMA posted another payer's answer on file that carries
    that CO-45 (a supplement taking the rest as contractual): that answer's own pricing, posted with it, so the line closed
    at the answers' postings, never by a person (a later closure is what lets the reversed-share rule read the share as
    taken off by a person). Guard: the same CO-45 beside a check no 835 on file carries is no answer's: closed later, by a
    person, on Jun 3."""
    store, lg = ema_world
    _closed_later(store, lg, tmp_path, rest_on=D(2026, 6, 3), rest_with=rest_with)
    run(store, today="2026-08-30")
    got = [i for i in items(store, "procedure_code = ? AND signal = 'DENIED_CODING'", E_CODE) if not i["stale"]]
    assert [(i["ema_outcome"], i["ema_outcome_on"]) for i in got] == [outcome], [
        (i["signal"], i["ema_outcome"], i["ema_outcome_on"]) for i in got]
