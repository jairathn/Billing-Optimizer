"""
Money on the table: every rule of the weekly self-audit reads a line's holding the same way (selfcheck._line_entries), so a
line an item in Work now or Waiting holds is never counted on no list.

The audit's automatic write-off and takeback rules read only the items on the line's own service (bill, date, code). A
claim the payer denied as a whole is listed by one item that names no code (detection's CLAIM_DENIED_UNPAID), so the line
EMA wrote off at posting, or the payment the payer took back before denying the claim, was counted on no list while that
item was on Work now, and its gap named that very item as its holding. A gap is never held by a listed item.

Invented data only (tests/test_selfcheck.py's and tests/test_audit_money_rules.py's builders). Every test runs on the
server's file store, the compact store of the serverless host and that store's image opened again.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_audit_money_rules import _paid_then_taken, _written_off, audit, gaps, usual  # noqa: E402
from tests.test_selfcheck import CAN_SERIALIZE, Kind, add_item, ema_line, remit  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402

SVC = "2026-09-20"
BILL = "ZZ00T0501"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_TODAY", "REMITWATCH_AUDIT_WASTED_ITEMS", "REMITWATCH_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    sc._GROUPS.clear()


@pytest.fixture(params=["file", "compact", "image"])
def kind(request, tmp_path):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    k = Kind(request.param, tmp_path)
    yield k
    k.store.close()


def _whole_item(c, fid: str = "F-cdu-501", bill: str = BILL, svc: str = SVC, **kw) -> None:
    """Detection's item for a claim the payer denied as a whole: it names the claim and no code."""
    add_item(c, fid, signal="CLAIM_DENIED_UNPAID", patient_control_number=bill + "C001", service_date=svc, procedure_code=None,
             payment_date="2026-10-01", shortfall_cents=15000, expected_cents=15000, **kw)


def _written_off_and_denied(c) -> None:
    """Bill 501's 99213 (usual $90): the payer denied the claim as a whole (status 4, CO-197, no authorization) on Oct 1,
    and EMA's posting rule wrote the denial off the same day (an automatic write-off, still appealable)."""
    usual(c)
    _written_off(c, 501, SVC, "2026-10-01", code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH")
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="4")


def _lines(c) -> dict[str, list[tuple]]:
    return {lst: sorted((x["key"], x["category"], x["cents"], x["finding_id"]) for x in gaps(c, lst=lst))
            for lst in ("gap", "listed", "held")}


def _listed_holders_of_gaps(c) -> list[tuple]:
    """Every gap whose own holding (as the audit names it) is an item in Work now or Waiting: must be none."""
    out = []
    for g in gaps(c):
        if not g["finding_id"]:
            continue
        row = c.execute("SELECT work_state, status FROM findings WHERE finding_id = ?", (g["finding_id"],)).fetchone()
        if row and row[0] in ("work_now", "waiting") and row[1] in sc.OPEN_STATUSES:
            out.append((g["key"], g["category"], g["finding_id"], row[0]))
    return out


# ================================================================================== the automatic write-off of a whole-claim denial
def test_a_whole_claim_item_holds_the_automatic_write_off_of_its_service(kind):
    """The write-off and the denial are one service's money, counted once, as the write-off (the answer key's R20): the
    whole-claim item on Work now holds it, so the $90 is on the lists, held by that item."""
    c = kind.conn
    _written_off_and_denied(c)
    _whole_item(c)
    kind.reopen()
    a = audit(kind.conn)
    d = a["rows"]["denials"]
    assert (d["listed_n"], d["listed_cents"], d["gap_n"], d["gap_cents"]) == (1, 9000, 0, 0), _lines(kind.conn)
    assert _lines(kind.conn)["listed"] == [(f"{BILL}|{SVC}|99213", "auto_written_off_appealable", 9000, "F-cdu-501")]
    assert a["coverage"]["missed"] == 0 and not _listed_holders_of_gaps(kind.conn)


def test_a_whole_claim_item_in_waiting_holds_the_write_off_too(kind):
    c = kind.conn
    _written_off_and_denied(c)
    _whole_item(c, work_state="waiting", status="appealed")
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["listed_n"], d["gap_n"]) == (1, 0), _lines(kind.conn)


@pytest.mark.parametrize("state", ["done", "expired"])
def test_a_whole_claim_item_remitwatch_set_aside_leaves_the_write_off_a_gap_naming_it(kind, state):
    """The item set aside by RemitWatch's own rules holds nothing: the line stays a gap, and the gap names that item."""
    c = kind.conn
    _written_off_and_denied(c)
    _whole_item(c, work_state=state)
    kind.reopen()
    a = audit(kind.conn)
    assert _lines(kind.conn)["gap"] == [(f"{BILL}|{SVC}|99213", "auto_written_off_appealable", 9000, "F-cdu-501")]
    assert a["gaps_by_holding"] == [{"held_as": state, "n": 1, "cents": 9000}] and a["unseen_by_holding"] == []


def test_a_write_off_whose_item_says_it_cannot_be_checked_is_neither_listed_nor_a_gap(kind):
    """The item says that nothing on file can check the claim: the line is counted apart with its dollars and names that item, in
    neither side of the share and in no gap."""
    c = kind.conn
    _written_off_and_denied(c)
    _whole_item(c, work_state="cant_check")
    kind.reopen()
    a = audit(kind.conn)
    assert _lines(kind.conn)["gap"] == [] and a["gaps_by_holding"] == []
    assert [(x["key"], x["category"], x["cents"], x["finding_id"]) for x in sc.audit_lists(kind.conn, "unseen")] == [
        (f"{BILL}|{SVC}|99213", "auto_written_off_appealable", 9000, "F-cdu-501")]
    assert a["unseen_by_holding"] == [{"held_as": "cant_check", "n": 1, "cents": 9000}]
    r = a["rows"]["denials"]
    assert (r["listed_n"], r["gap_n"], r["held_n"], r["unseen_n"], r["unseen_cents"]) == (0, 0, 0, 1, 9000)
    assert (a["totals"]["on_table_n"], a["totals"]["unseen_n"], a["coverage"]["share"]) == (0, 1, None)


def test_a_write_off_with_no_item_at_all_is_still_a_gap(kind):
    c = kind.conn
    _written_off_and_denied(c)
    kind.reopen()
    a = audit(kind.conn)
    assert _lines(kind.conn)["gap"] == [(f"{BILL}|{SVC}|99213", "auto_written_off_appealable", 9000, None)]
    assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 9000}]


def test_a_whole_claim_item_of_another_bill_holds_nothing(kind):
    c = kind.conn
    _written_off_and_denied(c)
    _whole_item(c, fid="F-cdu-502", bill="ZZ00T0502")
    kind.reopen()
    audit(kind.conn)
    assert _lines(kind.conn)["gap"] == [(f"{BILL}|{SVC}|99213", "auto_written_off_appealable", 9000, None)]


# ================================================================================== a takeback, then the claim denied as a whole
def test_a_takeback_the_payer_answered_with_a_whole_claim_denial_is_held_by_that_item(kind):
    """$90 paid on Mar 10 and taken back on May 1 (claim status 22); on May 20 the payer answered the claim again, denying it
    as a whole (status 4). Detection lists the payer's new answer, the denial, as the work (detect._taken_back_items: a
    service answered again since the payment), with its whole-claim item: that item holds the money, which is the
    denial's line, never a takeback beside it (TB10: the payer answered it again with a denial)."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    remit(c, "2026-05-20", "ZZ00T0601C001", [("99213", 150, 0, [("CO", "197", 150)], "2026-03-02")], status="4")
    _whole_item(c, fid="F-cdu-601", bill="ZZ00T0601", svc="2026-03-02")
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    t, d = a["rows"]["takebacks"], a["rows"]["denials"]
    assert (t["listed_n"], t["gap_n"], d["listed_n"], d["listed_cents"], d["gap_n"]) == (0, 0, 1, 9000, 0), _lines(kind.conn)
    assert _lines(kind.conn)["listed"] == [("ZZ00T0601|2026-03-02|99213", "denial_in_window", 9000, "F-cdu-601")]
    assert not _listed_holders_of_gaps(kind.conn)


def test_a_takeback_with_no_item_is_still_a_takeback_gap(kind):
    c = kind.conn
    _paid_then_taken(c, n=602)
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    assert _lines(kind.conn)["gap"] == [("ZZ00T0602|2026-03-02|99213", "taken_back_in_window", 9000, None)]


# ================================================================================== the invariant
@pytest.mark.parametrize("case", ["write_off", "takeback", "denial"])
def test_no_gap_is_held_by_an_item_on_the_lists(kind, case):
    """Whatever rule found the line, a gap never names an item in Work now or Waiting as its holding."""
    c = kind.conn
    usual(c)
    if case == "write_off":
        _written_off_and_denied(c)
        _whole_item(c)
    elif case == "takeback":
        _paid_then_taken(c, n=601)
        remit(c, "2026-05-20", "ZZ00T0601C001", [("99213", 150, 0, [("CO", "197", 150)], "2026-03-02")], status="4")
        _whole_item(c, fid="F-cdu-601", bill="ZZ00T0601", svc="2026-03-02")
    else:
        remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="4")
        _whole_item(c)
    kind.reopen()
    a = audit(kind.conn, "2026-06-01" if case == "takeback" else "2026-11-01")
    assert not _listed_holders_of_gaps(kind.conn), _lines(kind.conn)
    assert not [h for h in a["gaps_by_holding"] if h["held_as"] in ("work_now", "waiting")], a["gaps_by_holding"]


# ================================================================================== an EMA-only denial: its EMA claim, every line it lists
def _ema_written_off(c, link: int, cpt: str, cents: int, bill: str | None = None, svc: str = SVC) -> None:
    """An EMA line of an EMA claim no 835 answered (no bill known unless given), denied CO-197 and written off by EMA's
    posting rule on the payer's first answer (Oct 1)."""
    c.execute("""INSERT OR REPLACE INTO ema_lines (link, svc, cpt, bill, payer_group, payer_kind, charges, ins_charges, ins_paid,
                 contractual, noncontractual, nonroutine, balance, facility, ins_answer_rows, status_class, first_charge_posted,
                 denial_first_posted) VALUES (?,?,?,?,'Testcare Health','commercial',?,?,0,0,?,?,0,0,0,'paid',?,'2026-10-01')""",
              (link, svc, cpt, bill, cents, cents, cents, cents, svc))
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                 first_posted, last_posted) VALUES (?, ?, ?, 'CO', '197', 'auth', 'TESTCARE HEALTH', 0, ?, 1, '2026-10-01', '2026-10-01')""",
              (link, svc, cpt, cents))
    c.commit()


def _ema_denied_item(c, fid: str, link: int, lines: list[tuple[str, int]], svc: str = SVC, evidence: str | None = None, **kw) -> None:
    """Detection's EMA-only denial (ema_checks.ema_denials, C5): one item for an EMA claim's lines denied for one reason. It
    names the largest line's code and lists every line in its evidence ([code, date, cents, reason, posted, paid])."""
    top = max(lines, key=lambda x: x[1])[0]
    ev = evidence if evidence is not None else json.dumps(
        {"lines": [[code, svc, cents, "CO-197", "2026-10-01", 0] for code, cents in lines]})
    add_item(c, fid, signal="EMA_DENIED", patient_control_number=kw.pop("pcn", None), ema_link=link, service_date=svc,
             procedure_code=top, billed_code=top, payment_date="2026-10-01", evidence=ev, **kw)


def _ema_claim(c, link: int = 701, bill: str | None = None) -> None:
    usual(c)
    usual(c, code="11102", paid=110, charge=200, start=500)
    _ema_written_off(c, link, "11102", 20000, bill=bill)
    _ema_written_off(c, link, "99213", 15000, bill=bill)


def test_an_ema_only_denial_holds_every_line_of_its_ema_claim_it_lists(kind):
    """EMA claim 701 (no 835, no bill known): EMA wrote off a denied 11102 and a denied 99213 at posting. Detection lists both
    on one EMA-only denial (named by the 11102, the larger, with both lines in its evidence and the EMA claim's number): both
    lines are on the lists, held by that item. Before, the audit never read its items by EMA claim and read the item at its
    one code, so both lines were counted on no list."""
    c = kind.conn
    _ema_claim(c)
    _ema_denied_item(c, "F-ema-701", 701, [("11102", 20000), ("99213", 15000)])
    kind.reopen()
    a = audit(kind.conn)
    assert _lines(kind.conn)["listed"] == [(f"link:701|{SVC}|11102", "auto_written_off_appealable", 11000, "F-ema-701"),
                                           (f"link:701|{SVC}|99213", "auto_written_off_appealable", 9000, "F-ema-701")]
    assert a["coverage"]["missed"] == 0 and not _lines(kind.conn)["gap"]


def test_an_ema_only_denial_holds_the_lines_of_its_claims_bill_when_the_map_knows_it(kind):
    """The same claim with its bill known to the EMA claim map (ema_link_map) but not on the item (an EMA-only claim has no
    claim id of its own on the item): the audit names the lines by that bill, and the item still holds them."""
    c = kind.conn
    _ema_claim(c)
    c.execute("INSERT INTO ema_link_map (link, bill) VALUES (701, 'ZZ00T0701')")
    c.commit()
    _ema_denied_item(c, "F-ema-701", 701, [("11102", 20000), ("99213", 15000)])
    kind.reopen()
    audit(kind.conn)
    assert [x[0] for x in _lines(kind.conn)["listed"]] == [f"ZZ00T0701|{SVC}|11102", f"ZZ00T0701|{SVC}|99213"], _lines(kind.conn)
    assert not _lines(kind.conn)["gap"]


def test_an_ema_only_denial_holds_only_the_lines_it_lists(kind):
    """A third line of the claim EMA wrote off (a 99212) is not among the item's lines: it stays a gap with no item."""
    c = kind.conn
    _ema_claim(c)
    usual(c, code="99212", paid=60, charge=100, start=600)
    _ema_written_off(c, 701, "99212", 10000)
    _ema_denied_item(c, "F-ema-701", 701, [("11102", 20000), ("99213", 15000)])
    kind.reopen()
    audit(kind.conn)
    assert _lines(kind.conn)["gap"] == [(f"link:701|{SVC}|99212", "auto_written_off_appealable", 6000, None)]
    assert len(_lines(kind.conn)["listed"]) == 2


def test_an_ema_only_denial_of_another_ema_claim_holds_nothing(kind):
    c = kind.conn
    _ema_claim(c)
    _ema_denied_item(c, "F-ema-702", 702, [("11102", 20000), ("99213", 15000)])
    kind.reopen()
    audit(kind.conn)
    assert len(_lines(kind.conn)["gap"]) == 2 and not _lines(kind.conn)["listed"]


@pytest.mark.parametrize("evidence", ["not json", "{}", '{"lines": "11102"}', '{"lines": [null, [], ["99213"], [7, 8]]}'])
def test_an_item_whose_lines_cannot_be_read_still_holds_its_own_code_and_never_fails(kind, evidence):
    c = kind.conn
    _ema_claim(c)
    _ema_denied_item(c, "F-ema-701", 701, [("11102", 20000), ("99213", 15000)], evidence=evidence)
    kind.reopen()
    audit(kind.conn)
    assert [x[0] for x in _lines(kind.conn)["listed"]] == [f"link:701|{SVC}|11102"]
    assert [x[0] for x in _lines(kind.conn)["gap"]] == [f"link:701|{SVC}|99213"]


# ================================================================================== the bill of a claim id, in SQL and in Python
ODD_IDS = ("ZZ00T0501C001", "ZZ00T0501C01", "ZZ00T0501C1", "ZZ00T0501C", "ZZ00T0501", "ZZ00TX0501C017", "FZZ00T0501C002",
           "TESTCLAIM77C5", "TESTCLAIM77C", "DATE0315C1", "DATE0315C2", "zz00t0501c001", "ZZ00T0501C0017", "ZZ00T05C001",
           "ZZ00T050111C001", "ZZ00T0501CC01", "ZZ00T050CC01", "", "C001")


@pytest.mark.parametrize("pcn", ODD_IDS)
def test_the_audits_sql_gives_every_claim_id_the_bill_its_items_are_indexed_by(pcn):
    """selfcheck._bill_sql (the 835 lines' bill in SQL) and selfcheck.bill_of (the items' bill) agree on every id: an EMA
    claim id loses its C and up to three digits, any other id is its own bill, so two claims whose other ids end in C1 and
    C2 never share a bill, and an item on such a claim is found under the bill its line is counted by."""
    import sqlite3
    conn = sqlite3.connect(":memory:")
    got = conn.execute(f"SELECT {sc._bill_sql('x')} FROM (SELECT ? AS x)", (pcn,)).fetchone()[0]
    assert got == (sc.bill_of(pcn) or ""), (pcn, got, sc.bill_of(pcn))


def test_an_item_on_a_claim_id_outside_emas_shape_holds_its_line(kind):
    """A paper claim's id (outside EMA's shape) that ends in C and a digit: its denial's item in Work now holds the line, and
    a denial of another claim whose id differs only in that digit is a gap of its own."""
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", "TESTCLAIM77C5", [("99213", 150, 0, [("CO", "197", 150)], SVC)])
    remit(c, "2026-10-01", "TESTCLAIM77C6", [("99213", 150, 0, [("CO", "197", 150)], SVC)])
    add_item(c, "F-paper-5", signal="DENIED_AUTH", patient_control_number="TESTCLAIM77C5", service_date=SVC, procedure_code="99213",
             payment_date="2026-10-01", shortfall_cents=9000, expected_cents=9000)
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    assert lines["listed"] == [(f"TESTCLAIM77C5|{SVC}|99213", "denial_in_window", 9000, "F-paper-5")], lines
    assert lines["gap"] == [(f"TESTCLAIM77C6|{SVC}|99213", "denial_in_window", 9000, None)], lines


# ================================================================================== a person's decision on an item no longer raised
def _denied_501(c) -> None:
    """Bill 501's 99213 (usual $90), denied CO-197 on Oct 1: a denial inside its window."""
    usual(c)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)])


@pytest.mark.parametrize("status,auto,held", [("dismissed", None, "reason"), ("lost", None, "reason"), ("resolved", None, "reason"),
                                              ("resolved", "RemitWatch closed it", None), ("open", None, None)])
def test_a_persons_decision_on_an_item_the_rules_no_longer_raise_still_holds_its_line(kind, status, auto, held):
    """A person let the item go (or marked it lost, or paid), then the rules stopped raising it (stale): the decision is
    kept on file, and the money still has its owner (the owner's rule 2), so the line is held by that decision. A stale item
    nobody decided (open, or closed by RemitWatch itself) holds nothing: the line stays a gap."""
    c = kind.conn
    _denied_501(c)
    add_item(c, "F-den-501", patient_control_number=BILL + "C001", service_date=SVC, procedure_code="99213",
             payment_date="2026-10-01", status=status, auto_note=auto, work_state="done", stale=1)
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    if held == "reason":
        assert lines["held"] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-den-501")] and not lines["gap"], lines
    else:
        assert [g[:3] for g in lines["gap"]] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000)] and not lines["held"], lines


def test_a_stale_item_a_person_only_started_holds_nothing(kind):
    """A person pressed Started on the item, then the rules stopped raising it: work begun is not a decision, and no list
    shows the item any more, so the line is a gap (naming nothing that holds it)."""
    c = kind.conn
    _denied_501(c)
    add_item(c, "F-den-old", patient_control_number=BILL + "C001", service_date=SVC, procedure_code="99213",
             payment_date="2026-10-01", status="in_progress", work_state="work_now", stale=1)
    kind.reopen()
    a = audit(kind.conn)
    assert _lines(kind.conn)["gap"] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, None)]
    assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 9000}]


@pytest.mark.parametrize("status,held", [("dismissed", "reason"), ("open", None)])
def test_an_ema_only_denial_a_person_let_go_holds_every_line_it_lists_after_the_rules_stop_raising_it(kind, status, held):
    """The EMA claim's item, let go by a person, then no longer raised: the decision holds both lines it lists, not only the
    code it names; the same stale item nobody decided holds neither."""
    c = kind.conn
    _ema_claim(c)
    _ema_denied_item(c, "F-ema-701", 701, [("11102", 20000), ("99213", 15000)], status=status, work_state="done", stale=1)
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    keys = [f"link:701|{SVC}|11102", f"link:701|{SVC}|99213"]
    if held == "reason":
        assert [x[0] for x in lines["held"]] == keys and not lines["gap"], lines
    else:
        assert [x[0] for x in lines["gap"]] == keys and not lines["held"], lines


# ================================================================================== the owner's rule: a code never pursued
def _owner_rule(c, payer_group: str = "*", code: str = "77600") -> None:
    """The owner's rule (the Hide rules page, owner's password): never pursue the code, for every payer by default."""
    from remitwatch import actions
    actions.apply(c, {"kind": "hide_rule", "op": "add", "payer_group": payer_group, "signal": "*", "code": code, "modifier": "*",
                      "reason": "*", "actor": "Owner Test (owner's password)", "note": "not pursued", "at": "2026-09-01T15:00:00+00:00"})
    c.commit()


def _denied_77600(c) -> None:
    """Bill 501's 77600 (usual $120), denied CO-50 on Oct 1, with no item: detection leaves the owner's codes out."""
    usual(c, code="77600", paid=120, charge=300, start=700)
    remit(c, "2026-10-01", BILL + "C001", [("77600", 300, 0, [("CO", "50", 300)], SVC)])


@pytest.mark.parametrize("rule,held", [("*", "reason"), ("Testcare Health", None), (None, None)])
def test_a_code_the_owner_never_pursues_is_held_by_that_decision_with_no_item(kind, rule, held):
    """77600 is never pursued: the owner's rule for every payer. Its denial is held by that decision though no item names
    it (the owner's rule 2: the money has its owner). A rule for one payer only, or none, leaves the line a gap."""
    c = kind.conn
    _denied_77600(c)
    if rule:
        _owner_rule(c, payer_group=rule)
    kind.reopen()
    a = audit(kind.conn)
    lines = _lines(kind.conn)
    if held == "reason":
        assert lines["held"] == [(f"{BILL}|{SVC}|77600", "denial_in_window", 12000, None)] and not lines["gap"], lines
        assert a["coverage"]["missed"] == 0 and a["coverage"]["held_by_reason"] == 1
    else:
        assert lines["gap"] == [(f"{BILL}|{SVC}|77600", "denial_in_window", 12000, None)] and not lines["held"], lines


def test_a_payment_ema_never_posted_stays_a_line_to_post_whatever_the_owners_code_rule(kind):
    """The owner's rule not to pursue a code is about chasing payers: a payment of that code a payer made and EMA never
    posted is still money to post, a gap until posted."""
    from tests.test_audit_money_rules import AFTER, SVC2, check, ema_check, ema_line
    c = kind.conn
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")
    posted = check(c, "2026-09-01", [("ZZ00T0057", SVC2, "99213", 60)])          # a check EMA posted: its span reaches Oct 20
    ema_check(c, "CHK-P", "2026-09-05", "2026-10-20", trace_key=posted)
    ema_line(c, 557, svc=SVC2, cpt="99213", bill="ZZ00T0057", ins_paid=6000, balance=0, status_class="paid")
    check(c, "2026-09-02", [("ZZ00T0058", SVC2, "77600", 40)])
    ema_line(c, 559, svc=SVC2, cpt="77600", bill="ZZ00T0058", charges=8000, ins_charges=8000, balance=8000)
    _owner_rule(c)
    kind.reopen()
    audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert got == [(f"ZZ00T0058|{SVC2}|77600", "check_not_posted", 4000)], got


# ============================================================================== G2211 and the post-op visit (99024)
G2211_KEY = f"{BILL}|{SVC}|G2211"


def _g2211_denied(c, payer: str = "TESTCARE HEALTH", payer_id: str = "TC001", visit_mods: str | None = None,
                  visit_payer: dict | None = None, carc: str = "16", paid_answers: int = 12) -> None:
    """Bill 501's visit (99213, paid) and its G2211 (usual $16), the G2211 denied CO-16 (information missing) on Oct 1, at a
    payer that paid G2211 on 12 other answers that year: a claim to correct, as detection reads it (_g2211_correctable).
    The visit is on the same answer, or on another payer's answer that day (visit_payer)."""
    usual(c, code="G2211", paid=16, charge=30, start=720, payer=payer, payer_id=payer_id, n=paid_answers)
    visit = ("99213", 150, 90, [("CO", "45", 60)], SVC) + (({"mods": visit_mods},) if visit_mods else ())
    g2211 = ("G2211", 30, 0, [("CO", carc, 30)], SVC)
    if visit_payer:
        remit(c, "2026-10-01", BILL + "C001", [visit], **visit_payer)
        remit(c, "2026-10-01", BILL + "C001", [g2211], payer=payer, payer_id=payer_id)
    else:
        remit(c, "2026-10-01", BILL + "C001", [visit, g2211], payer=payer, payer_id=payer_id)


def _g2211_question(c, fid: str = "F-g2211", payer_group: str = "Testcare Health", payer_name: str = "TESTCARE HEALTH",
                    year: str = "2026", **kw) -> None:
    """The owner's G2211 question (detection's G2211_DENIED): one per payer and service year, naming no claim or code."""
    add_item(c, fid, signal="G2211_DENIED", category="info", severity="low", actionable="review", payer_group=payer_group,
             payer_name=payer_name, year=year, patient_control_number=None, service_date=None, procedure_code=None,
             payment_date=None, shortfall_cents=None, expected_cents=None, carc="16", **kw)


@pytest.mark.parametrize("mods,visit_payer,line", [('["25"]', None, "none"), ('["59"]', None, "gap"), (None, None, "gap"),
                                                   ('["25"]', {"payer": "OTHERPLAN HEALTH", "payer_id": "OP001"}, "apart")])
def test_a_g2211_denied_beside_a_visit_billed_with_modifier_25_is_no_money(kind, mods, visit_payer, line):
    """G2211 is never paid beside a visit billed with modifier 25 (MLN Matters MM13473; plans that follow Medicare do the
    same): detection lists nothing for it (g2211_visit_25), and the audit counts nothing. Another modifier, or none, leaves
    the G2211 a denial like any other. A visit only another payer answered that day is no visit of the G2211's payer:
    detection lists nothing to correct (g2211_no_visit), so the audit counts it apart as the payer's G2211 policy."""
    c = kind.conn
    _g2211_denied(c, visit_mods=mods, visit_payer=visit_payer)
    kind.reopen()
    a = audit(kind.conn, "2026-11-24")
    got = [x for x in _lines(kind.conn)["gap"] if x[0] == G2211_KEY]
    assert got == ([(G2211_KEY, "denial_in_window", 1600, None)] if line == "gap" else [])
    d = a["rows"]["denials"]
    assert (d.get("g2211_policy_n") or 0, d.get("g2211_policy_cents") or 0) == ((1, 1600) if line == "apart" else (0, 0)), d


@pytest.mark.parametrize("question,held", [("open", "listed"), ("decided", "held"), ("another_year", "gap"),
                                           ("another_payer", "gap"), ("stale_open", "gap"), (None, "gap")])
def test_a_g2211_denied_under_its_payers_policy_is_held_by_the_owners_g2211_question(kind, question, held):
    """The owner's G2211 question for the payer and the service's year names no claim or code: it holds the payer's G2211
    denials of that year, listed on the owner's line while it is open, held by the owner's decision once decided. A
    question for another year or another payer, or one the rules no longer raise and nobody decided, holds nothing."""
    c = kind.conn
    _g2211_denied(c)
    if question:
        kw = {"decided": dict(status="dismissed", work_state="accepted"), "another_year": dict(year="2025"),
              "another_payer": dict(payer_group="Otherplan Health", payer_name="OTHERPLAN HEALTH"),
              "stale_open": dict(stale=1)}.get(question, {})
        _g2211_question(c, **kw)
    kind.reopen()
    a = audit(kind.conn, "2026-11-24")
    lines = _lines(kind.conn)
    where = {lst: [x for x in lines[lst] if x[0] == G2211_KEY] for lst in lines}
    fid = "F-g2211" if held != "gap" else None
    assert where[held] == [(G2211_KEY, "denial_in_window", 1600, fid)], where
    assert a["rows"]["denials"]["listed_owner_n"] == (1 if held == "listed" else 0)
    assert not _listed_holders_of_gaps(kind.conn)


@pytest.mark.parametrize("asker,held", [("ZORBLE BENEFIT ADMINISTRATORS", True), ("QUILLON BENEFIT ADMINISTRATORS", False),
                                        ("Self-funded plan TPAs", True)])
def test_in_a_group_of_many_payers_the_g2211_question_of_the_payer_itself_holds_its_g2211(kind, asker, held):
    """In a group that holds many payers (the self-funded plans' administrators) each payer has its own G2211 question
    (stakes.g2211_who): one administrator's question never holds another's G2211. The whole group's question an earlier
    release raised, kept for a person's work, holds every payer's of the group."""
    c = kind.conn
    _g2211_denied(c, payer="ZORBLE BENEFIT ADMINISTRATORS", payer_id="ZB001")
    _g2211_question(c, payer_group="Self-funded plan TPAs", payer_name=asker)
    kind.reopen()
    audit(kind.conn, "2026-11-24")
    lines = _lines(kind.conn)
    got = {lst: [x[3] for x in lines[lst] if x[0] == G2211_KEY] for lst in ("listed", "gap")}
    assert got == ({"listed": ["F-g2211"], "gap": []} if held else {"listed": [], "gap": [None]})


def _g2211_items(c) -> list[tuple]:
    return c.execute("""SELECT signal, work_state, shortfall_cents FROM findings WHERE procedure_code = 'G2211'
                        AND COALESCE(stale, 0) = 0 ORDER BY signal""").fetchall()


@pytest.mark.parametrize("case", ["bundled_at_a_payer_that_pays_it", "other_reason_at_a_payer_that_pays_it",
                                  "information_at_a_payer_with_few_answers", "information_with_no_visit_that_day",
                                  "information_beside_a_visit_with_25_on_the_patients_other_claim"])
def test_a_g2211_denial_detection_never_lists_is_the_payers_policy_counted_apart_never_a_gap(kind, case):
    """Detection lists a G2211 denial only as a claim to correct: denied for missing or invalid information, at a payer that
    paid G2211 on more than half of at least 10 answers that year, beside an office visit the payer answered that day with
    no modifier 25 on any of the patient's claims (detect._g2211_correctable). Any other G2211 denial is the payer's G2211
    policy, the owner's question once the payer denies most of 25 or more, and never a line (critic-1 of 11 Dec: a CO-97
    at a payer that pays G2211 12 times in 13 was a $16 gap the lists could never hold). The real Detector lists nothing,
    and the audit counts the $16 apart in the denials row, with its words: never a gap, never dropped."""
    c = kind.conn
    kw = {"bundled_at_a_payer_that_pays_it": dict(carc="97"), "other_reason_at_a_payer_that_pays_it": dict(carc="234"),
          "information_at_a_payer_with_few_answers": dict(paid_answers=4)}.get(case, {})
    if case == "information_with_no_visit_that_day":
        usual(c, code="G2211", paid=16, charge=30, start=720, n=12)
        remit(c, "2026-10-01", BILL + "C001", [("G2211", 30, 0, [("CO", "16", 30)], SVC)])
    elif case == "information_beside_a_visit_with_25_on_the_patients_other_claim":
        _g2211_denied(c)
        remit(c, "2026-10-01", "ZZ00T0777C001", [("99213", 150, 90, [("CO", "45", 60)], SVC, {"mods": '["25"]'})])
        c.execute("UPDATE claims SET patient_id = 'ZZM0001', patient_first = 'INVENTA' WHERE patient_control_number IN (?, ?)",
                  (BILL + "C001", "ZZ00T0777C001"))
        c.commit()
    else:
        _g2211_denied(c, **kw)
    kind.reopen()
    Detector(kind.store, "d1", today="2026-11-24").run()
    kind.reopen()
    assert not [x for x in _g2211_items(kind.conn) if x[0] != "G2211_DENIED"], _g2211_items(kind.conn)
    a = audit(kind.conn, "2026-11-24")
    lines = _lines(kind.conn)
    assert not [x for lst in lines for x in lines[lst] if x[0] == G2211_KEY], lines
    d = a["rows"]["denials"]
    assert (d["gap_n"], d.get("g2211_policy_n"), d.get("g2211_policy_cents")) == (0, 1, 1600), d
    words = " ".join(next(x for x in sc.money_table(kind.conn, "2026-11-24")["latest"]["rows"] if x["key"] == "denials")["notes"])
    assert "1 line of G2211 denied under the payer's G2211 policy (about $16 at the usual payment)" in words, words


@pytest.mark.parametrize("detect", [True, False])
def test_a_g2211_denial_detection_lists_to_correct_is_held_by_its_item_and_a_gap_without_it(kind, detect):
    """The control: CO-16 at a payer that paid G2211 on 12 of 13 answers, beside the visit it paid that day, is a claim to
    correct. Detection lists it (Work now), and its item holds the line; with no item it is a gap, never counted apart."""
    c = kind.conn
    _g2211_denied(c)
    kind.reopen()
    if detect:
        Detector(kind.store, "d1", today="2026-11-24").run()
        kind.reopen()
        assert [(x[1], x[2]) for x in _g2211_items(kind.conn)] == [("work_now", 1600)], _g2211_items(kind.conn)
    a = audit(kind.conn, "2026-11-24")
    lines = _lines(kind.conn)
    got = {lst: [x[:3] for x in lines[lst] if x[0] == G2211_KEY] for lst in ("listed", "gap")}
    want = [(G2211_KEY, "denial_in_window", 1600)]
    assert got == ({"listed": want, "gap": []} if detect else {"listed": [], "gap": want}), got
    assert not a["rows"]["denials"].get("g2211_policy_n")


WHOLE_G2211 = {
    # case: (where the denial reason is written: on each line or only at the claim's level, the reason, what the audit
    # makes of the G2211 with no item: "gap" or "apart")
    "information_on_the_claim": ("claim", "16", "gap"),
    "information_on_each_line": ("line", "16", "gap"),
    "bundled_on_the_claim": ("claim", "97", "apart"),
    "bundled_on_each_line": ("line", "97", "apart"),
}


@pytest.mark.parametrize("detect", [True, False])
@pytest.mark.parametrize("case", sorted(WHOLE_G2211))
def test_a_g2211_on_a_claim_denied_as_a_whole_is_read_as_detections_claim_rule_reads_it(kind, case, detect):
    """The payer denied bill 501's claim as a whole (claim status 4): the visit and its G2211, at a payer that paid G2211
    on 12 answers that year. Detection's item for the claim (CLAIM_DENIED_UNPAID) lists both, and pursues the G2211 on
    its own when the reason is a claim to correct (detect._not_pursued_alone: the line's own reason, else the claim's).
    The audit read only status 1 answers and only the line's own reason, so with no item the G2211 of a claim denied for
    missing information was counted apart as the payer's G2211 policy instead of a $16 gap. A bundling reason (CO-97) is
    the payer's policy, never pursued on its own: counted apart without the item. Held by the claim's item when listed."""
    where, carc, without = WHOLE_G2211[case]
    c = kind.conn
    usual(c)
    usual(c, code="G2211", paid=16, charge=30, start=720, n=12)
    reasons = (lambda dollars: [("CO", carc, dollars)]) if where == "line" else (lambda dollars: [])
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, reasons(150), SVC), ("G2211", 30, 0, reasons(30), SVC)],
          status="4")
    if where == "claim":
        ck, tk = c.execute("SELECT claim_key, transaction_key FROM claims WHERE patient_control_number = ?",
                           (BILL + "C001",)).fetchone()
        c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                     VALUES (?, ?, NULL, 'claim', 'CO', ?, 18000)""", (tk, ck, carc))
        c.commit()
    kind.reopen()
    if detect:
        Detector(kind.store, "d1", today="2026-11-24").run()
        kind.reopen()
        items = kind.conn.execute("""SELECT signal, work_state, shortfall_cents FROM findings
                                     WHERE COALESCE(stale, 0) = 0""").fetchall()
        assert [tuple(x) for x in items] == [("CLAIM_DENIED_UNPAID", "work_now", 10600)], items
    a = audit(kind.conn, "2026-11-24")
    lines = _lines(kind.conn)
    got = {lst: [x[:3] for x in lines[lst] if x[0] == G2211_KEY] for lst in ("listed", "gap")}
    want = [(G2211_KEY, "denial_in_window", 1600)]
    d = a["rows"]["denials"]
    if detect:
        assert got == {"listed": want, "gap": []} and not d.get("g2211_policy_n"), (got, d)
    elif without == "gap":
        assert got == {"listed": [], "gap": want} and not d.get("g2211_policy_n"), (got, d)
    else:
        assert got == {"listed": [], "gap": []}, got
        assert (d.get("g2211_policy_n"), d.get("g2211_policy_cents")) == (1, 1600), d


def test_a_post_op_visit_denied_is_no_money(kind):
    """A post-op visit (99024) has no fee: nothing to pursue, as detection reads it, so never a line."""
    c = kind.conn
    remit(c, "2026-10-01", BILL + "C001", [("99024", 50, 0, [("CO", "16", 50)], SVC)])
    kind.reopen()
    audit(kind.conn, "2026-11-24")
    lines = _lines(kind.conn)
    assert not [x for lst in lines for x in lines[lst] if x[0].endswith("|99024")]


def _g2211_written_off(c, payer: str = "TESTCARE HEALTH", group: str = "Testcare Health", paid_answers: int = 4) -> None:
    """EMA's posting rule wrote off bill 501's G2211 ($30, CO-16) on the payer's first answer, Oct 2 (G2211's usual $16)."""
    usual(c, code="G2211", paid=16, charge=30, start=720, n=paid_answers)
    ema_line(c, 501, svc=SVC, cpt="G2211", bill=BILL, payer_group=group, payer_kind="commercial", charges=3000, ins_charges=3000,
             nonroutine=3000, noncontractual=3000, balance=0, denial_first_posted="2026-10-02", first_charge_posted=SVC,
             status_class="paid", primary_payer=payer)
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                 first_posted, last_posted) VALUES (501, ?, 'G2211', 'CO', '16', 'info', ?, 0, 3000, 1, '2026-10-02', '2026-10-02')""",
              (SVC, payer))
    c.commit()


@pytest.mark.parametrize("mods,answer,line", [('["25"]', True, "none"), ('["59"]', True, "gap"), ('["59"]', False, "apart"),
                                              (None, False, "apart")])
def test_a_g2211_ema_wrote_off_beside_a_visit_billed_with_modifier_25_is_no_money(kind, mods, answer, line):
    """EMA's automatic write-off of a G2211 is read as the denial rule reads it: beside a visit the payer answered billed
    with modifier 25 that day it was never payable, so it is no money; beside any other visit, where the payer's 835 answer
    denied it as a claim to correct (CO-16 at a payer that paid G2211 on 12 answers that year), it is a line. With no 835
    answer of the G2211 on file detection never lists it (ema_checks.POLICY_CODES): the payer's G2211 policy, counted apart
    in the denials row, never a gap (critic-1 of 11 Dec)."""
    c = kind.conn
    lines = [("99213", 150, 90, [("CO", "45", 60)], SVC, {"mods": mods})]
    if answer:
        lines.append(("G2211", 30, 0, [("CO", "16", 30)], SVC))
    remit(c, "2026-10-01", BILL + "C001", lines)
    _g2211_written_off(c, paid_answers=12)
    kind.reopen()
    a = audit(kind.conn, "2026-11-24")
    got = [x for x in _lines(kind.conn)["gap"] if x[0] == G2211_KEY]
    assert got == ([(G2211_KEY, "auto_written_off_appealable", 1600, None)] if line == "gap" else []), got
    d = a["rows"]["denials"]
    assert (d.get("g2211_policy_n") or 0, d.get("g2211_policy_cents") or 0) == ((1, 1600) if line == "apart" else (0, 0)), d


def test_a_g2211_an_835_denied_and_ema_wrote_off_is_the_payers_policy_once(kind):
    """The payer's 835 denied bill 501's G2211 (CO-16, at a payer with too few G2211 answers to be a claim to correct) and
    EMA's posting rule wrote the denial off. The denial rule and the write-off rule both read it as the payer's G2211
    policy: one $16 counted apart, never $32."""
    c = kind.conn
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 90, [("CO", "45", 60)], SVC), ("G2211", 30, 0, [("CO", "16", 30)], SVC)])
    _g2211_written_off(c)
    c.execute("UPDATE ema_lines SET status_class = 'denied'")        # EMA's status of the claim: never paid (both rules read it)
    c.commit()
    kind.reopen()
    a = audit(kind.conn, "2026-11-24")
    lines = _lines(kind.conn)
    assert not [x for lst in lines for x in lines[lst] if x[0] == G2211_KEY], lines
    d = a["rows"]["denials"]
    assert (d.get("g2211_policy_n"), d.get("g2211_policy_cents")) == (1, 1600), d


def _by_period(c, day: str, *line_keys: str) -> None:
    """The payer dated these lines by a one-day service period, with no date of service of their own."""
    c.executemany("UPDATE lines SET service_date = NULL, service_period_start = ?, service_period_end = ? WHERE line_key = ?",
                  [(day, day, lk) for lk in line_keys])
    c.commit()


@pytest.mark.parametrize("detect", [True, False])
@pytest.mark.parametrize("visit_25", [False, True], ids=["to_correct", "visit_with_25_on_the_patients_other_claim"])
def test_a_g2211_dated_by_its_service_period_is_read_on_that_day_as_detection_reads_it(kind, visit_25, detect):
    """The payer dated bill 501's visit and G2211 of Dec 15 by their one-day service period and answered on Jan 6 (CO-16).
    Detection counts the payer's G2211 answers in the year of that day (13 in 2026, 12 of them paid), so the denial is a
    claim to correct; counted in January's year the payer had one answer, and the audit called it the payer's policy. The
    patient's other claim that day (a stay billed over three days) has a visit billed with modifier 25, dated by its own
    service period: G2211 is not paid beside it, detection lists nothing, and the audit counts it apart."""
    c, day = kind.conn, "2026-12-15"
    usual(c, code="G2211", paid=16, charge=30, start=720, n=12)
    _by_period(c, day, *remit(c, "2027-01-06", BILL + "C001", [("99213", 150, 90, [("CO", "45", 60)], day),
                                                              ("G2211", 30, 0, [("CO", "16", 30)], day)]))
    if visit_25:
        _by_period(c, day, *remit(c, "2027-01-06", "ZZ00T0777C001", [("99213", 150, 90, [("CO", "45", 60)], day, {"mods": '["25"]'})]))
        c.execute("UPDATE claims SET patient_id = 'ZZM0001', patient_first = 'INVENTA' WHERE patient_control_number IN (?, ?)",
                  (BILL + "C001", "ZZ00T0777C001"))
        c.execute("""UPDATE claims SET statement_from = '2026-12-13', statement_to = '2026-12-15'
                     WHERE patient_control_number = 'ZZ00T0777C001'""")
        c.commit()
    kind.reopen()
    if detect:
        Detector(kind.store, "d1", today="2027-02-10").run()
        kind.reopen()
        assert [x[1] for x in _g2211_items(kind.conn)] == ([] if visit_25 else ["work_now"]), _g2211_items(kind.conn)
    a = audit(kind.conn, "2027-02-10")
    key = f"{BILL}|{day}|G2211"
    lines = _lines(kind.conn)
    got = {lst: [x[:3] for x in lines[lst] if x[0] == key] for lst in ("listed", "gap")}
    line = [(key, "denial_in_window", 1600)]
    apart = a["rows"]["denials"].get("g2211_policy_n") or 0
    if visit_25:
        assert (got, apart) == ({"listed": [], "gap": []}, 1), (got, apart)
    else:
        assert (got, apart) == ({"listed": line if detect else [], "gap": [] if detect else line}, 0), (got, apart)


def test_a_g2211_ema_wrote_off_is_held_by_the_owners_g2211_question(kind):
    c = kind.conn
    _g2211_written_off(c)
    _g2211_question(c)
    kind.reopen()
    a = audit(kind.conn, "2026-11-24")
    assert [x for x in _lines(kind.conn)["listed"] if x[0] == G2211_KEY] == [(G2211_KEY, "auto_written_off_appealable", 1600, "F-g2211")]
    assert a["rows"]["denials"]["listed_owner_n"] == 1


def test_a_post_op_visit_ema_wrote_off_is_no_money(kind):
    c = kind.conn
    ema_line(c, 501, svc=SVC, cpt="99024", bill=BILL, charges=5000, ins_charges=5000, nonroutine=5000, noncontractual=5000, balance=0,
             denial_first_posted="2026-10-02", first_charge_posted=SVC, status_class="paid")
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                 first_posted, last_posted) VALUES (501, ?, '99024', 'CO', '16', 'info', 'TESTCARE HEALTH', 0, 5000, 1, '2026-10-02',
                 '2026-10-02')""", (SVC,))
    c.commit()
    kind.reopen()
    audit(kind.conn, "2026-11-24")
    lines = _lines(kind.conn)
    assert not [x for lst in lines for x in lines[lst] if x[0].endswith("|99024")]


# ============================================================================== the owner's rate questions, the repricing requests
# A routine-rate review (SECOND_RATE), a clinician's rate gap (PROVIDER_RATE_GAP) and a repricing request (OLD_FEE_SCHEDULE)
# stand for many claims: detection sends a short line to one of them instead of a one-off, and the item's own row names no
# claim and no date (its evidence lists its lines: line_keys, and a claim row for each). The audit found no item on the line's
# service and counted the money on no list while the item was on Work now.
SHORT_BILL, SHORT_SVC = "ZZ00T0601", "2026-08-20"
SHORT_KEY = f"{SHORT_BILL}|{SHORT_SVC}|99214"


def _short_paid(c) -> str:
    """Bill 601's 99214 paid $110 where the payer's own rate is $120 (twenty lines at $120): $10 short. Its line key."""
    usual(c, code="99214", paid=120, charge=200, n=20, start=610)
    return remit(c, "2026-09-01", SHORT_BILL + "C001", [("99214", 200, 110, [("CO", "45", 90)], SHORT_SVC)])[0]


def _claim_row(signal: str, bill: str = SHORT_BILL, svc: str = SHORT_SVC, code: str = "99214") -> list:
    """The item's claim row for a line, as detection writes it: [claim, date, code, allowed, owed, due] for a repricing
    request, [claim, date, allowed, due] for a review (its code is the item's own)."""
    if signal == "OLD_FEE_SCHEDULE":
        return [bill + "C001", svc, code, 11000, 12000, "2027-03-01"]
    return [bill + "C001", svc, 11000, "2027-03-01"]


def _rate_item(c, signal: str, line_keys: list, claims: list | None = None, fid: str = "F-rate-601", code: str | None = "99214",
               evidence: str | None = None, **kw) -> None:
    """Detection's item for many claims: no claim id, no date of service; its lines are in its evidence."""
    ev = evidence if evidence is not None else json.dumps({"line_keys": line_keys, "claims": claims or [],
                                                           "key_parts": [signal, "Testcare Health", "2026"]})
    add_item(c, fid, signal=signal, category="contract" if signal == "PROVIDER_RATE_GAP" else "underpayment", actionable="review",
             title="Invented rate question", patient_control_number=None, service_date=None, payment_date=None,
             procedure_code=code, carc=None, shortfall_cents=1000, expected_cents=12000, paid_cents=11000, evidence=ev, **kw)


def _short_held(c) -> tuple:
    """The short payment's line: (how it is held, the item its list names)."""
    for lst, held in (("listed", "listed"), ("held", "held"), ("gap", "gap")):
        got = [x for x in gaps(c, "short_payments", lst=lst) if x["key"] == SHORT_KEY]
        if got:
            return held, got[0]["finding_id"]
    return None, None


RATE_SIGNALS = ("SECOND_RATE", "OLD_FEE_SCHEDULE", "PROVIDER_RATE_GAP")


@pytest.mark.parametrize("signal", RATE_SIGNALS)
@pytest.mark.parametrize("state,held", [("open", "listed"), ("waiting", "listed"), ("dismissed", "held"), ("stale_open", "gap"),
                                        ("stale_dismissed", "held"), ("expired", "gap")])
def test_a_short_payment_an_owners_rate_question_lists_is_on_its_list(kind, signal, state, held):
    """On Work now or Waiting, the item lists the money (on the owner's line); decided, it holds it by that decision; one the
    rules no longer raise holds it only by a decision; one RemitWatch set aside by itself holds nothing."""
    c = kind.conn
    lk = _short_paid(c)
    kw = {"open": {}, "waiting": {"work_state": "waiting"}, "dismissed": {"status": "dismissed", "work_state": "done"},
          "stale_open": {"stale": 1}, "stale_dismissed": {"stale": 1, "status": "dismissed", "work_state": "done"},
          "expired": {"work_state": "expired", "status": "expired", "auto_note": "every claim is past its window"}}[state]
    _rate_item(c, signal, [lk], [_claim_row(signal)], **kw)
    kind.reopen()
    a = audit(kind.conn)
    how, fid = _short_held(kind.conn)
    assert how == held
    if held != "gap":
        assert fid == "F-rate-601"
    row = a["rows"]["short_payments"]
    assert (row["listed_n"], row["listed_owner_n"], row["held_n"], row["gap_n"]) == (
        {"listed": (1, 1, 0, 0), "held": (0, 0, 1, 0), "gap": (0, 0, 0, 1)}[held])
    assert row[f"{held}_cents"] == 1000


def test_a_short_payment_with_no_item_is_still_a_gap(kind):
    c = kind.conn
    _short_paid(c)
    kind.reopen()
    a = audit(kind.conn)
    assert _short_held(kind.conn) == ("gap", None)
    assert (a["rows"]["short_payments"]["gap_n"], a["rows"]["short_payments"]["gap_cents"]) == (1, 1000)


@pytest.mark.parametrize("signal,code,held", [("SECOND_RATE", "99214", "listed"), ("OLD_FEE_SCHEDULE", None, "listed"),
                                              ("PROVIDER_RATE_GAP", "99214", "listed"), ("PROVIDER_RATE_GAP", None, "gap"),
                                              ("SECOND_RATE", "99213", "gap")])
def test_an_owners_rate_question_holds_a_line_no_longer_on_file_by_its_claim_row(kind, signal, code, held):
    """A remittance delivered again has new line keys: the item's claim row names the claim, the date and (a repricing
    request's own, else the item's) code, as detection keeps a worked item's claims with it. A clinician's rate gap over
    several codes names none: its row cannot say which line it is."""
    c = kind.conn
    _short_paid(c)
    _rate_item(c, signal, ["TX99999-C0-L0"], [_claim_row(signal)], code=code)
    kind.reopen()
    audit(kind.conn)
    assert _short_held(kind.conn)[0] == held


@pytest.mark.parametrize("rows", ["none", "of_another_claim"])
def test_an_owners_rate_question_holds_its_line_by_its_line_key_alone(kind, rows):
    """The line key on file names the line, whatever claim rows the item carries beside it."""
    c = kind.conn
    lk = _short_paid(c)
    _rate_item(c, "SECOND_RATE", [lk], {"none": [], "of_another_claim": [_claim_row("SECOND_RATE", bill="ZZ00T0602")]}[rows])
    kind.reopen()
    audit(kind.conn)
    assert _short_held(kind.conn) == ("listed", "F-rate-601")


@pytest.mark.parametrize("names", ["another_line", "another_bill_row", "another_date_row", "another_code_row"])
def test_an_owners_rate_question_holds_only_the_lines_it_lists(kind, names):
    c = kind.conn
    _short_paid(c)
    other = c.execute("SELECT line_key FROM lines WHERE patient_control_number = 'ZZ00T0610C001'").fetchone()[0]
    keys, rows = {"another_line": ([other], [_claim_row("OLD_FEE_SCHEDULE", bill="ZZ00T0610", svc="2026-02-01")]),
                  "another_bill_row": (["TX99999-C0-L0"], [_claim_row("OLD_FEE_SCHEDULE", bill="ZZ00T0602")]),
                  "another_date_row": (["TX99999-C0-L0"], [_claim_row("OLD_FEE_SCHEDULE", svc="2026-08-21")]),
                  "another_code_row": (["TX99999-C0-L0"], [_claim_row("OLD_FEE_SCHEDULE", code="99213")])}[names]
    _rate_item(c, "OLD_FEE_SCHEDULE", keys, rows, code=None)
    kind.reopen()
    audit(kind.conn)
    assert _short_held(kind.conn) == ("gap", None)


def test_an_owners_rate_question_holds_the_short_payment_never_a_takeback_of_its_service(kind):
    """The payer took the $110 back and never paid again: the takeback is money the review of the payer's rate does not ask
    for, so the review never holds it (it holds the short payment only)."""
    c = kind.conn
    lk = _short_paid(c)
    remit(c, "2026-10-01", SHORT_BILL + "C001", [("99214", -200, -110, [("CO", "45", -90)], SHORT_SVC)], status="22")
    _rate_item(c, "SECOND_RATE", [lk], [_claim_row("SECOND_RATE")])
    kind.reopen()
    a = audit(kind.conn)
    tb = [(x["key"], x["finding_id"]) for x in gaps(kind.conn, "takebacks")]
    assert tb == [(SHORT_KEY, None)]
    assert a["rows"]["takebacks"]["gap_n"] == 1


@pytest.mark.parametrize("evidence", ["not json", "{}", '{"line_keys": "abc", "claims": "def"}',
                                      '{"line_keys": [null, 7, ""], "claims": [null, [], ["ZZ00T0601C001"], [7, 8, 9]]}',
                                      '["ZZ00T0601C001"]'])
def test_an_owners_rate_question_whose_lines_cannot_be_read_holds_nothing_and_never_fails(kind, evidence):
    c = kind.conn
    _short_paid(c)
    _rate_item(c, "SECOND_RATE", [], evidence=evidence)
    kind.reopen()
    audit(kind.conn)
    assert _short_held(kind.conn) == ("gap", None)
