"""Medicare takes a claim's money back, approves the claim again, and gives the money back by an entry of its own.

How it goes, remittance by remittance (one claim, one visit):
1. The visit is paid (the insurer's claim number N1).
2. Medicare reverses the payment and answers the claim again under a new number, N2, usually paying nothing. The remittance has no
   money to take back from, so the balance is carried forward (PLB FB, below zero, naming N2 and our claim).
3. About two weeks later the money is withheld from a check to other patients (PLB WO, naming "66" and N2).
4. Medicare approves the claim again under a third number, N3, on a remittance of $0: the new payment is held back by an entry
   beside it (PLB J1), so no money comes with it.
5. The money itself comes by an entry on another check: a WO below zero naming N3, or a 72 with a number of its own for what was
   withheld and a C5 for the small rest. A reference holds our claim id, or the patient's Medicare number in its place.

RemitWatch read none of the last ones. The money that came back stood as lost, and money that never came as paid.

Every name, claim id, insurer's number, member number, trace and amount here is invented. Each test runs on both kinds of
store: the server's file and the serverless image held in memory (compact)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, api, cloud, detect, insights, mpfs, returned, states, story  # noqa: E402
from remitwatch import every_dollar as ed  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests.review3.r3helpers import WHO, clm, sv, visit_paid  # noqa: E402
from tests.test_activity import PW  # noqa: E402
from tests.test_features import clean_visits  # noqa: E402
from tests.test_fx_ledger import OTHER, World as _World  # noqa: E402
from tests.test_remitwatch import remit  # noqa: E402

C = "CB0000400C017"
C2 = "CB0000500C017"
MEDICARE = {"payer": "KY MEDICARE", "payer_id": "MCRKY"}
SOON, LATER, YEARS = "2026-06-30", "2026-12-20", "2028-11-20"      # 15 days after the approval; six months; past every window
FULL = "120.00"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def member() -> str:
    """A word shaped as a patient's Medicare number (invented, put together here): it must never be kept, shown or logged."""
    return "".join(["1EG4", "TE5", "MK73"])


def number(n: int) -> str:
    """An insurer's claim number of Medicare's length, invented: thirteen digits."""
    return "".join(["1120", "2604", f"{n:05d}"])


def own_number(n: int) -> str:
    """The number a 72 or a C5 carries: one of the insurer's own that no claim on file has."""
    return "".join(["4", "0012", f"{n:04d}"])


def names(n: int, who: str = C) -> str:
    """The reference of an FB or a J1: the insurer's number, then who."""
    return f"{number(n):<19}{who}"


def withheld(n: int, who: str = C) -> str:
    """The reference of a WO: two digits, the insurer's number, then who."""
    return f"{'66' + number(n):<19}{who}"


def plb(*entries: tuple) -> str:
    return "PLB*1777777772*20261231" + "".join(f"*{code}:{ref}*{cents:.2f}" for code, ref, cents in entries) + "~"


class World(_World):
    """tests/test_fx_ledger.py's world, with the check's own amount ($0 for an approval that brings no money)."""

    def remit(self, claims: list[str], pay_date: str, entries: tuple | list = (), amount: str = "100.00", payer: str = MEDICARE["payer"],
              payer_id: str = MEDICARE["payer_id"]) -> None:
        self.n += 1
        p = self.tmp / f"r{self.n:04d}.RMT"
        p.write_bytes(remit("".join(claims), amount, payer=payer, payer_id=payer_id, seg_count=99, isa_ctrl=f"{self.n:09d}",
                            pay_date=pay_date, plb=plb(*entries) if entries else ""))
        self.store.ingest_835_paths([str(p)])

    def one(self, where: str = "1=1") -> dict:
        got = self.rows(where)
        assert len(got) == 1, [(r["signal"], r["work_state"], r["state_rule"], r["shortfall_cents"], r["title"]) for r in got]
        return got[0]

    def takeback(self, claim: str = C) -> dict:
        return self.one(f"signal = 'TAKEBACK' AND patient_control_number = '{claim}'")


def visit(status: str, paid: str, n: int, claim: str = C, charge: str = "240.00", code: str = "99214", cas: str | None = None) -> str:
    """The claim's visit in one answer: paid, refused as bundled (CO-97) at $0, or reversed (status 22, the amounts below zero)."""
    sign = -1 if status == "22" else 1
    money = lambda v: f"{sign * float(v):.2f}"      # noqa: E731
    if cas is None:
        cas = f"CAS*CO*45*{money(float(charge) - float(paid))}~" if float(paid) else f"CAS*CO*97*{money(charge)}~"
    allowed = None if status == "22" or not float(paid) else paid
    return clm(claim, status, money(charge), money(paid), sv(code, money(charge), money(paid), sign, cas, "20260401", allowed=allowed),
               who=WHO if claim == C else f"ELM*KA****MI*W55500{claim[5:8]}", payer_ctl=number(n))


def others(n: int) -> str:
    """Another patient's visit, paid: the check that carries an entry."""
    return visit_paid(f"CB0000{900 + n}C017", FULL, who=OTHER, payer_ctl=number(900 + n), charge="240.00")


def usual(w: World) -> None:
    w.remit(clean_visits(1, 25, "99214", "240.00", FULL), "20260301")


def paid_then_withheld(w: World, claim: str = C, at: int = 0, who: str | None = None, on: str = "20260515", paid: str = FULL) -> None:
    """Steps 1 to 3 for a claim: its insurer's numbers are at + 1, at + 2 and (approved) at + 3."""
    w.remit([visit("1", paid, at + 1, claim)], "20260410")
    w.remit([visit("22", paid, at + 1, claim), visit("1", "0.00", at + 2, claim)], "20260501", [("FB", names(at + 2, claim), -float(paid))], amount="0.00")
    w.remit([others(at + 1)], on, [("WO", withheld(at + 2, who or claim), float(paid))], amount="0.00")


def approved(w: World, claim: str = C, at: int = 0, paid: str = FULL, on: str = "20260615") -> None:
    """Step 4: approved again on a remittance that brings no money."""
    w.remit([visit("22", "0.00", at + 2, claim), visit("1", paid, at + 3, claim)], on, [("J1", names(at + 2, claim), float(paid))], amount="0.00")


def standing(det, claim: str = C) -> int:
    return sum(det.standing.get(l["line_key"], 0) for l in det.lines if l["patient_control_number"] == claim)


def audit(w: World, today: str, claim: str = C) -> tuple[list, dict, int]:
    """What the weekly self-audit says by its own rules: ([(list, cents)] of the claim's takeback, the entries' account, in cents, the
    parts that are not zero, the cents it counts past every window). Its checks of the run find nothing."""
    bad = [x["id"] for x in sc.run_checks(w.store.conn, today=today) if x["status"] == "fail" and x["id"] != "feed_835"]
    assert not bad, bad
    a = sc.self_audit(w.store.conn, today=today, force=True)
    return ([(lst, g["cents"]) for lst in sc.AUDIT_LISTS for g in sc.audit_lists(w.store.conn, lst, row=None, limit=10_000)
             if g["category"] == "taken_back_in_window" and str(g["key"]).startswith(claim[:-4])],
            {k[:-6]: v for k, v in a["plb"].items() if k.endswith("_cents") and v}, a["totals"]["past_window"]["cents"])


def every_dollar(w: World, today: str) -> tuple[int, list]:
    """What the check on every dollar says of the payments: (cents taken back, what nobody works). Each of its accounts closes."""
    a = ed.account(w.store.conn, today)
    assert a["checks"] == {}, a["checks"]
    return a["places"].get("taken_back", (0, 0))[1], [(g["part"], g["cents"]) for g in a["gap"]]


def recovered(w: World, claim: str = C) -> int:
    """What the claim's items count as recovered, all together: money that came once is counted once, whichever item holds it (the refusal's
    where one was listed, whose category every page of money paid back reads, else the takeback's)."""
    return sum(r["recovered_cents"] or 0 for r in w.rows(f"patient_control_number = '{claim}' AND COALESCE(stale, 0) = 0"))


@pytest.fixture(autouse=True)
def every_page_agrees(monkeypatch):
    """After each test, on its last run: the run's own checks pass, the weekly self-audit finds no money the list leaves out, and the check
    on every dollar closes each of its accounts and finds nothing that nobody works. No two pages disagree about a claim."""
    last, run = [], World.run

    def noted(self, *a, **k):
        det = run(self, *a, **k)
        last[:] = [(self, k["today"])]
        return det
    monkeypatch.setattr(World, "run", noted)
    yield
    for w, today in last:
        w.store.conn.commit()
        bad = [x["id"] for x in sc.run_checks(w.store.conn, today=today) if x["status"] == "fail" and x["id"] != "feed_835"]
        sc.self_audit(w.store.conn, today=today, force=True)
        left_out = [(g["category"], g["cents"]) for g in sc.audit_lists(w.store.conn, "gap", row=None, limit=10_000)]
        assert (bad, left_out, every_dollar(w, today)[1]) == ([], [], [])


def everything_kept(w: World) -> str:
    """Every word the store keeps of the items and of the run's own tables (the remittances' own rows aside)."""
    out = []
    for t in ("findings", "finding_events", "item_decisions", "ledger_taken", "ledger_reversed", "ledger_returned", "meta", "run_log"):
        if w.store.conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (t,)).fetchone():
            out += [str(tuple(r)) for r in w.store.conn.execute(f"SELECT * FROM {t}")]
    return "\n".join(out)


# ================================================================================================ the money came back
def test_money_given_back_under_the_claims_new_number_closes_the_takeback(tmp_path, kind):
    """The WO below zero names N3 (after its two digits) with our claim id beside it."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    assert w.takeback()["status"] == "open"
    w.remit([others(5)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")
    det = w.run("r2", today=LATER)
    f = w.takeback()
    assert (f["status"], f["work_state"], recovered(w), standing(det)) == ("resolved", "done", 12000, 12000), f
    assert "gave the money back on 2026-07-02" in f["auto_note"], f["auto_note"]


@pytest.mark.parametrize("taken_by, given_by", [(C, "member"), ("member", C), ("member", "member")])
def test_a_reference_with_the_patients_number_names_the_claim_by_the_insurers(tmp_path, kind, taken_by, given_by):
    """A WO that holds the patient's Medicare number in place of our claim id: the insurer's own number after its two digits still
    names the claim, whichever way the money goes. The patient's number is on no item, event, decision or table of the run."""
    who = lambda x: member() if x == "member" else x        # noqa: E731
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w, who=who(taken_by)), approved(w)
    w.run("r1", today=SOON)
    f = w.takeback()
    assert (f["status"], f["shortfall_cents"]) == ("open", 12000), f
    w.remit([others(5)], "20260702", [("WO", withheld(3, who(given_by)), -120.0)], amount="240.00")
    det = w.run("r2", today=LATER)
    f = w.takeback()
    assert (f["status"], f["work_state"], recovered(w), standing(det)) == ("resolved", "done", 12000, 12000), f
    assert member() not in everything_kept(w)


def test_money_given_back_by_a_72_and_the_small_rest_by_a_c5(tmp_path, kind):
    """The 72 has a number of its own and the exact amount that was withheld, and comes before the approval; the C5 brings what the
    new payment adds. Between the two, only the rest is missing."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w, paid="121.50")
    w.run("r1", today=SOON)
    assert w.takeback()["shortfall_cents"] == 12150
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    det = w.run("r2", today=SOON)
    f = w.takeback()
    assert (f["status"], f["shortfall_cents"], standing(det)) == ("open", 150, 12000), f
    w.remit([others(6)], "20260620", [("C5", own_number(6), -1.5)], amount="240.00")
    det = w.run("r3", today=LATER)
    f = w.takeback()
    assert (f["status"], f["work_state"], standing(det)) == ("resolved", "done", 12150), f
    assert "gave the money back" in f["auto_note"], f["auto_note"]


def test_a_72_already_on_file_when_the_claim_is_first_read_leaves_nothing_to_work(tmp_path, kind):
    """The whole story read at once (a first run): the money is back, so no takeback is listed and the visit stands as paid."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    approved(w)
    det = w.run("r1", today=LATER)
    assert not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'")
    assert standing(det) == 12000


def test_a_part_given_back_leaves_the_rest_open(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    w.remit([others(5)], "20260702", [("WO", withheld(3), -75.0)], amount="240.00")
    det = w.run("r2", today=LATER)
    f = w.takeback()
    assert (f["status"], f["work_state"], f["shortfall_cents"], standing(det)) == ("open", "work_now", 4500, 7500), f
    assert "$45.00 is missing ($75.00 came back by Jul 2, 2026)" in f["state_basis"], f["state_basis"]
    # the day is the approval's, never the day a part of the money came: on the item, and in the run's own table (Results reads it)
    assert "approved the claim again on 2026-06-15" in f["title"] and f["payment_date"] == "2026-06-15", (f["title"], f["payment_date"])
    assert [tuple(r) for r in w.store.conn.execute("SELECT taken_cents, taken_on FROM ledger_taken")] == [(4500, "2026-06-15")]


def test_a_part_that_came_at_medicares_own_fee_leaves_the_rest_open(tmp_path, kind):
    """What is left of the payment is Medicare's published fee for the code to the cent, so a payment cut down to it would be paid right.
    This one was approved at $45.00 more, and Medicare has not sent them."""
    fee = mpfs.medicare_amount("2026", "KY", "99214")
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w, paid=f"{fee / 100 + 45:.2f}")
    w.remit([others(5)], "20260702", [("WO", withheld(3), -fee / 100)], amount=f"{120 + fee / 100:.2f}")
    det = w.run("r1", today=LATER)
    f = w.takeback()
    assert (f["status"], f["work_state"], f["shortfall_cents"], standing(det)) == ("open", "work_now", 4500, fee), f


def test_money_withheld_again_after_it_came_back_is_open_for_what_was_withheld_again(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([others(5)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r1", today="2026-07-10")
    assert not w.rows("signal = 'TAKEBACK' AND work_state <> 'done'")
    w.remit([others(6)], "20260801", [("WO", withheld(3), 48.0)], amount="0.00")
    det = w.run("r2", today="2026-08-10")
    f = w.takeback()
    assert (f["status"], f["work_state"], f["shortfall_cents"], standing(det)) == ("open", "work_now", 4800, 7200), f
    # money taken anew is a takeback to look into by its last day, no approval whose money is still to come
    assert f["state_rule"] != "approved_not_paid" and f["appeal_deadline"] and "took its payment back, then approved" not in f["title"], f


# ================================================================================================ one entry, one withholding
def test_one_72_never_closes_two_withholdings(tmp_path, kind):
    """Two claims, the same amount withheld from each, one 72 of it. Only one of them was approved again: the money is that one's."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), paid_then_withheld(w, C2, at=10)
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    approved(w)
    det = w.run("r1", today="2026-08-10")
    assert standing(det) == 12000 and standing(det, C2) == 0
    assert not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'")
    assert w.rows(f"patient_control_number = '{C2}' AND work_state = 'work_now'")


def test_a_72_that_can_be_either_claims_is_given_to_neither_and_says_so(tmp_path, kind):
    """Both claims were approved again and one 72 came: nothing on the remittances says whose it is. Both stay open, each says
    what came, and the run counts it."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), paid_then_withheld(w, C2, at=10)
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    approved(w), approved(w, C2, at=10)
    det = w.run("r1", today=LATER)
    assert standing(det) == standing(det, C2) == 0
    for claim in (C, C2):
        f = w.takeback(claim)
        assert (f["status"], f["work_state"], f["shortfall_cents"]) == ("open", "work_now", 12000), f
        assert "$120.00" in f["state_basis"] and "Jun 5, 2026" in f["state_basis"] and "another claim" in f["state_basis"], f["state_basis"]


def test_two_72s_close_both_each_by_its_own(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), paid_then_withheld(w, C2, at=10)
    approved(w), approved(w, C2, at=10)
    w.run("r1", today=SOON)
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    w.remit([others(6)], "20260608", [("72", own_number(6), -120.0)], amount="240.00")
    det = w.run("r2", today=LATER)
    assert standing(det) == standing(det, C2) == 12000
    assert [w.takeback(x)["work_state"] for x in (C, C2)] == ["done", "done"]
    used = w.store.conn.execute("SELECT claim_id, plb_id FROM ledger_returned").fetchall()
    assert len(used) == len({r[1] for r in used}) == 2 and {r[0] for r in used} == {C, C2}, used


def test_one_72_for_one_of_two_equal_withholdings_of_a_claim_is_that_claims(tmp_path, kind):
    """The visit's money was withheld half and half from two checks, and one 72 brings a half back: whichever half it is, it is this
    claim's. The other half stays open."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.remit([others(1)], "20260515", [("WO", withheld(2), 60.0)], amount="60.00")
    w.remit([others(2)], "20260518", [("WO", withheld(2), 60.0)], amount="60.00")
    approved(w)
    w.remit([others(5)], "20260620", [("72", own_number(5), -60.0)], amount="180.00")
    det = w.run("r1", today=LATER)
    f = w.takeback()
    assert (f["work_state"], f["shortfall_cents"], standing(det), len(det.returned_rows)) == ("work_now", 6000, 6000, 1), f
    assert "another claim" not in f["state_basis"], f["state_basis"]


def test_one_72_for_all_of_a_claims_withholdings_before_the_approval(tmp_path, kind):
    """Withheld in two parts from two checks, and given back whole, ten days before the approval: the 72 is the two together."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.remit([others(1)], "20260515", [("WO", withheld(2), 70.0)], amount="50.00")
    w.remit([others(2)], "20260518", [("WO", withheld(2), 50.0)], amount="70.00")
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    approved(w)
    det = w.run("r1", today=LATER)
    assert standing(det) == 12000 and not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'")


def test_a_72_whose_claim_nobody_can_say_is_not_guessed_by_what_is_missing(tmp_path, kind):
    """$120.00 was withheld from two claims and both were approved again, one at $120.00 and one at $121.50. The 72 of $120.00 is what
    was withheld from either: that the first is still short of exactly $120.00 says nothing of whose it is."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), paid_then_withheld(w, C2, at=10)
    approved(w), approved(w, C2, at=10, paid="121.50")
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    det = w.run("r1", today=LATER)
    assert standing(det) == standing(det, C2) == 0 and not det.returned_rows, det.returned_rows
    assert all("another claim" in w.takeback(x)["state_basis"] for x in (C, C2)), [w.takeback(x)["state_basis"] for x in (C, C2)]


@pytest.mark.parametrize("beside, sure", [
    ([("20260301", "WO", 120.0)], False), ([("20260301", "WO", 120.0), ("20260608", "72", -120.0)], True),
    ([("20260301", "WO", 120.0), ("20260401", "WO", -120.0)], True), ([("20260606", "WO", 120.0)], True), ([("20260301", "WO", 119.0)], True),
    ([("20260301", "WO", 120.0, {"payer": "HUMANA", "payer_id": "61101"})], True), ([("20260301", "WO", 120.0, {"payer_id": "15009"})], False),
], ids=["one_72", "two_72s", "given_back_already", "withheld_after_the_72", "another_amount", "another_insurer", "the_insurer_under_another_id"])
def test_a_72_can_be_for_a_claim_no_remittance_on_file_holds(tmp_path, kind, beside, sure):
    """Medicare also withheld $120.00 under a number that is on no claim on file: the one 72 can be that claim's money, so it closes
    nothing while an approval of that claim can still arrive, and the item says so. Two 72s give back both; a withholding given back
    already, made after the 72, of another amount or by another insurer leaves no doubt. After the 30 days the claim approved again
    has it."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    for n, (day, code, cents, *who) in enumerate(beside):
        w.remit([others(20 + n)], day, [(code, own_number(6) if code == "72" else withheld(77, member()), cents)], amount=f"{120 - cents:.2f}",
                **(who[0] if who else {}))
    det = w.run("r1", today="2026-06-20")
    if not sure:
        f = w.takeback()
        assert (f["status"], f["shortfall_cents"], standing(det), det.returned_rows) == ("open", 12000, 0, []), f
        assert "Jun 5, 2026 and named no claim: it can be for this one or another claim" in f["state_basis"], f["state_basis"]
        assert det.ema_counts["returns_that_can_be_several_claims"] == 1
        det = w.run("r2", today=LATER)
    assert [r[1:3] for r in det.returned_rows] == [(C, 12000)] and standing(det) == 12000, det.returned_rows
    assert not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'")
    assert member() not in everything_kept(w)


def test_what_was_withheld_for_no_claim_on_file_takes_nothing_from_a_claim_approved_again(tmp_path, kind):
    """Our claim was withheld in two parts, $70.00 and $50.00, and approved again; $120.00 was withheld at once under a number no claim
    on file has. The 72 of $120.00 can be either's for 30 days; then it is our claim's."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.remit([others(1)], "20260515", [("WO", withheld(2), 70.0)], amount="50.00")
    w.remit([others(2)], "20260518", [("WO", withheld(2), 50.0)], amount="70.00")
    w.remit([others(20)], "20260301", [("WO", withheld(77, member()), 120.0)], amount="0.00")
    approved(w)
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    det = w.run("r1", today="2026-06-30")
    assert not det.returned_rows and det.ema_counts["returns_that_can_be_several_claims"] == 1, det.returned_rows
    det = w.run("r2", today=LATER)
    assert [r[1:3] for r in det.returned_rows] == [(C, 12000)] and standing(det) == 12000, det.returned_rows


def test_a_72_under_the_reference_of_another_withholding_is_that_ones_money(tmp_path, kind):
    """The 72 carries the very reference of $120.00 withheld for a claim that is not on file: it says whose it is, so our claim stays
    open after the 30 days as well."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([others(20)], "20260301", [("WO", withheld(77, member()), 120.0)], amount="0.00")
    w.remit([others(5)], "20260605", [("72", withheld(77, member()), -120.0)], amount="240.00")
    det = w.run("r1", today=LATER)
    f = w.takeback()
    assert (f["work_state"], f["shortfall_cents"], standing(det), det.returned_rows) == ("work_now", 12000, 0, []), f
    assert "it can be for" not in f["state_basis"] and det.ema_counts["returns_that_can_be_several_claims"] == 0, f["state_basis"]


def test_a_72_for_a_claim_not_approved_or_for_one_not_on_file_is_neithers(tmp_path, kind):
    """The claim was never approved again, and the same amount was withheld under a number that is on no claim: after the 30 days too,
    nothing says whose the 72 is."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.remit([others(20)], "20260301", [("WO", withheld(77, member()), 120.0)], amount="0.00")
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    for run, today in (("r1", "2026-06-10"), ("r2", LATER)):
        det = w.run(run, today=today)
        assert not det.returned_rows and standing(det) == 0 and det.ema_counts["returns_that_can_be_several_claims"] == 1, (today, det.returned_rows)


@pytest.mark.parametrize("why", ["a_wo_gave_its_money_back", "it_is_owed_less"])
def test_a_72_is_not_for_a_claim_that_is_owed_less(tmp_path, kind, why):
    """The same amount was withheld from two claims. One has its money back already (by an entry that names it), or was paid all but a
    part by the new payment's own check: the 72 of the whole is the other's, at once."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), paid_then_withheld(w, C2, at=10)
    if why == "a_wo_gave_its_money_back":       # (Medicare dropped the recoupment, with no new answer)
        w.remit([others(7)], "20260601", [("WO", withheld(12, C2), -120.0)], amount="240.00")
    else:
        w.remit([visit("22", "0.00", 12, C2), visit("1", FULL, 13, C2)], "20260615", [("J1", names(12, C2), 45.0)], amount="75.00")
    approved(w)
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    det = w.run("r1", today=SOON)
    assert [r[1:3] for r in det.returned_rows] == [(C, 12000)] and standing(det) == 12000, det.returned_rows


def test_a_72_beside_a_claim_whose_balance_was_carried_forward_is_still_a_return(tmp_path, kind):
    """The check with the 72 also reverses another claim of the same amount, and carries that balance forward: the reversal took nothing
    from the check, so the 72 brought its money."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([visit("1", FULL, 21, C2)], "20260411")
    w.remit([visit("22", FULL, 21, C2), visit("1", "0.00", 22, C2), others(5)], "20260620",
            [("FB", names(22, C2), -120.0), ("72", own_number(5), -120.0)], amount="240.00")
    det = w.run("r1", today=LATER)
    assert standing(det) == 12000 and not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'")


def test_the_money_can_come_on_the_day_of_the_approval(tmp_path, kind):
    """The approval's remittance of $0 and the check with the money are dated the same day: the 72 and the small rest both count."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w, paid="121.50")
    w.remit([others(5)], "20260615", [("72", own_number(5), -120.0), ("C5", own_number(6), -1.5)], amount="240.00")
    det = w.run("r1", today=LATER)
    assert standing(det) == 12150 and not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'")


@pytest.mark.parametrize("what", ["another insurer", "before the withholding", "another amount", "a refund it acknowledges"])
def test_a_72_that_gives_nothing_back(tmp_path, kind, what):
    """Another insurer's 72, one dated before the money was withheld, one of another amount, and one beside an entry of the same
    amount the other way on its own remittance (the practice's refund check acknowledged: no money moved): none is a return."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    if what == "another insurer":
        w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00", payer="HUMANA", payer_id="61101")
    elif what == "before the withholding":
        w.remit([others(5)], "20260510", [("72", own_number(5), -120.0)], amount="240.00")
    elif what == "another amount":
        w.remit([others(5)], "20260605", [("72", own_number(5), -119.0)], amount="239.00")
    else:
        w.remit([others(5)], "20260605", [("72", own_number(5), -120.0), ("WO", own_number(5), 120.0)], amount="120.00")
    det = w.run("r1", today=LATER)
    assert (w.takeback()["work_state"], standing(det), det.returned_rows) == ("work_now", 0, [])


def test_a_72_beside_a_claim_reversed_on_its_own_remittance_gives_nothing_back(tmp_path, kind):
    """The practice refunded another claim by a check of its own: Medicare reverses that claim and acknowledges the check by a 72 of the
    same amount on the same remittance. No money came, so it closes no withholding."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([visit("1", FULL, 21, C2)], "20260411")
    w.remit([visit("22", FULL, 21, C2), others(5)], "20260620", [("72", own_number(5), -120.0)], amount="120.00")
    det = w.run("r1", today=LATER)
    assert (w.takeback()["work_state"], w.takeback()["state_rule"], standing(det)) == ("work_now", "approved_not_paid", 0), w.takeback()


# ================================================================================================ approved again, and no money
def test_a_payment_held_back_after_the_practice_asked_for_a_review_is_followed_on_its_own_item(tmp_path, kind):
    """The first payment came before the files begin. Medicare refused the claim, received the practice's request to look at it again on May
    20, approved it and held the payment back. The item of that payment is the one that asks for it: it never says another one does."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.remit([others(1)], "20260515", [("WO", withheld(2), 120.0)], amount="0.00")
    asked = visit("1", FULL, 3).replace("DTM*232*20260401~", "DTM*232*20260401~DTM*050*20260520~")
    w.remit([visit("22", "0.00", 2), asked], "20260615", [("J1", names(2), 120.0)], amount="0.00")
    for i, (today, state) in enumerate((("2026-06-30", ("waiting", "approved_no_payment_yet", "waiting")), (LATER, ("work_now", "approved_not_paid", "call")))):
        w.run(f"r{i}", today=today)
        f = w.takeback()
        assert (f["work_state"], f["state_rule"], f["appeal_block"]) == state, (today, f["state_rule"], f["state_basis"])
        assert f["state_basis"].startswith("Medicare KY (CGS J15) approved it again on Jun 15, 2026"), f["state_basis"]


def test_approved_again_and_no_payment_waits_then_is_a_call_with_no_last_day(tmp_path, kind):
    """The approval brings no money. For some weeks the payment may still come; then the insurer is asked for it. It was approved, so
    there is nothing to appeal: no last day to appeal, and the item never expires by one."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    f = w.takeback()
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("waiting", "approved_no_payment_yet", 12000), f
    assert f["follow_up_on"] == "2026-07-15", f["follow_up_on"]
    for n, today in enumerate(("2026-07-16", LATER, YEARS)):
        w.run(f"r{2 + n}", today=today)
        f = w.takeback()
        assert (f["work_state"], f["state_rule"], f["appeal_block"]) == ("work_now", "approved_not_paid", "call"), (today, f)
        assert f["state_basis"].startswith("Medicare KY (CGS J15) approved it again on Jun 15, 2026") and "we have no payment for it" in f["state_basis"], f["state_basis"]
        assert (f["appeal_deadline"], f["legal_deadline"], f["closes_on"]) == (None, None, None), (today, f)


def test_a_refusal_is_not_closed_as_paid_by_an_approval_that_brought_nothing(tmp_path, kind):
    """The $0 answer of step 2 was an item somebody worked. The approval alone is no payment: what it asked for stays on the lists,
    once, until the money is on file."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w, who=member())
    w.run("r1", today="2026-05-20")
    before = w.one(f"patient_control_number = '{C}' AND work_state = 'work_now'")
    assert before["signal"] != "TAKEBACK", before
    approved(w)
    w.run("r2", today=LATER)
    rows = w.rows(f"patient_control_number = '{C}'")
    assert sum(r["shortfall_cents"] for r in rows if r["work_state"] == "work_now") == 12000, [(r["signal"], r["work_state"], r["auto_note"]) for r in rows]
    assert sum(r["recovered_cents"] or 0 for r in rows) == 0, [(r["signal"], r["work_state"], r["auto_note"]) for r in rows]
    w.remit([others(5)], "20260702", [("WO", withheld(3, member()), -120.0)], amount="240.00")
    w.run("r3", today=LATER)
    rows = w.rows(f"patient_control_number = '{C}'")
    assert not [r for r in rows if r["work_state"] != "done"], [(r["signal"], r["work_state"], r["state_basis"]) for r in rows]
    # the $120.00 came back once, so it is recovered once: on the refusal's item, which every page of money paid back counts
    assert {r["signal"]: r["recovered_cents"] for r in rows} == {"TAKEBACK": 0, before["signal"]: 12000}, [(r["signal"], r["recovered_cents"]) for r in rows]
    # and the refusal says where the money is: the remittance that approved it is a check of $0.00
    note = next(r["auto_note"] for r in rows if r["signal"] != "TAKEBACK")
    assert "that remittance brought no money: it came on 2026-07-02 (trace TRACE" in note, note


def test_a_refusal_whose_money_came_before_anyone_listed_the_takeback_recovers_it_itself(tmp_path, kind):
    """The money is back before the approval is read, so no takeback was ever listed: the refusal's item recovers it."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.run("r1", today="2026-05-20")
    w.remit([others(5)], "20260605", [("WO", withheld(3), -120.0)], amount="240.00")
    approved(w)
    w.run("r2", today=LATER)
    f = w.one(f"patient_control_number = '{C}'")
    assert (f["work_state"], recovered(w)) == ("done", 12000), f
    assert "it came on 2026-06-05 (trace TRACE" in f["auto_note"], f["auto_note"]


def test_only_a_part_of_the_payment_held_back_is_no_check_of_nothing(tmp_path, kind):
    """The approval's own remittance paid all but $20.00 of it: its closing note never says that it brought no money."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.run("r1", today="2026-05-20")
    w.remit([visit("22", "0.00", 2), visit("1", FULL, 3)], "20260615", [("J1", names(2), 20.0)], amount="100.00")
    w.remit([others(5)], "20260702", [("WO", withheld(3), -20.0)], amount="240.00")
    w.run("r2", today=LATER)
    assert not [r["auto_note"] for r in w.rows(f"patient_control_number = '{C}'") if "brought no money" in (r["auto_note"] or "")]


# ================================================================================================ read as the files come
def test_a_run_after_each_remittance_ends_where_one_run_does(tmp_path, kind):
    """The usual order, with an analysis after every file: the 72 comes before the approval is on file."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.run("r1", today="2026-05-20")
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    det = w.run("r2", today="2026-06-06")
    assert [r[1:3] for r in det.returned_rows] == [(C, 12000)], det.returned_rows
    approved(w, paid="121.50")
    det = w.run("r3", today="2026-06-16")
    f = w.takeback()
    assert (f["work_state"], f["shortfall_cents"], standing(det)) == ("waiting", 150, 12000), f
    w.remit([others(6)], "20260620", [("C5", own_number(6), -1.5)], amount="240.00")
    det = w.run("r4", today="2026-06-21")
    assert not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'")
    assert (w.takeback()["recovered_cents"], recovered(w), standing(det)) == (150, 12150, 12150)      # (the refusal's $120.00 and $1.50)
    det = w.run("r5", today=LATER)
    assert not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'") and standing(det) == 12150


def test_a_72_waits_for_a_claim_that_can_still_be_approved(tmp_path, kind):
    """Two claims, the same amount withheld from each, one 72 of it, and only one approved again so far. Medicare sends the money some
    ten days before it approves the claim, so for 30 days the 72 can be the other claim's: neither has it. After that it is the
    approved one's."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), paid_then_withheld(w, C2, at=10)
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    approved(w)
    det = w.run("r1", today="2026-06-30")
    assert standing(det) == 0 and not det.returned_rows and det.ema_counts["returns_that_can_be_several_claims"] == 1
    assert "it can be for this one or another claim" in w.takeback()["state_basis"], w.takeback()["state_basis"]
    det = w.run("r2", today="2026-08-10")
    assert standing(det) == 12000 and [r[1] for r in det.returned_rows] == [C]


def test_a_part_and_then_the_rest_recovers_all_of_it(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    w.remit([others(5)], "20260702", [("WO", withheld(3), -75.0)], amount="240.00")
    w.run("r2", today="2026-07-10")
    w.remit([others(6)], "20260710", [("WO", withheld(3), -45.0)], amount="240.00")
    w.run("r3", today="2026-07-20")
    f = w.takeback()
    assert (f["work_state"], recovered(w)) == ("done", 12000), f
    entries = json.loads(f["evidence"])["paid_later"]["entries"]
    assert [(e["date"], e["cents"], e["reason"]) for e in entries] == [("2026-07-02", 7500, "WO"), ("2026-07-10", 4500, "WO")], entries


def test_a_balance_carried_forward_is_never_the_entry_that_brought_the_money(tmp_path, kind):
    """Beside it Medicare carried $50.00 of the claim forward and recovered it. The closing names the entry that added $120.00 to a
    check, and no other."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    w.remit([others(4)], "20260620", [("FB", withheld(3), -50.0)], amount="120.00")
    w.remit([others(5)], "20260625", [("WO", withheld(3), 50.0)], amount="70.00")
    w.remit([others(6)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r2", today=LATER)
    f = w.takeback()
    paid = json.loads(f["evidence"])["paid_later"]
    assert (f["work_state"], recovered(w), paid["payment_date"], paid.get("entries")) == ("done", 12000, "2026-07-02", None), (f["state_basis"], paid)


def test_withheld_a_second_time_after_a_new_refusal(tmp_path, kind):
    """The whole of it twice: returned, reversed again under a fourth number with the balance carried forward, and withheld again.
    The second balance carried forward is no money given back, so the claim is owed again."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    w.remit([others(5)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r2", today="2026-07-20")
    w.remit([visit("22", FULL, 3), visit("1", "0.00", 4)], "20260801", [("FB", names(4), -120.0)], amount="0.00")
    w.remit([others(6)], "20260815", [("WO", withheld(4), 120.0)], amount="0.00")
    det = w.run("r3", today="2026-08-30")
    open_ = w.rows(f"patient_control_number = '{C}' AND work_state = 'work_now'")
    assert (sum(f["shortfall_cents"] for f in open_), standing(det)) == (12000, 0), open_


# ================================================================================================ a reversal with no new answer
def reversed_only(w: World, *entries: tuple) -> None:
    """The payment is reversed on a remittance that answers nothing again; its balance is carried forward. `entries`: (day, code, amount),
    each on a check of its own, with the reference of a withholding, or the one given after them."""
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1)], "20260501", [("FB", names(1), -120.0)], amount="0.00")
    for n, (day, code, cents, *ref) in enumerate(entries):
        w.remit([others(3 + n)], day, [(code, *(ref or [withheld(1)]), cents)], amount=f"{max(0.0, 240.0 - max(cents, 0)):.2f}")


def test_a_reversed_payment_that_came_back_closes(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), reversed_only(w, ("20260515", "WO", 120.0))
    w.run("r1", today="2026-05-20")
    assert (w.takeback()["work_state"], w.takeback()["shortfall_cents"]) == ("work_now", 12000)
    w.remit([others(6)], "20260605", [("WO", withheld(1), -120.0)], amount="240.00")
    w.run("r2", today="2026-06-10")
    f = w.takeback()
    assert (f["status"], f["work_state"], recovered(w)) == ("resolved", "done", 12000), f
    assert "gave the money back on 2026-06-05" in f["auto_note"], f["auto_note"]


def test_a_reversed_payment_that_came_back_before_the_first_analysis_is_no_item(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), reversed_only(w, ("20260515", "WO", 120.0), ("20260605", "WO", -120.0))
    det = w.run("r1", today="2026-06-10")
    assert not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'")
    assert det.ema_counts["takeback_given_back_cents"] == 12000


def test_a_reversed_payment_of_which_a_part_came_back_asks_for_the_rest(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), reversed_only(w, ("20260515", "WO", 120.0), ("20260605", "WO", -50.0))
    w.run("r1", today="2026-06-10")
    f = w.takeback()
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 7000), f
    assert "($50.00 of it came back on Jun 5, 2026)" in f["state_basis"], f["state_basis"]
    w.remit([others(6)], "20260620", [("WO", withheld(1), -70.0)], amount="240.00")
    w.run("r2", today="2026-06-25")
    assert (w.takeback()["work_state"], recovered(w)) == ("done", 12000), w.takeback()


@pytest.mark.parametrize("how", ["reversed", "approved again"])
def test_an_item_that_closed_stays_as_it_closed_run_after_run(tmp_path, kind, how):
    """A part came back, then the rest: the item closes at the whole of what was taken, once. The runs after it change nothing: not
    what it asked for, not what it recovered, and no last day stands on a claim that was approved again."""
    w = World(tmp_path, kind)
    usual(w)
    if how == "reversed":
        reversed_only(w, ("20260601", "WO", 120.0))
    else:
        paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    for n, (day, cents) in enumerate((("20260702", -75.0), ("20260710", -45.0))):
        w.remit([others(6 + n)], day, [("WO", withheld(1 if how == "reversed" else 3), cents)], amount="240.00")
        w.run(f"r{2 + n}", today=f"2026-07-{12 + n}")
    kept = ("work_state", "status", "shortfall_cents", "recovered_cents", "recovered_date", "auto_note", "title", "evidence")
    first = {k: w.takeback()[k] for k in kept}
    assert (first["work_state"], first["shortfall_cents"], recovered(w)) == ("done", 12000, 12000), first
    for n in range(4, 7):
        w.run(f"r{n}", today=f"2026-07-{12 + n}")
        assert {k: w.takeback()[k] for k in kept} == first, (n, w.takeback()["shortfall_cents"])
        assert recovered(w) == 12000, n
    if how == "approved again":
        assert (w.takeback()["appeal_deadline"], w.takeback()["legal_deadline"], w.takeback()["closes_on"]) == (None, None, None)


def test_a_reversed_balance_no_check_ever_took_is_no_loss(tmp_path, kind):
    """Carried forward and never withheld: worked while the window to dispute is open; then nothing was lost, so it never counts as
    lost to a deadline. Withheld later, it is a loss."""
    w = World(tmp_path, kind)
    usual(w), reversed_only(w)
    w.run("r1", today="2026-05-20")
    assert w.takeback()["work_state"] == "work_now"
    w.run("r2", today=LATER)
    f = w.takeback()
    assert (f["work_state"], f["state_rule"], f["closes_on"]) == ("done", "carried_never_taken", None), f
    assert "no check on file took it since" in f["state_basis"], f["state_basis"]
    w.remit([others(6)], "20261221", [("WO", withheld(1), 120.0)], amount="120.00")
    w.run("r3", today="2026-12-28")
    assert w.takeback()["work_state"] == "expired"


@pytest.mark.parametrize("cents, day, who, rule", [
    (120.0, "20260515", MEDICARE, "expired"), (75.0, "20260515", MEDICARE, "carried_never_taken"),
    (120.0, "20260420", MEDICARE, "carried_never_taken"), (120.0, "20260515", {"payer": "HUMANA", "payer_id": "61101"}, "carried_never_taken")])
def test_a_withholding_that_names_nothing_can_be_the_balance_carried_forward(tmp_path, kind, cents, day, who, rule):
    """Medicare withheld exactly that balance since, under a number and a patient's number that name nothing on file: nobody can say
    that no check took it, so it is not called safe. Another amount, an earlier day or another insurer is another matter."""
    w = World(tmp_path, kind)
    usual(w), reversed_only(w)
    w.remit([others(3)], day, [("WO", withheld(77, member()), cents)], amount=f"{240.0 - cents:.2f}", **who)
    w.run("r1", today=LATER)
    f = w.takeback()
    assert f["state_rule"] == rule, (f["work_state"], f["state_rule"], f["state_basis"])


def two_services_reversed(w: World, visit_paid_at: int, biopsy_paid_at: int) -> int:
    """A claim of two services (99213 and 11102) paid, reversed together, and the whole of it withheld. The dollars withheld."""
    one = lambda code, paid, sign: sv(code, f"{sign}240.00", f"{sign}{paid}.00", cas=f"CAS*CO*45*{sign}{240 - paid}.00~")      # noqa: E731
    whole = visit_paid_at + biopsy_paid_at
    both = lambda status, sign: clm(C, status, f"{sign}480.00", f"{sign}{whole}.00",      # noqa: E731
                                    one("99213", visit_paid_at, sign) + one("11102", biopsy_paid_at, sign), payer_ctl=number(1))
    usual(w)
    w.remit([both("1", "")], "20260410", amount=f"{whole}.00")
    w.remit([both("22", "-")], "20260501", [("FB", names(1), -whole)], amount="0.00")
    w.remit([others(3)], "20260515", [("WO", withheld(1), whole)], amount=f"{240 - whole}.00")
    return whole


def still_listed(w: World) -> list[tuple]:
    return sorted((f["procedure_code"], f["shortfall_cents"]) for f in w.rows(
        f"signal = 'TAKEBACK' AND patient_control_number = '{C}' AND work_state = 'work_now'"))


def test_what_came_back_for_one_of_two_services_is_not_guessed(tmp_path, kind):
    """A claim of two services reversed together, $90.00 withheld of each: $90.00 that came back can be either's. Both stay, on the list,
    in the self-audit and in the check on every dollar; the whole amount closes both."""
    w = World(tmp_path, kind)
    two_services_reversed(w, 90, 90)
    w.run("r1", today="2026-05-20")
    assert still_listed(w) == [("11102", 9000), ("99213", 9000)]
    w.remit([others(4)], "20260605", [("WO", withheld(1), -90.0)], amount="240.00")
    w.run("r2", today="2026-06-10")
    assert still_listed(w) == [("11102", 9000), ("99213", 9000)]
    assert audit(w, "2026-06-10")[0] == [("listed", 9000), ("listed", 9000)] and every_dollar(w, "2026-06-10") == (18000, [])
    w.remit([others(5)], "20260612", [("WO", withheld(1), -90.0)], amount="240.00")
    w.run("r3", today="2026-06-20")
    assert still_listed(w) == [] == audit(w, "2026-06-20")[0] and every_dollar(w, "2026-06-20") == (0, [])
    assert sum(f["recovered_cents"] or 0 for f in w.rows(f"signal = 'TAKEBACK' AND patient_control_number = '{C}'")) == 18000


def test_what_came_back_is_the_service_it_is_to_the_cent(tmp_path, kind):
    """$90.00 was withheld of the visit and $60.00 of the biopsy: the $60.00 that came back is the biopsy's, for every reader alike."""
    w = World(tmp_path, kind)
    two_services_reversed(w, 90, 60)
    w.run("r1", today="2026-05-20")
    w.remit([others(4)], "20260605", [("WO", withheld(1), -60.0)], amount="240.00")
    w.run("r2", today="2026-06-10")
    assert still_listed(w) == [("99213", 9000)]
    assert audit(w, "2026-06-10")[0] == [("listed", 9000)] and every_dollar(w, "2026-06-10") == (9000, [])


def test_a_balance_carried_forward_and_never_withheld_is_no_loss(tmp_path, kind):
    """Approved again before Medicare took anything: the first payment is still the practice's."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.run("r1", today="2026-05-20")
    approved(w)
    det = w.run("r2", today=LATER)
    assert standing(det) == 12000
    assert not w.rows(f"patient_control_number = '{C}' AND work_state <> 'done'")


@pytest.mark.parametrize("decided", ["dismissed", "resolved"])
def test_a_persons_own_decision_stays(tmp_path, kind, decided):
    """A takeback a person let go, or marked paid: the money that came back changes nothing of what they said."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    f = w.takeback()
    w.store.conn.execute("UPDATE findings SET status = ?, status_changed_at = '2026-06-30T15:00:00' WHERE finding_id = ?", (decided, f["finding_id"]))
    w.store.conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note) VALUES (?,?,?,?,?,?,?)",
                         (f["finding_id"], "2026-06-30T15:00:00", "manual", "open", decided, "Test Person", "a person's own words"))
    w.store.conn.commit()
    w.remit([others(5)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r2", today=LATER)
    f = w.takeback()
    assert (f["status"], f["work_state"]) == (decided, "accepted" if decided == "dismissed" else "done"), f
    assert "Test Person" in f["state_basis"], f["state_basis"]


@pytest.mark.parametrize("status, rule", [("in_progress", "person_started"), ("appealed", "follow_up_due")])
def test_what_a_person_started_on_it_holds_and_no_appeal_day_ends_it(tmp_path, kind, status, rule):
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today="2026-07-20")
    actions.apply_status(w.store.conn, w.takeback()["finding_id"], status, actor="oda", at="2026-07-20T12:00:00")
    w.store.conn.commit()
    for n, today in enumerate((LATER, YEARS)):
        w.run(f"r{2 + n}", today=today)
        f = w.takeback()
        assert (f["status"], f["work_state"], f["state_rule"], f["appeal_deadline"], f["closes_on"]) == (status, "work_now", rule, None, None), (today, f)


def test_no_last_day_stands_where_nothing_is_left_to_dispute():
    """Approved again, or never taken: whatever day was worked out for the item before, none stays on it."""
    from remitwatch import returned
    days = ("deadline", "deadline_basis", "last_window", "late_window", "legal_deadline")
    for rule, ev in ((returned.approved_state, {"approved_again": {"date": "2026-06-15"}}), (returned.never_taken_state, {"carried_only": {"cents": 12000, "date": "2026-05-01"}})):
        f, res = {"signal": "TAKEBACK", "shortfall_cents": 12000, "evidence": json.dumps(ev)}, dict.fromkeys(days, "2026-09-03")
        got = rule(f, LATER, res, lambda *a, **k: a) if rule is returned.approved_state else rule(f, res, lambda *a, **k: a)
        assert got and [res[d] for d in days] == [None] * 5, (got, res)


def test_the_wait_for_the_money_is_the_one_the_fax_line_gives_a_payment():
    from remitwatch import fax, returned, states
    assert returned.APPROVAL_DAYS == fax.PAID_WAIT_DAYS == states.CALL_WAIT_DAYS


# ==================================================================================== items as the release before left them
def as_before(w: World, where: str, evidence: dict | None = None, **row) -> None:
    """The item as the release before this one left it: `row` over its columns, `evidence` over what it keeps, without what only
    this release writes there."""
    f = w.one(where)
    ev = {k: v for k, v in json.loads(f["evidence"]).items() if k not in ("approved_again", "maybe_returned", "came_back", "carried_only")}
    row = dict(row, evidence=json.dumps(dict(ev, **(evidence or {}))))
    w.store.conn.execute(f"UPDATE findings SET {', '.join(k + ' = ?' for k in row)} WHERE finding_id = ?", (*row.values(), f["finding_id"]))
    w.store.conn.commit()


def test_an_item_closed_as_paid_by_the_approval_alone_is_open_again(tmp_path, kind):
    """The release before read no withholding whose reference holds the patient's number, so it took the approval for the payment."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w, who=member())
    w.run("r1", today="2026-05-20")
    approved(w)
    note = "Paid on a later remittance (2026-06-15, trace TRACE000000005, $120.00)"
    as_before(w, f"patient_control_number = '{C}'", {"paid_later": {"claim_status": "1", "payment_date": "2026-06-15", "trace": "TRACE000000005",
                                                                    "paid_cents": 12000, "claim": C}},
              status="resolved", prev_status="open", work_state="done", state_rule="auto_closed", auto_note=note, state_basis=note,
              recovered_cents=12000, recovered_date="2026-06-15")
    w.run("r2", today=LATER)
    rows = w.rows(f"patient_control_number = '{C}' AND COALESCE(stale, 0) = 0")
    assert [(r["signal"], r["work_state"], r["state_rule"], r["shortfall_cents"]) for r in rows if r["work_state"] != "done"] == [
        ("TAKEBACK", "work_now", "approved_not_paid", 12000)], rows
    assert not sum(r["recovered_cents"] or 0 for r in rows), [(r["signal"], r["recovered_cents"]) for r in rows]


@pytest.mark.parametrize("since, state", [([], ("open", "work_now", "approved_not_paid", None)),
                                          ([("72", own_number(5), -120.0)], ("resolved", "done", "auto_closed", 12000)),
                                          ([("WO", withheld(3, member()), -120.0)], ("resolved", "done", "auto_closed", 12000))])
def test_an_item_counted_as_lost_to_its_appeal_day_is_read_again(tmp_path, kind, since, state):
    """The release before let the takeback expire by the appeal's day. Its money came back, or was approved and never sent."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    as_before(w, "signal = 'TAKEBACK'", work_state="expired", state_rule="expired", appeal_deadline="2026-10-18", closes_on="2026-10-18",
              title="99214 paid, then taken back", state_basis="The last window closed on Oct 18, 2026, with no work pending")
    if since:
        w.remit([others(5)], "20260620", since, amount="240.00")
    w.run("r2", today=LATER)
    f = w.takeback()
    assert (f["status"], f["work_state"], f["state_rule"], recovered(w) or None) == state, f


def test_the_patients_number_leaves_the_items_that_kept_it(tmp_path, kind):
    """The release before kept each reference whole. The next analysis cleans the takeback items, a closed one too, which no rule
    raises again; what is left names the claim by the insurer's number."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w, who=member()), paid_then_withheld(w, C2, at=10, who=member()), approved(w)
    approved(w, C2, at=10)
    w.run("r1", today=SOON)
    w.remit([others(5)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r2", today="2026-07-20")
    states = {claim: w.takeback(claim)["work_state"] for claim in (C, C2)}
    assert states == {C: "done", C2: "work_now"}, states
    for claim, n in ((C, 2), (C2, 12)):
        as_before(w, f"signal = 'TAKEBACK' AND patient_control_number = '{claim}'", {"reference": withheld(n, member())})
    assert member() in everything_kept(w)
    w.run("r3", today="2026-07-21")
    assert member() not in everything_kept(w)
    assert {claim: w.takeback(claim)["work_state"] for claim in (C, C2)} == states


def test_a_large_withholding_listed_on_its_own_keeps_no_word_of_the_patients(tmp_path, kind):
    """$700.00 withheld under a number that is on no claim on file and the patient's number: the item keeps neither (a long number can be the
    patient's own as well), and stays the same item as before (its id is made from the whole reference)."""
    w = World(tmp_path, kind)
    ref = withheld(77, member())
    usual(w), w.remit([others(1)], "20260515", [("WO", ref, 700.0)], amount="0.00")
    w.run("r1", today="2026-06-01")
    f = w.one("signal = 'TAKEBACK'")
    key = w.store.conn.execute("SELECT transaction_key FROM plb WHERE amount_cents = 70000").fetchone()[0]
    assert (f["shortfall_cents"], json.loads(f["evidence"])["reference"]) == (70000, None), f["evidence"]
    assert f["finding_id"] == detect._fid("TAKEBACK", key, ref, 70000)
    assert member() not in everything_kept(w)
    # an item an older release listed, with the whole reference, that no rule raises any more: cleaned too
    as_before(w, "signal = 'TAKEBACK'", {"reference": ref}, finding_id="ab" * 12)
    w.run("r2", today="2026-06-20")
    kept = {r["finding_id"]: json.loads(r["evidence"])["reference"] for r in w.rows("signal = 'TAKEBACK'")}
    assert kept == {"ab" * 12: None, f["finding_id"]: None}, kept
    assert member() not in everything_kept(w)


def test_how_an_insurers_claim_number_is_read_in_a_reference():
    """Medicare writes two digits before its own long number. A word is read as it stands first, and without the two digits only where
    no word of the reference names a claim. A shorter word of digits is another number (a patient's, a check's): never cut."""
    from remitwatch import returned
    short = "".join(["66", "0000", "300100"])
    assert [returned.bare(x) for x in ("66" + number(2), number(2), short, member(), C, "", None)] == [number(2), None, None, None, None, None, None]
    claims = {number(2): C, number(3): C2}
    found = lambda *words: returned.by_number(words, claims.get)        # noqa: E731
    assert found("66" + number(2)) == [C] and found(number(2)) == [C] and found(member(), "66" + number(3)) == [C2]
    assert found(number(2), "66" + number(3)) == [C] and found("66" + number(2), "66" + number(3)) == [C, C2] and found(member()) == []


def test_what_of_a_reference_may_be_kept():
    """The words that name a claim on file; of a reference that names none, only a claim id by its shape. No number stays for its length: a
    state's Medicaid gives its members up to thirteen digits, and a card's number is longer."""
    from remitwatch import returned
    on_file = {number(2), C, "PC100"}
    keeps = lambda ref: returned.kept(ref, on_file.__contains__)      # noqa: E731
    assert [keeps(x) for x in (withheld(2), withheld(2, member()), names(2, member()), f"PC100 {C} ROE ANN", member(), "", None)] == [
        f"66{number(2)} {C}", "66" + number(2), number(2), f"PC100 {C}", None, None, None]
    twelve = "".join(["91", "0000", "300100"])
    assert [returned.unnamed(x) for x in (withheld(77, member()), member(), f"ROE ANN {twelve}", own_number(5), f"{twelve} {C2}", "", None)] == [
        None, None, None, None, C2, None, None]


LETTER, BETWEEN = "P" + C + "/" + number(1), "AB1CD2EF3456-" + C + "-2026-01-05"


def test_our_claim_number_is_read_where_an_insurer_writes_around_it():
    """Humana writes a letter before our claim id, Aetna its own number before it and the day after it. The F of a surgery center's claim
    belongs to the claim."""
    from remitwatch import returned
    assert [returned.our_claim(x) for x in (C, C.lower(), "P" + C, "F" + C, "PF" + C, "7" + C, C + "1", member(), "", None)] == [
        C, C, C, "F" + C, None, None, None, None, None, None]
    assert [returned.claims_in(x) for x in (LETTER, BETWEEN, f"{C} P{C2}", withheld(2, member()), "", None)] == [[C], [C], [C, C2], [], [], []]
    on_file = {number(1), C}
    assert [returned.kept(x, on_file.__contains__) for x in (LETTER, BETWEEN, "P" + C2)] == [f"{C} {number(1)}", C, None]
    assert [returned.unnamed(x) for x in (LETTER, BETWEEN, "F" + C)] == [C, C, "F" + C]


@pytest.mark.parametrize("ref", [LETTER, BETWEEN])
def test_an_item_and_the_claims_panel_name_our_claim_where_an_insurer_writes_around_it(tmp_path, kind, monkeypatch, ref):
    """The withholding is on the claim's panel, and its item keeps our claim id of the reference: it is what a biller looks for."""
    w = World(tmp_path, kind)
    usual(w), w.remit([visit("1", FULL, 1)], "20260120", amount=FULL)
    w.remit([others(3)], "20260515", [("WO", ref, 120.0)], amount="120.00")
    w.run("r1", today=SOON)
    want = f"{C} {number(1)}" if ref == LETTER else C
    assert json.loads(w.takeback()["evidence"])["reference"] == want
    assert [(p["reason_code"], p["amount_cents"], p["reference"]) for p in panel(w, kind, monkeypatch)["taken_back"]] == [("WO", 12000, want)]


# ================================================================================================ a claim of two services
def both_services(status: str, visit_paid: str, biopsy_paid: str, n: int) -> str:
    """The claim's visit and biopsy in one answer, each paid, or refused as bundled at $0."""
    sign = "-" if status == "22" else ""
    one = lambda code, paid: sv(code, f"{sign}240.00", f"{sign}{paid}", cas=f"CAS*CO*45*{sign}{240 - float(paid):.2f}~" if float(paid)      # noqa: E731
                                else f"CAS*CO*97*{sign}240.00~")
    return clm(C, status, f"{sign}480.00", f"{sign}{float(visit_paid) + float(biopsy_paid):.2f}", one("99214", visit_paid) + one("11102", biopsy_paid),
               who=WHO, payer_ctl=number(n))


def biopsy_alone(status: str, paid: str, n: int) -> str:
    """An answer that holds the claim's biopsy alone."""
    sign = "-" if status == "22" else ""
    cas = f"CAS*CO*45*{sign}{240 - float(paid):.2f}~" if float(paid) else f"CAS*CO*97*{sign}240.00~"
    return clm(C, status, f"{sign}240.00", f"{sign}{paid}", sv("11102", f"{sign}240.00", f"{sign}{paid}", cas=cas), who=WHO, payer_ctl=number(n))


def of_service(w: World, code: str) -> dict:
    """The service's refusal that counts what came, or its only one."""
    got = w.rows(f"patient_control_number = '{C}' AND procedure_code = '{code}' AND signal <> 'TAKEBACK'")
    return max(got, key=lambda f: (f["recovered_cents"] or 0, f["finding_id"]))


def test_an_approval_that_only_repeats_the_other_services_payment_leaves_that_one_alone(tmp_path, kind):
    """Both services refused; the biopsy paid $90.00 in May. In June Medicare approves the visit, holds its $120.00 back, and repeats the
    biopsy's payment on the same remittance. The visit waits for its money, as an approval: nothing is disputed. The biopsy's money had come in
    May: its item says nothing of a check that brought none, and counts its own dollars. In July the visit's $120.00 comes, and is the visit's."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("1", "0.00", "0.00", 1)], "20260410", amount="0.00")
    w.remit([both_services("22", "0.00", "0.00", 1), both_services("1", "0.00", "90.00", 2)], "20260501", amount="90.00")
    w.run("r0", today="2026-05-20")
    its_own = of_service(w, "11102")["recovered_cents"]
    assert its_own > 0
    w.remit([both_services("22", "0.00", "90.00", 2), both_services("1", FULL, "90.00", 3)], "20260615", [("J1", names(2), 120.0)], amount="0.00")
    w.run("r1", today=SOON)
    f = w.takeback()
    assert (f["procedure_code"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("99214", "waiting", returned.NOT_YET, 12000), f["state_basis"]
    biopsy = of_service(w, "11102")
    assert (biopsy["work_state"], biopsy["recovered_cents"]) == ("done", its_own) and "brought no money" not in biopsy["state_basis"], biopsy["state_basis"]
    assert recovered(w) == its_own
    w.remit([others(5)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r2", today="2026-07-20")
    visit_, biopsy = of_service(w, "99214"), of_service(w, "11102")
    assert (visit_["work_state"], visit_["recovered_cents"]) == ("done", 12000), visit_["state_basis"]
    assert "that remittance brought no money: it came on 2026-07-02" in visit_["state_basis"], visit_["state_basis"]
    assert (biopsy["work_state"], biopsy["recovered_cents"]) == ("done", its_own) and "brought no money" not in biopsy["state_basis"], biopsy["state_basis"]
    assert recovered(w) == 12000 + its_own


def came_on(f: dict) -> list[tuple]:
    """The days the refusal says its money came, with the dollars."""
    return [(m["date"], m["cents"]) for m in json.loads(f["evidence"])["paid_later"]["money_came"]]


@pytest.mark.parametrize("between", ["", "0502", "0710"], ids=["all_at_once", "the_biopsys_first", "the_biopsys_last"])
def test_two_services_approved_one_after_the_other_each_say_where_their_money_came(tmp_path, kind, between):
    """Both services were paid, and taken back in April. On May 1 Medicare approves the biopsy and holds its $90.00 back; on June 15 it
    approves the visit, repeats the biopsy's payment and holds the visit's $120.00 back. The $210.00 comes on July 2: each refusal closes on the
    June remittance, which brought neither service a dollar, and says where its own money came: the biopsy's where its $90.00 came by an
    entry of its own, on May 2 or on July 10."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("1", FULL, "90.00", 1)], "20260310", amount="210.00")
    w.remit([both_services("22", FULL, "90.00", 1), both_services("1", "0.00", "0.00", 2)], "20260401", [("FB", names(2), -210.0)], amount="0.00")
    w.remit([others(1)], "20260415", [("WO", withheld(2), 210.0)], amount="0.00")
    w.run("r0", today="2026-04-20")
    w.remit([both_services("22", "0.00", "0.00", 2), both_services("1", "0.00", "90.00", 3)], "20260501", [("J1", names(2), 90.0)], amount="0.00")
    w.remit([both_services("22", "0.00", "90.00", 3), both_services("1", FULL, "90.00", 4)], "20260615", [("J1", names(3), 120.0)], amount="0.00")
    if between:
        w.remit([others(5)], f"2026{between}", [("WO", withheld(3), -90.0)], amount="210.00")
    w.remit([others(6)], "20260702", [("WO", withheld(4), -120.0 if between else -210.0)], amount="240.00" if between else "330.00")
    w.run("r1", today="2026-07-20")
    visit_, biopsy = of_service(w, "99214"), of_service(w, "11102")
    assert (visit_["work_state"], visit_["recovered_cents"], biopsy["work_state"], biopsy["recovered_cents"]) == (
        "done", 12000, "done", biopsy["shortfall_cents"]), (visit_["state_basis"], biopsy["state_basis"])
    its = {"": "2026-07-02", "0502": "2026-05-02", "0710": "2026-07-10"}[between]
    assert (came_on(visit_), came_on(biopsy)) == ([("2026-07-02", 12000)], [(its, 9000)])
    for f, on in ((visit_, "2026-07-02"), (biopsy, its)):
        assert f"that remittance brought no money: it came on {on} (trace" in f["state_basis"], f["state_basis"]
    assert recovered(w) == 12000 + biopsy["shortfall_cents"]


@pytest.mark.parametrize("steps", ["at_once", "one_after_the_other"])
def test_a_whole_claim_refused_and_approved_again_is_asked_for_and_counted_once(tmp_path, kind, steps):
    """Medicare refused the claim as a whole in April. In May it approves it and holds the $210.00 back; or it approves the biopsy in May and
    the visit in June, each held back. The money taken back is followed on its own items, and the refused claim asks for none of it beside
    them. Once the $210.00 came, the refusal closes with it, and every dollar counts once."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("4", "0.00", "0.00", 1)], "20260401", amount="0.00")
    w.run("r0", today="2026-04-20")
    refused = w.one(f"patient_control_number = '{C}'")
    assert (refused["signal"], refused["work_state"]) == ("CLAIM_DENIED_UNPAID", "work_now")
    one = steps == "at_once"
    # (a day whose item ids sort the refused claim before its visit's own refusal: the order the rules must not lean on)
    w.remit([both_services("22", "0.00", "0.00", 1), both_services("1", FULL if one else "0.00", "90.00", 2)], "20260504",
            [("J1", names(1), 210.0 if one else 90.0)], amount="0.00")
    if not one:
        w.remit([both_services("22", "0.00", "90.00", 2), both_services("1", FULL, "90.00", 3)], "20260515", [("J1", names(2), 120.0)], amount="0.00")
    w.run("r1", today="2026-05-20")
    listed = w.rows(f"patient_control_number = '{C}' AND work_state IN ('work_now', 'waiting')")
    assert sorted((f["signal"], f["procedure_code"], f["state_rule"], f["shortfall_cents"]) for f in listed) == [
        ("TAKEBACK", "11102", returned.NOT_YET, 9000), ("TAKEBACK", "99214", returned.NOT_YET, 12000)]
    assert "on May 4, 2026" in next(f for f in listed if f["procedure_code"] == "11102")["state_basis"]     # (each by its own approval's day)
    w.remit([others(5)], "20260601", [("WO", withheld(2 if one else 3), -210.0)], amount="330.00")
    w.run("r2", today="2026-06-20")
    assert not w.rows(f"patient_control_number = '{C}' AND work_state IN ('work_now', 'waiting')")
    refused = w.one(f"patient_control_number = '{C}' AND signal = 'CLAIM_DENIED_UNPAID'")
    assert (refused["work_state"], refused["recovered_cents"]) == ("done", refused["shortfall_cents"] if one else 9000), refused["state_basis"]
    assert "that remittance brought no money: it came on 2026-06-01" in refused["state_basis"] and came_on(refused) == [("2026-06-01", 21000)]
    assert recovered(w) == 21000
    if not one:
        assert of_service(w, "99214")["recovered_cents"] == 12000


def test_an_approval_taken_back_again_leaves_the_refused_claim_to_be_asked_for(tmp_path, kind):
    """Medicare refused the claim as a whole, approved it on May 1 and held the $210.00 back, and on May 15 refused it as a whole again:
    nothing is on its way any more, and the refused claim is back on the list."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("4", "0.00", "0.00", 1)], "20260401", amount="0.00")
    w.run("r0", today="2026-04-20")
    w.remit([both_services("22", "0.00", "0.00", 1), both_services("1", FULL, "90.00", 2)], "20260501", [("J1", names(1), 210.0)], amount="0.00")
    w.run("r1", today="2026-05-10")
    assert {f["signal"] for f in w.rows(f"patient_control_number = '{C}' AND work_state IN ('work_now', 'waiting')")} == {"TAKEBACK"}
    w.remit([both_services("22", FULL, "90.00", 2), both_services("4", "0.00", "0.00", 3)], "20260515", [("WO", withheld(2), -210.0)], amount="0.00")
    w.run("r2", today="2026-05-20")
    f = w.one(f"patient_control_number = '{C}' AND work_state IN ('work_now', 'waiting')")
    assert (f["signal"], f["work_state"], f["shortfall_cents"]) == ("CLAIM_DENIED_UNPAID", "work_now", 20202)


def test_a_payment_repeated_and_withheld_is_no_new_approval(tmp_path, kind):
    """The visit is approved in May and its $120.00 comes. In August Medicare reverses that payment, pays the same again on the same
    remittance and withholds $120.00 beside it: nothing new is approved, so the money is taken back, and that is disputed at once."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", "0.00", 1)], "20260410", amount="0.00")
    w.run("r0", today="2026-04-20")
    w.remit([visit("22", "0.00", 1), visit("1", FULL, 2)], "20260501", [("J1", names(1), 120.0)], amount="0.00")
    w.remit([others(5)], "20260520", [("WO", withheld(2), -120.0)], amount="240.00")
    w.run("r1", today="2026-06-01")
    assert of_service(w, "99214")["recovered_cents"] == 12000
    w.remit([visit("22", FULL, 2), visit("1", FULL, 3)], "20260801", [("J1", names(2), 120.0)], amount="0.00")
    w.run("r2", today="2026-08-10")
    f = w.takeback()
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "fees", 12000), f["state_basis"]


def test_a_claim_approved_for_one_service_still_asks_for_the_other(tmp_path, kind):
    """Medicare refused the claim as a whole; in May it approves the visit alone, holds its $120.00 back, and says nothing of the biopsy. The
    refused claim still asks for the biopsy, and only for it."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("4", "0.00", "0.00", 1)], "20260401", amount="0.00")
    w.run("r0", today="2026-04-20")
    before = w.one(f"patient_control_number = '{C}'")
    w.remit([both_services("22", "0.00", "0.00", 1), visit("1", FULL, 2)], "20260501", [("J1", names(1), 120.0)], amount="0.00")
    w.run("r1", today="2026-05-20")
    listed = w.rows(f"patient_control_number = '{C}' AND work_state IN ('work_now', 'waiting')")
    assert sorted((f["signal"], f["work_state"], f["shortfall_cents"]) for f in listed) == [
        ("CLAIM_DENIED_UNPAID", "work_now", before["shortfall_cents"] - 12000), ("TAKEBACK", "waiting", 12000)]
    assert json.loads(next(f for f in listed if f["signal"] != "TAKEBACK")["evidence"])["codes"] == ["11102"]


def test_a_claim_refused_as_a_whole_counts_what_two_approvals_brought(tmp_path, kind):
    """The claim's $210.00 was paid in March, taken back in April and the claim refused as a whole. Medicare approves the biopsy in May, by an
    answer that holds nothing else, and the visit in June, each held back; the $210.00 comes in July. The refusal names that check and all of
    it, and counts what it asked for."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("1", FULL, "90.00", 1)], "20260310", amount="210.00")
    w.remit([both_services("22", FULL, "90.00", 1), both_services("4", "0.00", "0.00", 2)], "20260401", [("FB", names(2), -210.0)], amount="0.00")
    w.remit([others(1)], "20260415", [("WO", withheld(2), 210.0)], amount="0.00")
    w.run("r0", today="2026-04-20")
    w.remit([both_services("22", "0.00", "0.00", 2), biopsy_alone("1", "90.00", 3)], "20260504", [("J1", names(2), 90.0)], amount="0.00")
    w.remit([biopsy_alone("22", "90.00", 3), both_services("1", FULL, "90.00", 4)], "20260615", [("J1", names(3), 120.0)], amount="0.00")
    w.remit([others(6)], "20260702", [("WO", withheld(4), -210.0)], amount="330.00")
    w.run("r1", today="2026-07-20")
    f = w.one(f"patient_control_number = '{C}' AND signal = 'CLAIM_DENIED_UNPAID'")
    assert (f["work_state"], f["recovered_cents"], came_on(f)) == ("done", f["shortfall_cents"], [("2026-07-02", 21000)]), f["state_basis"]
    assert recovered(w) == f["shortfall_cents"] == 20202


def test_each_refusal_of_the_service_says_where_the_money_came(tmp_path, kind):
    """Medicare refuses the visit twice, then approves it and holds its $120.00 back: it comes in July. Both refusals say on which check, and
    the money counts once."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", "0.00", 1)], "20260410", amount="0.00")
    w.run("r0", today="2026-04-20")
    w.remit([visit("22", "0.00", 1), visit("1", "0.00", 2)], "20260501", amount="0.00")
    w.run("r1", today="2026-05-10")
    w.remit([visit("22", "0.00", 2), visit("1", FULL, 3)], "20260615", [("J1", names(2), 120.0)], amount="0.00")
    w.remit([others(5)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r2", today="2026-07-20")
    both = w.rows(f"patient_control_number = '{C}' AND signal <> 'TAKEBACK'")
    assert len(both) == 2 and all("that remittance brought no money: it came on 2026-07-02" in f["state_basis"] for f in both), [f["state_basis"] for f in both]
    assert sorted(f["recovered_cents"] for f in both) == [0, 12000] and recovered(w) == 12000


def shared(status: str, n: int) -> str:
    """The visit at $120.00 allowed: $96.00 from Medicare, $24.00 left to the second insurer."""
    return visit(status, "96.00", n, cas="CAS*CO*45*120.00~CAS*PR*2*24.00~")


@pytest.mark.parametrize("first, second", [("the_second_insurers", "24.00"), ("medicares", "24.00"), ("medicares", "30.00")],
                         ids=["the_second_insurers", "medicares", "more_than_was_asked_in_all"])
def test_what_a_second_insurer_paid_on_its_own_check_is_recovered_too(tmp_path, kind, first, second):
    """Refused in April, approved in May with the $96.00 held back. The second insurer pays its $24.00 on a check of its own, before or
    after Medicare's money comes. The refusal brought in the $120.00 it asked for, never more, and its note says which of the two
    remittances brought no money."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", "0.00", 1)], "20260401", amount="0.00")
    w.run("r0", today="2026-04-10")
    w.remit([visit("22", "0.00", 1), shared("1", 2)], "20260501", [("J1", names(1), 96.0)], amount="0.00")
    medicares = "20260520" if first == "medicares" else "20260620"
    w.remit([others(6)], medicares, [("WO", withheld(2), -96.0)], amount="216.00")
    w.remit([visit("2", second, 3, cas="CAS*OA*23*216.00~")], "20260601", payer="ANTHEM", payer_id="ANTHM", amount=second)
    w.run("r1", today="2026-06-25")
    f = w.one(f"patient_control_number = '{C}'")
    assert (f["work_state"], f["recovered_cents"], recovered(w)) == ("done", 12000, 12000)
    on = f"{medicares[:4]}-{medicares[4:6]}-{medicares[6:]}"
    assert f"; the one of 2026-05-01 brought no money: it came on {on} (trace" in f["auto_note"] and came_on(f) == [(on, 9600)], f["auto_note"]


@pytest.mark.parametrize("second, counts", [("24.00", 2400), ("125.00", 12000)], ids=["its_share", "more_than_was_asked"])
def test_a_refusal_whose_first_payment_was_never_taken_recovers_the_second_insurers_alone(tmp_path, kind, second, counts):
    """Paid in March, reversed and refused in April, the balance carried forward and never taken: Medicare's approval in May brings nothing
    new. What the second insurer pays then is new money, never more than the refusal asked for."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([shared("1", 1)], "20260310", amount="96.00")
    w.remit([visit("22", "96.00", 1), visit("1", "0.00", 2)], "20260401", [("FB", names(2), -96.0)], amount="0.00")
    w.run("r0", today="2026-04-10")
    w.remit([visit("22", "0.00", 2), shared("1", 3)], "20260501", [("J1", names(2), 96.0)], amount="0.00")
    w.remit([visit("2", second, 4, cas="CAS*OA*23*96.00~")], "20260601", payer="ANTHEM", payer_id="ANTHM", amount=second)
    w.run("r1", today="2026-06-25")
    f = w.one(f"patient_control_number = '{C}' AND signal <> 'TAKEBACK'")
    assert (f["work_state"], f["recovered_cents"], recovered(w)) == ("done", counts, counts)
    assert "; the one of 2026-05-01 brought no money, and none was missing" in f["auto_note"], f["auto_note"]


def half_of_the_biopsy(status: str, n: int) -> str:
    """The biopsy, worth $82.02, allowed at half beside a dearer procedure: $32.81 from Medicare, $8.20 the patient's."""
    return visit(status, "32.81", n, code="11102", cas="CAS*CO*45*157.98~CAS*CO*59*41.01~CAS*PR*2*8.20~")


@pytest.mark.parametrize("was", ["never_paid", "never_taken", "never_taken_and_refused_twice"])
def test_a_refusal_the_payer_reversed_and_paid_at_half_says_where_the_money_came_too(tmp_path, kind, was):
    """Another closing of a refusal, by the payer's own reversal and an approval at half the price: it says on which check the money held
    back came, or that Medicare had never taken its first payment, and then counts nothing as recovered."""
    w = World(tmp_path, kind)
    usual(w)
    refused, last = visit("1", "0.00", 2, code="11102"), 2
    if was == "never_paid":
        w.remit([refused], "20260401", amount="0.00")
    else:
        w.remit([half_of_the_biopsy("1", 1)], "20260310", amount="32.81")
        w.remit([half_of_the_biopsy("22", 1), refused], "20260401", [("FB", names(2), -32.81)], amount="0.00")
    w.run("r0", today="2026-04-10")
    if was.endswith("twice"):
        w.remit([visit("22", "0.00", 2, code="11102"), visit("1", "0.00", 3, code="11102")], "20260415", amount="0.00")
        last = 3
    w.remit([visit("22", "0.00", last, code="11102"), half_of_the_biopsy("1", last + 1)], "20260501", [("J1", names(last), 32.81)], amount="0.00")
    if was == "never_paid":
        w.remit([others(6)], "20260520", [("WO", withheld(3), -32.81)], amount="152.81")
    w.run("r1", today="2026-06-25")
    got = w.rows(f"patient_control_number = '{C}' AND signal <> 'TAKEBACK'")
    assert len(got) == (2 if was.endswith("twice") else 1) and {f["work_state"] for f in got} == {"done"}
    said = "came on 2026-05-20 (trace" if was == "never_paid" else "and none was missing: the payer had never taken its first payment back"
    assert all("paid this line $32.81 on 2026-05-01; that remittance brought no money" in f["auto_note"] and said in f["auto_note"] for f in got), got
    assert sum(f["recovered_cents"] or 0 for f in got) == recovered(w) == (3281 if was == "never_paid" else 0)


def test_a_service_billed_on_two_lines_waits_for_both_payments(tmp_path, kind):
    """The visit's $120.00 stands on two lines of the claim, refused in April and approved in June, both payments held back. Both wait for
    their money, neither is disputed. The $240.00 comes in July."""
    twice = lambda status, paid, n: clm(C, status, "480.00", f"{2 * float(paid):.2f}", "".join(        # noqa: E731
        sv("99214", "240.00", paid, cas="CAS*CO*45*120.00~" if float(paid) else "CAS*CO*97*240.00~") for _ in range(2)), who=WHO, payer_ctl=number(n))
    back = clm(C, "22", "-480.00", "0.00", "".join(sv("99214", "-240.00", "0.00", cas="CAS*CO*97*-240.00~") for _ in range(2)), who=WHO, payer_ctl=number(1))
    w = World(tmp_path, kind)
    usual(w)
    w.remit([twice("1", "0.00", 1)], "20260410", amount="0.00")
    w.run("r0", today="2026-05-20")
    w.remit([back, twice("1", FULL, 2)], "20260615", [("J1", names(1), 240.0)], amount="0.00")
    w.run("r1", today=SOON)
    held = w.rows(f"patient_control_number = '{C}' AND signal = 'TAKEBACK'")
    assert [(f["work_state"], f["state_rule"], f["shortfall_cents"]) for f in held] == [("waiting", returned.NOT_YET, 12000)] * 2
    w.remit([others(5)], "20260702", [("WO", withheld(2), -240.0)], amount="360.00")
    w.run("r2", today="2026-07-20")
    assert not w.rows(f"patient_control_number = '{C}' AND work_state IN ('work_now', 'waiting')") and recovered(w) == 24000


def test_a_payment_approved_and_then_raised_has_the_money_of_both_approvals(tmp_path, kind):
    """The visit is refused in April and approved in May at $80.00, held back; in June Medicare raises it to $120.00 and holds the other
    $40.00 back. The $80.00 comes on May 20 and the $40.00 on July 2: the refusal names both checks and counts $120.00."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", "0.00", 1)], "20260410", amount="0.00")
    w.run("r0", today="2026-04-20")
    w.remit([visit("22", "0.00", 1), visit("1", "80.00", 2)], "20260501", [("J1", names(1), 80.0)], amount="0.00")
    w.remit([others(5)], "20260520", [("WO", withheld(2), -80.0)], amount="200.00")
    w.remit([visit("22", "80.00", 2), visit("1", FULL, 3)], "20260615", [("J1", names(2), 40.0)], amount="0.00")
    w.remit([others(6)], "20260702", [("WO", withheld(3), -40.0)], amount="160.00")
    w.run("r1", today="2026-07-20")
    f = of_service(w, "99214")
    assert (f["work_state"], f["recovered_cents"]) == ("done", 12000), f["state_basis"]
    assert came_on(f) == [("2026-05-20", 8000), ("2026-07-02", 4000)]
    assert recovered(w) == 12000


@pytest.mark.parametrize("sent", [120, 135], ids=["what_was_held", "more_than_was_held"])
def test_the_money_of_a_later_round_is_not_said_of_an_earlier_payment(tmp_path, kind, sent):
    """The visit is approved in June and its $120.00 comes in July (or $135.00: the check brought more for the claim). The biopsy of the same
    claim is taken back in August, approved in September, and its $90.00 comes after that. The visit's money came in July, and only then,
    all of it."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("1", FULL, "90.00", 1)], "20260410", amount="210.00")
    w.remit([both_services("22", FULL, "90.00", 1), both_services("1", "0.00", "90.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.remit([others(1)], "20260515", [("WO", withheld(2), 120.0)], amount="0.00")
    w.run("r0", today="2026-05-20")
    w.remit([both_services("22", "0.00", "90.00", 2), both_services("1", FULL, "90.00", 3)], "20260615", [("J1", names(2), 120.0)], amount="0.00")
    w.remit([others(5)], "20260702", [("WO", withheld(3), -float(sent))], amount=f"{120 + sent}.00")
    w.run("r1", today="2026-07-20")
    was = of_service(w, "99214")
    assert was["recovered_cents"] == 12000 and "it came on 2026-07-02" in was["state_basis"] and came_on(was) == [("2026-07-02", sent * 100)]
    w.remit([biopsy_alone("22", "90.00", 3), biopsy_alone("1", "0.00", 4)], "20260801", [("FB", names(4), -90.0)], amount="0.00")
    w.remit([others(6)], "20260815", [("WO", withheld(4), 90.0)], amount="30.00")
    w.run("r2", today="2026-08-30")
    w.remit([biopsy_alone("22", "0.00", 4), biopsy_alone("1", "90.00", 5)], "20260901", [("J1", names(4), 90.0)], amount="0.00")
    w.remit([others(7)], "20260920", [("WO", withheld(5), -90.0)], amount="210.00")
    w.run("r3", today="2026-09-30")
    visit_, its = of_service(w, "99214"), of_service(w, "11102")
    assert visit_["recovered_cents"] == 12000 and "it came on 2026-07-02" in visit_["state_basis"] and "2026-09-20" not in visit_["state_basis"], visit_["state_basis"]
    assert came_on(visit_) == [("2026-07-02", sent * 100)] and came_on(its) == [("2026-09-20", 9000)]
    assert its["work_state"] == "done" and "it came on 2026-09-20" in its["state_basis"] and "2026-07-02" not in its["state_basis"], its["state_basis"]


def test_the_recovery_of_one_service_put_off_is_not_the_other_ones_money(tmp_path, kind):
    """The visit is reversed in May and its $120.00 withheld. In June the biopsy of the same claim is reversed on a check that puts its recovery
    off by an entry of $90.00 below zero: that check moved no money. The visit is still owed in full, on the list and in the self-audit."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("1", FULL, "90.00", 1)], "20260410", amount="210.00")
    w.remit([visit("22", FULL, 1)], "20260501", [("FB", names(1), -120.0)], amount="0.00")
    w.remit([others(3)], "20260515", [("WO", withheld(1), 120.0)], amount="0.00")
    w.remit([biopsy_alone("22", "90.00", 1)], "20260605", [("WO", withheld(1), -90.0)], amount="0.00")
    w.run("r1", today="2026-06-20")
    owed = {f["procedure_code"]: f["shortfall_cents"] for f in w.rows(f"patient_control_number = '{C}' AND work_state = 'work_now'")}
    assert owed["99214"] == 12000 and ("listed", 12000) in audit(w, "2026-06-20")[0], (owed, audit(w, "2026-06-20")[0])


def test_what_a_correction_adds_and_holds_back_is_no_approval(tmp_path, kind):
    """A visit paid $80.00 is corrected to $120.00, and the remittance holds the $40.00 back, with no withholding on file. Nothing was refused
    and nothing taken back before: this is no approval whose money comes by an entry. It is asked for as money held back."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", "80.00", 1)], "20260410", amount="80.00")
    w.remit([visit("22", "80.00", 1), visit("1", FULL, 2)], "20260615", [("J1", names(1), 40.0)], amount="0.00")
    w.run("r1", today=SOON)
    f = w.takeback()
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 4000) and f["state_rule"] not in (returned.NOT_YET, returned.NOT_PAID), f["state_rule"]


def test_a_check_that_brings_it_by_two_entries_and_withholds_some_brought_only_the_rest(tmp_path, kind):
    """After an approval of $120.00 one check adds $80.00 and $40.00 for the claim and withholds $60.00 of it. It brought $60.00: each entry is
    said with its own part of that, once, the check is named once, and the other $60.00 is still asked for."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.run("r0", today="2026-05-20")
    approved(w)
    w.remit([others(5)], "20260705", [("WO", withheld(3), -80.0), ("C5", withheld(3), -40.0), ("FB", names(3), 60.0)], amount="180.00")
    det = w.run("r1", today="2026-07-20")
    assert standing(det) == 6000 == recovered(w) and w.takeback()["shortfall_cents"] == 6000
    less = {r[0]: r[1] for r in w.store.conn.execute(
        "SELECT p.amount_cents, r.came_cents FROM plb p LEFT JOIN ledger_returned r ON r.plb_id = p.id WHERE p.amount_cents IN (-8000, -4000)")}
    came = {cents: -cents if got is None else got for cents, got in less.items()}
    assert sum(came.values()) == 6000, came
    said = of_service(w, "99214")["state_basis"]
    assert said.count("2026-07-05") == 1, said


def test_a_refusal_closed_by_an_approval_that_was_never_taken_back_recovers_nothing(tmp_path, kind):
    """The visit was paid, then refused, and Medicare only carried the balance forward: no check ever took it. The approval of June brought no
    money and none was missing. The refusal closes, and counts nothing as won back."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", FULL, 1)], "20260410")
    w.remit([visit("22", FULL, 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.run("r0", today="2026-05-20")
    assert w.one(f"patient_control_number = '{C}'")["work_state"] == "work_now"
    approved(w)
    w.run("r1", today=SOON)
    f = w.one(f"patient_control_number = '{C}'")
    assert (f["work_state"], f["recovered_cents"]) == ("done", 0) and "none was missing" in f["state_basis"], (f["recovered_cents"], f["state_basis"])


def test_what_came_for_a_payment_is_counted_once_however_many_items_it_closed(tmp_path, kind):
    """$150.00 came for a remittance that approved the visit at $120.00 and the biopsy at $90.00: the items it closed count $150.00 in all."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("1", "0.00", "0.00", 1)], "20260410", amount="0.00")
    w.remit([both_services("22", "0.00", "0.00", 1), both_services("1", FULL, "90.00", 2)], "20260615", [("J1", names(1), 210.0)], amount="0.00")
    w.remit([others(5)], "20260702", [("WO", withheld(2), -150.0)], amount="270.00")
    det = w.run("r1", today="2026-07-20")
    (key, held), = det.held_beside.items()
    day, trace = w.store.conn.execute("SELECT payment_date, trace_number FROM transactions WHERE transaction_key = ?", (key[0],)).fetchone()
    closed = lambda code, cents: {"finding_id": code * 2, "signal": "EM_BUNDLED_NO_MODIFIER", "procedure_code": code, "service_date": "2026-04-01",      # noqa: E731
                                  "auto_status": "resolved", "recovered_cents": cents, "auto_notes": None,
                                  "evidence": json.dumps({"paid_later": {"payment_date": day, "trace": trace, "claim": C, "paid_cents": cents}})}
    det.findings = {f["finding_id"]: f for f in (closed("99214", 12000), closed("11102", 9000))}
    det._held_money()
    assert sum(f["recovered_cents"] for f in det.findings.values()) == 15000, det.findings


# ==================================================================================== the list, the self-audit and every dollar agree
@pytest.mark.parametrize("back", ["a_wo", "a_wo_with_the_patients_number", "a_72", "a_72_and_a_c5"])
def test_every_reader_says_what_the_list_says(tmp_path, kind, back):
    """The takeback is asked for by the list, held by its item in the check on every dollar, and gone from both once the money came. The
    self-audit counts it with the entries that take money back (it judges reversals only, claim by claim)."""
    first = 119.0 if back == "a_72_and_a_c5" else 120.0         # what was paid first and withheld; the new payment is $120.00
    entries = {"a_wo": [("WO", withheld(3), -120.0)], "a_wo_with_the_patients_number": [("WO", withheld(3, member()), -120.0)],
               "a_72": [("72", own_number(1), -120.0)], "a_72_and_a_c5": [("72", own_number(1), -119.0), ("C5", own_number(2), -1.0)]}[back]
    w = World(tmp_path, kind)
    usual(w)
    w.remit([visit("1", f"{first:.2f}", 1)], "20260410")
    w.remit([visit("22", f"{first:.2f}", 1), visit("1", "0.00", 2)], "20260501", [("FB", names(2), -first)], amount="0.00")
    w.remit([others(1)], "20260515", [("WO", withheld(2), first)], amount=f"{120 - first:.2f}")
    approved(w)
    w.run("r1", today="2026-08-01")
    assert (w.takeback()["state_rule"], w.takeback()["shortfall_cents"]) == ("approved_not_paid", 12000)
    assert audit(w, "2026-08-01") == ([], {"recouped": 12000, "total": 12000}, 0)
    assert every_dollar(w, "2026-08-01") == (12000, [])
    w.remit([others(5)], "20260802", entries, amount="240.00")
    w.run("r2", today="2026-08-10")
    assert (w.takeback()["work_state"], recovered(w)) == ("done", 12000)
    assert audit(w, "2026-08-10") == ([], {}, 0), "the claim's entries come to nothing"
    assert every_dollar(w, "2026-08-10") == (0, [])


def test_every_reader_asks_for_the_rest_of_a_part_sent(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([others(5)], "20260702", [("WO", withheld(3), -50.0)], amount="170.00")
    w.run("r1", today="2026-08-01")
    assert (w.takeback()["state_rule"], w.takeback()["shortfall_cents"]) == ("approved_not_paid", 7000)
    assert audit(w, "2026-08-01") == ([], {"recouped": 7000, "total": 7000}, 0)
    assert every_dollar(w, "2026-08-01") == (7000, [])


@pytest.mark.parametrize("since,listed,dollars", [
    ([], 12000, 12000), ([("20260605", "WO", -120.0)], 0, 0), ([("20260605", "WO", -50.0)], 7000, 7000),
    ([("20260515", "WO", 120.0), ("20260605", "WO", -120.0)], 0, 0), ([("20260515", "WO", 120.0), ("20260605", "WO", -50.0)], 7000, 7000),
    ([("20260501", "72", -120.0)], 12000, 12000), ([("20260515", "WO", 120.0), ("20260605", "72", -120.0, own_number(5))], 0, 0),
    ([("20260515", "WO", 120.0), ("20260515", "FB", -120.0)], 12000, 12000),
], ids=["carried_only", "sent_back", "a_part_sent_back", "withheld_and_sent_back", "withheld_and_a_part_sent_back", "a_refund_of_the_practices",
        "withheld_and_sent_back_by_a_72", "carried_forward_again"])
def test_every_reader_reads_a_reversed_payment_alike(tmp_path, kind, since, listed, dollars):
    """What the payer sent back of a payment it reversed comes off the list, the self-audit's line and the check on every dollar alike.
    A 72 on the reversal's own remittance says that the practice's own refund arrived, and a balance recovered from a check too small for
    it and carried forward again moved no money: nothing came back."""
    w = World(tmp_path, kind)
    usual(w), reversed_only(w, *since)
    w.run("r1", today="2026-06-20")
    assert [(f["signal"], f["work_state"], f["shortfall_cents"]) for f in w.rows(f"patient_control_number = '{C}'")] == (
        [("TAKEBACK", "work_now", listed)] if listed else [])
    assert audit(w, "2026-06-20")[0] == ([("listed", listed)] if listed else [])
    assert every_dollar(w, "2026-06-20") == (dollars, [])


def test_a_refund_that_pays_the_balance_of_a_reversal_brings_nothing_back(tmp_path, kind):
    """The payment is reversed and its balance carried forward. The practice sends the $120.00 by a check of its own, and Medicare's next
    remittance acknowledges it (72) where it would have taken it (WO). The practice is still without its $120.00: every reader says so, and the
    payments' account says a claim adjustment, never $120.00 that Medicare returned."""
    w = World(tmp_path, kind)
    usual(w), reversed_only(w)
    w.remit([others(3)], "20260515", [("WO", withheld(1), 120.0), ("72", withheld(1), -120.0)], amount="120.00")
    w.run("r1", today="2026-06-20")
    assert (w.takeback()["work_state"], w.takeback()["shortfall_cents"]) == ("work_now", 12000)
    assert audit(w, "2026-06-20") == ([("listed", 12000)], {"adjustment": -12000, "total": -12000}, 0)
    assert every_dollar(w, "2026-06-20") == (12000, [])


def test_a_small_allowance_nobody_can_place_is_a_claim_adjustment_in_every_account(tmp_path, kind):
    """A C5 that is no claim's rest: counted by its name in the payments' account, never as a reason nobody knows."""
    w = World(tmp_path, kind)
    usual(w), w.remit([others(5)], "20260605", [("C5", own_number(6), -3.0)], amount="123.00")
    det = w.run("r1", today=LATER)
    assert not det.returned_rows and audit(w, LATER)[1] == {"adjustment": -300, "total": -300}
    a = ed.account(w.store.conn, LATER)
    assert a["checks"] == {} and a["plb"] == {"adjustment": (1, -300)}, a["plb"]


@pytest.mark.parametrize("since,state,past", [([], "carried_never_taken", 0), ([("20260515", "WO", 120.0)], "expired", 12000)],
                         ids=["never_taken", "taken"])
def test_the_self_audit_counts_no_loss_of_a_balance_no_check_took(tmp_path, kind, since, state, past):
    w = World(tmp_path, kind)
    usual(w), reversed_only(w, *since)
    w.run("r1", today=LATER)
    assert w.takeback()["state_rule"] == state
    assert audit(w, LATER)[2] == past and every_dollar(w, LATER)[1] == []


@pytest.mark.parametrize("back,came", [([], 0), ([("WO", withheld(3), -120.0)], 12000), ([("WO", withheld(3, member()), -120.0)], 12000),
                                       ([("72", own_number(1), -120.0)], 12000), ([("WO", withheld(3), -50.0)], 5000)],
                         ids=["held_back", "a_wo", "a_wo_with_the_patients_number", "a_72", "a_part"])
def test_the_guard_against_wasted_work_counts_only_the_money_that_came(tmp_path, kind, back, came):
    """The self-audit asks of every open refusal what was paid for its service later: an approval that brought nothing is no payment."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    if back:
        w.remit([others(5)], "20260702", back, amount="240.00")
    det = w.run("r1", today="2026-08-01")
    refusal = {"finding_id": "X1", "patient_control_number": C, "service_date": "2026-04-01", "procedure_code": "99214",
               "payment_date": "2026-05-01", "category": "denial", "payer_group": "Medicare KY (CGS J15)", "paid_cents": 0}
    assert sc.later_payments(w.store.conn, [refusal])["X1"]["total"] == came == standing(det)


# ================================================================================================ the item's story, verdict and step
def told(w: World, today: str, where: str = "signal = 'TAKEBACK'") -> dict:
    got = story.explain(w.store.conn, w.one(where)["finding_id"], today=today)
    assert member() not in json.dumps(got, default=str)
    return got


def test_the_story_says_which_way_each_entrys_money_went_and_cites_the_one_that_brought_it(tmp_path, kind):
    """The balance carried forward moved no money; the withholding and the new payment held back took it; the 72 and the C5 brought it,
    and say why they are this claim's. The verdict cites their own rows: the day, check and amount are what a person checks by hand."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w, who=member()), approved(w, paid="121.50")
    w.run("r1", today=SOON)
    w.remit([others(5)], "20260702", [("72", own_number(5), -120.0), ("C5", own_number(6), -1.5)], amount="240.00")
    w.run("r2", today=LATER)
    got = told(w, LATER)
    entries = [r for r in got["story"]["rows"] if "provider-level adjustment" in r["text"]]
    assert [(r["date"], r["amount_cents"], r["decisive"]) for r in entries] == [
        ("2026-05-01", 12000, False), ("2026-05-15", -12000, False), ("2026-06-15", -12150, False), ("2026-07-02", 12000, True),
        ("2026-07-02", 150, True)], entries
    for r, words in zip(entries, ("no money moved", "took back $120.00", "held back $121.50", "gave back $120.00", "gave back $1.50")):
        assert words in r["text"], r["text"]
    assert ["names no claim" in r["text"] for r in entries] == [False, False, False, True, True], entries
    assert {r["n"] for r in entries[3:]} <= set(got["verdict"]["rows"]), got["verdict"]


def test_a_c5_nets_with_what_the_claim_was_withheld():
    """The states ask whether money is still taken of a claim (states.taken_back_since): the C5 brought the last of it."""
    entries = [{"claim_id": C, "reason": code, "cents": cents, "date": day} for code, cents, day in (
        ("FB", -12000, "2026-05-01"), ("WO", 12000, "2026-05-15"), ("J1", 12150, "2026-06-15"), ("72", -12000, "2026-07-02"), ("C5", -150, "2026-07-02"))]
    assert states.taken_back_since({"r835": {"plb": entries[:4]}}, "2026-04-10") and not states.taken_back_since({"r835": {"plb": entries}}, "2026-04-10")


def test_the_step_is_to_wait_and_then_one_call(tmp_path, kind):
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.run("r1", today=SOON)
    step = told(w, SOON)["next_step"]
    assert (step["route"], step["deadline"]) == ("wait", "2026-07-15") and step["action"].startswith("Nothing to do until Jul 15, 2026"), step
    w.run("r2", today=LATER)
    got = told(w, LATER)
    step = got["next_step"]
    assert (step["route"], step["deadline"]) == ("call", None) and "on which date and check it sent the $120.00" in step["action"], step
    assert any("nothing to appeal" in s for s in step["steps"]), step["steps"]
    f = w.takeback()
    assert insights.work_type(f["signal"], f["actionable"], f["carc"], f["state_rule"], f["late_kind"]) == "follow", "every list calls it a follow-up"
    assert "we have no payment for it: $120.00 is missing" in got["verdict"]["sentence"] and got["verdict"]["strength"] == "proven", got["verdict"]


# ================================================================================================ the pages
def panel(w: World, kind: str, monkeypatch, claim: str = C) -> dict:
    """The claim's panel as the web app answers it, names shown: from the server's store, or (compact) from the dashboard's copy of the
    image. The patient's number of a reference is nowhere in it."""
    from fastapi.testclient import TestClient
    db = str(w.tmp / "s.sqlite")
    if kind == "compact":
        db = str(w.tmp / f"copy{w.n}.sqlite")
        cloud.build_serving(w.store.conn, db)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.setattr(api, "SHOW_PHI", True)
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    r = TestClient(api.app).get("/api/claims/view", headers={"X-Claim": claim}, auth=("oda", PW))
    assert r.status_code == 200 and member() not in r.text, r.text[:300]
    return r.json()


def test_the_claims_panel_holds_every_entry_of_its_money(tmp_path, kind, monkeypatch):
    """The balance carried forward, the withholding whose reference holds the patient's number, the new payment held back, the 72 and
    the C5 that name no claim: each is on the claim's panel once, and the last two say that they name none. Another claim's panel holds
    none of them."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w, who=member()), paid_then_withheld(w, C2, at=10), approved(w, paid="121.50")
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.remit([others(6)], "20260622", [("C5", own_number(6), -1.5)], amount="240.00")
    w.run("r1", today=LATER)
    got = panel(w, kind, monkeypatch)["taken_back"]
    assert [(p["reason_code"], p["amount_cents"], bool(p.get("settled"))) for p in got] == [
        ("FB", -12000, False), ("WO", 12000, False), ("J1", 12150, False), ("72", -12000, True), ("C5", -150, True)], got
    assert [p["reference"] for p in got[:3]] == [f"{number(2)} {C}", "66" + number(2), f"{number(2)} {C}"], got
    assert [p["reason_code"] for p in panel(w, kind, monkeypatch, C2)["taken_back"]] == ["FB", "WO"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_claims_page_says_which_way_each_entrys_money_went():
    """The panel's words and the spreadsheet's signs (tests/claim_entries_check.js)."""
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run(["node", os.path.join(here, "claim_entries_check.js"),
                        os.path.join(os.path.dirname(here), "remitwatch", "static")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, (r.stdout + r.stderr)[-1500:]


# ================================================================================================ taken back once more
HUMANA = {"payer": "HUMANA", "payer_id": "61101"}


def refused_again(w: World, n: int, on: str = "20260805", carried_by: str = "FB", **payer) -> None:
    """The approval (the insurer's number n) is taken back too, refused again, and the balance put off to a later check."""
    w.remit([visit("22", FULL, n), visit("1", "0.00", n + 1)], on, [(carried_by, names(n + 1), -120.0)], amount="0.00", **payer)


def listed(w: World, claim: str = C) -> list[tuple]:
    return [(f["signal"], f["shortfall_cents"], f["payment_date"]) for f in w.rows(f"patient_control_number = '{claim}'") if f["work_state"] == "work_now"]


def test_a_visit_refused_a_second_time_is_asked_for_though_its_money_had_come_back(tmp_path, kind):
    """Refused, withheld, approved, paid by a 72: closed. In August Medicare refuses it again and carries the balance to a later check. The
    money of June is the approval's, and Medicare takes it now: the refusal is work, as the first one was before its balance was withheld."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w), approved(w)
    w.remit([others(5)], "20260620", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-08-01")
    assert listed(w) == []
    refused_again(w, 3)
    w.run("r2", today="2026-08-06")
    assert listed(w) == [("EM_BUNDLED_NO_MODIFIER", 12000, "2026-08-05")]
    assert "nothing more is owed" not in w.one(f"patient_control_number = '{C}' AND work_state = 'work_now'")["state_basis"]


def test_a_second_refusal_is_asked_for_where_the_approval_is_not_on_file(tmp_path, kind):
    """The same, but the remittance that approved the visit never arrived: only the balance carried forward in August says that the money of
    June goes back."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.remit([others(5)], "20260605", [("72", own_number(5), -120.0)], amount="240.00")
    w.run("r1", today="2026-07-20")
    assert listed(w) == []
    refused_again(w, 3)
    w.run("r2", today="2026-08-06")
    assert listed(w) == [("EM_BUNDLED_NO_MODIFIER", 12000, "2026-08-05")]


def test_a_second_refusal_is_asked_for_where_the_payer_puts_its_recovery_off_by_a_wo(tmp_path, kind):
    """A payer that writes no FB: it puts the recovery off by a WO below zero on the remittance that reverses, takes it on the next check,
    and gives the money back by another. Its second refusal puts the recovery off the same way."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "240.00", FULL), "20260301", **HUMANA)
    w.remit([visit("1", FULL, 1)], "20260410", **HUMANA)
    refused_again(w, 1, "20260501", "WO", **HUMANA)
    w.remit([others(1)], "20260515", [("WO", names(2), 120.0)], amount="0.00", **HUMANA)
    w.remit([others(2)], "20260612", [("WO", names(2), -120.0)], amount="240.00", **HUMANA)
    w.run("r1", today="2026-06-20")
    assert listed(w) == []
    w.remit([visit("1", FULL, 3)], "20260701", [("WO", names(3), 120.0)], amount="0.00", **HUMANA)
    refused_again(w, 3, "20260805", "WO", **HUMANA)
    w.run("r2", today="2026-08-06")
    assert listed(w) == [("EM_BUNDLED_NO_MODIFIER", 12000, "2026-08-05")]


def test_another_service_of_the_claim_taken_back_later_does_not_bring_a_paid_visit_back(tmp_path, kind):
    """The visit and a biopsy on one claim. The visit's money was taken and came back in June. In August Medicare takes the biopsy's $90.00
    back: that is the work, and the visit's $120.00 stays paid."""
    def both(status: str, n: int, paid: float, biopsy: float) -> str:
        s = -1 if status == "22" else 1
        lines = [sv("99214", f"{s * 240:.2f}", f"{s * paid:.2f}", s, f"CAS*CO*{'45' if paid else '97'}*{s * (240 - paid):.2f}~", "20260401")] if paid is not None else []
        lines += [sv("11102", f"{s * 200:.2f}", f"{s * biopsy:.2f}", s, f"CAS*CO*{'45' if biopsy else '50'}*{s * (200 - biopsy):.2f}~", "20260401")]
        return clm(C, status, f"{s * (440 if paid is not None else 200):.2f}", f"{s * ((paid or 0) + biopsy):.2f}", "".join(lines), who=WHO, payer_ctl=number(n))
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both("1", 1, 120.0, 90.0)], "20260410", amount="210.00")
    w.remit([both("22", 1, 120.0, 90.0), both("1", 2, 0.0, 90.0)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
    w.remit([others(2)], "20260515", [("WO", withheld(2), 120.0)], amount="0.00")
    w.remit([others(5)], "20260605", [("WO", withheld(2), -120.0)], amount="240.00")
    w.run("r1", today="2026-07-20")
    assert listed(w) == []
    w.remit([both("22", 2, None, 90.0), both("1", 3, None, 0.0)], "20260805", amount="0.00")
    w.run("r2", today="2026-08-06")
    assert [(s, on) for s, _cents, on in listed(w) if s == "EM_BUNDLED_NO_MODIFIER"] == [], listed(w)
