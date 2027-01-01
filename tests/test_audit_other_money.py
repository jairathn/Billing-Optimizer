"""
The weekly self-audit answers one question for each line of recoverable money: does a list hold it? An item holds only the
money it is about (selfcheck._line_entries). The release review found lines the audit called held because of an item about
other money on the same service or bill, so the coverage figure read better than the lists were:

- H2: a next payer's denial of the share, once EMA's posting rule wrote it off, read as held by the first payer's item on
  the service, or by a person's decision on that item.
- H1: a first payer's short payment read as held by the item that bills the second payer for its share, by the second
  payer's own denial, or by a credit to give back.
- H23: every never-answered line of a claim read as held by an item that lists only some of its lines.

Invented data only (the builders of tests/test_selfcheck.py, tests/test_audit_money_rules.py and
tests/test_audit_more_writeoffs.py). Every test runs on the server's file store, the serverless host's compact store and
that store's image opened again.
"""
from __future__ import annotations

import json
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests import test_audit_more_writeoffs as more_writeoffs  # noqa: E402
from tests import test_detect_line_left_out as left_out  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_audit_holdings import _listed_holders_of_gaps  # noqa: E402
from tests.test_audit_money_rules import _env, _paid_then_taken, audit, gaps, kind, plus, usual  # noqa: E402,F401  (kind, _env: fixtures)
from tests.test_audit_more_writeoffs import _second_denied_and_written_off  # noqa: E402
from tests.test_selfcheck import add_item, ema_line, payment, remit  # noqa: E402

WRITTEN_OFF, SHORT = "auto_written_off_appealable", "short_vs_payer_rate"
LEFT_OUT_KINDS = left_out.KINDS        # the stores the whole path runs on (detection, then the audit)


def lines(c, lst: str) -> list[tuple]:
    """A list of the audit's newest run: (its key, its category, its cents, the item that holds it)."""
    return sorted((x["key"], x["category"], x["cents"], x["finding_id"]) for x in gaps(c, lst=lst))


# ================================================================================== H2: a next payer's denial EMA wrote off
SHARE_KEY = "ZZ00T0690|2026-03-02|99213"
DECIDED = dict(status="dismissed", work_state="accepted")
# the first payer's item on bill 690's 99213: Blue Cross paid less than it usually does
FIRST_PAYERS = dict(signal="UNDERPAID", category="underpayment", payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST",
                    patient_control_number="ZZ00T0690C001", service_date="2026-03-02", procedure_code="99213", ema_link=690,
                    payment_date="2026-03-25", shortfall_cents=4000)
# the next payer's own: Otherplan denied the $20 share
NEXT_PAYERS = dict(FIRST_PAYERS, signal="DENIED_MISSING_INFO", category="denial", payer_group="Otherplan Health",
                   payer_name="OTHERPLAN HEALTH", payment_date="2026-03-27", shortfall_cents=2000)


def _share_denied(c, who: str) -> None:
    """Bill 690's 99213 (_second_denied_and_written_off), or the same with no remittance of Otherplan's on file ('ema_alone'):
    EMA's postings alone say that Otherplan, its second payer, denied the $20 Blue Cross left."""
    if who != "ema_alone":
        return _second_denied_and_written_off(c, who, 90)
    real = more_writeoffs.remit
    with mock.patch.object(more_writeoffs, "remit", lambda *a, **k: None if k.get("status") == "2" else real(*a, **k)):
        _second_denied_and_written_off(c, "another_plan", 90)


@pytest.mark.parametrize("decided", [False, True], ids=["in_work_now", "let_go"])
@pytest.mark.parametrize("who", ["another_plan", "no_payer_named", "ema_alone"])
def test_the_first_payers_item_never_holds_a_next_payers_denial_ema_wrote_off(kind, who, decided):
    """Bill 690's 99213: Blue Cross allowed $50 where it usually pays $90 ($40 short) and left $20, Otherplan denied that $20,
    and EMA's posting rule wrote it off. The one item on the service asks Blue Cross for its $40 (in Work now, or let go by a
    person): it holds the $40 alone. Nobody asks Otherplan for the $20, so it is a gap with no item, whether or not EMA names
    who denied it, and whether or not Otherplan's own remittance is on file (without it the $20 took the $40's place)."""
    c = kind.conn
    _share_denied(c, who)
    add_item(c, "F-first-690", **{**FIRST_PAYERS, **(DECIDED if decided else {})})
    kind.reopen()
    a = audit(kind.conn, "2026-05-03")
    assert lines(kind.conn, "gap") == [(SHARE_KEY + "|denials|next", WRITTEN_OFF, 2000, None)]
    assert lines(kind.conn, "held" if decided else "listed") == [(SHARE_KEY + "|short_payments", SHORT, 4000, "F-first-690")]
    assert a["totals"]["gap_cents"] == 2000 and a["totals"]["listed_cents"] == (0 if decided else 4000), a["totals"]
    assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 2000}]


@pytest.mark.parametrize("item,lst", [({}, "listed"), (DECIDED, "held")], ids=["in_work_now", "let_go"])
@pytest.mark.parametrize("who", ["another_plan", "no_payer_named", "ema_alone"])
def test_the_next_payers_own_item_holds_its_denial_ema_wrote_off(kind, who, item, lst):
    """The same $20 with Otherplan's own denial on the lists, or let go by a person: that item holds it, whether or not EMA
    names who denied it, and never Blue Cross's $40."""
    c = kind.conn
    _share_denied(c, who)
    add_item(c, "F-next-690", **{**NEXT_PAYERS, **item})
    kind.reopen()
    audit(kind.conn, "2026-05-03")
    assert (SHARE_KEY + "|denials|next", WRITTEN_OFF, 2000, "F-next-690") in lines(kind.conn, lst)
    assert lines(kind.conn, "gap") == [(SHARE_KEY + "|short_payments", SHORT, 4000, None)]


def test_a_next_payers_denial_ema_wrote_off_past_its_window_never_names_the_first_payers_item(kind):
    """The same denial of a March 2025 service, Medicaid's: its window closed on March 3, 2026. The list of money past its
    window names the item that holds a line; Blue Cross's own item on the service is none of Medicaid's $5."""
    c = kind.conn
    _second_denied_and_written_off(c, "medicaid", 50, svc="2025-03-03", days=("2025-03-17", "2025-03-19", "2025-03-20"))
    add_item(c, "F-first-690", **{**FIRST_PAYERS, "service_date": "2025-03-03", "payment_date": "2025-03-17"})
    kind.reopen()
    audit(kind.conn, "2026-05-03")
    assert lines(kind.conn, "past_window") == [("ZZ00T0690|2025-03-03|99213", WRITTEN_OFF, 500, None)]
    assert not _listed_holders_of_gaps(kind.conn)


@pytest.mark.parametrize("group,held", [("Otherplan Health", True), ("Cigna", True), ("Anthem / BCBS", False)])
def test_a_share_two_next_payers_denied_is_held_by_either_ones_item(kind, group, held):
    """Otherplan and then a third payer, Cigna, denied the $20, and EMA wrote Otherplan's denial off. It is one share, so the
    item of either next payer's denial works it; the first payer's works none of it."""
    c = kind.conn
    _second_denied_and_written_off(c, "another_plan", 50)
    remit(c, "2026-04-01", "ZZ00T0690C001", [("99213", 150, 0, [("OA", "23", 130), ("CO", "16", 20)], "2026-03-02")], status="3",
          payer="CIGNA TEST", payer_id="CG001")
    add_item(c, "F-690", **{**NEXT_PAYERS, "payer_group": group, "payer_name": group.upper(), "payment_date": "2026-04-01"})
    kind.reopen()
    audit(kind.conn, "2026-05-03")
    want = (SHARE_KEY + "|denials|next", WRITTEN_OFF, 2000, "F-690" if held else None)
    assert (lines(kind.conn, "listed"), lines(kind.conn, "gap")) == (([want], []) if held else ([], [want]))


@pytest.mark.parametrize("group,held", [("Otherplan Health", True), ("Anthem / BCBS", False)])
def test_a_next_payers_denial_of_the_whole_claim_works_the_share_when_ema_names_no_denier(kind, group, held):
    """Otherplan denied the whole claim, EMA wrote the 99213's $20 share off and does not say who denied it (its line then
    reads under Blue Cross, the first payer). The 835 says it was Otherplan, so Otherplan's item for the claim, which names
    the 99213 as paid by another payer, works the $20. Blue Cross's own item for the claim works none of it."""
    c = kind.conn
    _second_denied_and_written_off(c, "no_payer_named", 90)
    add_item(c, "F-cdu-690", signal="CLAIM_DENIED_UNPAID", payer_group=group, payer_name=group.upper(), procedure_code=None,
             patient_control_number="ZZ00T0690C001", service_date="2026-03-02", payment_date="2026-03-27",
             evidence=json.dumps({"codes": ["11102"], "unpaid": [["11102", "2026-03-02"]], "codes_paid_on_the_bill": ["99213"]}))
    kind.reopen()
    audit(kind.conn, "2026-05-03")
    want = (SHARE_KEY + "|denials|next", WRITTEN_OFF, 2000, "F-cdu-690" if held else None)
    assert want in lines(kind.conn, "listed" if held else "gap"), (lines(kind.conn, "listed"), lines(kind.conn, "gap"))


# ================================================================================== H1: a first payer's money, and the other money on its service
SVC = "2026-03-02"
SHORT_KEY = f"ZZ00T0008|{SVC}|99213"
CIGNA = "CIGNA TEST PLAN"
ON_508 = dict(patient_control_number="ZZ00T0008C001", service_date=SVC, procedure_code="99213", ema_link=508)
NEVER_BILLED = dict(ON_508, signal="SECONDARY_NOT_BILLED", category="denial", payer_group="Testcare Health", shortfall_cents=3000)


def _short_beside_a_share(c) -> None:
    """Bill 8's 99213: Testcare allowed $80 where it allows $90 on every other one (24 lines), so it paid $10 short, and left
    $30 of coinsurance; Cigna is the second payer on file, and EMA's $30 balance waits for it."""
    for i in range(24):
        remit(c, "2026-02-20", f"ZZ00T{600 + i:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-02-02")])
    remit(c, "2026-04-01", "ZZ00T0008C001", [("99213", 150, 50, [("CO", "45", 70), ("PR", "2", 30)], SVC, {"allowed": 80})])
    ema_line(c, 508, svc=SVC, cpt="99213", bill="ZZ00T0008", secondary_payer=CIGNA, primary_payer="TESTCARE HEALTH",
             ins_paid=5000, balance=3000, pat_paid_joined=0, last_ins_paid="2026-04-03", first_charge_posted=SVC)
    payment(c, 508, "2026-04-03", 5000, svc=SVC, in_835=1, payer="TESTCARE HEALTH")


@pytest.mark.parametrize("item,share", [
    (NEVER_BILLED, "listed"),                                                       # bill Cigna for its $30
    (dict(NEVER_BILLED, **DECIDED), "held"),                                        # the same, let go by a person
    (dict(ON_508, signal="DENIED_MISSING_INFO", category="denial", payer_group="Cigna", payer_name=CIGNA,
          shortfall_cents=3000), "listed"),                                         # Cigna's own denial of the $30
    (dict(ON_508, signal="CREDIT_BALANCE", category="refund", payer_group="Testcare Health"), "gap"),     # money to give back
], ids=["never_billed", "never_billed_let_go", "the_second_payers_denial", "a_credit"])
def test_a_first_payers_short_payment_is_never_held_by_other_money_on_its_service(kind, item, share):
    """Testcare owes $10 more on the 99213, and no item asks it for them. An item on the same service that asks Cigna for its
    $30, a person's decision on that item, and a credit to give back are about other money: the $10 is a gap with no item.
    Cigna's $30 is held by the items that are about it."""
    c = kind.conn
    _short_beside_a_share(c)
    add_item(c, "F-508", **item)
    kind.reopen()
    a = audit(kind.conn, "2026-05-10")
    first = (SHORT_KEY, SHORT, 1000, None)
    assert first in lines(kind.conn, "gap"), {lst: lines(kind.conn, lst) for lst in ("gap", "listed", "held")}
    second = [(lst, x[2], x[3]) for lst in ("gap", "listed", "held") for x in lines(kind.conn, lst) if x[1] == "secondary_not_billed"]
    assert second == [(share, 3000, None if share == "gap" else "F-508")]
    assert a["rows"]["short_payments"]["gap_cents"] == 1000 and not _listed_holders_of_gaps(kind.conn)


@pytest.mark.parametrize("item,lst", [
    (dict(signal="UNDERPAID", category="underpayment", payer_group="Testcare Health"), "listed"),
    (dict(signal="UNDERPAID", category="underpayment", payer_group="Testcare Health Medicare Advantage"), "listed"),
    (dict(signal="UNDERPAID", category="underpayment", payer_group=None), "listed"),
    (dict(signal="UNDERPAID", category="underpayment", payer_group="Testcare Health", **DECIDED), "held"),
], ids=["its_item", "another_plan_of_the_company", "no_payer_named", "let_go"])
def test_a_first_payers_short_payment_is_held_by_the_items_that_ask_it_for_more(kind, item, lst):
    """An item that asks Testcare for the $10 lists it, under any plan of the company and when the item names no payer; a
    person's decision on it holds it."""
    c = kind.conn
    _short_beside_a_share(c)
    add_item(c, "F-508", **ON_508, **item)
    kind.reopen()
    audit(kind.conn, "2026-05-10")
    assert (SHORT_KEY, SHORT, 1000, "F-508") in lines(kind.conn, lst)


@pytest.mark.parametrize("signal,category", [("SECONDARY_NOT_BILLED", "denial"), ("CREDIT_BALANCE", "refund")])
def test_a_takeback_is_never_held_by_a_share_to_bill_or_a_credit(kind, signal, category):
    """Testcare took its $90 back and never paid again. Billing the second payer for its share, or giving a credit back, asks
    nobody for the $90: a gap with no item."""
    c = kind.conn
    _paid_then_taken(c, n=21)
    add_item(c, "F-21", signal=signal, category=category, payer_group="Testcare Health", patient_control_number="ZZ00T0021C001",
             service_date="2026-03-02", procedure_code="99213")
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    assert [x for x in lines(kind.conn, "gap") if x[1] == "taken_back_in_window"] == [
        ("ZZ00T0021|2026-03-02|99213", "taken_back_in_window", 9000, None)]


def test_a_short_payment_past_its_window_never_names_the_item_about_other_money(kind, monkeypatch):
    """The list of money past its window names the item that holds each line: the item that bills Cigna is none of the $10
    Testcare still owed when its window closed."""
    every_limit_confirmed(monkeypatch)
    c = kind.conn
    _short_beside_a_share(c)
    add_item(c, "F-508", **NEVER_BILLED)
    kind.reopen()
    closed = sc._appeal_end("Testcare Health", "other", "2026-04-01", SVC, payer_name="TESTCARE HEALTH", paid=True)
    audit(kind.conn, plus(closed, 10))
    past = [x for x in lines(kind.conn, "past_window") if x[1] == SHORT]
    assert past == [(SHORT_KEY, SHORT, 1000, None)], lines(kind.conn, "past_window")


# ================================================================================== H23: a claim's item holds the lines it lists
BILL_9, CLAIM_9 = "ZZ00T0009", "ZZ00T0009C001"


def _never_answered(c) -> None:
    """Bill 9's visit of March 2: an 11102 ($200) and a 17110 ($130), charged on March 3 and never answered. Testcare usually
    pays $100 for each."""
    for code, charge, start in (("11102", 200, 420), ("17110", 130, 430)):
        usual(c, code=code, paid=100, charge=charge, start=start)
        ema_line(c, 509, svc=SVC, cpt=code, bill=BILL_9, charges=charge * 100, ins_charges=charge * 100, balance=charge * 100)


def _claims_item(c, fid: str = "F-509", evidence: dict | None = None, **kw) -> None:
    """The item that chases claim 9: it names the code of the largest line it lists, and lists its lines in its evidence."""
    add_item(c, fid, **{**dict(signal="NO_ANSWER", category="denial", payer_group="Testcare Health", patient_control_number=CLAIM_9,
                               ema_link=509, service_date=SVC, procedure_code="11102", evidence=json.dumps(evidence or {})), **kw})


def never_answered(c) -> dict[str, tuple]:
    """Each never-answered line of bill 9: {its code: (the list it is on, its cents, the item it names)}."""
    return {x[0].split("|")[2]: (lst, x[2], x[3]) for lst in ("gap", "listed", "held") for x in lines(c, lst)
            if x[1] == "unanswered_in_filing_limit" and x[0].startswith(BILL_9)}


@pytest.mark.parametrize("signal", ["NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT"])
@pytest.mark.parametrize("decided", [False, True], ids=["in_work_now", "let_go"])
def test_a_claims_item_holds_only_the_never_answered_lines_it_lists(kind, signal, decided):
    """The item that chases the claim lists the 11102 alone (the payer's remittance left it out; nothing on file tells about
    the 17110). In Work now, or let go by a person, it holds the $100 of the 11102. The 17110's $100 is on no list: a gap
    with no item, never counted as listed because another line of its claim is."""
    c = kind.conn
    _never_answered(c)
    _claims_item(c, evidence={"codes": ["11102"], "lines": [["11102", SVC, 20000, 10000]]}, signal=signal,
                 **(DECIDED if decided else {}))
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    assert never_answered(kind.conn) == {"11102": ("held" if decided else "listed", 10000, "F-509"), "17110": ("gap", 10000, None)}
    assert a["rows"]["never_answered"]["gap_cents"] == 10000 and a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 10000}]


@pytest.mark.parametrize("evidence,held", [
    ({"codes": ["11102", "17110"], "lines": [["11102", SVC, 20000, 10000], ["17110", SVC, 13000, 10000]]}, True),
    ({}, True),                                                             # it lists no line (an earlier build's): its whole claim
    ({"lines": [["11102", None, 20000], ["17110", None, 13000]]}, True),    # its lines have no date: the code on any date
    ({"lines": [["11102", SVC, 20000], ["17110", "2026-03-05", 13000]]}, False),        # the 17110 of another day
], ids=["lists_both", "lists_none", "no_dates", "another_day"])
def test_a_claims_item_that_lists_a_line_or_none_holds_it(kind, evidence, held):
    c = kind.conn
    _never_answered(c)
    _claims_item(c, evidence=evidence)
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    assert never_answered(kind.conn) == {"11102": ("listed", 10000, "F-509"),
                                         "17110": ("listed", 10000, "F-509") if held else ("gap", 10000, None)}


def test_a_never_answered_gap_names_the_closed_item_that_listed_it_and_no_other(kind):
    """An item RemitWatch closed by itself holds nothing. The gap names it, so a person can open it, for the lines it listed
    alone: the 17110 it left out has no item."""
    c = kind.conn
    _never_answered(c)
    _claims_item(c, evidence={"lines": [["11102", SVC, 20000, 10000]]}, work_state="done", status="resolved", auto_note="closed")
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    assert never_answered(kind.conn) == {"11102": ("gap", 10000, "F-509"), "17110": ("gap", 10000, None)}
    assert {(h["held_as"], h["cents"]) for h in a["gaps_by_holding"]} == {("closed_by_remitwatch", 10000), ("no_item", 10000)}


@pytest.mark.parametrize("store", LEFT_OUT_KINDS)
def test_a_line_no_file_tells_about_is_no_part_of_its_claims_item(tmp_path, store, monkeypatch):
    """The whole path. Claim 412: Blue Cross paid the 99214, left the 11102 out, and names a 17110 over several days, with no
    day. Detection lists the 11102 and counts the 17110 as one nothing can tell about (left_out_undated). The weekly audit
    says the same: $100 on the lists, and the 17110's $100 a gap no item holds."""
    s, lg = left_out._world(tmp_path, store, monkeypatch)
    left_out._rates(s, {"11102": (200, 100), "17110": (130, 100)})
    left_out._visit(s, lg, tmp_path, "ema", 412, billed=[("99214", 180), ("17110", 130), ("11102", 200)])
    left_out._answer(s, 412, [left_out.PAID, (left_out.SVC, "17110", 130, 60, [("CO", "45", 70)])])
    left_out._period(s, left_out.F.claim_id(412), left_out.SVC, "2026-03-05")
    det = left_out.run(s, lg)
    item, = left_out._chased(s, 412)
    assert json.loads(item["evidence"])["codes"] == ["11102"] and det.ema_counts["left_out_undated"] == 1
    a = sc.self_audit(s.conn, today=left_out.TODAY, force=True)
    got = {(lst, x[0].split("|")[2]): (x[2], x[3]) for lst in ("gap", "listed", "held") for x in lines(s.conn, lst)
           if x[0].startswith(left_out.F.bill_id(412))}
    assert got == {("listed", "11102"): (10000, item["finding_id"]), ("gap", "17110"): (10000, None)}, got
    assert (a["rows"]["never_answered"]["listed_cents"], a["rows"]["never_answered"]["gap_cents"]) == (10000, 10000)
    lg.close()
    s.close()


@pytest.mark.parametrize("decision,lst", [("accept", "held"), ("pursue", "listed"), (None, "gap")])
@pytest.mark.parametrize("way,neighbour", [("ema", False), ("both", False), ("ema", True), ("both", True)],
                         ids=["ema", "both", "ema_beside_a_listed_line", "both_beside_a_listed_line"])
@pytest.mark.parametrize("store", LEFT_OUT_KINDS)
def test_the_owners_policy_holds_a_line_left_out_of_a_code_the_payer_never_pays(tmp_path, store, monkeypatch, way, neighbour, decision, lst):
    """The whole path. Blue Cross pays no 17110 (25 denials on file), and its remittance left claim 430's out, alone or beside an
    11102 the lists chase. The owner accepted that Blue Cross does not pay the code: that decision holds the line, the day it
    is left out, and the 11102's item holds none of it. Where the owner chose to pursue it, its item does. Where nobody has
    decided, no item works it: a gap."""
    s, lg = left_out._world(tmp_path, store, monkeypatch)
    left_out._never_pays_17110(s, decision)
    left_out._rates(s, {"11102": (200, 100)})
    left_out._visit(s, lg, tmp_path, way, 430, billed=left_out.VISIT + ([("11102", 200)] if neighbour else []))
    left_out._answer(s, 430, [left_out.PAID])
    left_out.run(s, lg)
    s.conn.row_factory = None
    audit(s.conn, left_out.TODAY)
    got = {x[0].split("|")[2]: (where, x[3] is not None) for where in ("gap", "listed", "held") for x in lines(s.conn, where)
           if x[1] == "unanswered_in_filing_limit" and x[0].startswith(left_out.F.bill_id(430))}
    lg.close()
    s.close()
    assert got == {"17110": (lst, decision == "pursue"), **({"11102": ("listed", True)} if neighbour else {})}, got
