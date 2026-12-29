"""
Payments EMA never posted, and what EMA holds of an answer, condition by condition (29 Dec 2026). Like test_each_condition_of_rules_223: every
condition of these small rules was put out of action on purpose, one at a time, and where no test noticed, the case it is there for stands
here. Invented rows only, in a small database of their own where a rule reads one.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict

import pytest

from remitwatch import ema_checks as E


# ------------------------------------------------------------------- what had gone back before the insurer reversed the claim
def gone(*answers, services=None) -> int:
    """_gone_back_before of a claim's answers: (day, status, cents), each a remittance of its own unless `day` names one twice."""
    ps, lines_of = [], {}
    for i, (day, status, cents, *named) in enumerate(answers):
        ck = f"K{i}"
        ps.append((f"T{day}", f"2026-{day}", status, cents, None, ck))
        lines_of[ck] = [(f"{ck}-{j}", code, "2026-03-02", c) for j, (code, c) in enumerate(named[0] if named else [("99213", cents)])]
    return E._gone_back_before(ps, lines_of)


@pytest.mark.parametrize("name,answers,cents", [
    ("it reverses less than it paid, and pays again", [("04-01", "1", 32000), ("08-01", "22", -26000), ("08-01", "1", 26000)], 6000),
    ("whatever order they come in", [("08-01", "1", 26000), ("08-01", "22", -26000), ("04-01", "1", 32000)], 6000),
    ("it reverses all of it", [("04-01", "1", 32000), ("08-01", "22", -32000), ("08-01", "1", 26000)], 0),
    ("all of it but a dollar", [("04-01", "1", 32000), ("08-01", "22", -31900), ("08-01", "1", 26000)], 0),
    ("all of it but two dollars", [("04-01", "1", 32000), ("08-01", "22", -31800), ("08-01", "1", 26000)], 200),
    ("nothing is paid again", [("04-01", "1", 32000), ("08-01", "22", -26000)], 0),
    ("the answer after it pays nothing", [("04-01", "1", 32000), ("08-01", "22", -26000), ("08-01", "1", 0)], 0),
    ("only another reversal comes after it", [("04-01", "1", 32000), ("08-01", "22", -26000), ("09-01", "22", -100)], 0),
    ("two payments stand", [("04-01", "1", 32000), ("05-01", "1", 9000), ("08-01", "22", -26000), ("08-01", "1", 26000)], 0),
    ("an answer that paid nothing is none of them", [("04-01", "1", 32000), ("05-01", "1", 0), ("08-01", "22", -26000), ("08-01", "1", 26000)], 6000),
    ("a reversal of nothing is none", [("04-01", "1", 32000), ("06-01", "22", 0), ("08-01", "22", -26000), ("08-01", "1", 26000)], 6000),
    ("a payment reversed whole leaves the other alone", [("04-01", "1", 9000), ("05-01", "1", 32000), ("06-01", "22", -9000), ("08-01", "22", -26000),
                                                        ("08-01", "1", 26000)], 6000),
    ("one service of two reversed whole", [("04-01", "1", 32000, [("99213", 12000), ("11102", 20000)]), ("08-01", "22", -20000, [("11102", -20000)]),
                                           ("08-01", "1", 20000)], 0),
    ("one service of two, less than it paid", [("04-01", "1", 32000, [("99213", 12000), ("11102", 20000)]), ("08-01", "22", -15000, [("11102", -15000)]),
                                               ("08-01", "1", 15000)], 5000),
    ("which of two services, it does not say", [("04-01", "1", 32000, [("99213", 12000), ("11102", 20000)]), ("08-01", "22", -26000, []),
                                                ("08-01", "1", 26000)], 0),
    ("one paid service, and the reversal names none", [("04-01", "1", 32000, [("99213", 32000), ("G2211", 0)]), ("08-01", "22", -26000, []),
                                                       ("08-01", "1", 26000)], 6000),
    ("a service it paid nothing for is named beside it", [("04-01", "1", 32000, [("99213", 32000), ("G2211", 0)]),
                                                          ("08-01", "22", -26000, [("99213", -26000), ("G2211", 0)]), ("08-01", "1", 26000)], 6000),
    ("the reversal's one line carries no money", [("04-01", "1", 32000), ("08-01", "22", -26000, [("99213", 0)]), ("08-01", "1", 26000)], 6000),
    ("a reversal that gives another service money", [("04-01", "1", 32000), ("08-01", "22", -26000, [("99213", -27000), ("G2211", 1000)]),
                                                    ("08-01", "1", 26000)], 5000),
    ("one service reversed whole the second time: nobody can say", [
        ("04-01", "1", 32000, [("99213", 12000), ("11102", 20000)]), ("08-01", "22", -27000, [("99213", -12000), ("11102", -15000)]),
        ("08-01", "1", 27000, [("99213", 12000), ("11102", 15000)]), ("09-01", "22", -15000, [("11102", -15000)]), ("09-01", "1", 15000)], 0)])
def test_what_of_a_payment_had_gone_back_before(name, answers, cents):
    assert gone(*answers) == cents, name


# ------------------------------------------------------------------- the same money taken out of EMA twice
MINE, THEIRS = ("CK1", "TK1"), ("CK2", "TK2")


def posting(cents: int, on: str, check=MINE, code="99213") -> tuple:
    return ("L", code, *check, on, None, cents, False)


def twice(*rows, took=0, paid=10000, gap=4000):
    return E._out_twice({"took": took, "paid": paid}, list(rows), {MINE}, {MINE, THEIRS}, gap)


WHOLE, PERSON, OWN = posting(10000, "2026-04-05"), posting(-4000, "2026-05-01"), posting(-4000, "2026-06-01", THEIRS)


def test_a_persons_entry_and_the_payers_own_takeback_are_one_too_many():
    assert twice(WHOLE, PERSON, OWN) == {"undone": [["2026-05-01", "99213", 4000]], "undone_cents": 4000, "own_back_on": "2026-06-01"}
    parts = [posting(-1000, f"2026-05-0{d}", code=c) for d, c in ((1, "A"), (2, "B"), (3, "C"), (4, "D"), (5, "E"))]
    got = twice(WHOLE, *parts, OWN, posting(-10, "2026-06-09", THEIRS))
    assert got["undone_cents"] == 5000 and [u[1] for u in got["undone"]] == ["E", "D", "C", "B"] and got["own_back_on"] == "2026-06-09"


@pytest.mark.parametrize("name,rows,kw,found", [
    ("the payment itself took money back", (WHOLE, PERSON, OWN), {"took": 100}, False),
    ("no takeback of the payer's own is posted", (WHOLE, PERSON), {}, False),
    ("the other check is not this payer's", (WHOLE, PERSON, posting(-4000, "2026-06-01", ("CK9", "TK9"))), {}, False),
    ("under that check only a payment", (WHOLE, PERSON, posting(4000, "2026-06-01", THEIRS)), {}, False),
    ("EMA posted the payment short", (posting(8000, "2026-04-05"), PERSON, OWN), {}, False),
    ("short by a dollar", (posting(9900, "2026-04-05"), PERSON, OWN), {}, True),
    ("short by more than a dollar", (posting(9899, "2026-04-05"), PERSON, OWN), {}, False),
    ("what a person took out explains less than is missing", (WHOLE, posting(-3000, "2026-05-01"), OWN), {}, False),
    ("all but a dollar of it", (WHOLE, posting(-3900, "2026-05-01"), OWN), {}, True),
    ("a payment under another check is not this one's", (WHOLE, PERSON, OWN, posting(500, "2026-06-05", THEIRS)), {}, True)])
def test_money_is_out_twice_only_where_the_postings_add_up_so(name, rows, kw, found):
    assert bool(twice(*rows, **kw)) is found, name


@pytest.mark.parametrize("hows,n,says", [
    (["out_twice"], 1, "reverse the second entry"), (["out_twice", "out_twice"], 2, "reverse the second entry"), (["out_twice"], 2, None),
    (["out_twice", "missing"], 2, None), (["missing"], 1, None), ([], 0, None), (["voided"], 1, "voided the charge"), (["backed_out"], 1, "reversed part")])
def test_the_hint_speaks_of_an_entry_to_reverse_only_where_every_claim_has_one(hows, n, says):
    got = E._missing_hint({"missing_claims": [{"how": h} for h in hows], "missing_claims_n": n})
    assert (got is None) if says is None else says in got


# ------------------------------------------------------------------- a small database of their own
def small(**tables) -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    for name, (cols, rows) in tables.items():
        c.execute(f"CREATE TABLE {name} ({cols})")
        for r in rows:
            c.execute(f"INSERT INTO {name} VALUES ({','.join('?' * len(r))})", r)
    return c


T_COLS = "transaction_key TEXT, claim_paid_total_cents INT, payment_amount_cents INT, payment_method TEXT, plb_total_cents INT"


@pytest.mark.parametrize("name,row,plb,beyond", [
    ("the claims say more than the check", (20000, 15000, "CHK", None), [], 5000),
    ("by a dollar", (15100, 15000, "CHK", None), [], None), ("by more than a dollar", (15101, 15000, "CHK", None), [], 101),
    ("what was withheld explains it", (20000, 15000, "CHK", None), [5000], None), ("only part of it", (20000, 15000, "CHK", None), [3000], 2000),
    ("the sum of its entries, where no entry is on file", (20000, 15000, "CHK", 5000), [], None),
    ("no money moved", (20000, 0, "CHK", None), [], None), ("a remittance with no payment", (20000, 15000, "NON", None), [], None),
    ("the check is more than its claims", (15000, 20000, "CHK", None), [], None)])
def test_what_a_remittance_claims_beyond_its_check(name, row, plb, beyond):
    c = small(transactions=(T_COLS, [("T1", *row)]), plb=("transaction_key TEXT, amount_cents INT", [("T1", x) for x in plb]))
    assert E._beyond_the_check(c, ["T1", None, ""]) == ({"T1": beyond} if beyond else {}), name


def test_a_store_with_no_provider_level_entries_reads_the_remittances_own_sum():
    c = small(transactions=(T_COLS, [("T1", 20000, 15000, "CHK", 3000)]))
    assert E._beyond_the_check(c, ["T1"]) == {"T1": 2000}
    assert E._kept_back(c, ["T1"]) == {} and E._kept_back(c, []) == {} and E._kept_back(c, [None, ""]) == {}


def test_what_a_payer_kept_of_a_payment_and_for_which_claims(monkeypatch):
    """Two entries for one claim are one; an entry that names two bills, or nothing, only adds to the amount."""
    named = {"A": {"AB12CDEF3C017"}, "A2": {"AB12CDEF3C024", "AB12CDEF3C017"}, "B": {"AB12CDEF4C017"}, "BOTH": {"AB12CDEF3C017", "AB12CDEF4C017"}, "?": set()}
    monkeypatch.setattr(E, "_plb_named_claims", lambda conn, refs: {r: named[r] for r in refs})
    c = small(plb=("transaction_key TEXT, reference TEXT, amount_cents INT, reason_code TEXT", [
                  ("T1", "A", 3000, "WO"), ("T1", "A2", 1000, "WO"), ("T1", "B", 9000, "wo"), ("T1", "BOTH", 700, "WO"), ("T1", "?", 50, "WO"),
                  ("T1", "B", -9000, "WO"), ("T1", "B", 500, "72x"), ("T2", "A", -100, "WO"), ("T3", "B", 800, "WO")]),
              claims=("claim_key TEXT, patient_control_number TEXT", [("K1", "AB12CDEF3C017"), ("K2", "AB12CDEF4C017")]),
              lines=("claim_key TEXT, procedure_code TEXT, service_date TEXT, service_period_start TEXT, paid_cents INT", [
                  ("K1", "99213", "2026-03-09", None, 100), ("K1", "11102", "2026-03-02", None, 100), ("K1", None, None, None, 100), ("K1", "17110", "2026-02-02", None, 0),
                  ("K2", "99213", None, "2026-01-05", 100)]))
    assert E._kept_back(c, ["T1", "T2", None]) == {"T1": {"cents": 13750, "claims": [
        {"claim": "AB12CDEF4C017", "svc": "2026-01-05", "codes": ["99213"], "cents": 9000},
        {"claim": "AB12CDEF3C017", "svc": "2026-03-02", "codes": ["11102", "99213"], "cents": 4000}]}}


# ------------------------------------------------------------------- a visit EMA closed after its claim went to the second payer
def shut(*reasons, first=("2026-04-01", "primary", 8000), sent="2026-04-10", open_cents=0):
    c = small(ema_line_payments=("link INT, posted TEXT, role TEXT, ins_paid INT", [(1, first[0], first[1], first[2])] if first else []),
              ema_line_reasons=("link INT, grp TEXT, code TEXT, last_posted TEXT, contractual INT, noncontractual INT", [(1, *r) for r in reasons]))
    return E._visit_closed(c, 1, sent, open_cents)


OFF, CUT = ("CO", "45", "2026-06-01", 0, 2000), ("CO", "45", "2026-06-01", 2000, 0)


@pytest.mark.parametrize("name,args,kw,by,cents", [
    ("written off since", [OFF], {}, "write_off", 2000), ("taken off as a contractual cut since", [CUT], {}, "contractual", 2000),
    ("money is still open", [OFF], {"open_cents": 5000}, None, 0), ("nobody knows when the claim went out", [OFF], {"sent": None}, None, 0),
    ("before the claim went out", [OFF], {"sent": "2026-06-05"}, None, 0), ("on the very day it went out", [OFF], {"sent": "2026-06-01"}, None, 0),
    ("before the first payer's last answer", [OFF], {"first": ("2026-06-10", "primary", 8000)}, None, 0),
    ("the second payer's own posting is no first answer", [OFF], {"first": ("2026-06-10", "secondary", 0)}, "write_off", 2000),
    ("no payment of the first payer is on file", [OFF], {"first": None}, "write_off", 2000),
    ("only the patient's own share", [("PR", "2", "2026-06-01", 0, 2000)], {}, None, 0),
    ("a reason with no money", [("CO", "45", "2026-06-01", 0, 0)], {}, None, 0), ("a reason with no day", [("CO", "45", None, 0, 2000)], {}, None, 0),
    ("an older reason beside it is not counted", [OFF, ("CO", "97", "2026-05-01", 0, 700)], {}, "write_off", 2000),
    ("an entry of nothing on a later day is no closing", [OFF, ("CO", "97", "2026-07-01", 0, 0)], {}, "write_off", 2000),
    ("a cut beside a write-off that day", [("CO", "97", "2026-06-01", 0, 700), CUT], {}, "write_off", 700)])
def test_a_visit_is_closed_by_what_was_taken_off_since(name, args, kw, by, cents):
    got = shut(*args, **kw)
    assert ((got or {}).get("by"), (got or {}).get("cents", 0)) == (by, cents), name


# ------------------------------------------------------------------- an answer EMA posted without its check number
def unnumbered(*reasons, adj=(("CO", "45", 3000), ("OA", "97", 9000)), lines=1, paid_on="2026-04-01"):
    c = small(adjustments=("line_key TEXT, group_code TEXT, reason_code TEXT, amount_cents INT", [("LK", *a) for a in adj]))
    out = {"F1": {"lines": [("L", i) for i in range(lines)]}}
    held = {("L", 0): [{"code": code, "first": a, "last": b, "contr": x, "nonc": y} for code, a, b, x, y in reasons]}
    return E._posted_unnumbered(c, [{"finding_id": "F1", "line_key": "LK", "payment_date": paid_on}], defaultdict(dict, out), held).get("F1")


BOTH = (("CO-45", "2026-04-08", "2026-04-08", 3000, 0), ("OA-97", "2026-04-08", "2026-04-08", 0, 9000))


@pytest.mark.parametrize("name,reasons,kw,day", [
    ("both reductions on one day", BOTH, {}, "2026-04-08"),
    ("the patient's own amount apart", BOTH, {"adj": (("CO", "45", 3000), ("OA", "97", 9000), ("PR", "2", 1000))}, "2026-04-08"),
    ("a reduction of nothing says nothing", BOTH, {"adj": (("CO", "45", 3000), ("OA", "97", 9000), ("CO", "253", 0))}, "2026-04-08"),
    ("one reduction alone is what a person writes off", BOTH, {"adj": (("CO", "45", 3000),)}, None),
    ("one of them is another amount", (BOTH[0], ("OA-97", "2026-04-08", "2026-04-08", 0, 8000)), {}, None),
    ("on two days", (BOTH[0], ("OA-97", "2026-04-20", "2026-04-20", 0, 9000)), {}, None),
    ("one of them posted over several days", (BOTH[0], ("OA-97", "2026-04-08", "2026-05-08", 0, 9000)), {}, None),
    ("a posting with no day", (BOTH[0], ("OA-97", None, None, 0, 9000)), {}, None),
    ("postings with no day at all", (("CO-45", None, None, 3000, 0), ("OA-97", None, None, 0, 9000)), {}, None),
    ("before the answer came", BOTH, {"paid_on": "2026-05-01"}, None), ("the service is on two lines in EMA", BOTH, {"lines": 2}, None),
    ("EMA holds no line of it", BOTH, {"lines": 0}, None), ("nothing is posted", (), {}, None)])
def test_an_answer_posted_without_its_number_is_known_by_all_its_reductions(name, reasons, kw, day):
    assert unnumbered(*reasons, **kw) == day, name


def test_with_nothing_to_read_nothing_is_posted():
    assert E._posted_unnumbered(small(), [{"finding_id": "F1", "line_key": "LK"}], {}, {}) == {}
    assert E._posted_unnumbered(small(adjustments=("line_key TEXT", [])), [], {}, {}) == {}


# ------------------------------------------------------------------- lines a payer priced beside the ones it refused
def shared(priced) -> dict:
    lines = [["99213", "2026-03-02", 15000, "CO-97", None, None, 9000, 8000], ["17110", "2026-03-02", 20000, "CO-45", None, None, 1500, 1500]]
    it = {"lines": lines, "copies": [0, 1], "priced": priced, "charge": 35000, "ask": 10500, "expected": 9500, "bases": {"a", "b"},
          "bases_by": {("99213", "2026-03-02"): "a", ("17110", "2026-03-02"): "b"}}
    E._priced_apart(it)
    return it


@pytest.mark.parametrize("name,priced,left,beside", [
    ("one of two", [("17110", "2026-03-02", 1500)], ["99213"], [["17110", 1500]]),
    ("none", [], ["99213", "17110"], None),
    ("all of them", [("17110", "2026-03-02", 1500), ("99213", "2026-03-02", 9000)], ["99213", "17110"], None)])
def test_a_priced_line_leaves_an_item_that_holds_a_refused_one(name, priced, left, beside):
    it = shared(priced)
    assert [x[0] for x in it["lines"]] == left and it.get("beside") == beside, name
    if beside:
        assert (it["charge"], it["ask"], it["expected"], it["bases"], it["copies"], it["priced"]) == (15000, 9000, 8000, {"a"}, [0], [])
