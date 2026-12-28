"""
Money on the table, the rule of 835 money EMA never posted (selfcheck._cov_unposted, the not_posted row): the ways such
money landed on no list, or was counted where it does not belong, that the catalog of plans/progress/money-gaps.md names,
each fixed in the audit's own rule (never detection's code). Detection has its own rules for most of this money since
release 2 (tests/test_detect_unposted_more.py: a check split over two 835s, a number two payers used, a large check posted
short, a payment some of whose claims Production cannot show), so it lists what was on no list when these were written. The
audit's rule is there for the day detection misses the money, so a test of money both see says both (listed_and_proven):
the item is there and lists the audit's line at the same cents, and without that item the audit still finds the line:

- NP7: a check is one payer's. Its 835s and EMA's money under its number are keyed by the number and the payer group, so a
  number another payer used is another check; an 835 paid before Production's first posting that no EMA check names is
  left out (the audit counts it unchecked), unless another 835 of the check was paid the same day (one check split in two),
  or EMA posted money of the check more than 3 days before the first 835 that stays was paid (an older payment's posting,
  made in the span: the 835s left out that were paid in the 45 days before it stay in the check).
  A number two payer groups used, whose EMA check names a group neither has or was matched by the ledger to the other
  group's 835 (by date alone: it takes an 835 of EMA's own group first), is one check: whose check EMA posted cannot be
  told.
- NP12: a check is posted in full only within $1 (or over), never within C4's 0.5% share: a large check's short line goes
  to the posted-elsewhere note only up to what EMA posted over the 835 on the check's other bills; the rest stays a line.
  A payment with no link the audit trusts has its own fee read as C4 reads it: a shortfall no larger than the fee (and
  $1), beyond what the check's linked payments are missing, is the fee.
- NP-L (the line lookup): a line of money to post is listed and named only by an item that asks someone to post it (the
  payment's REMIT_NOT_POSTED item, or one of that kind on the service); an item of another kind on the service neither
  lists it nor is named by its gap, and a person's decision on the service still holds it.
- NP8 (3): a remittance that moved no money (BPR04 'NON', or a $0 deposit) funds nothing unless the payer took the money
  by a recovery (a PLB reason of C4's OFFSET_PLB that took money): its claims' money is no money to post, whoever else paid
  them (C4 counts it informational, or asks the payer for it), and it is no part of a check judged whole. One the ledger's
  tie-break gave EMA's check, beside a funded payment of the same number and payer group paid within a month of it, is that
  check's copy: the same, and EMA's check is the funded payment's.
- NP8 (4): a takeback (PLB) whose reference holds no claim id names the claim whose payer's own claim number it is, when
  that payer's number is on exactly one claim; on a bill EMA has no line for, a takeback takes from the money to post as
  the bill-by-bill comparison takes it (after what the checks EMA posted paid the bill).
- NP6b: a claim of a payment EMA never posted that Production cannot show (C4's test, ema_checks._remit_covered, read claim
  by claim: its service dates in no current service box reported at least 21 days after the payment, and the payment in
  no posted-date box) cannot be checked: its money is counted unchecked, never a line.
- NP11 (P4 done): a check the audit caps at what it paid, its bills with no link it trusts, nets the payer's own
  same-remittance recovery as C4 does (P4: a PLB of a recovery reason equal to the payment's negative CAS on its own
  lines): EMA's posting of the deposit is the whole payment, and the money the payer added and kept back is explained.

Each scenario builds a store with the builders of tests/test_guard_unposted_claims.py (835s written straight into the
store, EMA's Production and A/R reports read by the real readers and the ledger), runs the real detection, then the weekly
self-audit, and reads what the audit counted. Invented data only: made-up claim ids (ZZ00T...), payers (BLUE CROSS TEST,
OTHERPLAN HEALTH), check numbers and amounts. Every scenario runs on the server's file store, the compact store of the
serverless host, and that store's image opened again (the `world` fixture).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import detect  # noqa: E402
from remitwatch import ema_checks as ec  # noqa: E402
from remitwatch import ema_ledger as el  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
import tests.test_guard_unposted_claims as G  # noqa: E402
from tests.test_audit_money_rules import AFTER, audit, check, ema_check, gaps, kind, tk_of  # noqa: E402,F401  (kind: the fixture)
from tests.test_selfcheck import CAN_SERIALIZE, add_item, ema_line, remit  # noqa: E402

D = dt.date
TODAY = "2026-05-03"
OTHER = "OTHERPLAN HEALTH"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_TODAY",
              "REMITWATCH_AUDIT_WASTED_ITEMS"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    sc._GROUPS.clear()


class World:
    """One store of a kind, its EMA ledger and its folder. `image` builds in a compact store and runs the audit on its
    serialized image opened again (the serverless host's next invocation, cloud.load_raw)."""

    def __init__(self, kind: str, tmp_path):
        self.kind, self.tmp = kind, tmp_path
        self.s = Store(str(tmp_path / "store.sqlite")) if kind == "file" else Store(":memory:", compact=True)
        er.ensure_schema(self.s.conn)
        detect.ensure_schema(self.s.conn)
        self.s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (G.SALT_HEX,))
        self.s.conn.commit()
        self.lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))

    def reopen(self) -> None:
        if self.kind == "image":
            data = self.s.to_bytes()
            self.s.close()
            self.s = Store.from_bytes(data)
            detect.ensure_schema(self.s.conn)


@pytest.fixture(params=["file", "compact", "image"])
def world(request, tmp_path, monkeypatch):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    if request.param != "file":
        # the serverless host: the store in memory, the EMA reports read there too
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
    w = World(request.param, tmp_path)
    yield w
    w.lg.close()
    w.s.close()


# ------------------------------------------------------------------------------------------------------------ helpers
def frame(s, rows: list, pcns: list) -> None:
    """The span both sides judge: an earlier check EMA posted (Production's first posting, 8 Mar 2026), a later one
    (posted 28 Apr: the audit's cut is 21 days before, 7 Apr), and a charge that carries Production's as_of to 1 May."""
    G.remit(s, trace="880000009", paid_on="2026-03-05",
            claims=[{"pcn": F.claim_id(9), "lines": [G.ln("99212", 90, 50, [("CO", "45", 40)])]}])
    rows += [G.charge(F.link_no(9), cpt="99212", amount=90),
             G.pay(F.link_no(9), "880000009", 50, cpt="99212", posted=D(2026, 3, 8))]
    G.remit(s, trace="880000033", paid_on="2026-04-20",
            claims=[{"pcn": F.claim_id(3), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)])]}])
    rows += [G.charge(F.link_no(3)), G.pay(F.link_no(3), "880000033", 60, posted=D(2026, 4, 28)), G.later()]
    pcns += [9, 3]


def observe(w: World, today: str, monkeypatch) -> dict:
    """The weekly self-audit's view of money to post: each line as _cov_unposted returned it (key, reason, cents, how it is
    held and the item that holds it), the not_posted row's figures, the gaps of the row, the posted-elsewhere row's."""
    w.reopen()
    got: list[dict] = []
    real = sc._cov_unposted

    def wrap(facts, idx):
        out = real(facts, idx)
        got.extend(x for x in out if "key" in x)
        return out
    monkeypatch.setattr(sc, "_cov_unposted", wrap)
    a = sc.self_audit(w.s.conn, today=today, force=True, why="weekly")
    monkeypatch.setattr(sc, "_cov_unposted", real)
    idx = sc._item_index(w.s.conn)
    lines = []
    for ln in got:
        held_as, fid = sc._held_as(sc._line_entries(idx, ln)) if ln.get("held") is None else (ln["held"], None)
        lines.append({"key": ln["key"], "reason": ln.get("reason"), "cents": ln["cents"], "held_as": held_as, "fid": fid})
    flat = lambda r: {k: v for k, v in (r or {}).items() if v and not isinstance(v, (list, dict))}     # noqa: E731
    return {"lines": sorted(lines, key=lambda x: x["key"]), "row": flat(a["rows"].get("not_posted")),
            "elsewhere": flat(a["rows"].get("posted_elsewhere")),
            "gaps": [(g["key"], g["reason"], g["cents"], g["finding_id"]) for g in sc.audit_lists(w.s.conn, "gap", row="not_posted")],
            "listed": [(g["key"], g["cents"], g["finding_id"]) for g in sc.audit_lists(w.s.conn, "listed", row="not_posted")]}


def items(w: World) -> list[tuple]:
    """Every REMIT_NOT_POSTED item that is not stale: (dollars, work state, the rule that set it)."""
    return [tuple(r) for r in w.s.conn.execute(
        """SELECT shortfall_cents, work_state, state_rule FROM findings WHERE signal = 'REMIT_NOT_POSTED'
           AND COALESCE(stale, 0) = 0 ORDER BY finding_id""")]


def one_run(w: World, monkeypatch, build, today: str = TODAY) -> dict:
    rows, pcns = [], []
    tks = build(w.s, rows, pcns)
    frame(w.s, rows, pcns)
    G.load(w.s, w.lg, w.tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(w.s, today=today)
    o = observe(w, today, monkeypatch)
    o["tks"], o["items"] = tks, items(w)
    return o


def lk(n: int, svc: str = "2026-03-02", cpt: str = "99213") -> str:
    """The audit's line key: the EMA bill (the invented claim id without its sequence), the date of service, the code."""
    return f"{F.claim_id(n)[:-4]}|{svc}|{cpt}"


def gap(n: int, cents: int, reason: str = "check_not_posted", svc: str = "2026-03-02", cpt: str = "99213", fid=None):
    """One gap of the not_posted row, as audit_lists gives it: (key, reason, cents, the item it names)."""
    return (lk(n, svc, cpt), reason, cents, fid)


def moved(o: dict) -> tuple:
    return o["elsewhere"].get("moved_n"), o["elsewhere"].get("moved_cents")


def listed_and_proven(w: World, monkeypatch, o: dict, on: str, *lines: tuple, today: str = TODAY) -> None:
    """Money both halves of the product see (`o`: one_run's; `lines`: as gap() writes them). Detection lists it: one item in
    Work now on the 835 payment `on`, worth the lines together, which lists each of the audit's lines at the same cents, so no
    gap is left. And the audit's own rule finds it alone, as on a day detection misses it: with the items of the payments
    taken out of the store and the audit run again, the same lines are gaps no item holds, and what the audit counts apart
    (moved, explained, unchecked) is the same to the cent."""
    its = [tuple(r) for r in w.s.conn.execute(
        """SELECT finding_id, shortfall_cents, work_state, state_rule FROM findings WHERE signal = 'REMIT_NOT_POSTED'
           AND COALESCE(stale, 0) = 0 AND transaction_key = ?""", (on,))]
    assert [i[1:] for i in its] == [(sum(x[2] for x in lines), "work_now", "post_payment")], (its, o["items"])
    assert [(x["key"], x["reason"], x["cents"], x["held_as"]) for x in o["lines"]] == [(*x[:3], "listed") for x in lines], o["lines"]
    assert o["listed"] == [(x[0], x[2], its[0][0]) for x in lines] and o["gaps"] == [], (o["listed"], o["gaps"])
    w.s.conn.execute("DELETE FROM findings WHERE signal = 'REMIT_NOT_POSTED'")
    w.s.conn.commit()
    alone = observe(w, today, monkeypatch)
    assert alone["gaps"] == list(lines) and alone["listed"] == [], (alone["gaps"], alone["listed"])
    apart = lambda x: (moved(x), x["row"].get("explained_cents"), x["row"].get("unchecked_cents"))      # noqa: E731
    assert apart(alone) == apart(o), (apart(alone), apart(o))


# =============================================================== NP7: a check is one payer's (_whole_checks)
def reused_number(s, rows, pcns, *, old_payer=OTHER, old_on="2025-01-03"):
    """A paper number used twice: an old 835 under it (paid before Production's first posting, 8 Mar 2026, so the audit
    counts it unchecked), and this payer's 835 of 20 Mar 2026, $150. EMA posted the $150 in full under the number: $100 on
    claim 602, and $50 on the wrong claim (604), nothing on 603: a posting to move, not money to post."""
    out = {}
    if old_payer:
        out["old"] = G.remit(s, trace="PAPER0234", paid_on=old_on, payer=old_payer, method="CHK",
                             claims=[{"pcn": F.claim_id(601), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)], svc="2024-12-20")]}])
    out["new"] = G.remit(s, trace="PAPER0234", paid_on="2026-03-20", method="CHK",
                         claims=[{"pcn": F.claim_id(602), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]},
                                 {"pcn": F.claim_id(603), "lines": [G.ln("99212", 120, 50, [("CO", "45", 70)])]}])
    rows += [G.charge(F.link_no(602)), G.charge(F.link_no(603), cpt="99212", amount=120, status="Payment Pending"),
             G.charge(F.link_no(604), cpt="99212", amount=120),
             G.pay(F.link_no(602), "PAPER0234", 100, posted=D(2026, 3, 24)),
             G.pay(F.link_no(604), "PAPER0234", 50, cpt="99212", posted=D(2026, 3, 24))]
    pcns += [602, 603, 604]
    return out


def test_np7_an_old_835_of_another_payer_under_the_same_number_is_another_check(world, monkeypatch):
    """The old 835 is another payer's: it is no part of this payer's check, which EMA posted in full. The $50 is money EMA
    posted on another claim of the check (the posted-elsewhere row), never a gap; the old 835 stays counted unchecked."""
    o = one_run(world, monkeypatch, reused_number)
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == []
    assert moved(o) == (1, 5000)
    assert o["row"].get("unchecked_cents") == 8000


def test_np7_an_old_835_of_the_same_payer_paid_before_productions_first_posting_is_left_out(world, monkeypatch):
    """The same payer used the number 14 months before: that 835 is before Production's first posting and no EMA check
    names it (counted unchecked), so it is left out of the check EMA posted in full."""
    o = one_run(world, monkeypatch, lambda s, r, p: reused_number(s, r, p, old_payer="BLUE CROSS TEST"))
    assert o["items"] == [] and o["gaps"] == [] and moved(o) == (1, 5000)
    assert o["row"].get("unchecked_cents") == 8000


def test_np7_control_without_the_old_835_the_money_is_posted_elsewhere(world, monkeypatch):
    o = one_run(world, monkeypatch, lambda s, r, p: reused_number(s, r, p, old_payer=None))
    assert o["gaps"] == [] and moved(o) == (1, 5000) and not o["row"].get("unchecked_cents")


def test_np7_an_old_835_of_the_same_payer_across_a_year_end_is_left_out(world, monkeypatch):
    """The old 835 paid on 31 Dec 2025, the new one in 2026: the year end changes nothing."""
    o = one_run(world, monkeypatch, lambda s, r, p: reused_number(s, r, p, old_payer="BLUE CROSS TEST", old_on="2025-12-31"))
    assert o["gaps"] == [] and moved(o) == (1, 5000) and o["row"].get("unchecked_cents") == 8000


def split_before_the_span(s, rows, pcns):
    """One check of one payer split over two 835s paid the same day, 5 Mar 2026, before Production's first posting. EMA
    posted both under the number on 9 Mar: claim 32's $80 in full, claim 31's $100 short by $40 (it holds $60). The ledger
    matches EMA's check to the first 835; the second, named by no EMA check, is counted unchecked, yet it is part of the
    check EMA posted: summed with it, the check is $40 short, and that $40 is money to post on claim 31."""
    a = G.remit(s, trace="880000031", paid_on="2026-03-05",
                claims=[{"pcn": F.claim_id(31), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace="880000031", paid_on="2026-03-05",
                claims=[{"pcn": F.claim_id(32), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}])
    rows += [G.charge(F.link_no(31)), G.charge(F.link_no(32)),
             G.pay(F.link_no(31), "880000031", 60, posted=D(2026, 3, 9)),
             G.pay(F.link_no(32), "880000031", 80, posted=D(2026, 3, 9))]
    pcns += [31, 32]
    return {"a": a, "b": b}


def test_np7_one_check_split_over_two_835s_paid_the_same_day_before_the_span_is_one_check(world, monkeypatch):
    """Detection judges the two 835s as one check too (its NP2) and lists the $40 on the first one."""
    o = one_run(world, monkeypatch, split_before_the_span)
    assert world.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = '880000031'").fetchone()[0] == o["tks"]["a"]
    assert not moved(o)[0] and o["row"].get("unchecked_cents") == 8000      # the 835 no EMA check names: counted, never dropped
    listed_and_proven(world, monkeypatch, o, o["tks"]["a"], gap(31, 4000, "posted_short"))


def split_in_the_span(s, rows, pcns):
    """A guard: one check of one payer split over two 835s in the span; EMA posted only the first one's claim. The check
    is $80 short: claim 2's $80 is money to post (detection lists it on the second 835: its NP2)."""
    a = G.remit(s, trace=F.check_no(1), paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(1), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace=F.check_no(1), paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(2), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}])
    rows += [G.charge(F.link_no(1)), G.charge(F.link_no(2), status="Payment Pending"),
             G.pay(F.link_no(1), F.check_no(1), 100, posted=D(2026, 3, 24))]
    pcns += [1, 2]
    return {"a": a, "b": b}


def test_np7_guard_a_check_split_over_two_835s_is_still_summed(world, monkeypatch):
    """And detection's own item for it, on the second 835, holds the audit's line."""
    o = one_run(world, monkeypatch, split_in_the_span)
    assert not moved(o)[0], o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["b"], gap(2, 8000))


def two_payers_in_the_span(s, rows, pcns):
    """A guard: one paper number, two payers, both in the span; EMA posted only the first payer's check. The second
    payer's $70 is money to post, whatever EMA posted under the first payer's check."""
    a = G.remit(s, trace="PAPER0777", paid_on="2026-03-18", method="CHK",
                claims=[{"pcn": F.claim_id(11), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace="PAPER0777", paid_on="2026-03-26", method="CHK", payer=OTHER,
                claims=[{"pcn": F.claim_id(12), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
    rows += [G.charge(F.link_no(11)), G.charge(F.link_no(12), status="Payment Pending"),
             G.pay(F.link_no(11), "PAPER0777", 100, posted=D(2026, 3, 22))]
    pcns += [11, 12]
    return {"posted": a, "other_payer": b}


def test_np7_guard_a_number_two_payers_used_in_the_span_keeps_the_second_payers_money(world, monkeypatch):
    """Detection judges the second payer's 835 as its own payment too (its NP2) and lists the $70 on it."""
    o = one_run(world, monkeypatch, two_payers_in_the_span)
    assert not moved(o)[0], o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["other_payer"], gap(12, 7000))


def two_payers_over_posted(s, rows, pcns):
    """Two payers, one number, both in the span: EMA posted the first payer's check $70 over (on its own claim), and
    nothing of the second payer's. The over-posting is the first payer's: it never pays the second payer's $70."""
    a = G.remit(s, trace="PAPER0778", paid_on="2026-03-18", method="CHK",
                claims=[{"pcn": F.claim_id(13), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace="PAPER0778", paid_on="2026-03-18", method="CHK", payer=OTHER,
                claims=[{"pcn": F.claim_id(14), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
    rows += [G.charge(F.link_no(13)), G.charge(F.link_no(14), status="Payment Pending"),
             G.pay(F.link_no(13), "PAPER0778", 100, posted=D(2026, 3, 22)),
             G.pay(F.link_no(13), "PAPER0778", 70, posted=D(2026, 3, 23))]
    pcns += [13, 14]
    return {"posted": a, "other_payer": b}


def test_np7_an_over_posting_of_one_payers_check_never_pays_another_payers_check_of_that_number(world, monkeypatch):
    """Detection never sets the first payer's over-posting against the second payer's 835 either: it lists the $70."""
    o = one_run(world, monkeypatch, two_payers_over_posted)
    assert not moved(o)[0], o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["other_payer"], gap(14, 7000))


# The checks of one number, read straight (hand-built stores: the `kind` fixture's file store, compact store and image)
def ema_row(c, check: str, payer: str, cents: int, *, group=None, trace_key=None, pair=None, first: str = "2026-09-05") -> None:
    """One check EMA posted (ema_checks): its number, its payer as EMA names it (and the payer group the ledger gave it), the
    insurance money under it, the 835 the ledger matched it to (trace_key) or C1 paired it with (pair), and the day EMA
    first posted under it (`first`; the last posting 5 Sep 2026, or `first` when later)."""
    c.execute("""INSERT INTO ema_checks (check_no, payer, payer_group, first_posted, last_posted, trace_key, pair_trace, ins_paid)
                 VALUES (?,?,?,?,?,?,?,?)""", (check, payer, group, first, max(first, "2026-09-05"), trace_key, pair, cents))
    c.commit()


def paid_on_check(c, trace: str, n: int, dollars: float, *, on: str = "2026-09-01", payer: str = "TESTCARE HEALTH") -> str:
    """One 835 under a check number: bill n's 99213 paid `dollars`. Returns its transaction key."""
    pid = "OP001" if payer == OTHER else "TC001"
    return tk_of(c, remit(c, on, f"ZZ00T{n:04d}C001", [("99213", 150, dollars, [], "2026-08-20")], trace=trace, payer=payer,
                          payer_id=pid)[0])


def test_np7_emas_money_no_835_is_named_for_goes_to_its_own_payers_check_of_the_number(kind):
    """Two payers' 835s under one number. EMA's checks of it name no 835 (a ledger not run since): each goes to the check of
    its own payer group (the group the ledger gave it, else its payer name's), never to the other payer's."""
    c = kind.conn
    mine = paid_on_check(c, "PAPER0951", 951, 90)
    theirs = paid_on_check(c, "PAPER0951", 952, 60, payer=OTHER)
    ema_row(c, "PAPER0951", "TC PLAN OF TEST", 5000, group="Testcare Health")
    ema_row(c, "PAPER0951", "Otherplan Health", 6000)
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [mine, theirs], "2026-08-01")
    assert (of[mine], of[theirs]) == (("PAPER0951", "=testcare health"), ("PAPER0951", "=otherplan health"))
    assert {k: (v["paid"], v["posted"], v["full"]) for k, v in checks.items()} == {
        ("PAPER0951", "=testcare health"): (9000, 5000, False), ("PAPER0951", "=otherplan health"): (6000, 6000, True)}


def test_np7_emas_money_under_a_number_one_payer_used_goes_to_that_check(kind):
    """EMA's payer group for the check is not the 835's (two vocabularies), and it names no 835: the number's only check
    takes it."""
    c = kind.conn
    tk = paid_on_check(c, "PAPER0953", 953, 90)
    ema_row(c, "PAPER0953", "Blue Cross Test Plan", 9000, group="Anthem / BCBS")
    kind.reopen()
    _of, checks = sc._whole_checks(kind.conn, [tk], "2026-08-01")
    assert [(v["paid"], v["posted"], v["full"]) for v in checks.values()] == [(9000, 9000, True)]


def test_np7_an_835_before_the_span_an_ema_check_was_paired_with_stays_in_its_check(kind):
    """An 835 paid before Production's first posting that C1 paired with an EMA check under another number is named by
    EMA: it stays in its check, with the money EMA posted for it."""
    c = kind.conn
    old = paid_on_check(c, "PAPER0955", 955, 50, on="2026-07-01")
    new = paid_on_check(c, "PAPER0955", 956, 90)
    ema_row(c, "PAPER0955", "Testcare Health", 9000, trace_key=new)
    ema_row(c, "PAPER0955A", "Testcare Health", 5000, pair=old)
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [new], "2026-08-01")
    assert of[old] == of[new] and [(v["paid"], v["posted"], v["full"]) for v in checks.values()] == [(14000, 14000, True)]


def test_np7_a_payment_the_audit_judges_is_never_left_out_of_its_check(kind):
    c = kind.conn
    tk = paid_on_check(c, "PAPER0957", 957, 90, on="2026-07-01")
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [tk], "2026-08-01")
    assert of == {tk: ("PAPER0957", "=testcare health")}
    assert checks == {("PAPER0957", "=testcare health"): {"paid": 9000, "posted": 0, "short": 9000, "cap": 9000, "full": False}}


@pytest.mark.parametrize("ema_payer,want", [
    ("Testcare Health", {("PAPER0959", "*"): (15000, 6000)}),
    ("Otherplan Health", {("PAPER0959", "=testcare health"): (9000, 0)})], ids=["another_group", "guard_the_835s_own_group"])
def test_np7_emas_check_the_ledger_matched_to_an_835_of_another_group_makes_the_number_one_check(kind, ema_payer, want):
    """(Second review, Q1.) The ledger takes an 835 of the group EMA names first, so a match to an 835 of another group was
    made by date alone: whose check EMA posted cannot be told, and the number's 835s are one check with all of EMA's money
    under it (before: TESTCARE's check stayed $90 short and OTHERPLAN's read full, so a line of OTHERPLAN's EMA left short
    went to the posted-elsewhere row; $60 hidden). Guard: EMA names the group of the 835 it was matched to, and the split
    by payer holds."""
    c = kind.conn
    mine = paid_on_check(c, "PAPER0959", 959, 90)
    theirs = paid_on_check(c, "PAPER0959", 960, 60, payer=OTHER)
    ema_row(c, "PAPER0959", ema_payer, 6000, trace_key=theirs)
    kind.reopen()
    _of, checks = sc._whole_checks(kind.conn, [mine], "2026-08-01")
    assert {k: (v["paid"], v["posted"]) for k, v in checks.items()} == want


def two_payers_ema_names_neither(s, rows, pcns, *, ema_payer="Blue Cross Test Medicare Advantage"):
    """BLUE CROSS TEST paid claim 23 $100 on paper number PAPER0779 (18 Mar), and OTHERPLAN HEALTH paid claim 24 $70 under
    the same number (26 Mar). EMA posted the $100 on claim 23 under the number, naming `ema_payer`: by default the company's
    Medicare Advantage plan, a payer group neither 835 has, so the ledger gives EMA's check the newest 835 of the number
    (OTHERPLAN's). OTHERPLAN's $70 was never posted: money to post."""
    out = {"posted": G.remit(s, trace="PAPER0779", paid_on="2026-03-18", method="CHK",
                             claims=[{"pcn": F.claim_id(23), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}]),
           "other_payer": G.remit(s, trace="PAPER0779", paid_on="2026-03-26", method="CHK", payer=OTHER,
                                  claims=[{"pcn": F.claim_id(24), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])}
    rows += [G.charge(F.link_no(23), primary=ema_payer), G.charge(F.link_no(24), status="Payment Pending"),
             G.pay(F.link_no(23), "PAPER0779", 100, posted=D(2026, 3, 22), payer=ema_payer, primary=ema_payer)]
    pcns += [23, 24]
    return out


@pytest.mark.parametrize("ema_payer", ["Blue Cross Test Medicare Advantage", F.PAYERS["medicare"], F.PAYERS["bcbs"]],
                         ids=["the_companys_ma_plan", "another_group", "control_the_835s_own_group"])
def test_np7_a_number_two_payers_used_whose_ema_check_names_neither_keeps_the_money_never_posted(world, monkeypatch, ema_payer):
    """(Review.) EMA's check under the number names a payer group neither 835 has: the ledger chose between the two payers'
    835s by date alone, so whose check EMA posted cannot be told, and the number is judged as one check, as before checks
    were split by payer. OTHERPLAN's $70 stays money to post (before: EMA's $100 paid OTHERPLAN's $70 check in full, and the
    $70 went to the posted-elsewhere row, a gap no row showed). Control: EMA names BLUE CROSS TEST's own group, and the
    split by payer holds. (The ledger's match decides the reason: OTHERPLAN's 835 is the one EMA's check names, so its $70
    is posted short of it.) Detection reads what EMA posted under the number claim by claim (its NP2 and N1) and lists the
    $70 on OTHERPLAN's 835, whatever payer EMA names."""
    o = one_run(world, monkeypatch, lambda s, r, p: two_payers_ema_names_neither(s, r, p, ema_payer=ema_payer))
    reason = "check_not_posted"
    if ema_payer != F.PAYERS["bcbs"]:
        assert world.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = 'PAPER0779'").fetchone()[0] \
            == o["tks"]["other_payer"]
        reason = "posted_short"
    assert not moved(o)[0], o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["other_payer"], gap(24, 7000, reason))


def two_payers_ema_spells_the_plan_apart(s, rows, pcns, *, payer_835: str, ema_payer: str):
    """A company's Medicare Advantage plan (`payer_835`) paid claim 27 $100 on paper number PAPER0791 (18 Mar), and
    OTHERPLAN HEALTH paid claim 28 $70 under the same number (26 Mar). EMA posted the $100 on claim 27 under the number,
    naming the plan as `ema_payer`: by default the same company's plan spelt another way (one family, another payer group
    by its exact name), so no 835 of EMA's group carries the number and the ledger gives EMA's check the newest 835 of it
    (OTHERPLAN's), by date alone. OTHERPLAN's $70 was never posted: money to post."""
    out = {"posted": G.remit(s, trace="PAPER0791", paid_on="2026-03-18", method="CHK", payer=payer_835,
                             claims=[{"pcn": F.claim_id(27), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}]),
           "other_payer": G.remit(s, trace="PAPER0791", paid_on="2026-03-26", method="CHK", payer=OTHER,
                                  claims=[{"pcn": F.claim_id(28), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])}
    rows += [G.charge(F.link_no(27), primary=ema_payer), G.charge(F.link_no(28), status="Payment Pending"),
             G.pay(F.link_no(27), "PAPER0791", 100, posted=D(2026, 3, 22), payer=ema_payer, primary=ema_payer)]
    pcns += [27, 28]
    return out


@pytest.mark.parametrize("payer_835,ema_payer", [("TESTCARE HEALTH MEDICARE ADVANTAGE", "Testcare Medicare Advantage"),
                                                 ("SMALLCO HEALTH MEDICARE ADVANTAGE", "Smallco Medicare Advantage")],
                         ids=["testcare", "smallco"])
def test_np7_a_number_two_payers_used_whose_ema_check_the_ledger_gave_the_other_payer_keeps_the_money_never_posted(
        world, monkeypatch, payer_835, ema_payer):
    """(Second review, Q1.) EMA names the first payer's plan by another exact group of its family: the check names a family
    of the number, yet the ledger, finding no 835 of EMA's exact group, matched it to OTHERPLAN's 835 by date. Before,
    that match was trusted: EMA's $100 paid OTHERPLAN's $70 check in full and its $70 went to the posted-elsewhere row (and
    C4 read it over by $30 and listed nothing). Now the number is one check, and OTHERPLAN's $70 is money to post. Detection
    lists it too: it reads EMA's $100 as the first payer's, on the claim that payer alone paid (its N1)."""
    o = one_run(world, monkeypatch, lambda s, r, p: two_payers_ema_spells_the_plan_apart(s, r, p, payer_835=payer_835,
                                                                                         ema_payer=ema_payer))
    assert world.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = 'PAPER0791'").fetchone()[0] \
        == o["tks"]["other_payer"]
    assert not moved(o)[0], o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["other_payer"], gap(28, 7000, "posted_short"))


def test_np7_guard_emas_check_the_ledger_gave_its_own_groups_835_keeps_the_split_by_payer(world, monkeypatch):
    """A guard: EMA spells the plan as the 835 does, so the ledger matches its check to the plan's own 835 and the split
    by payer holds: OTHERPLAN's check is one EMA never posted, for the audit and for detection."""
    o = one_run(world, monkeypatch, lambda s, r, p: two_payers_ema_spells_the_plan_apart(
        s, r, p, payer_835="TESTCARE HEALTH MEDICARE ADVANTAGE", ema_payer="TESTCARE HEALTH MEDICARE ADVANTAGE"))
    assert world.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = 'PAPER0791'").fetchone()[0] \
        == o["tks"]["posted"]
    assert not moved(o)[0], o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["other_payer"], gap(28, 7000))


@pytest.mark.parametrize("via", ["trace_key", "pair", "number"])
def test_np7_emas_check_naming_neither_payer_of_a_number_makes_the_number_one_check(kind, via):
    """(Review.) Two payer groups' 835s carry PAPER0961, and EMA's check of it names a third group (the first payer's
    company under its Medicare Advantage plan's name). The number's 835s are judged as one check holding all of EMA's money
    under it, whichever way EMA's check reaches the number: the ledger's match (here a loose one, the number spelt with a
    dash), C1's pair under another number, or the number alone."""
    c = kind.conn
    mine = paid_on_check(c, "PAPER0961", 961, 90)
    theirs = paid_on_check(c, "PAPER0961", 962, 60, payer=OTHER)
    if via == "pair":
        ema_row(c, "PAPER0961X", "Testcare Medicare Advantage", 9000, pair=theirs)
    elif via == "trace_key":
        ema_row(c, "PAPER-0961", "Testcare Medicare Advantage", 9000, trace_key=theirs)
    else:
        ema_row(c, "PAPER0961", "Testcare Medicare Advantage", 9000)
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [mine, theirs], "2026-08-01")
    assert of == {mine: ("PAPER0961", "*"), theirs: ("PAPER0961", "*")}
    assert {k: (v["paid"], v["posted"], v["short"]) for k, v in checks.items()} == {("PAPER0961", "*"): (15000, 9000, 6000)}


def test_np7_a_number_one_payer_used_keeps_its_payer_group_whatever_group_emas_check_names(kind):
    """A guard: one payer group's 835 under the number, EMA's check naming another group (two vocabularies): the check is
    that payer's, keyed by its group, and holds EMA's money."""
    c = kind.conn
    tk = paid_on_check(c, "PAPER0963", 963, 90)
    ema_row(c, "PAPER0963", "Testcare Medicare Advantage", 9000, trace_key=tk)
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [tk], "2026-08-01")
    assert of == {tk: ("PAPER0963", "=testcare health")}
    assert [(v["paid"], v["posted"], v["full"]) for v in checks.values()] == [(9000, 9000, True)]


def reused_within_weeks(s, rows, pcns, *, on_702: float = 30, on_703: float = 0, year_before: bool = False):
    """BLUE CROSS TEST paid claim 701 $100 on paper number PAPER0881 on 5 Mar 2026, three days before Production's first
    posting (8 Mar); EMA posted it on 9 Mar, inside the span. The payer used PAPER0881 again on 1 Apr for claim 702, $70,
    of which EMA posted `on_702` on claim 702 (and `on_703` on claim 703, which no 835 paid). EMA's postings under the
    number and payer are one check of EMA's, which the ledger gives the newest 835. With `year_before`, the payer used the
    number a year before too (claim 700, $80, paid 3 Jan 2025, posted long before Production's span)."""
    out = {}
    if year_before:
        out["year_before"] = G.remit(s, trace="PAPER0881", paid_on="2025-01-03", method="CHK",
                                     claims=[{"pcn": F.claim_id(700), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)],
                                                                                     svc="2024-12-20")]}])
    out["old"] = G.remit(s, trace="PAPER0881", paid_on="2026-03-05", method="CHK",
                         claims=[{"pcn": F.claim_id(701), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    out["new"] = G.remit(s, trace="PAPER0881", paid_on="2026-04-01", method="CHK",
                         claims=[{"pcn": F.claim_id(702), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
    rows += [G.charge(F.link_no(701)), G.charge(F.link_no(702)), G.charge(F.link_no(703)),
             G.pay(F.link_no(701), "PAPER0881", 100, posted=D(2026, 3, 9)),
             G.pay(F.link_no(702), "PAPER0881", on_702, posted=D(2026, 4, 3))]
    if on_703:
        rows.append(G.pay(F.link_no(703), "PAPER0881", on_703, posted=D(2026, 4, 3)))
    pcns += [701, 702, 703]
    return out


def test_np7_an_older_payment_ema_posted_in_the_span_under_a_number_its_payer_used_again_stays_in_the_check(world, monkeypatch):
    """(Second review, R.) The 5 Mar 835 is before Production's first posting and the ledger names the newer one, yet EMA
    posted it in the span (9 Mar, more than 3 days before the newer 835 was paid): EMA's $130 under the check holds it.
    Before, the 835 was left out while its $100 of EMA's money stayed: the check read $60 over, and claim 702's $40 went
    to the posted-elsewhere row (C4 read it over too). Now it stays in the check, and the $40 is money to post. The old
    835 is still counted unchecked: no EMA check names it. Detection judges the payer's two uses of the number together too
    (its NP2) and lists the $40 on the newer 835."""
    o = one_run(world, monkeypatch, reused_within_weeks)
    r = world.s.conn.execute("SELECT trace_key, ins_paid, first_posted FROM ema_checks WHERE check_no = 'PAPER0881'").fetchall()
    assert [(tk == o["tks"]["new"], cents, first) for tk, cents, first in r] == [(True, 13000, "2026-03-09")]
    assert not moved(o)[0] and o["row"].get("unchecked_cents") == 10000, (o["row"], o["elsewhere"])
    listed_and_proven(world, monkeypatch, o, o["tks"]["new"], gap(702, 4000, "posted_short"))


def test_np7_guard_a_year_old_use_of_the_number_stays_out_of_the_check(world, monkeypatch):
    """A guard: the payer used the number a year before too, and EMA posted all of the 1 Apr payment, $40 of it on claim
    703 (a posting to move). Only the 835s EMA's 9 Mar posting can be (paid in the 45 days before it) join the check: the
    year-old one, posted long before Production's span, stays out, so the check reads posted in full and the $40 is a
    posting to move, never money to post."""
    o = one_run(world, monkeypatch, lambda s, r, p: reused_within_weeks(s, r, p, on_703=40, year_before=True))
    assert o["gaps"] == [] and o["lines"] == [] and moved(o) == (1, 4000), (o["gaps"], o["elsewhere"])
    assert o["row"].get("unchecked_cents") == 18000


@pytest.mark.parametrize("first,kept", [("2026-08-29", False), ("2026-08-28", True)], ids=["3_days_before", "4_days_before"])
def test_np7_emas_first_posting_more_than_3_days_before_the_835s_that_stay_keeps_the_older_835(kind, first, kept):
    """EMA's money for the check first posted 3 days before the 835 that stays was paid can be that payment's (C4's window
    opens 3 days before a payment): the 835 paid before Production's first posting stays out. Posted 4 days before, it is
    an older payment's: that 835 joins the check."""
    c = kind.conn
    old = paid_on_check(c, "PAPER0965", 965, 50, on="2026-07-28")
    new = paid_on_check(c, "PAPER0965", 966, 90)
    ema_row(c, "PAPER0965", "Testcare Health", 14000, trace_key=new, first=first)
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [new], "2026-08-01")
    assert (old in of) is kept
    assert [(v["paid"], v["posted"], v["full"]) for v in checks.values()] == [(14000 if kept else 9000, 14000, True)]


def test_np7_only_the_835s_emas_early_posting_can_be_join_the_check(kind):
    """Of the 835s left out, only those paid in the 45 days before EMA's early posting (C1's window for a payment and its
    posting) join the check: one paid two months before it stays out."""
    c = kind.conn
    long_ago = paid_on_check(c, "PAPER0967", 967, 30, on="2026-06-01")
    old = paid_on_check(c, "PAPER0967", 968, 50, on="2026-07-28")
    new = paid_on_check(c, "PAPER0967", 969, 90)
    ema_row(c, "PAPER0967", "Testcare Health", 14000, trace_key=new, first="2026-08-02")
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [new], "2026-08-01")
    assert old in of and long_ago not in of
    assert [(v["paid"], v["posted"], v["full"]) for v in checks.values()] == [(14000, 14000, True)]


def test_np7_guard_another_payers_early_posting_under_the_number_keeps_no_835_of_this_payer(kind):
    """A guard: the early posting under the number is another payer's check (the ledger matched it to OTHERPLAN's 835 of
    1 Aug). This payer's own EMA money was first posted after its 835 that stays, so its 835 of 28 Jul stays out and its
    check reads posted in full: never short by a payment EMA posted before Production's span."""
    c = kind.conn
    old = paid_on_check(c, "PAPER0971", 971, 50, on="2026-07-28")
    new = paid_on_check(c, "PAPER0971", 972, 90)
    theirs = paid_on_check(c, "PAPER0971", 973, 60, on="2026-08-01", payer=OTHER)
    ema_row(c, "PAPER0971", "Testcare Health", 9000, trace_key=new, first="2026-09-03")
    ema_row(c, "PAPER0971", "Otherplan Health", 6000, trace_key=theirs, first="2026-08-03")
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [new], "2026-08-01")
    assert old not in of
    assert {k: (v["paid"], v["posted"], v["full"]) for k, v in checks.items()} == {
        ("PAPER0971", "=testcare health"): (9000, 9000, True)}


# ================================================ NP12: a large check short within C4's 0.5% keeps what it is short by
def big_check(s, rows, pcns, *, on_200: float = 460, on_201: float = 500, fee: float = 0):
    """A $10,000 check of 20 claims, $500 each (bills 200 to 219, 99214). EMA posted it under its number: claim 200 at
    `on_200`, claim 201 at `on_201`, the rest in full. With `fee`, the payment's vendor kept that much of the deposit (a PLB
    CS naming no claim). A difference within max($1, 0.5%), $50 on this check, is rounding for C4 unless its claims say
    otherwise (detection's NP12: from $25 on it reads them)."""
    claims = [{"pcn": F.claim_id(200 + i), "lines": [G.ln("99214", 700, 500, [("CO", "45", 200)])]} for i in range(20)]
    tk = G.remit(s, trace="880000200", paid_on="2026-03-20", claims=claims, plb=[("CS", "PROCESSING FEE", fee)] if fee else ())
    for i in range(20):
        rows += [G.charge(F.link_no(200 + i), cpt="99214", amount=700),
                 G.pay(F.link_no(200 + i), "880000200", on_200 if i == 0 else on_201 if i == 1 else 500, cpt="99214",
                       posted=D(2026, 3, 24))]
        pcns.append(200 + i)
    return {"check": tk}


def test_np12_a_big_check_posted_40_dollars_short_keeps_the_40_dollars_to_post(world, monkeypatch):
    """EMA posted the check $40 short (0.4%), all on claim 200, and posted that $40 nowhere else: money to post, never
    'posted to other lines of the check'. It was on no list (C4 let any 0.5% pass): detection reads such a check claim by
    claim now (its NP12) and lists the $40."""
    o = one_run(world, monkeypatch, big_check)
    assert not moved(o)[0], o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["check"], gap(200, 4000, "posted_short", cpt="99214"))


def test_np12_80_cents_short_on_a_big_check_is_rounding(world, monkeypatch):
    o = one_run(world, monkeypatch, lambda s, r, p: big_check(s, r, p, on_200=499.20))
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == [] and not moved(o)[0]


def test_np12_a_check_short_by_80_cents_beside_a_posting_to_move_keeps_no_rounding_line(world, monkeypatch):
    """Claim 200 is $40.80 short, claim 201 $40 over: the check is 80 cents short, C4's rounding. The $40.80 is a posting
    to move, and no line of 80 cents is kept."""
    o = one_run(world, monkeypatch, lambda s, r, p: big_check(s, r, p, on_200=459.20, on_201=540))
    assert o["gaps"] == [] and o["lines"] == [] and moved(o) == (1, 4080)


def test_np12_only_what_ema_posted_over_on_the_checks_other_bills_moves(world, monkeypatch):
    """Claim 200 is $60 short, claim 201 $20 over: the check is $40 short. $20 of claim 200's is a posting to move (it is on
    claim 201), the other $40 is money to post, as detection lists it: never the whole $60."""
    o = one_run(world, monkeypatch, lambda s, r, p: big_check(s, r, p, on_200=440, on_201=520))
    assert moved(o) == (1, 2000), o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["check"], gap(200, 4000, "posted_short", cpt="99214"))


def test_np12_a_big_check_ema_posted_over_moves_its_short_line(world, monkeypatch):
    """Claim 200 is $40 short, claim 201 $50 over: EMA posted the check $10 over. The $40 is on claim 201: to move."""
    o = one_run(world, monkeypatch, lambda s, r, p: big_check(s, r, p, on_201=550))
    assert o["gaps"] == [] and moved(o) == (1, 4000)


def test_np12_the_payments_own_fee_explains_what_the_big_check_is_short_by(world, monkeypatch):
    """The vendor kept $40 of the deposit and EMA posted the deposit, $40 short on claim 200: C4's claim-by-claim reading
    explains it (the payment's own fee), never money to post nor a posting to move."""
    o = one_run(world, monkeypatch, lambda s, r, p: big_check(s, r, p, fee=40))
    assert o["gaps"] == [] and not moved(o)[0] and o["row"].get("explained_cents") == 4000


def unlinked_run(w: World, monkeypatch, build, bill: int) -> dict:
    """one_run, with the link EMA's postings made for `bill` marked in conflict (two EMA claims vote for it) before detection
    runs: the payment that paid it has no link the audit trusts, so C4's claim-by-claim reading is not read for it."""
    rows, pcns = [], []
    tks = build(w.s, rows, pcns)
    frame(w.s, rows, pcns)
    G.load(w.s, w.lg, w.tmp, rows, G.pairs(*sorted(set(pcns))))
    w.s.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE bill = ?", (F.claim_id(bill)[:-4],))
    w.s.conn.commit()
    G.run(w.s, today=TODAY)
    o = observe(w, TODAY, monkeypatch)
    o["tks"], o["items"] = tks, items(w)
    return o


@pytest.mark.parametrize("fee,explained", [(40, 4000), (10, None)], ids=["the_fee", "a_smaller_fee"])
def test_np12_a_fee_explains_what_a_big_check_with_no_trusted_link_is_short_by(world, monkeypatch, fee, explained):
    """(Review.) The fee case with bill 219's link in conflict: no link the audit trusts, so the check is capped at what it is
    short by, and no claim-by-claim reading sees the fee. A shortfall no larger than the payment's own fee (and $1) is the
    fee, as C4 reads it: the $40 the vendor kept never arrived, explained (before: a gap). A fee of $10 explains none of
    the $40 (C4's reading: the shortfall is not the fee), which stays money to post, and detection lists it."""
    o = unlinked_run(world, monkeypatch, lambda s, r, p: big_check(s, r, p, fee=fee), 219)
    assert not moved(o)[0] and o["row"].get("explained_cents") == explained, (o["row"], o["elsewhere"])
    if explained:
        assert o["gaps"] == [] and o["lines"] == [], (o["gaps"], o["lines"])
    else:
        listed_and_proven(world, monkeypatch, o, o["tks"]["check"], gap(200, 4000, "posted_short", cpt="99214"))


def split_with_a_fee(s, rows, pcns, *, on_250: float = 60, on_251: float = 100):
    """One check, 880000250, split over two 835s of 20 Mar: the first paid claim 250 $100, the second claim 251 $100, and
    the second's vendor kept $40 of its deposit (a PLB CS naming no claim). EMA posted claim 250 at `on_250` and claim 251
    at `on_251` under the check: by default claim 251 in full and claim 250 $40 short, which is the check's $40."""
    out = {"linked": G.remit(s, trace="880000250", paid_on="2026-03-20",
                             claims=[{"pcn": F.claim_id(250), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}]),
           "fee": G.remit(s, trace="880000250", paid_on="2026-03-20", plb=[("CS", "PROCESSING FEE", 40)],
                          claims=[{"pcn": F.claim_id(251), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])}
    rows += [G.charge(F.link_no(250)), G.charge(F.link_no(251))]
    rows += [G.pay(F.link_no(n), "880000250", dollars, posted=D(2026, 3, 24)) for n, dollars in ((250, on_250), (251, on_251))
             if dollars]
    pcns += [250, 251]
    return out


@pytest.mark.parametrize("on_250,on_251,moved_cents", [(60, 100, None), (0, 160, 6000)], ids=["posted_short", "on_the_other_claim"])
def test_np12_the_fee_of_a_payment_with_no_trusted_link_never_explains_what_a_linked_one_is_missing(world, monkeypatch, on_250,
                                                                                                     on_251, moved_cents):
    """A guard: the check's two payments, one with a link the audit trusts (claim 250's) and one without (claim 251's link is
    in conflict) that carries the vendor's $40 fee. The check is $40 short, and C4's claim-by-claim reading finds the linked
    payment missing $40 (EMA posted claim 250 $60), or all its $100 (EMA posted it on claim 251): no part of the check's
    shortfall is left for the other payment's fee, so $40 stays money to post on claim 250, never more than the check is
    short by (the rest of claim 250's $100 is on claim 251: a posting to move). Detection lists it on the linked payment:
    what EMA shows missing comes before a claim nobody can read (its NP2)."""
    o = unlinked_run(world, monkeypatch, lambda s, r, p: split_with_a_fee(s, r, p, on_250=on_250, on_251=on_251), 251)
    assert moved(o)[1] == moved_cents and not o["row"].get("explained_cents"), (o["row"], o["elsewhere"])
    listed_and_proven(world, monkeypatch, o, o["tks"]["linked"], gap(250, 4000, "posted_short"))


# ================================================ NP-L: only an item that asks someone to post the money lists or names it
SVC_L = "2026-08-20"
KEY_L = f"ZZ00T0061|{SVC_L}|99213"


def never_posted(c, *, n: int = 61, dollars: float = 250) -> str:
    """Hand-built: Production's postings run from 1 Jun to 20 Oct 2026 (a check EMA posted in full, matched to its 835),
    and a check of 2 Sep EMA never posted paid bill n's 99213 `dollars`; EMA's line for it shows nothing paid. Returns
    that check's 835 payment."""
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")
    posted = check(c, "2026-09-01", [("ZZ00T0060", SVC_L, "99212", 60)])
    ema_check(c, "CHK-T", "2026-09-05", "2026-10-20", trace_key=posted, cents=6000)
    ema_line(c, 560, svc=SVC_L, cpt="99212", bill="ZZ00T0060", ins_paid=6000, balance=0, status_class="paid")
    tk = check(c, "2026-09-02", [(f"ZZ00T{n:04d}", SVC_L, "99213", dollars)])
    ema_line(c, 500 + n, svc=SVC_L, cpt="99213", bill=f"ZZ00T{n:04d}", charges=30000, ins_charges=30000, balance=30000)
    return tk


def on_the_service(c, fid: str, **kw) -> None:
    """An item on bill 61's 99213 of another kind (a short payment's), in the state `kw` gives."""
    add_item(c, fid, **{**dict(signal="UNDERPAID", category="underpayment", actionable="review", patient_control_number="ZZ00T0061C001",
                               service_date=SVC_L, procedure_code="99213", payment_date="2026-09-02", carc=None), **kw})


def to_post(kind) -> tuple:
    """The not_posted row's figures and its gaps (key, reason, cents, the item a gap names) and how they are held."""
    a = audit(kind.conn, AFTER)
    r = a["rows"]["not_posted"]
    return ((r["listed_n"], r["listed_cents"], r["held_n"], r["held_cents"], r["gap_n"], r["gap_cents"]),
            [(g["key"], g["reason"], g["cents"], g["finding_id"]) for g in gaps(kind.conn, "not_posted")],
            [(h["held_as"], h["cents"]) for h in a["gaps_by_holding"]])


def test_np_l_an_item_of_another_kind_in_work_now_never_lists_money_to_post(kind):
    """The CAVEAT's (b): a short payment's item in Work now on the same service asks nobody to post the $250."""
    never_posted(kind.conn)
    on_the_service(kind.conn, "e" * 24, work_state="work_now", status="open")
    kind.reopen()
    figures, got, holding = to_post(kind)
    assert figures == (0, 0, 0, 0, 1, 25000), figures
    assert got == [(KEY_L, "check_not_posted", 25000, None)] and holding == [("no_item", 25000)]


@pytest.mark.parametrize("state", ["expired", "done", "cant_check"])
def test_np_l_a_gap_never_names_an_item_of_another_kind(kind, state):
    """The CAVEAT's (a): an item of another kind RemitWatch set aside by itself is no item about this money."""
    never_posted(kind.conn)
    on_the_service(kind.conn, "f" * 24, work_state=state, status="open")
    kind.reopen()
    figures, got, holding = to_post(kind)
    assert got == [(KEY_L, "check_not_posted", 25000, None)] and holding == [("no_item", 25000)], (got, holding)


@pytest.mark.parametrize("state,status,want", [("work_now", "open", "listed"), ("waiting", "in_progress", "listed"),
                                                ("expired", "open", "expired"), ("accepted", "dismissed", "held")])
def test_np_l_the_payments_own_item_holds_or_names_the_line(kind, state, status, want):
    """Detection's item for the payment (REMIT_NOT_POSTED, one per 835 payment, no code) holds the line by the payment, even
    beside an item of another kind in Work now on the service; set aside by itself, it is the item a gap names."""
    tk = never_posted(kind.conn)
    on_the_service(kind.conn, "e" * 24, work_state="work_now", status="open")
    add_item(kind.conn, "a" * 24, signal="REMIT_NOT_POSTED", category="fees", actionable="review", transaction_key=tk,
             patient_control_number="ZZ00T0061C001", service_date=SVC_L, procedure_code=None, payment_date="2026-09-02",
             shortfall_cents=25000, expected_cents=25000, carc=None, work_state=state, status=status)
    kind.reopen()
    figures, got, holding = to_post(kind)
    if want == "listed":
        assert figures == (1, 25000, 0, 0, 0, 0) and [x["finding_id"] for x in gaps(kind.conn, "not_posted", "listed")] == ["a" * 24]
    elif want == "held":
        assert figures == (0, 0, 1, 25000, 0, 0) and [x["finding_id"] for x in gaps(kind.conn, "not_posted", "held")] == ["a" * 24]
    else:
        assert got == [(KEY_L, "check_not_posted", 25000, "a" * 24)] and holding == [("expired", 25000)], (got, holding)


def test_np_l_an_item_on_the_service_that_asks_for_the_posting_lists_it(kind):
    """An item of the posting kind (REMIT_NOT_POSTED) named by the service, not by the payment, lists the line too."""
    never_posted(kind.conn)
    on_the_service(kind.conn, "b" * 24, signal="REMIT_NOT_POSTED", category="posting", work_state="work_now", status="open")
    kind.reopen()
    figures, _got, _holding = to_post(kind)
    assert figures == (1, 25000, 0, 0, 0, 0), figures


def test_np_l_a_persons_decision_on_the_service_still_holds_its_money_to_post(kind):
    """A person let the service go on an item of another kind: the decision owns the service's money (the owner's rule 2,
    as tests/test_money_review_fixes2.py's two kinds on one service hold it): held, never a gap."""
    never_posted(kind.conn)
    on_the_service(kind.conn, "d" * 24, work_state="accepted", status="dismissed")
    kind.reopen()
    figures, _got, _holding = to_post(kind)
    assert figures == (0, 0, 1, 25000, 0, 0), figures


def test_np_l_the_payments_item_in_work_now_lists_it_beside_a_decision_on_the_service(kind):
    """The payment's own item in Work now lists the line: a person's decision on another item of the service never turns it
    into money a person decided."""
    tk = never_posted(kind.conn)
    on_the_service(kind.conn, "d" * 24, work_state="accepted", status="dismissed")
    add_item(kind.conn, "a" * 24, signal="REMIT_NOT_POSTED", category="fees", actionable="review", transaction_key=tk,
             patient_control_number="ZZ00T0061C001", service_date=SVC_L, procedure_code=None, payment_date="2026-09-02",
             shortfall_cents=25000, expected_cents=25000, carc=None, work_state="work_now", status="open")
    kind.reopen()
    figures, _got, _holding = to_post(kind)
    assert figures == (1, 25000, 0, 0, 0, 0), figures


def test_np_l_other_kinds_of_money_are_still_held_by_their_services_items():
    """_line_entries is shared: a line of another kind is held by its service's items as before."""
    work = ("e" * 24, "work_now", "open", "UNDERPAID", False)
    idx = {"service": {("ZZ00T0061", SVC_L, "99213"): [work]}, "payment": {}, "bill": {}, "whole": {}, "rate": {}}
    for cat in ("denial_in_window", "short_vs_payer_rate", "unanswered_in_filing_limit", "taken_back_in_window"):
        assert sc._line_entries(idx, {"key": KEY_L, "category": cat}) == [work], cat
    assert sc._line_entries(idx, {"key": KEY_L, "category": "era_payment_not_posted", "tks": ["TX1"]}) == []


def test_np_l_a_decision_on_an_item_no_longer_raised_holds_money_to_post_only_when_about_the_posting():
    """Release 2's merge with release 1's rule for decisions on items the rules no longer raise (_live, LINE_WORKS): a
    person's decision on the service holds its money to post whatever kind of item it was made on while detection still
    raises that item (NP-L); on an item no longer raised, only when the item asked for the posting."""
    svc = ("ZZ00T0061", SVC_L, "99213")
    let_go = ("d" * 24, "accepted", "dismissed", "UNDERPAID", False)
    posting = ("c" * 24, "accepted", "dismissed", "REMIT_NOT_POSTED", False)
    base = {"payment": {}, "bill": {}, "whole": {}, "rate": {}, "matter": {let_go[0]: "rate", posting[0]: "REMIT_NOT_POSTED"}}
    line = {"key": KEY_L, "category": "era_payment_not_posted", "tks": ["TX1"]}
    assert sc._covered(sc._line_entries(dict(base, service={svc: [let_go]}), line)) == "reason"
    for ent, want in ((let_go, None), (posting, "reason")):
        idx = dict(base, service={svc: [ent]}, stale_on={ent[0]: "2026-09-10"}, answered={ent[0]: "2026-09-02"})
        assert sc._covered(sc._line_entries(idx, line)) == want, ent[3]


# ================================================ NP8 (3): a remittance that moved no money funds nothing
def c4(w: World) -> dict:
    """C4's counters of this run (meta ema:unposted) that are not zero."""
    r = w.s.conn.execute("SELECT value FROM meta WHERE key = ?", (ec.UNPOSTED_KEY,)).fetchone()
    d = json.loads(r[0]) if r else {}
    return {k: v for k, v in d.items() if type(v) is int and v}


def informational(s, rows, pcns, *, payer=OTHER, method="NON", plb=(("CS", "ADJ 0001", 10),), deposit=0, twin=True):
    """Claim 71's 99213, $90: a remittance of `payer` of 20 Mar (no EMA check names it) reports it paid, with the payer's
    adjustments `plb` (reason, reference, dollars) and the deposit `deposit` (None: the claims less the adjustments). With
    `twin`, the plan's own funded 835 of 21 Mar paid the claim too, and EMA posted that one; without, EMA's claim 71 shows
    nothing paid."""
    out = {"informational": G.remit(s, trace="ADMIN0041", paid_on="2026-03-20", payer=payer, method=method, deposit=deposit,
                                    plb=list(plb), claims=[{"pcn": F.claim_id(71), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])}
    if twin:
        out["funded"] = G.remit(s, trace="880000042", paid_on="2026-03-21",
                                claims=[{"pcn": F.claim_id(71), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])
        rows += [G.charge(F.link_no(71)), G.pay(F.link_no(71), "880000042", 90, posted=D(2026, 3, 25))]
    else:
        rows += [G.charge(F.link_no(71), status="Payment Pending")]
    pcns += [71]
    return out


def held(o: dict) -> list[tuple]:
    """The audit's lines of money to post: (key, cents, how the line is held)."""
    return [(x["key"], x["cents"], x["held_as"]) for x in o["lines"]]


@pytest.mark.parametrize("method", ["NON", "ACH"], ids=["non", "zero_deposit"])
def test_np8_3_an_informational_remittance_beside_another_payers_funded_835_is_no_money_to_post(world, monkeypatch, method):
    """Another payer's administrator reported claim 71 paid on a remittance that moved no money ('NON', or a $0 deposit),
    with a CS of $10 (no recovery), and the plan's own 835, which EMA posted, paid it: C4 counts it informational, and the
    audit counts no money to post (before: a gap no item holds)."""
    o = one_run(world, monkeypatch, lambda s, r, p: informational(s, r, p, method=method))
    got = c4(world)
    assert (got.get("informational_n"), got.get("informational_cents")) == (1, 9000), got
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == []
    assert not moved(o)[0], o["elsewhere"]          # nor money EMA posted on another line of the funded check


def test_np8_3_the_same_payers_informational_copy_is_no_money_to_post_nor_paid_twice(world, monkeypatch):
    """The copy is the same payer's: it never paid the claim a second time (no money moved), so nothing is 'paid twice'."""
    o = one_run(world, monkeypatch, lambda s, r, p: informational(s, r, p, payer="BLUE CROSS TEST"))
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == [] and not o["row"].get("paid_twice_cents"), o["row"]
    assert not moved(o)[0], o["elsewhere"]


def test_np8_3_no_funded_835_is_money_to_ask_the_payer_for_never_money_to_post(world, monkeypatch):
    """No funded 835 paid the claim: C4 asks the payer for the payment it reported (payment never arrived). No money came,
    so there is nothing to post: the audit counts no line of it, as it counts none of a remittance with no adjustment."""
    o = one_run(world, monkeypatch, lambda s, r, p: informational(s, r, p, twin=False))
    assert o["items"] == [(9000, "work_now", "payment_never_arrived")]
    assert o["gaps"] == [] and o["lines"] == []


@pytest.mark.parametrize("plb", [[("WO", "ADJ 0001", 10)], [("72", "ADJ 0001", 10)], [("CS", "ADJ 0001", 5), ("WO", "ADJ 0002", 5)]],
                         ids=["wo", "72", "cs_and_wo"])
def test_np8_3_a_recovery_the_payer_took_keeps_the_remittance_funded(world, monkeypatch, plb):
    """The payer took money back by a recovery (WO, 72: C4's OFFSET_PLB): the remittance moved its money all the same, C4
    lists it to post, and the audit counts it, listed."""
    o = one_run(world, monkeypatch, lambda s, r, p: informational(s, r, p, plb=plb))
    assert o["items"] == [(9000, "work_now", "post_payment")]
    assert held(o) == [(lk(71), 9000, "listed")] and o["gaps"] == []


@pytest.mark.parametrize("amount", [0, -10], ids=["zero", "negative"])
def test_np8_3_a_recovery_reason_that_took_no_money_leaves_the_remittance_informational(world, monkeypatch, amount):
    """A WO of $0, or one that gave money back, took nothing from a remittance that moved no money: still informational for
    the audit (C4 reads the reason alone, and may list it: no line of the audit, no gap)."""
    o = one_run(world, monkeypatch, lambda s, r, p: informational(s, r, p, plb=[("WO", "ADJ 0001", amount)]))
    assert o["gaps"] == [] and o["lines"] == []


def test_np8_3_a_negative_deposit_moved_money_and_stays_counted(world, monkeypatch):
    """The payer kept $120 by an adjustment of no recovery reason (IS), more than the claim's $90: a deposit of -$30, not
    'NON'. Money moved, as C4 reads it: the claim's $90 EMA never posted stays counted, and C4 lists it."""
    o = one_run(world, monkeypatch, lambda s, r, p: informational(s, r, p, method="ACH", deposit=None,
                                                                   plb=[("IS", "ADJ 0001", 120)], twin=False))
    assert o["items"] == [(9000, "work_now", "post_payment")]
    assert held(o) == [(lk(71), 9000, "listed")] and o["gaps"] == []


@pytest.mark.parametrize("method", ["NON", "non"])
def test_np8_3_a_non_remittance_that_reports_a_deposit_is_informational_too(world, monkeypatch, method):
    """BPR04 'NON' with the $90 the plan paid in BPR02 (read as it came, in capitals or not, as C4 reads it): no money came
    with it, whatever amount it reports."""
    o = one_run(world, monkeypatch, lambda s, r, p: informational(s, r, p, method=method, deposit=90))
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == [] and not moved(o)[0]


def test_np8_3_an_informational_reversal_never_hides_another_bills_short_posting(world, monkeypatch):
    """The administrator's remittance reports claim 72 reversed (-$50) beside claim 71 paid. It moved no money, so it takes
    nothing from bill 72 either: the plan's own check paid bill 72 $100 and EMA posted $50 of it, $50 to post."""
    def build(s, rows, pcns):
        out = informational(s, rows, pcns)
        G.remit(s, trace="ADMIN0042", paid_on="2026-03-20", payer=OTHER, method="NON", deposit=0,
                plb=[("CS", "ADJ 0002", 10)],
                claims=[{"pcn": F.claim_id(71), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]},
                        {"pcn": F.claim_id(72), "status": "22", "lines": [G.ln("99214", 400, -50, [("CO", "45", -350)])]}])
        out["short"] = G.remit(s, trace="880000072", paid_on="2026-03-22",
                               claims=[{"pcn": F.claim_id(72), "lines": [G.ln("99214", 400, 100, [("CO", "45", 300)])]}])
        rows += [G.charge(F.link_no(72), cpt="99214", amount=400),
                 G.pay(F.link_no(72), "880000072", 50, cpt="99214", posted=D(2026, 3, 26))]
        pcns += [72]
        return out
    o = one_run(world, monkeypatch, build)
    assert [(k, c) for k, c, _h in held(o)] == [(lk(72, cpt="99214"), 5000)], held(o)
    assert o["gaps"] == [] and not moved(o)[0], (o["gaps"], o["elsewhere"])


def test_np8_3_a_remittance_that_moved_no_money_ema_posted_a_check_under_stays_the_bills(world, monkeypatch):
    """EMA posted a paper check under the 'NON' remittance's own number (the money came on paper): its $90 on bill 73's
    99212 is the bill's, so EMA's $90 there never covers the $90 EMA left short on the bill's 99213."""
    def build(s, rows, pcns):
        out = {"paper": G.remit(s, trace="PAPER0073", paid_on="2026-03-20", method="NON", deposit=0,
                                claims=[{"pcn": F.claim_id(73), "lines": [G.ln("99212", 120, 90, [("CO", "45", 30)])]}]),
               "short": G.remit(s, trace="880000073", paid_on="2026-03-21",
                                claims=[{"pcn": F.claim_id(73), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])}
        rows += [G.charge(F.link_no(73), cpt="99212", amount=120), G.charge(F.link_no(73), amount=150),
                 G.pay(F.link_no(73), "PAPER0073", 90, cpt="99212", posted=D(2026, 3, 24)),
                 G.pay(F.link_no(73), "880000073", 10, posted=D(2026, 3, 24))]
        pcns += [73]
        return out
    o = one_run(world, monkeypatch, build)
    assert [(k, c) for k, c, _h in held(o)] == [(lk(73), 9000)], (held(o), o["elsewhere"], o["row"])


def test_np8_3_a_remittance_that_moved_no_money_is_no_part_of_a_check_judged_whole(world, monkeypatch):
    """The payer's own funded check 880000091 paid claim 91 $100 and claim 92 $50; EMA posted the $150 under it, all on
    claim 91 (claim 92's $50 is a posting to move). The same payer sent a 'NON' remittance under the same number reporting
    claim 93 paid $80: it moved no money, so it is no part of the check, which EMA posted in full (before: the check looked
    $80 short, and claim 92's $50 was counted money to post, a gap no item holds). Detection's only item asks the payer for
    the $80 it reported: nothing to post on the funded check."""
    def build(s, rows, pcns):
        out = {"funded": G.remit(s, trace="880000091", paid_on="2026-03-20",
                                 claims=[{"pcn": F.claim_id(91), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]},
                                         {"pcn": F.claim_id(92), "lines": [G.ln("99212", 120, 50, [("CO", "45", 70)])]}]),
               "copy": G.remit(s, trace="880000091", paid_on="2026-03-20", method="NON", deposit=0,
                               claims=[{"pcn": F.claim_id(93), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}])}
        rows += [G.charge(F.link_no(91)), G.charge(F.link_no(92), cpt="99212", amount=120),
                 G.pay(F.link_no(91), "880000091", 150, posted=D(2026, 3, 24))]
        pcns += [91, 92]
        return out
    o = one_run(world, monkeypatch, build)
    assert world.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = '880000091'").fetchone()[0] == o["tks"]["funded"]
    assert o["gaps"] == [] and o["lines"] == [] and moved(o) == (1, 5000), (o["gaps"], o["row"], o["elsewhere"])
    assert o["items"] == [(8000, "work_now", "payment_never_arrived")]


def copy_matched_first(s, rows, pcns, *, on_191: float = 150, plb=(), charge_193=False):
    """(Review.) The world above with the 'NON' remittance written first: the same payer, number and day, so the ledger's
    tie-break (the lower transaction key; live, the 835 file's hash, either way about half the time) gives EMA's check to
    the copy, not to the funded 835. EMA posted the funded check under the number, all on claim 191: $`on_191`. `plb`: the
    'NON' remittance's adjustments (reason, reference, dollars); with `charge_193`, EMA holds claim 193's charge, nothing
    paid on it."""
    out = {"copy": G.remit(s, trace="880000191", paid_on="2026-03-20", method="NON", deposit=0, plb=list(plb),
                           claims=[{"pcn": F.claim_id(193), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}]),
           "funded": G.remit(s, trace="880000191", paid_on="2026-03-20",
                             claims=[{"pcn": F.claim_id(191), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]},
                                     {"pcn": F.claim_id(192), "lines": [G.ln("99212", 120, 50, [("CO", "45", 70)])]}])}
    rows += [G.charge(F.link_no(191)), G.charge(F.link_no(192), cpt="99212", amount=120),
             G.pay(F.link_no(191), "880000191", on_191, posted=D(2026, 3, 24))]
    pcns += [191, 192]
    if charge_193:
        rows += [G.charge(F.link_no(193), status="Payment Pending")]
        pcns += [193]
    return out


def emas_check_names(w: World, check: str, payer: str = F.PAYERS["bcbs"]) -> str:
    """The 835 the ledger matched EMA's check (its number, and the payer EMA posted it under) to."""
    return w.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = ? AND payer = ?", (check, payer)).fetchone()[0]


def test_np8_3_a_copy_the_ledger_gave_emas_check_is_no_part_of_the_check_judged_whole(world, monkeypatch):
    """(Review.) The copy moved no money, and the funded 835 beside it (the same number and payer group, the same day) is the
    check EMA posted in full: claim 192's $50 is on claim 191, a posting to move (before: the copy counted as matched, so the
    check looked $80 short and the $50 was a gap no item holds). Detection asks the payer for the copy's $80, and lists
    nothing to post on the funded check either."""
    o = one_run(world, monkeypatch, copy_matched_first)
    assert emas_check_names(world, "880000191") == o["tks"]["copy"]
    assert o["gaps"] == [] and o["lines"] == [] and moved(o) == (1, 5000), (o["gaps"], o["row"], o["elsewhere"])
    assert o["items"] == [(8000, "work_now", "payment_never_arrived")]


def test_np8_3_a_check_posted_short_whose_copy_the_ledger_matched_keeps_the_money_to_post(world, monkeypatch):
    """(Review.) A guard: EMA posted only $100 of the funded check, on claim 191. The copy is no part of it, and the funded
    835 is the check EMA posted (posted short, never 'not posted'): claim 192's $50 is money to post. Detection reads the
    two remittances of the number as one check (its NP2) and lists the $50 on the funded one."""
    o = one_run(world, monkeypatch, lambda s, r, p: copy_matched_first(s, r, p, on_191=100))
    assert emas_check_names(world, "880000191") == o["tks"]["copy"]
    assert not moved(o)[0], o["elsewhere"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["funded"], gap(192, 5000, "posted_short", cpt="99212"))


def test_np8_3_a_remittance_a_recovery_took_the_money_of_is_never_a_copy(world, monkeypatch):
    """(Review.) A guard: the payer kept claim 193's $80 by a recovery (a PLB WO naming no claim): the 'NON' remittance moved
    its money all the same, so it is no copy. It is the payment EMA's check names, and EMA posted none of claim 193's $80:
    money to post, as detection lists it on that remittance (its NP2). The funded check's $150 under the number is all on
    claim 191: claim 192's $50 is a posting to move."""
    o = one_run(world, monkeypatch, lambda s, r, p: copy_matched_first(s, r, p, plb=[("WO", "RECOVERY 0193", 80)],
                                                                       charge_193=True))
    assert emas_check_names(world, "880000191") == o["tks"]["copy"]
    assert moved(o) == (1, 5000), (o["row"], o["elsewhere"])
    listed_and_proven(world, monkeypatch, o, o["tks"]["copy"], gap(193, 8000, "posted_short"))


def test_np8_3_the_same_payers_copy_of_a_payment_the_ledger_matched_is_never_paid_twice(world, monkeypatch):
    """(Review.) The payer sent a 'NON' copy of its own payment of claim 171 ($90) under the payment's number, the same day,
    and the ledger gave EMA's check to the copy. EMA posted the $90 on claim 171: nothing to post, nothing to move, and the
    claim was paid once (before: the copy's $90 beside the payment's made the row show $90 paid twice, a refund not owed)."""
    def build(s, rows, pcns):
        out = {"copy": G.remit(s, trace="880000171", paid_on="2026-03-21", method="NON", deposit=0,
                               claims=[{"pcn": F.claim_id(171), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}]),
               "funded": G.remit(s, trace="880000171", paid_on="2026-03-21",
                                 claims=[{"pcn": F.claim_id(171), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])}
        rows += [G.charge(F.link_no(171)), G.pay(F.link_no(171), "880000171", 90, posted=D(2026, 3, 25))]
        pcns += [171]
        return out
    o = one_run(world, monkeypatch, build)
    assert emas_check_names(world, "880000171") == o["tks"]["copy"]
    assert o["gaps"] == [] and o["lines"] == [] and not moved(o)[0], (o["gaps"], o["elsewhere"])
    assert not o["row"].get("paid_twice_cents"), o["row"]


def paper_beside(s, rows, pcns, *, payer=OTHER, paid_on="2026-03-20"):
    """Guards: the world of test_np8_3_a_remittance_that_moved_no_money_ema_posted_a_check_under_stays_the_bills (the 'NON'
    remittance PAPER0073 of 20 Mar reports bill 73's 99212 paid $90 and EMA posted a paper check of $90 under its number;
    check 880000073 paid the bill's 99213 $100 and EMA posted $10 of it), plus a funded payment of `payer` under PAPER0073 of
    `paid_on`, for claim 79's visit of 2 Feb ($60), which EMA posted in full under the number."""
    out = {"paper": G.remit(s, trace="PAPER0073", paid_on="2026-03-20", method="NON", deposit=0,
                            claims=[{"pcn": F.claim_id(73), "lines": [G.ln("99212", 120, 90, [("CO", "45", 30)])]}]),
           "short": G.remit(s, trace="880000073", paid_on="2026-03-21",
                            claims=[{"pcn": F.claim_id(73), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}]),
           "beside": G.remit(s, trace="PAPER0073", paid_on=paid_on, payer=payer, method="CHK",
                             claims=[{"pcn": F.claim_id(79), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)], svc="2026-02-02")]}])}
    ema_payer = F.PAYERS["commercial"] if payer == "TESTCARE HEALTH" else F.PAYERS["bcbs"]
    rows += [G.charge(F.link_no(73), cpt="99212", amount=120), G.charge(F.link_no(73), amount=150),
             G.charge(F.link_no(79), svc=D(2026, 2, 2)),
             G.pay(F.link_no(73), "PAPER0073", 90, cpt="99212", posted=D(2026, 3, 24)),
             G.pay(F.link_no(73), "880000073", 10, posted=D(2026, 3, 24)),
             G.pay(F.link_no(79), "PAPER0073", 60, svc=D(2026, 2, 2), posted=D(2026, 3, 24), payer=ema_payer, primary=ema_payer)]
    pcns += [73, 79]
    return out


@pytest.mark.parametrize("payer,paid_on", [("TESTCARE HEALTH", "2026-03-20"), ("BLUE CROSS TEST", "2026-02-10")],
                         ids=["another_payer_group", "more_than_a_month_apart"])
def test_np8_3_a_remittance_that_moved_no_money_is_a_copy_only_beside_its_own_payers_check_of_that_time(world, monkeypatch,
                                                                                                          payer, paid_on):
    """(Review.) A guard: a funded payment under the 'NON' remittance's number makes it a copy only when it is the same payer
    group's and paid within a month of it. Another payer group's payment under the number (a number two payers used), or
    the same payer's 38 days before it (a number used again), leaves the paper check EMA posted under it the bill's: its
    $90 on bill 73's 99212 never covers the $90 EMA left short on the 99213."""
    o = one_run(world, monkeypatch, lambda s, r, p: paper_beside(s, r, p, payer=payer, paid_on=paid_on))
    assert emas_check_names(world, "PAPER0073") == o["tks"]["paper"]
    assert [(k, c) for k, c, _h in held(o)] == [(lk(73), 9000)], (held(o), o["elsewhere"], o["row"])


# ================================================ NP8 (4): a takeback named by the payer's own claim number
def recouped(s, rows, pcns, *, ref="PAYERICN81001", dollars=100, lined=False, paid_by="BLUE CROSS TEST", twin_icn=None,
             icn="PAYERICN81001"):
    """Check A (12 Mar, `paid_by`) paid claim 81's 99213 $100 under the payer's claim number `icn` (PAYERICN81001), and EMA
    never posted it; check B (30 Mar, BLUE CROSS TEST) paid claim 82's 99214 $300, which EMA posted, and took back `dollars`
    by a PLB WO whose reference is `ref`. With `lined`, EMA has bill 81's charge (payment pending; the A/R pairs it);
    without, EMA has no line for bill 81. With `twin_icn`, check C (15 Mar, BLUE CROSS TEST) paid claim `twin_icn[0]`'s 99212
    $50 under the payer's claim number `twin_icn[1]`, and EMA never posted that either."""
    out = {"paid": G.remit(s, trace="880000081", paid_on="2026-03-12", payer=paid_by,
                           claims=[{"pcn": F.claim_id(81), "icn": icn, "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}]),
           "recouped_on": G.remit(s, trace="880000082", paid_on="2026-03-30", plb=[("WO", ref, dollars)],
                                  claims=[{"pcn": F.claim_id(82), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])}
    rows += [G.charge(F.link_no(82), cpt="99214", amount=400),
             G.pay(F.link_no(82), "880000082", 300, cpt="99214", posted=D(2026, 4, 2))]
    pcns += [82]
    if lined:
        rows += [G.charge(F.link_no(81), status="Payment Pending")]
        pcns += [81]
    if twin_icn:
        pcn, icn = twin_icn
        out["other"] = G.remit(s, trace="880000083", paid_on="2026-03-15",
                               claims=[{"pcn": pcn, "icn": icn, "lines": [G.ln("99212", 120, 50, [("CO", "45", 70)])]}])
    return out


def to_post_of(o: dict, n: int) -> list[tuple]:
    """The audit's lines of money to post on bill n: (key, cents)."""
    return [(k, c) for k, c, _h in held(o) if k.startswith(F.claim_id(n)[:-4] + "|")]


@pytest.mark.parametrize("lined", [False, True], ids=["no_ema_lines", "linked"])
def test_np8_4_a_takeback_named_by_the_payers_claim_number_takes_the_payment_back(world, monkeypatch, lined):
    """Check B took claim 81's $100 back naming the payer's claim number, not the claim id: there is nothing to post (C4
    accounts for it), on a bill EMA has no line for too (before: a gap of $100 no item holds)."""
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, lined=lined))
    assert c4(world).get("accounted_cents") == 10000, c4(world)
    assert o["items"] == [] and o["gaps"] == [] and to_post_of(o, 81) == [], (held(o), o["gaps"])


@pytest.mark.parametrize("ref", ["RECOUP PAYERICN81001 0326", "payericn81001"], ids=["a_word", "lower_case"])
def test_np8_4_the_payers_claim_number_inside_the_reference_or_in_lower_case_names_the_claim(world, monkeypatch, ref):
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, ref=ref))
    assert o["gaps"] == [] and to_post_of(o, 81) == [], (held(o), o["gaps"])


def test_np8_4_a_takeback_named_by_the_claim_id_on_a_bill_with_no_ema_lines_takes_the_payment_back(world, monkeypatch):
    """The claim id itself named the takeback: before, a bill EMA has no line for kept the whole $100 to post."""
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, ref=F.claim_id(81)))
    assert o["gaps"] == [] and to_post_of(o, 81) == [], (held(o), o["gaps"])


@pytest.mark.parametrize("dollars,left", [(40, 6000), (150, 0)], ids=["part", "more_than_paid"])
def test_np8_4_a_takeback_of_part_of_the_payment_leaves_the_rest_to_post(world, monkeypatch, dollars, left):
    """$40 taken back of the $100: $60 is still to post. $150 taken back: nothing, never less than nothing."""
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, dollars=dollars))
    assert to_post_of(o, 81) == ([(lk(81), left)] if left else []), held(o)


def test_np8_4_a_reference_that_names_no_claim_on_file_leaves_the_money_to_post(world, monkeypatch):
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, ref="PAYERICN99999"))
    assert to_post_of(o, 81) == [(lk(81), 10000)], held(o)


@pytest.mark.parametrize("ref", ["PAYERICN81001", "RECOUP PAYERICN81001 0326"], ids=["whole", "a_word"])
def test_np8_4_a_payers_claim_number_two_bills_carry_names_neither(world, monkeypatch, ref):
    """Bill 83's claim carries the same payer's claim number: the takeback names no one claim, whether the reference is the
    number or holds it as a word, so it takes from neither (the $100 stays to post, and bill 83's $50)."""
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, ref=ref, twin_icn=(F.claim_id(83), "PAYERICN81001")))
    assert to_post_of(o, 81) == [(lk(81), 10000)] and to_post_of(o, 83) == [(lk(83, cpt="99212"), 5000)], held(o)


def test_np8_4_two_words_that_name_two_claims_name_neither(world, monkeypatch):
    """The reference holds claim 81's number and bill 83's: it names no one claim, so it takes from neither."""
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, ref="RECOUP PAYERICN81001 PAYERICN83001",
                                                             twin_icn=(F.claim_id(83), "PAYERICN83001")))
    assert to_post_of(o, 81) == [(lk(81), 10000)] and to_post_of(o, 83) == [(lk(83, cpt="99212"), 5000)], held(o)


def test_np8_4_the_payers_claim_number_on_the_claim_in_lower_case_is_named_in_capitals(world, monkeypatch):
    """The payer sent its claim number in lower case on the claim and in capitals on the takeback: the same number."""
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, icn="PayerIcn81001", ref="PAYERICN81001"))
    assert o["gaps"] == [] and to_post_of(o, 81) == [], (held(o), o["gaps"])


def test_np8_4_a_claim_number_on_two_claims_of_one_bill_names_no_one_claim(world, monkeypatch):
    """A second claim of bill 81 carries the same number: the reference names no one claim, so it takes nothing."""
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, twin_icn=(F.claim_id(81, 2), "PAYERICN81001")))
    assert to_post_of(o, 81) == [(lk(81, cpt="99212"), 5000), (lk(81), 10000)], held(o)


def test_np8_4_a_reference_with_claim_ids_of_two_bills_names_no_claim_by_a_number_beside_them(world, monkeypatch):
    """The reference holds two claim ids of two bills and claim 81's number: it names no one claim (a number is read only
    from a reference that holds no claim id), so the $100 stays to post."""
    ref = f"{F.claim_id(91)} {F.claim_id(92)} PAYERICN81001"
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, ref=ref))
    assert to_post_of(o, 81) == [(lk(81), 10000)], held(o)


def test_np8_4_another_payers_claim_number_names_none_of_this_payers_claims(world, monkeypatch):
    """Check A was OTHERPLAN HEALTH's: BLUE CROSS TEST's takeback names a number of its own, never the other payer's claim."""
    o = one_run(world, monkeypatch, lambda s, r, p: recouped(s, r, p, paid_by=OTHER))
    assert to_post_of(o, 81) == [(lk(81), 10000)], held(o)


@pytest.mark.parametrize("dollars,left", [(50, 10000), (120, 3000)], ids=["what_the_posted_check_paid", "more"])
def test_np8_4_on_a_bill_with_no_ema_lines_a_takeback_takes_what_a_posted_check_paid_first(world, monkeypatch, dollars, left):
    """Bill 84 (no EMA line): check D, which EMA posted (on bill 85), paid claim 84-1 $50; check E, never posted, paid claim
    84-2's 99213 $100. A WO naming claim 84-1 took `dollars` back: it takes the posted check's $50 first, as the comparison
    of a bill EMA has lines for does, and only the rest of it from the $100 to post."""
    def build(s, rows, pcns):
        out = {"posted": G.remit(s, trace="880000084", paid_on="2026-03-12",
                                 claims=[{"pcn": F.claim_id(84), "lines": [G.ln("99212", 120, 50, [("CO", "45", 70)])]},
                                         {"pcn": F.claim_id(85), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}]),
               "never": G.remit(s, trace="880000086", paid_on="2026-03-14",
                                claims=[{"pcn": F.claim_id(84, 2), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}]),
               "took": G.remit(s, trace="880000087", paid_on="2026-03-30", plb=[("WO", F.claim_id(84), dollars)],
                               claims=[{"pcn": F.claim_id(87), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])}
        rows += [G.charge(F.link_no(85)), G.pay(F.link_no(85), "880000084", 70, posted=D(2026, 3, 16)),
                 G.charge(F.link_no(87), cpt="99214", amount=400),
                 G.pay(F.link_no(87), "880000087", 300, cpt="99214", posted=D(2026, 4, 2))]
        pcns += [85, 87]
        return out
    o = one_run(world, monkeypatch, build)
    assert to_post_of(o, 84) == [(lk(84), left)], (held(o), o["row"])
    assert o["row"].get("nolines_cents") == 5000, o["row"]


def test_np8_4_on_a_bill_with_no_ema_lines_a_takeback_leaves_the_largest_service_to_post_first(world, monkeypatch):
    """Bill 88 (no EMA line): a check EMA never posted paid its 99213 $100 and its 99212 $50; a WO naming the claim took
    $60 back. $90 is left to post, placed on the largest service first, as the comparison of a bill EMA has lines for
    places it: the 99213 keeps $90, the 99212 nothing."""
    def build(s, rows, pcns):
        out = {"paid": G.remit(s, trace="880000088", paid_on="2026-03-12",
                               claims=[{"pcn": F.claim_id(88), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)]),
                                                                         G.ln("99212", 120, 50, [("CO", "45", 70)])]}]),
               "took": G.remit(s, trace="880000089", paid_on="2026-03-30", plb=[("WO", F.claim_id(88), 60)],
                               claims=[{"pcn": F.claim_id(89), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])}
        rows += [G.charge(F.link_no(89), cpt="99214", amount=400),
                 G.pay(F.link_no(89), "880000089", 300, cpt="99214", posted=D(2026, 4, 2))]
        pcns += [89]
        return out
    o = one_run(world, monkeypatch, build)
    assert to_post_of(o, 88) == [(lk(88), 9000)], (held(o), o["row"])


def approved_again(s, rows, pcns, *, lined=True):
    """Claim 91's 99213, paid $100 on check 880000091 and then reversed on 880000092, which carried the balance forward and answered the
    claim again with nothing. The $100 was withheld from check 880000093, and the payer approved the claim again on 880000094, a
    remittance of $0 that holds the new payment back (J1). With `lined`, EMA has bill 91's charge, and posted the payment and its
    reversal; without, EMA has no line for bill 91."""
    c = F.claim_id(91)
    paid = [G.ln("99213", 150, 100, [("CO", "45", 50)])]
    back = [G.ln("99213", -150, -100, [("CO", "45", -50)])]
    none = lambda sign: [G.ln("99213", sign * 150, 0, [("CO", "97", sign * 150)])]      # noqa: E731
    G.remit(s, trace="880000091", paid_on="2026-03-12", claims=[{"pcn": c, "icn": "PAYERICN91001", "lines": paid}])
    G.remit(s, trace="880000092", paid_on="2026-03-16", plb=[("FB", f"PAYERICN91002 {c}", -100)],
            claims=[{"pcn": c, "icn": "PAYERICN91001", "status": "22", "lines": back}, {"pcn": c, "icn": "PAYERICN91002", "lines": none(1)}])
    G.remit(s, trace="880000093", paid_on="2026-03-20", plb=[("WO", f"PAYERICN91002 {c}", 100)],
            claims=[{"pcn": F.claim_id(92), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    G.remit(s, trace="880000094", paid_on="2026-03-24", plb=[("J1", f"PAYERICN91002 {c}", 100)],
            claims=[{"pcn": c, "icn": "PAYERICN91002", "status": "22", "lines": none(-1)}, {"pcn": c, "icn": "PAYERICN91003", "lines": paid}])
    a = F.link_no(91)
    rows += [G.charge(F.link_no(92), cpt="99214", amount=400), G.pay(F.link_no(92), "880000093", 300, cpt="99214", posted=D(2026, 3, 24))]
    rows += [G.charge(a, status="Payment Pending"), G.pay(a, "880000091", 100, posted=D(2026, 3, 16)),
             G.pay(a, "880000092", -100, posted=D(2026, 3, 18))] if lined else []
    pcns += [91, 92] if lined else [92]


@pytest.mark.parametrize("lined", [False, True], ids=["no_ema_lines", "linked"])
def test_a_payment_held_back_beside_a_new_approval_is_no_money_to_post(world, monkeypatch, lined):
    """The claim's remittances add up to $100 and EMA holds nothing of it: the payer holds that $100, so there is nothing to post. The
    balance of the first reversal is in the entries' own net (FB), so it is never taken off a second time."""
    o = one_run(world, monkeypatch, lambda s, r, p: approved_again(s, r, p, lined=lined))
    assert o["gaps"] == [] and to_post_of(o, 91) == [], (held(o), o["row"])


@pytest.mark.parametrize("net,reversed_,forward,left", [
    (0, 100, 100, 0), (100, 100, 0, 0), (100, 100, 100, 100), (100, 0, 0, 100), (30, 100, 100, 30), (150, 100, 0, 50), (-20, 100, 100, -20)],
    ids=["carried_and_taken", "carried_under_another_number", "held_back_after_a_new_approval", "taken_alone", "a_part_held", "beyond_the_reversal",
         "sent_back"])
def test_what_the_entries_take_beyond_the_claims_own_reversals(net, reversed_, forward, left):
    assert sc._plb_beyond(net, reversed_, forward) == left


# ================================================ a check short for one claim says nothing of another claim it paid
OTHER_EMA = "Otherplan Health"


def short_for_an_old_claim(s, rows, pcns, *, on_41=30, on_42=0, old="2025-12-31"):
    """Claim 41's 99213 ($150). Its first payer paid it $100 on check 880000141, which paid claim 42 $80 too; EMA posted that
    check in full, $40 of claim 41's money on claim 42. Its second payer paid it $30 on check 880000241, which paid claim 43
    $90 too, a service of `old`: by default of the year before, which Production's box does not cover, and EMA has no line
    for bill 43. EMA posted `on_41` dollars of the second check on claim 41 and `on_42` on claim 42."""
    first = G.remit(s, trace="880000141", paid_on="2026-03-18", claims=[
        {"pcn": F.claim_id(41), "lines": [G.ln("99213", 150, 100, [("CO", "45", 20), ("PR", "2", 30)])]},
        {"pcn": F.claim_id(42), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}])
    second = G.remit(s, trace="880000241", paid_on="2026-03-25", payer=OTHER, claims=[
        {"pcn": F.claim_id(41), "status": "2", "lines": [G.ln("99213", 150, 30, [("OA", "23", 120)])]},
        {"pcn": F.claim_id(43), "status": "2", "lines": [G.ln("99213", 150, 90, [("OA", "23", 60)], svc=old)]}])
    rows += [G.charge(F.link_no(41), secondary=OTHER_EMA), G.charge(F.link_no(42)),
             G.pay(F.link_no(41), "880000141", 60, posted=D(2026, 3, 21), secondary=OTHER_EMA),
             G.pay(F.link_no(42), "880000141", 120, posted=D(2026, 3, 21))]
    for link, dollars in ((41, on_41), (42, on_42)):
        if dollars:
            rows += [G.pay(F.link_no(link), "880000241", dollars, posted=D(2026, 3, 28), payer=OTHER_EMA, secondary=OTHER_EMA)]
    pcns += [41, 42]
    return {"first": first, "second": second}


def test_a_check_short_for_a_claim_the_report_cannot_show_leaves_nothing_to_post_on_a_claim_it_was_posted_on(world, monkeypatch):
    """EMA holds the second payer's $30 on claim 41 under its check, which is $90 short for claim 43 alone, a service the
    report cannot show. What claim 41 lacks is $40 of the first payer's check, which EMA posted in full: a posting to move,
    never money to post. (Before: $30 of it was a gap, charged to the second payer's check for being short.)"""
    o = one_run(world, monkeypatch, short_for_an_old_claim)
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == [], (o["items"], o["lines"])
    assert moved(o) == (1, 4000), (o["elsewhere"], o["row"])


def test_a_claim_ema_has_no_claim_for_is_listed_and_the_claim_beside_it_stays_a_posting_to_move(world, monkeypatch):
    """The same, claim 43 a service of 2 Mar the report covers: detection lists the $90 no EMA claim shows. Claim 41's $40
    is no part of that item's money, and never one of its lines."""
    o = one_run(world, monkeypatch, lambda s, r, p: short_for_an_old_claim(s, r, p, old="2026-03-02"))
    assert o["items"] == [(9000, "work_now", "post_payment")], o["items"]
    assert o["gaps"] == [] and [x["key"] for x in o["lines"] if x["key"] == lk(41)] == [], o["lines"]
    assert moved(o) == (1, 4000), (o["elsewhere"], o["row"])


def test_guard_what_the_second_check_left_out_of_a_claim_stays_money_to_post(world, monkeypatch):
    """The same, but EMA posted $5 of the second check on claim 42 and nothing of it on claim 41: the check lacks claim 41's
    money too, beside what the report cannot show. Of claim 41's $70, $25 is money to post and the rest a posting to move."""
    o = one_run(world, monkeypatch, lambda s, r, p: short_for_an_old_claim(s, r, p, on_41=0, on_42=5))
    listed_and_proven(world, monkeypatch, o, o["tks"]["second"], gap(41, 2500, "posted_short"))
    assert moved(o) == (1, 4500), (o["elsewhere"], o["row"])


def test_what_the_second_check_put_on_another_claim_is_a_posting_to_move(world, monkeypatch):
    """The same, but EMA posted all $30 of claim 41's money from the second check on claim 42: the check is short for claim
    43 alone. All $70 claim 41 lacks sits on claim 42."""
    o = one_run(world, monkeypatch, lambda s, r, p: short_for_an_old_claim(s, r, p, on_41=0, on_42=30))
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == [], (o["items"], o["lines"])
    assert moved(o) == (1, 7000), (o["elsewhere"], o["row"])


def under_no_number(s, rows, pcns, *, check=None, dollars=30, posted=D(2026, 3, 26), status="2"):
    """Claim 44's second payer paid it $30 on check 880000244; EMA holds `dollars` of that payer's on the claim, posted
    `posted` under `check` (no number by default)."""
    first = G.remit(s, trace="880000144", paid_on="2026-03-18", claims=[
        {"pcn": F.claim_id(44), "lines": [G.ln("99213", 150, 100, [("CO", "45", 20), ("PR", "2", 30)])]}])
    second = G.remit(s, trace="880000244", paid_on="2026-03-25", payer=OTHER, claims=[
        {"pcn": F.claim_id(44), "status": status, "lines": [G.ln("99213", 150, 30, [("OA", "23", 120)])]}])
    rows += [G.charge(F.link_no(44), secondary="Sample Commercial"),
             G.pay(F.link_no(44), "880000144", 100, posted=D(2026, 3, 21), secondary="Sample Commercial")]
    if dollars:
        rows += [G.pay(F.link_no(44), check, dollars, posted=posted, payer="Sample Commercial", secondary="Sample Commercial")]
    pcns += [44]
    return {"first": first, "second": second}


@pytest.mark.parametrize("check,status", [(None, "2"), ("PAPER0244", "1")], ids=["no_number", "a_number_the_835_says_paid_first"])
def test_a_payment_ema_posted_under_no_number_or_another_is_explained_as_detection_reads_it(world, monkeypatch, check, status):
    """EMA posted the second payer's $30 on the claim the day after it was paid, by its own name for the payer and under no
    check number (or under one no 835 carries, while the 835 says the payer paid first). Detection finds every claim of the
    payment posted for its amount and lists nothing; the audit counts the $30 as explained. (Before: a gap of $30.)"""
    o = one_run(world, monkeypatch, lambda s, r, p: under_no_number(s, r, p, check=check, status=status))
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == [], (o["items"], o["lines"])
    assert (o["row"].get("explained_cents") or 0) == 3000, o["row"]


@pytest.mark.parametrize("dollars,posted", [(0, None), (30, D(2026, 3, 10)), (12, D(2026, 3, 26))],
                         ids=["nothing_posted", "posted_two_weeks_before", "another_amount"])
def test_guard_a_payment_ema_posted_nowhere_stays_money_to_post(world, monkeypatch, dollars, posted):
    """EMA holds nothing of that payer's on the claim, or a posting made two weeks before the payment, or one of another
    amount: the $30 is money to post, detection's item and the audit's line alike."""
    o = one_run(world, monkeypatch, lambda s, r, p: under_no_number(s, r, p, dollars=dollars, posted=posted))
    listed_and_proven(world, monkeypatch, o, o["tks"]["second"], gap(44, 3000))


# ================================================ NP6b: a service Production's box does not cover cannot be checked
def unchecked(o: dict) -> tuple:
    return o["row"].get("unchecked_n"), o["row"].get("unchecked_cents")


def outside_the_box(s, rows, pcns, *, svc="2026-02-15", paid_on="2026-03-20", claim_paid=None, inside=False):
    """A check EMA never posted (paid `paid_on`) paid claim 25's 99213 $85, a service of `svc`; Production's service box runs
    from 2 Mar to 20 Mar 2026 (the frame's charges), and EMA has no line for bill 25. With `claim_paid`, the claim was paid
    that much in all, its line $85 and the rest at the claim's level. With `inside`, the same check paid claim 27's 99213
    $70 too, a service of 2 Mar, whose charge EMA holds with nothing paid on it."""
    claims = [{"pcn": F.claim_id(25), "lines": [G.ln("99213", 150, 85, [("CO", "45", 65)], svc=svc)]}]
    if claim_paid is not None:
        claims[0]["paid"] = claim_paid
    if inside:
        claims.append({"pcn": F.claim_id(27), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]})
        rows += [G.charge(F.link_no(27), status="Payment Pending")]
        pcns += [27]
    return {"pay": G.remit(s, trace="880000025", paid_on=paid_on, claims=claims)}


@pytest.mark.parametrize("svc,paid_on", [("2026-02-15", "2026-03-20"), ("2025-12-31", "2026-03-20"), ("2026-03-25", "2026-04-01")],
                         ids=["before_the_box", "the_year_before", "after_the_box"])
def test_np6b_a_service_productions_box_does_not_cover_is_counted_unchecked(world, monkeypatch, svc, paid_on):
    """The report cannot show EMA's lines for a service before (or after) its box: C4 stays silent, and the audit counts the
    $85 as a payment it could not check, never money on the table (before: a gap no item holds)."""
    o = one_run(world, monkeypatch, lambda s, r, p: outside_the_box(s, r, p, svc=svc, paid_on=paid_on))
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == [], (o["lines"], o["gaps"])
    assert unchecked(o) == (1, 8500), o["row"]


def test_np6b_two_claims_of_one_payment_outside_the_box_are_one_payment_unchecked(world, monkeypatch):
    """Claims 25 and 28 of one check, both of services before the box: one payment, $85 and $40, could not be checked."""
    def build(s, rows, pcns):
        return {"pay": G.remit(s, trace="880000025", paid_on="2026-03-20",
                               claims=[{"pcn": F.claim_id(25), "lines": [G.ln("99213", 150, 85, [("CO", "45", 65)], svc="2026-02-15")]},
                                       {"pcn": F.claim_id(28), "lines": [G.ln("99212", 120, 40, [("CO", "45", 80)], svc="2026-02-16")]}])}
    o = one_run(world, monkeypatch, build)
    assert o["gaps"] == [] and o["lines"] == [] and unchecked(o) == (1, 12500), (o["lines"], o["row"])


def test_np6b_a_claims_statement_dates_decide_as_c4_reads_them(world, monkeypatch):
    """Claim 29's line is of 2 Mar (inside the box), but the claim's statement starts on 15 Feb, before it: C4 reads the
    claim's statement dates first, so the report cannot show it, and neither can the audit."""
    def build(s, rows, pcns):
        tk = G.remit(s, trace="880000029", paid_on="2026-03-20",
                     claims=[{"pcn": F.claim_id(29), "lines": [G.ln("99213", 150, 85, [("CO", "45", 65)])]}])
        s.conn.execute("UPDATE claims SET statement_from = '2026-02-15' WHERE transaction_key = ?", (tk,))
        s.conn.commit()
        rows += [G.charge(F.link_no(29), status="Payment Pending")]
        pcns += [29]
        return {"pay": tk}
    o = one_run(world, monkeypatch, build)
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == [] and unchecked(o) == (1, 8500), (o["lines"], o["row"])


def test_np6b_a_takeback_outside_the_box_is_never_counted_as_money_unchecked(world, monkeypatch):
    """The check EMA never posted took claim 25's $85 back (a reversal of a service before the box) and paid claim 27 (2 Mar)
    $100: no dollars below zero are counted as a payment that could not be checked, and bill 25 has no line."""
    def build(s, rows, pcns):
        out = {"pay": G.remit(s, trace="880000025", paid_on="2026-03-20",
                              claims=[{"pcn": F.claim_id(25), "status": "22",
                                       "lines": [G.ln("99213", -150, -85, [("CO", "45", -65)], svc="2026-02-15")]},
                                      {"pcn": F.claim_id(27), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])}
        rows += [G.charge(F.link_no(27), status="Payment Pending")]
        pcns += [27]
        return out
    o = one_run(world, monkeypatch, build)
    assert not unchecked(o)[0] and not to_post_of(o, 25), (o["row"], held(o))


def test_np6b_money_the_claim_was_paid_above_its_line_is_counted_unchecked_too(world, monkeypatch):
    """The claim was paid $90, $85 on its line and $5 at the claim's level (interest): all of it is unchecked, never a line
    under no code."""
    o = one_run(world, monkeypatch, lambda s, r, p: outside_the_box(s, r, p, claim_paid=90))
    assert o["gaps"] == [] and o["lines"] == [] and unchecked(o) == (1, 9000), (o["lines"], o["row"])


def test_np6b_a_claim_inside_the_box_beside_one_outside_it_stays_money_to_post(world, monkeypatch):
    """One check paid both: claim 27 (2 Mar, inside the box) is money to post; claim 25 (15 Feb) cannot be checked. Detection
    judges the check on the claims Production covers too (its NP6: it dropped the whole payment before) and lists the $70."""
    o = one_run(world, monkeypatch, lambda s, r, p: outside_the_box(s, r, p, inside=True))
    assert unchecked(o) == (1, 8500), o["row"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["pay"], gap(27, 7000))


def test_np6b_guard_a_covered_claim_of_a_payment_c4_drops_stays_a_line(world, monkeypatch):
    """The NP6 world: a claim of 2024 service (outside the box, and before 2025: no line of the audit) beside claim 52 (2 Mar,
    inside the box). Claim 52 stays money to post; the 2024 service adds nothing to the unchecked figure. C4 dropped such a
    payment whole; it judges it on claim 52 now (its NP6) and lists the $70."""
    def build(s, rows, pcns):
        out = {"pay": G.remit(s, trace="880000021", paid_on="2026-03-20",
                              claims=[{"pcn": F.claim_id(51), "lines": [G.ln("11102", 200, 80, [("CO", "45", 120)], svc="2024-12-18")]},
                                      {"pcn": F.claim_id(52), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])}
        rows += [G.charge(F.link_no(52), status="Payment Pending")]
        pcns += [52]
        return out
    o = one_run(world, monkeypatch, build)
    assert not unchecked(o)[0], o["row"]
    listed_and_proven(world, monkeypatch, o, o["tks"]["pay"], gap(52, 7000))


def test_np6b_a_posted_date_box_covers_the_payment_whatever_its_service_date(world, monkeypatch):
    """Beside the frame's file (by service date), a second Production file filtered by posted date (10 Mar to 30 Apr; its
    first posting more than 45 days after its first service) holds every posting of those days: the $85 paid on 20 Mar for
    a service before the first file's box is checked, and EMA never posted it (C4 lists it)."""
    w = world
    rows, pcns = [], []
    outside_the_box(w.s, rows, pcns)
    frame(w.s, rows, pcns)
    G.load(w.s, w.lg, w.tmp, rows, G.pairs(*sorted(set(pcns))))
    G.load(w.s, w.lg, w.tmp, [G.charge(F.link_no(26), svc=D(2025, 11, 3), posted=D(2026, 3, 10)),
                              G.charge(F.link_no(36), svc=D(2025, 12, 3), posted=D(2026, 4, 30))])
    G.run(w.s, today=TODAY)
    o = observe(w, TODAY, monkeypatch)
    from remitwatch import ema_reports as er
    assert sorted(b["scope"] for b in er.coverage(w.s.conn)["production"]) == ["posted", "service"]
    assert held(o) == [(lk(25, svc="2026-02-15"), 8500, "listed")] and not unchecked(o)[0], (held(o), o["row"])


def test_np6b_a_box_reported_too_soon_after_the_payment_cannot_show_it(world, monkeypatch):
    """Two Production files: one of 2025 services (2 Jun to 30 Jun, as of 30 Jun 2025) and the frame's of 2026. A check of
    20 Mar 2026 EMA never posted paid a service of 10 Jun 2025: the 2025 file's box holds that day, but it was reported long
    before EMA could have posted the check (C4 asks for an as-of at least 21 days after the payment): unchecked."""
    w = world
    rows, pcns = [], []
    G.remit(w.s, trace="880000040", paid_on="2025-06-20",
            claims=[{"pcn": F.claim_id(40), "lines": [G.ln("99212", 90, 50, [("CO", "45", 40)], svc="2025-06-02")]}])
    old = [G.charge(F.link_no(40), cpt="99212", amount=90, svc=D(2025, 6, 2)),
           G.pay(F.link_no(40), "880000040", 50, cpt="99212", svc=D(2025, 6, 2), posted=D(2025, 6, 30)),
           G.charge(F.link_no(42), cpt="99212", amount=90, svc=D(2025, 6, 30))]
    G.load(w.s, w.lg, w.tmp, old, G.pairs(40))
    G.remit(w.s, trace="880000041", paid_on="2026-03-20",
            claims=[{"pcn": F.claim_id(41), "lines": [G.ln("99213", 150, 85, [("CO", "45", 65)], svc="2025-06-10")]}])
    frame(w.s, rows, pcns)
    G.load(w.s, w.lg, w.tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(w.s, today=TODAY)
    o = observe(w, TODAY, monkeypatch)
    from remitwatch import ema_reports as er
    assert sorted((b["svc_lo"], b["svc_hi"], b["as_of"]) for b in er.coverage(w.s.conn)["production"]) == [
        ("2025-06-02", "2025-06-30", "2025-06-30"), ("2026-03-02", "2026-03-20", "2026-05-01")]
    assert o["gaps"] == [] and o["lines"] == [] and unchecked(o) == (1, 8500), (o["lines"], o["row"])


# ================================================ NP11 (P4 done): the payer's own recovery on a bill with no trusted link
def own_recovery(s, rows, pcns, *, plb=20.0, added=20.0, paired=False, ema_lines=True):
    """Check 880000071 (20 Mar) paid claim 101's 99213 $110: CO-45 $60, and a CO-45 of -$`added` (money the payer added to
    the line), and kept back $`plb` of the deposit by a PLB WO naming no claim (C4's P4 when the two match). EMA holds bill
    101's charge (unless `ema_lines` is False); with `paired`, the A/R pairs claim 101 with it."""
    tk = G.remit(s, trace="880000071", paid_on="2026-03-20", plb=[("WO", "RECOVERY 0001", plb)],
                 claims=[{"pcn": F.claim_id(101), "lines": [G.ln("99213", 60 + 110 - added, 110, [("CO", "45", 60), ("CO", "45", -added)])]}])
    if ema_lines:
        rows += [G.charge(F.link_no(101), amount=60 + 110 - added)]
    if paired:
        pcns += [101]
    return {"p4": tk}


def posted_after(w: World, monkeypatch, *, plb=20.0, added=20.0, paired=False, conflict=False, posted=90.0) -> dict:
    """The P4 payment's world, then EMA's next report: EMA posted $`posted` on claim 101 under the check (2 May). With
    `conflict`, the link EMA's posting made for bill 101 is marked in conflict (two EMA claims vote for it): no link the
    audit trusts."""
    rows, pcns = [], []
    tks = own_recovery(w.s, rows, pcns, plb=plb, added=added, paired=paired)
    frame(w.s, rows, pcns)
    G.load(w.s, w.lg, w.tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(w.s, today=TODAY)
    G.load(w.s, w.lg, w.tmp, rows + [G.pay(F.link_no(101), "880000071", posted, posted=D(2026, 5, 2)),
                                     G.later(posted=D(2026, 5, 3))])
    if conflict:
        w.s.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE bill = ?", (F.claim_id(101)[:-4],))
        w.s.conn.commit()
    G.run(w.s, today="2026-05-04")
    o = observe(w, "2026-05-04", monkeypatch)
    o["tks"], o["items"] = tks, items(w)
    o["linked"] = [tuple(r) for r in w.s.conn.execute("SELECT method, COALESCE(conflict, 0) FROM ema_link_map WHERE bill = ?",
                                                      (F.claim_id(101)[:-4],))]
    return o


def test_np11_the_payers_own_recovery_on_a_bill_with_no_trusted_link_is_explained(world, monkeypatch):
    """The map's P4 case: C4 nets the payer's own $20 (PLB WO naming no claim, against the claim's -$20 CAS) and the item is
    done; with no link it trusts, the audit capped the check at what it paid and counted the $20 a gap held by that done
    item. Now it nets the recovery as C4 does: the $20 is explained, never money to post."""
    o = posted_after(world, monkeypatch, conflict=True)
    assert o["linked"] == [("payment", 1)]
    assert o["items"] == [(2000, "done", "posted_net_of_own_offset")]
    assert o["gaps"] == [] and o["lines"] == [] and o["row"].get("explained_cents") == 2000, (o["gaps"], o["row"])


@pytest.mark.parametrize("paired", [True, False], ids=["a_r_pair", "linked_by_the_posting"])
def test_np11_guard_with_a_trusted_link_the_recovery_is_explained_as_before(world, monkeypatch, paired):
    o = posted_after(world, monkeypatch, paired=paired)
    assert o["items"] == [(2000, "done", "posted_net_of_own_offset")]
    assert o["gaps"] == [] and o["row"].get("explained_cents") == 2000, (o["gaps"], o["row"])


def test_np11_a_recovery_that_does_not_match_the_money_added_is_never_netted(world, monkeypatch):
    """The payer added $5 to the line and kept back $20: the two do not match (C4 nets only to $1), so the recovery is no
    own offset. EMA posted the $90 deposit of the $110 the claim was paid: $20 short, still money to post. C4 lists it (from $1
    since the owner's decision of 22 Dec 2026; its $25 floor left it a gap no item held), so the audit holds it."""
    o = posted_after(world, monkeypatch, conflict=True, added=5)
    assert o["items"] == [(2000, "work_now", "post_payment")]
    assert o["gaps"] == [] and not o["row"].get("explained_cents"), (o["gaps"], o["row"])


@pytest.mark.parametrize("linked", [False, True], ids=["link_in_conflict", "linked"])
def test_np11_once_the_payer_answers_the_claim_again_its_own_recovery_is_no_longer_netted(world, monkeypatch, linked):
    """The payer reversed claim 101 on 1 Apr ($110, the $20 it had added and kept back among it) and answered it again at
    $100; EMA posted all of it ($80 in all). The P4 payment is no longer the payer's last word, so C4 no longer nets the $20
    (its bring-back), and neither does the audit: the payer took that $20 twice, and it stays counted, never explained away.
    With a link it can read, C4 lists it (from $1 since the owner's decision of 22 Dec 2026); with the link in conflict C4 sees
    nothing of the claim in EMA, both checks are posted in full, and the $20 is a gap no item holds."""
    w = world
    rows, pcns = [], []
    own_recovery(w.s, rows, pcns)
    G.remit(w.s, trace="880000072", paid_on="2026-04-01",
            claims=[{"pcn": F.claim_id(101), "status": "22", "lines": [G.ln("99213", -150, -110, [("CO", "45", -60), ("CO", "45", 20)])]},
                    {"pcn": F.claim_id(101), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]},
                    {"pcn": F.claim_id(102), "lines": [G.ln("99214", 400, 200, [("CO", "45", 200)])]}])
    rows += [G.pay(F.link_no(101), "880000071", 90, posted=D(2026, 3, 24)),
             G.pay(F.link_no(101), "880000072", -110, posted=D(2026, 4, 3)),
             G.pay(F.link_no(101), "880000072", 100, posted=D(2026, 4, 3)),
             G.charge(F.link_no(102), cpt="99214", amount=400),
             G.pay(F.link_no(102), "880000072", 200, cpt="99214", posted=D(2026, 4, 3))]
    pcns += [102]
    frame(w.s, rows, pcns)
    G.load(w.s, w.lg, w.tmp, rows, G.pairs(*sorted(set(pcns))))
    if not linked:
        w.s.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE bill = ?", (F.claim_id(101)[:-4],))
        w.s.conn.commit()
    G.run(w.s, today=TODAY)
    o = observe(w, TODAY, monkeypatch)
    assert items(w) == ([(2000, "work_now", "post_payment")] if linked else []), items(w)
    assert [g[:3] for g in o["gaps"]] == ([] if linked else [gap(101, 2000, "posted_short")[:3]]), (o["gaps"], o["row"])
    assert not o["row"].get("explained_cents"), o["row"]


@pytest.mark.parametrize("ema_lines", [False, True], ids=["no_ema_lines", "link_in_conflict"])
def test_np11_a_payment_ema_never_posted_is_money_to_post_net_of_the_payers_own_recovery(world, monkeypatch, ema_lines):
    """EMA never posted the P4 payment, and no link is trusted for bill 101 (EMA has no line for it, or the link of its
    charge is in conflict): what is to post is the $90 the payer kept, as C4 lists it; the $20 it added and kept back is
    explained (before: $110 to post)."""
    w = world
    rows, pcns = [], []
    own_recovery(w.s, rows, pcns, ema_lines=ema_lines)
    frame(w.s, rows, pcns)
    G.load(w.s, w.lg, w.tmp, rows, G.pairs(*sorted(set(pcns))))
    if ema_lines:
        w.s.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE bill = ?", (F.claim_id(101)[:-4],))
        w.s.conn.commit()
    G.run(w.s, today=TODAY)
    o = observe(w, TODAY, monkeypatch)
    assert items(w) == [(9000, "work_now", "post_payment")], items(w)
    assert held(o) == [(lk(101), 9000, "listed")] and o["row"].get("explained_cents") == 2000, (held(o), o["row"])
