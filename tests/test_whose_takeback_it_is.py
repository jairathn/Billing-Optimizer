"""
Whose takeback it is, and how much of it EMA still has to post.

29 Dec 2026, the read of every credit on the Payments pages found two faults in how an item's takebacks are gathered:

  1. a few claims on file are numbered with one digit. Such a number stands inside almost every insurer's reference, so whenever an item of such
     a claim was decided in the same batch, it took the other claims' takebacks to itself: what a page said hung on the batch;
  2. a second insurer whose answers give no day of service was compared by its takebacks alone, never by what it paid. Where it paid the claim
     several times, a biller was asked to post money EMA had never shown.

Now (returned.ours, states._payer_money): a reference names a claim by the whole number, never by a digit in it; and an insurer's payments count
beside its takebacks also where they give no day. Invented data only, on the file store and the compact image.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from remitwatch import returned, states, story
from tests import ema_fixtures as F
from tests.test_guard_ci import items
from tests.test_guard_unposted_claims import _env, charge, kind, later, ln, load, pay, remit, run, world  # noqa: F401

VISIT, TODAY = dt.date(2025, 10, 6), "2026-12-01"
CID, LINK = F.claim_id(1), F.link_no(1)
MEDICARE, SUP = "MEDICARE TEST REGION", "TESTGAP MEDICARE SUPPLEMENT"


def day(n: int) -> dt.date:
    return VISIT + dt.timedelta(days=n)


def _first_payer(store, **left) -> None:
    """Medicare's answer: what it leaves of each code to the second insurer."""
    charges = {"14040": 700, "99214": 160}
    remit(store, trace="880000301", paid_on=day(11).isoformat(), payer=MEDICARE, claims=[{"pcn": CID, "lines": [
        ln(code, charges[code], 4 * share, [("CO", "45", charges[code] - 5 * share), ("PR", "2", share)], svc=VISIT.isoformat())
        for code, share in ((k[1:], v) for k, v in left.items())]}])


def _supplement(store, trace: str, on: int, number: str, paid: dict, plb=()) -> None:
    """The supplement's answer: its lines give no day of service, and a takeback names only its own claim number."""
    remit(store, trace=trace, paid_on=day(on).isoformat(), payer=SUP, plb=[("WO", ref, dollars) for ref, dollars in plb],
          claims=[{"pcn": CID, "status": "2", "icn": number, "lines": [
              ln(code, {"14040": 700, "99214": 160}[code], cents, [("OA", "23", {"14040": 700, "99214": 160}[code] - cents)], svc=None)
              for code, cents in paid.items()]}])


def _in_ema(store, lg, tmp_path, left: dict, books: list, *more) -> None:
    charges = {"14040": 700, "99214": 160}
    rows = [charge(LINK, c, charges[c], svc=VISIT, primary="Medicare Test Region", contractual=charges[c] - 5 * s) for c, s in left.items()]
    rows += [pay(LINK, "880000301", 4 * s, c, svc=VISIT, posted=day(12), payer="Medicare Test Region") for c, s in left.items()]
    rows += [pay(LINK, check, dollars, c, svc=VISIT, posted=day(on), payer=SUP) for check, on, got in books for c, dollars in got.items()]
    load(store, lg, tmp_path, rows + [later(posted=day(400))] + list(more), [F.ar_row(claim=CID, link=LINK, svc=VISIT, current=0, aging=day(400))])


def _credit(store) -> tuple[dict, str, list[str]]:
    (f,) = items(store, "CREDIT_BALANCE")
    store.conn.row_factory = sqlite3.Row
    got = story.explain(store.conn, f["finding_id"], today=TODAY)
    nxt = (got.get("explain") or got)["next_step"]
    return f, nxt["action"], [s for s in nxt["steps"] or [] if s.startswith("Post $")]


# --------------------------------------------------------------------------------------- 1: a claim numbered with one digit
@pytest.mark.parametrize("odd", [None, "0", "40"])
def test_a_claim_with_a_short_number_takes_no_other_claims_takeback(world, tmp_path, odd):
    """The supplement paid $100, paid it again and withheld the first payment under its own claim number. EMA never posted the withholding,
    so the credit is a posting to make. The other claim's refusal is decided in the same batch, and its number stands in that reference."""
    store, lg = world
    _first_payer(store, _14040=100)
    _supplement(store, "880000302", 25, "700200300401", {"14040": 100})
    _supplement(store, "880000303", 60, "700200300402", {"14040": 100}, plb=[("700200300401", 100)])
    if odd:
        remit(store, trace="880000309", paid_on="2026-10-20", payer="BIGCO HEALTH", claims=[{"pcn": odd, "last": "OTHERPATIENT", "lines": [
            ln("99213", 150, 0, [("CO", "4", 150)], svc="2026-10-05")]}])
    _in_ema(store, lg, tmp_path, {"14040": 100}, [("880000302", 27, {"14040": 100}), ("880000303", 62, {"14040": 100})])
    run(store, today=TODAY)
    f, action, asked = _credit(store)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "credit_unposted_takeback"), (f["work_state"], f["state_rule"], f["state_basis"])
    assert [s.split(" from ")[0] for s in asked] == ["Post $100.00"], (action, asked)
    if odd:
        rows = [dict(r) for r in store.conn.execute("SELECT * FROM findings WHERE stale = 0")]
        assert any(r["patient_control_number"] == odd for r in rows)
        together = states.states_of(store.conn, rows, today=TODAY)
        assert {k: s["rule"] for k, s in together.items()} == {r["finding_id"]: states.state_of(store.conn, r, today=TODAY)["rule"] for r in rows}


OURS = {"0": "0", "40": "40", "A1": "a1", "7654321": "7654321", CID.upper(): CID, F.claim_id(2).upper(): F.claim_id(2).lower()}


@pytest.mark.parametrize("reference,named", [
    (CID, CID), (CID.lower(), CID), (f"  {CID} ", CID), (f"700200300401 {CID}", CID), (f"H{CID}", CID), (f"700{CID}261005", CID),
    (f"WO:{F.claim_id(2)}", F.claim_id(2).lower()), ("0", "0"), ("700200300401", None), ("700 40 300", None), ("700200300401 0", None),
    ("a1", "a1"), ("B2 A1", None), ("7654321", "7654321"), ("ICN 7654321/26", "7654321"), ("17654321", None), ("7654321 40", "7654321"),
    (f"{CID} {F.claim_id(2)}", None), (f"{CID} {CID}", CID), (F.claim_id(3), None), ("", None), (None, None)])
def test_a_reference_names_a_claim_by_its_whole_number(reference, named):
    assert returned.ours(reference, OURS) == named


# ---------------------------------------------------------------- 2: what is still to post of an insurer that gives no day of service
def test_only_what_ema_holds_too_much_of_is_still_to_post(world, tmp_path):
    """The supplement paid $60 and withheld it on the same remittance, then paid the whole share of $80 three times, and $20 less the last time:
    $220 came. EMA shows $240: the first payment stands under its first number, and the $20 withheld is the one entry missing."""
    store, lg = world
    left = {"14040": 60, "99214": 20}
    _first_payer(store, _14040=60, _99214=20)
    _supplement(store, "880000302", 40, "700200300401", {"14040": 60, "99214": 0}, plb=[("700200300401", 60)])
    _supplement(store, "880000303", 80, "700200300402", dict(left))
    _supplement(store, "880000304", 200, "700200300403", dict(left))
    _supplement(store, "880000305", 330, "700200300404", dict(left), plb=[("700200300403", 20)])
    _in_ema(store, lg, tmp_path, left, [("880000302", 42, {"14040": 60}), ("880000303", 82, {"99214": 20}), ("880000304", 202, dict(left)),
                                        ("880000305", 332, dict(left))])
    run(store, today=TODAY)
    f, action, asked = _credit(store)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "credit_unposted_takeback"), (f["work_state"], f["state_rule"], f["state_basis"])
    assert [s.split(" from ")[0] for s in asked] == ["Post $20.00"], (action, asked)
    assert "$80.00" not in action, action


def test_a_takeback_ema_already_took_more_than_is_no_posting(world, tmp_path):
    """The supplement paid $150 of a $90 share, paid $90 and withheld $90 of the first payment on one remittance, and paid $90 once more: $240 came.
    EMA took the whole $150 out again and shows $180. Nothing is left to post, and the $90 too much is the supplement's to ask for."""
    store, lg = world
    left = {"14040": 70, "99214": 20}
    _first_payer(store, _14040=70, _99214=20)
    _supplement(store, "880000302", 30, "700200300401", {"14040": 120, "99214": 30})
    _supplement(store, "880000303", 45, "700200300402", dict(left), plb=[("700200300401", 90)])
    _supplement(store, "880000304", 150, "700200300403", dict(left))
    _in_ema(store, lg, tmp_path, left, [("880000302", 32, {"14040": 120, "99214": 30}), ("880000303", 47, dict(left)),
                                        ("880000302", 75, {"14040": -120, "99214": -30}), ("880000304", 152, dict(left))])
    run(store, today=TODAY)
    (f,) = items(store, "CREDIT_BALANCE")
    assert (f["work_state"], f["state_rule"]) == ("done", "insurer_has_to_ask"), (f["work_state"], f["state_rule"], f["state_basis"])


def _row(tk: str, svc: str | None, code: str = "99213", ocode: str | None = None, line: str | None = "L") -> dict:
    return {"tk": tk, "svc": svc, "code": code, "ocode": ocode, "line_key": line, "paid": 2000, "payer": SUP, "status": "2"}


@pytest.mark.parametrize("name,rows,want", [
    ("an answer without a day", [_row("T1", None)], ["T1"]),
    ("its billed code changed by the insurer", [_row("T1", None, "99212", "99213")], ["T1"]),
    ("beside answers of the item's own day", [_row("T0", "2025-10-06"), _row("T1", None)], ["T1"]),
    ("the claim has that code on another day too", [_row("T0", "2025-10-07"), _row("T1", None)], []),
    ("another code on another day says nothing against it", [_row("T0", "2025-10-07", "11102"), _row("T1", None)], ["T1"]),
    ("another code", [_row("T1", None, "11102")], []),
    ("an answer the item's own rows hold already", [_row("T9", None)], []),
    ("a claim with no lines", [_row("T1", None, line=None)], []),
])
def test_which_answers_without_a_day_are_the_items(name, rows, want):
    fx = {"item": {"line_key": "L0", "service_date": "2025-10-06", "procedure_code": "99213"}, "r835": {"bill_rows": rows}}
    assert [x["tk"] for x in states._without_a_day(fx, [{"tk": "T9"}])] == want, name
