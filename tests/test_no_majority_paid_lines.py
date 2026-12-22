"""
A rate record whose lines agree on no amount: what sizes a denial and what judges a paid line (the gate review of the
release's last amounts fix, N1, N2 and N3, 14 Dec 2026).

The release review's amounts-3 found that five or more of a payer's lines of a code in a year with no clear majority at one
amount made a rate record whose mode is only the highest of the tied amounts, and that a denial was sized by it ($200.00
where four of five lines paid $50.00 to $80.00). Its fix read such a record as no usual rate everywhere detection reads a
rate, and so changed what judges a paid line too:

- N1: a visit paid exactly a lower level's rate (DOWNCODE_RATE) and a code the payer changed (remark N22, CODE_CHANGED)
  are listed only against a rate record of the payer's own. With the record read as none, both dropped, and an item listed
  before was closed in the next run as "nothing short": the money was on no list, and the weekly self-audit counted none.
- N2: a year whose lines agree on no amount borrowed the year before's usual rate, so lines paid a new amount were listed
  short of the old one (UNDERPAID_VS_OWN_RATE), where the year's own record had refused them. And a line no place of
  service names, allowed exactly the payer's facility amount, was no longer held to the facility amount when the facility
  lines agree on no amount: it was listed short of the office rate. The self-audit's mirror (selfcheck._short_pay_lines)
  still reads the year's own record, so it counted none of these: the two disagreed on the same money.

The rule now: such a record is no usual rate only where a denial is sized (Detector.denial_sizing). A paid line is judged
as before: against the year's own record, which calls no line short without a clear majority (FULL_SHARE), and the
self-audit reads it the same way. N3: where a denial is sized, five or more lines that agree on no amount size it by their
middle, whatever the year before's (or after's) usual rate is (tests/test_years_own_lines_first.py: the branch's first
answer to N3 put that rate first, an amount none of the year's lines was allowed).

Every payer, claim id, member id, amount and date here is invented (tests/test_features.py's builders). Each test runs on
the server's store file and on the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_expected_amounts import KINDS, World, ev, one_amount  # noqa: E402
from tests.test_features import claim, svc  # noqa: E402

BIGCO = {"payer": "BIGCO HEALTH", "payer_id": "BIG01"}
DOS, TODAY = "20260310", "2026-05-01"


def paid(i: int, code: str, charge: str, allowed: str, dos: str = DOS, pos: str = "11", rarc: str = "") -> str:
    """One clean one-unit line of a commercial plan (filed CI), allowed and paid `allowed`, the rest contractual."""
    co = f"{float(charge) - float(allowed):.2f}"
    return claim(i, svc(code, charge, allowed, allowed, f"CAS*CO*45*{co}~{rarc}", dos=dos), cfi="CI", plan="", dos=dos, pos=pos)


def items(w: World, code: str) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in w.rows("procedure_code=?", code):
        out.setdefault(r["signal"], []).append(r)
    return out


def short_pay_row(w: World) -> dict:
    """The weekly self-audit's short-payment row (money on the table) for the World's store."""
    from remitwatch import selfcheck as sc
    w.store.conn.commit()
    a = sc.self_audit(w.store.conn, today=TODAY, force=True, why="weekly")
    return (a.get("rows") or {}).get("short_payments") or {}


# ======================================================================== N1: a downcode and a changed code stay listed
@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_paid_a_lower_levels_rate_is_listed_when_its_levels_lines_agree_on_no_amount(tmp_path, kind):
    """25 visits of 99213 at $80.00 (the payer's usual rate), five 99214 at $110.00 to $130.00 (one line at each amount),
    and one 99214 allowed exactly $80.00: the 99213 rate, a downcode. The level's five lines make a rate record of the
    payer's own, and the item is listed against it, as before the amounts-3 fix: the visit is short of any of them."""
    w = World(tmp_path, kind)
    cl = [paid(1 + i, "99213", "150.00", "80.00") for i in range(25)]
    cl += [paid(100 + i, "99214", "220.00", a) for i, a in enumerate(["110.00", "115.00", "120.00", "125.00", "130.00"])]
    cl += [paid(300, "99214", "220.00", "80.00")]
    w.remit(cl, "20260410", **BIGCO)
    w.run(today=TODAY)
    got = items(w, "99214").get("DOWNCODE_RATE") or []
    assert len(got) == 1, items(w, "99214")
    f = got[0]
    assert f["work_state"] == "work_now" and f["shortfall_cents"] > 0, f
    assert f["shortfall_cents"] == f["expected_cents"] - 8000 and "99213" in f["title"], f
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_code_the_payer_changed_stays_listed_from_one_run_to_the_next_when_its_lines_agree_on_no_amount(tmp_path, kind):
    """Five 11102 lines at $50.00, $60.00, $70.00, $80.00 and $200.00, and one 11102 allowed $40.00 with remark N22 (the
    payer added or changed the code). The line is short of every one of them. It is listed (CODE_CHANGED), and the next
    run keeps it: it never leaves as "nothing short" (code_change_nothing_short) while its lines show it short."""
    from remitwatch.detect import Detector
    w = World(tmp_path, kind)
    cl = [paid(100 + i, "11102", "250.00", a) for i, a in enumerate(["50.00", "60.00", "70.00", "80.00", "200.00"])]
    cl += [paid(300, "11102", "250.00", "40.00", rarc="LQ*HE*N22~")]
    w.remit(cl, "20260410", **BIGCO)
    w.run(today=TODAY)
    got = items(w, "11102").get("CODE_CHANGED") or []
    assert len(got) == 1 and got[0]["shortfall_cents"] > 0 and got[0]["work_state"] == "work_now", items(w, "11102")
    Detector(w.store, run_id="r2", today="2026-05-02").run()
    again = items(w, "11102").get("CODE_CHANGED") or []
    assert [x["finding_id"] for x in again] == [got[0]["finding_id"]], items(w, "11102")
    gone = w.store.conn.execute("SELECT COUNT(*) FROM item_decisions WHERE rule LIKE '%code_change_nothing_short%'").fetchone()[0]
    assert gone == 0
    w.store.close()


# ======================================================================== N2: no paid line is called short of another year's rate
@pytest.mark.parametrize("kind", KINDS)
def test_lines_paid_a_new_amount_are_never_called_short_of_the_year_befores_rate(tmp_path, kind):
    """25 visits of 99213 at $80.00 in 2025. In 2026, after a contract cut: $70.00, $70.00, $70.00, $72.00, $72.00 and
    $80.00. Six lines make the year's own rate record, with no clear majority (three of six). No 2026 line is called short
    of 2025's $80.00, and the self-audit, which reads the year's own lines, counts none either."""
    w = World(tmp_path, kind)
    w.remit([paid(1 + i, "99213", "150.00", "80.00", dos="20250610") for i in range(25)], "20250701", **BIGCO)
    w.remit([paid(200 + i, "99213", "150.00", a) for i, a in enumerate(["70.00", "70.00", "70.00", "72.00", "72.00", "80.00"])],
            "20260410", **BIGCO)
    w.run(today=TODAY)
    assert not items(w, "99213").get("UNDERPAID_VS_OWN_RATE"), items(w, "99213")
    row = short_pay_row(w)
    assert (row.get("gap_n"), row.get("listed_n")) == (0, 0), row
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_allowed_the_payers_facility_amount_is_held_to_it_when_its_facility_lines_agree_on_no_amount(tmp_path, kind):
    """25 office visits of 99213 at $100.00 and five at a hospital (place of service 22) at $60.00 to $68.00, one line at
    each amount. A line no place of service names, allowed exactly $68.00, the facility record's amount, was priced at the
    facility: it is never called short of the office rate, and the self-audit holds it to that amount too."""
    w = World(tmp_path, kind)
    cl = [paid(1 + i, "99213", "150.00", "100.00") for i in range(25)]
    cl += [paid(100 + i, "99213", "150.00", a, pos="22") for i, a in enumerate(["60.00", "62.00", "64.00", "66.00", "68.00"])]
    cl += [paid(300, "99213", "150.00", "68.00", pos="")]
    w.remit(cl, "20260410", **BIGCO)
    w.run(today=TODAY)
    assert not items(w, "99213").get("UNDERPAID_VS_OWN_RATE"), items(w, "99213")
    row = short_pay_row(w)
    assert (row.get("gap_n"), row.get("listed_n")) == (0, 0), row
    w.store.close()


# ======================================================================== N2 and N3: the denial beside them
def _contract_cut(w: World) -> None:
    """25 new-patient visits (99203) at $120.00 in 2025; in 2026 five at $50.00, $60.00, $70.00, $80.00 and $200.00 (one
    line at each amount) and a missing authorization (CO-197)."""
    w.remit([paid(1 + i, "99203", "210.00", "120.00", dos="20250610") for i in range(25)], "20250701", **BIGCO)
    cl = [paid(100 + i, "99203", "210.00", a) for i, a in enumerate(["50.00", "60.00", "70.00", "80.00", "200.00"])]
    cl += [claim(300, svc("99203", "210.00", "0.00", None, "CAS*CO*197*210.00~", dos=DOS), cfi="CI", plan="", dos=DOS)]
    w.remit(cl, "20260410", **BIGCO)
    w.run(today=TODAY)


@pytest.mark.parametrize("kind", KINDS)
def test_the_years_lines_that_agree_on_no_amount_call_no_line_short_and_size_the_denial_by_their_middle(tmp_path, kind):
    """No 2026 visit is called short of 2025's $120.00 (four were, at $70.00, $60.00, $50.00 and $40.00). The denial is
    worth the middle of the year's five lines, $70.00, and the basis says so (docs/OPERATIONS.md, N3): never the highest of
    the five, and never 2025's $120.00, which four of the five are under."""
    w = World(tmp_path, kind)
    _contract_cut(w)
    got = items(w, "99203")
    assert not got.get("UNDERPAID_VS_OWN_RATE"), got
    auth = got["DENIED_AUTH"][0]
    assert (auth["expected_cents"], auth["shortfall_cents"]) == (7000, 7000), auth
    assert "own 2026 median for 99203" in (ev(auth).get("basis") or "") and "2025" not in ev(auth)["basis"], ev(auth)
    w.store.close()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_list_the_drawer_the_export_and_ask_show_the_middle_of_the_years_lines(host, tmp_path, monkeypatch):
    w = World(tmp_path, "file" if host == "server" else "compact")
    _contract_cut(w)
    got = one_amount(w, host, tmp_path, monkeypatch, items(w, "99203")["DENIED_AUTH"][0]["finding_id"], today=TODAY)
    assert got == {"list": 7000, "drawer": 7000, "export": 7000, "ask": 7000}, got


# ======================================================================== every size of a line nothing was paid for, one reading
@pytest.mark.parametrize("kind", KINDS)
def test_a_line_no_payer_answered_and_a_claim_only_ema_shows_are_sized_as_a_denial_is(tmp_path, kind):
    """The five 2026 lines at $50.00 to $200.00 and no other year. A line no payer answered (_unanswered_yardstick) and a
    claim only EMA shows (_rate, _rate_as_sent) are worth what a denial of the code is: the lines' middle, $70.00 (at a
    facility, its share of it), never the record's $200.00. The record still judges a paid line (usual_rate outside
    denial_sizing), and calls none short without a clear majority."""
    w = World(tmp_path, kind)
    w.remit([paid(100 + i, "99203", "210.00", a) for i, a in enumerate(["50.00", "60.00", "70.00", "80.00", "200.00"])],
            "20260410", **BIGCO)
    det = w.run(today=TODAY)
    line = {"payer_group": "Bigco Health", "payer_kind": "commercial", "year": "2026", "provider_tier": "unknown",
            "pos_class": "office"}
    rate, basis, own = det._unanswered_yardstick(dict(line), "99203", None)
    assert (rate, own) == (7000, True) and "the middle of its 5 lines that year, too far apart" in basis, basis
    assert det._rate("Bigco Health", "99203", "2026") == 7000
    at_fac = det._rate_as_sent("Bigco Health", "99203", "2026", None, "22", None)
    assert at_fac and 0 < at_fac[0] < 7000, at_fac
    judged, why, rec = det.usual_rate(dict(line), "99203")
    assert judged == 20000 and rec is not None and rec["share"] < 0.6 and "usual 2026 rate" in why, (judged, why, rec)
    assert not items(w, "99203").get("UNDERPAID_VS_OWN_RATE"), items(w, "99203")
    w.store.close()
