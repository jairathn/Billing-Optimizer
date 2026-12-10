"""
Scratch (never committed): the ways a payment EMA never posted (the self-audit's era_payment_not_posted) lands on no
list, checked at the branch head with invented data. Each scenario (explore_*) builds a store, runs the real detection (C4
is ema_checks.unposted_remits, called by Detector.run_ema_unposted), then the weekly self-audit, and returns what it saw:
the audit's lines of this kind (key, reason, cents, how held, the 835 payments that paid it), the gaps, C4's items and
counters, and the items of other kinds. The pins (test_np*, test_caveat_*) hold what the head does today, on the file store
and on the compact store; a pin of a confirmed mechanism fails once that mechanism is fixed.

Every row is invented (tests/ema_fixtures.py; the 835s are written straight into the store by the builders of
tests/test_guard_unposted_claims.py). No real name, member id, claim id or check number.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import pathlib

import pytest

from remitwatch import detect
from remitwatch import ema_checks as ec
from remitwatch import ema_ledger as el
from remitwatch import ema_reports as er
from remitwatch import selfcheck as sc
from remitwatch.store import Store
from tests import ema_fixtures as F
import tests.test_guard_unposted_claims as G

D = dt.date
TODAY = "2026-05-03"
_N = itertools.count(1)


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


@pytest.fixture(params=["file", "compact"])
def kind(request, monkeypatch):
    if request.param == "compact":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
    return request.param


@pytest.fixture
def world(tmp_path, kind):
    if kind == "file":
        s = Store(str(tmp_path / "store.sqlite"))
    else:
        s = Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (G.SALT_HEX,))
    s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    yield s, lg, tmp_path
    lg.close()
    s.close()


# ------------------------------------------------------------------------------------------------------------ helpers
def frame(s, rows: list, pcns: list) -> None:
    """The span both sides judge: an earlier check EMA posted (Production's first posting, 8 Mar 2026), and a later one
    (posted 28 Apr: the audit's cut is 21 days before, 7 Apr), and a charge that carries Production's as_of to 1 May."""
    G.remit(s, trace="880000009", paid_on="2026-03-05",
            claims=[{"pcn": F.claim_id(9), "lines": [G.ln("99212", 90, 50, [("CO", "45", 40)])]}])
    rows += [G.charge(F.link_no(9), cpt="99212", amount=90),
             G.pay(F.link_no(9), "880000009", 50, cpt="99212", posted=D(2026, 3, 8))]
    G.remit(s, trace="880000033", paid_on="2026-04-20",
            claims=[{"pcn": F.claim_id(3), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)])]}])
    rows += [G.charge(F.link_no(3)), G.pay(F.link_no(3), "880000033", 60, posted=D(2026, 4, 28)), G.later()]
    pcns += [9, 3]


def items(s) -> list[dict]:
    """Every REMIT_NOT_POSTED item, stale or not: (payment, dollars, work state, state rule, status, stale)."""
    s.conn.row_factory = None
    cols = [r[1] for r in s.conn.execute("PRAGMA table_info(findings)")]
    got = [dict(zip(cols, r)) for r in s.conn.execute(
        "SELECT * FROM findings WHERE signal = 'REMIT_NOT_POSTED' ORDER BY finding_id")]
    return [{"tk": f["transaction_key"], "cents": f["shortfall_cents"], "ws": f["work_state"], "rule": f["state_rule"],
             "status": f["status"], "stale": f["stale"], "fid": f["finding_id"]} for f in got]


def c4_summary(s) -> dict:
    r = s.conn.execute("SELECT value FROM meta WHERE key = ?", (ec.UNPOSTED_KEY,)).fetchone()
    if not r:
        return {}
    d = json.loads(r[0])
    return {k: v for k, v in d.items() if k not in ("rows", "by_group", "by_month", "as_of") and v}


def observe(s, today: str, monkeypatch) -> dict:
    """Run the weekly self-audit and read its lines of money to post: each line as _cov_unposted returned it (key, reason,
    cents, held, held_as, the payments that paid it), the not_posted row, the gaps by holding, and the notes."""
    got: list[dict] = []
    real = sc._cov_unposted

    def wrap(facts, idx):
        out = real(facts, idx)
        got.extend(x for x in out if "key" in x)
        return out
    monkeypatch.setattr(sc, "_cov_unposted", wrap)
    a = sc.self_audit(s.conn, today=today, force=True, why="weekly")
    monkeypatch.setattr(sc, "_cov_unposted", real)
    idx = sc._item_index(s.conn)
    lines = []
    for ln in got:
        held_as, fid = sc._held_as(sc._line_entries(idx, ln)) if ln.get("held") is None else (ln["held"], None)
        lines.append({"key": ln["key"], "reason": ln.get("reason"), "cents": ln["cents"], "held": ln.get("held"),
                      "held_as": held_as, "fid": fid, "tks": sorted(ln.get("tks") or ())})
    row = {k: v for k, v in (a.get("rows", {}).get("not_posted") or {}).items() if v and not isinstance(v, (list, dict))}
    return {"lines": sorted(lines, key=lambda x: x["key"]), "row": row, "by_holding": a.get("gaps_by_holding"),
            "gaps": [(g["key"], g["reason"], g["cents"], g["finding_id"]) for g in sc.audit_lists(s.conn, "gap", row="not_posted")],
            "elsewhere": {k: v for k, v in (a.get("rows", {}).get("posted_elsewhere") or {}).items() if v and not isinstance(v, (list, dict))}}


def show(tag: str, **kw) -> dict:
    print(f"\n=== {tag}")
    for k, v in kw.items():
        print(f"  {k}: {json.dumps(v, default=str)}")
    return kw


def others(s) -> list[tuple]:
    """The items of other kinds that are not stale: (signal, work state, dollars)."""
    return [tuple(r) for r in s.conn.execute(
        "SELECT signal, work_state, shortfall_cents FROM findings WHERE signal <> 'REMIT_NOT_POSTED' "
        "AND COALESCE(stale, 0) = 0 ORDER BY signal, shortfall_cents")]


# ========================================================================================= scenarios (each returns what it saw)
def explore_np1_old_payment(world, monkeypatch):
    s, lg, tmp = world
    rows, pcns = [], []
    # Production starts early in 2025: a check EMA posted on 7 Mar 2025
    G.remit(s, trace="880000008", paid_on="2025-03-04",
            claims=[{"pcn": F.claim_id(8), "lines": [G.ln("99212", 90, 50, [("CO", "45", 40)], svc="2025-03-01")]}])
    rows += [G.charge(F.link_no(8), cpt="99212", amount=90, svc=D(2025, 3, 1), posted=D(2025, 3, 2)),
             G.pay(F.link_no(8), "880000008", 50, cpt="99212", svc=D(2025, 3, 1), posted=D(2025, 3, 7))]
    old = G.remit(s, trace="880000011", paid_on="2025-03-20",
                  claims=[{"pcn": F.claim_id(1), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)], svc="2025-03-03")]}])
    rows += [G.charge(F.link_no(1), svc=D(2025, 3, 3), posted=D(2025, 3, 4), status="Payment Pending")]
    # control: the same story inside 365 days
    new = G.remit(s, trace="880000012", paid_on="2026-03-20",
                  claims=[{"pcn": F.claim_id(2), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}])
    rows += [G.charge(F.link_no(2), status="Payment Pending")]
    pcns += [1, 2, 8]
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*pcns))
    G.run(s)
    return show("np1", tks={"old": old, "new": new}, items=items(s), c4=c4_summary(s), **observe(s, TODAY, monkeypatch))


def _one_run(world, monkeypatch, build, tag, today=TODAY):
    s, lg, tmp = world
    rows, pcns = [], []
    tks = build(s, rows, pcns)
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s, today=today)
    obs = observe(s, today, monkeypatch)
    return show(tag, tks=tks, items=items(s), c4=c4_summary(s), other=others(s), **obs)


def _np2_split(s, rows, pcns):
    a = G.remit(s, trace=F.check_no(1), paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(1), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace=F.check_no(1), paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(2), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}])
    rows += [G.charge(F.link_no(1)), G.charge(F.link_no(2), status="Payment Pending"),
             G.pay(F.link_no(1), F.check_no(1), 100, posted=D(2026, 3, 24))]
    pcns += [1, 2]
    return {"a": a, "b": b}


def explore_np2_split(world, monkeypatch):
    return _one_run(world, monkeypatch, _np2_split, "np2 split")


def _np2_split_b_posted(s, rows, pcns):
    """The mirror: EMA posted the second 835's claim, not the first's."""
    a = G.remit(s, trace=F.check_no(1), paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(1), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace=F.check_no(1), paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(2), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]}])
    rows += [G.charge(F.link_no(1), status="Payment Pending"), G.charge(F.link_no(2)),
             G.pay(F.link_no(2), F.check_no(1), 80, posted=D(2026, 3, 24))]
    pcns += [1, 2]
    return {"a": a, "b": b}


def explore_np2_split_mirror(world, monkeypatch):
    return _one_run(world, monkeypatch, _np2_split_b_posted, "np2 split mirror")


def _np3_offset(s, rows, pcns):
    a = G.remit(s, trace="880000041", paid_on="2026-03-10",
                claims=[{"pcn": F.claim_id(4), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    b = G.remit(s, trace="880000042", paid_on="2026-03-25",
                claims=[{"pcn": F.claim_id(5), "lines": [G.ln("99213", 300, 250, [("CO", "45", 50)])]}])
    rows += [G.charge(F.link_no(4), cpt="99214", amount=400), G.charge(F.link_no(5), amount=300, status="Payment Pending"),
             G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 14)),
             G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 15))]
    pcns += [4, 5]
    return {"over": a, "short": b}


def explore_np3_offset(world, monkeypatch):
    return _one_run(world, monkeypatch, _np3_offset, "np3 offset")


def _np4_floor(s, rows, pcns):
    a = G.remit(s, trace=F.check_no(1), paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(1), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]},
                        {"pcn": F.claim_id(2), "lines": [G.ln("99213", 300, 200, [("CO", "45", 100)])]}])
    rows += [G.charge(F.link_no(1), cpt="99214", amount=400), G.charge(F.link_no(2), amount=300, status="Payment Pending"),
             G.pay(F.link_no(1), F.check_no(1), 300, cpt="99214", posted=D(2026, 3, 24)),
             G.pay(F.link_no(2), F.check_no(1), 185, posted=D(2026, 3, 24))]
    pcns += [1, 2]
    return {"check": a}


def explore_np4_floor_posted_short(world, monkeypatch):
    return _one_run(world, monkeypatch, _np4_floor, "np4 posted short $15")


def _np4_tiny(s, rows, pcns):
    a = G.remit(s, trace="880000071", paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(7), "lines": [G.ln("99211", 30, 0.90, [("CO", "45", 29.10)])]}])
    rows += [G.charge(F.link_no(7), cpt="99211", amount=30, status="Payment Pending")]
    pcns += [7]
    return {"tiny": a}


def explore_np4_tiny_never_posted(world, monkeypatch):
    return _one_run(world, monkeypatch, _np4_tiny, "np4 never posted $0.90")


def _np6_box(s, rows, pcns):
    a = G.remit(s, trace="880000021", paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(51), "lines": [G.ln("11102", 200, 80, [("CO", "45", 120)], svc="2024-12-18")]},
                        {"pcn": F.claim_id(52), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
    rows += [G.charge(F.link_no(52), status="Payment Pending")]
    pcns += [52]
    return {"pay": a}


def explore_np6_claim_outside_box(world, monkeypatch):
    return _one_run(world, monkeypatch, _np6_box, "np6 a claim older than Production's service box")


def _np10_no_trace(s, rows, pcns):
    a = G.remit(s, trace="", paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(61), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])
    rows += [G.charge(F.link_no(61), status="Payment Pending")]
    pcns += [61]
    return {"pay": a}


def explore_np10_no_trace(world, monkeypatch):
    return _one_run(world, monkeypatch, _np10_no_trace, "np10 an 835 with no trace")


def _np7_reused(s, rows, pcns, *, old=True):
    out = {}
    if old:
        # another payer, 14 months earlier, under the same paper number: EMA posted it before Production begins
        out["old"] = G.remit(s, trace="PAPER0234", paid_on="2025-01-03", payer="OTHERCARE PLAN TEST", method="CHK",
                             claims=[{"pcn": F.claim_id(601), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)], svc="2024-12-20")]}])
    out["new"] = G.remit(s, trace="PAPER0234", paid_on="2026-03-20", method="CHK",
                         claims=[{"pcn": F.claim_id(602), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]},
                                 {"pcn": F.claim_id(603), "lines": [G.ln("99212", 120, 50, [("CO", "45", 70)])]}])
    # EMA posted the check in full: $100 on claim 602 and $50 on the wrong claim (604), nothing on 603
    rows += [G.charge(F.link_no(602)), G.charge(F.link_no(603), cpt="99212", amount=120, status="Payment Pending"),
             G.charge(F.link_no(604), cpt="99212", amount=120),
             G.pay(F.link_no(602), "PAPER0234", 100, posted=D(2026, 3, 24)),
             G.pay(F.link_no(604), "PAPER0234", 50, cpt="99212", posted=D(2026, 3, 24))]
    pcns += [602, 603, 604]
    return out


def explore_np7_reused_number(world, monkeypatch):
    return _one_run(world, monkeypatch, _np7_reused, "np7 a number reused by another payer a year before")


def explore_np7_control(world, monkeypatch):
    return _one_run(world, monkeypatch, lambda s, r, p: _np7_reused(s, r, p, old=False), "np7 control: no reused number")


def _np8_info_twin(s, rows, pcns, plb_reason="CS"):
    a = G.remit(s, trace="ADMIN0041", paid_on="2026-03-20", payer="TESTCARE ADMINISTRATORS", method="NON", deposit=0,
                plb=[(plb_reason, "ADJ 0001", 10)],
                claims=[{"pcn": F.claim_id(71), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])
    b = G.remit(s, trace="880000042", paid_on="2026-03-21",
                claims=[{"pcn": F.claim_id(71), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])
    rows += [G.charge(F.link_no(71)), G.pay(F.link_no(71), "880000042", 90, posted=D(2026, 3, 25))]
    pcns += [71]
    return {"informational": a, "funded": b}


def explore_np8_informational_with_a_funded_twin(world, monkeypatch):
    return _one_run(world, monkeypatch, _np8_info_twin, "np8(3) informational remittance with a positive PLB and a funded twin")


def _np8_icn(s, rows, pcns):
    a = G.remit(s, trace="880000081", paid_on="2026-03-12",
                claims=[{"pcn": F.claim_id(81), "icn": "PAYERICN81001", "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace="880000082", paid_on="2026-03-30", plb=[("WO", "PAYERICN81001", 100)],
                claims=[{"pcn": F.claim_id(82), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    # EMA never posted check A; it posted check B's claim 82 ($300) and nothing for the recoupment
    rows += [G.charge(F.link_no(81), status="Payment Pending"), G.charge(F.link_no(82), cpt="99214", amount=400),
             G.pay(F.link_no(82), "880000082", 300, cpt="99214", posted=D(2026, 4, 2))]
    pcns += [81, 82]
    return {"paid": a, "recouped_on": b}


def explore_np8_recoupment_named_by_the_payers_claim_number(world, monkeypatch):
    return _one_run(world, monkeypatch, _np8_icn, "np8(4) a recoupment named by the payer's claim number")


def _np4_tiny_unlinked(world, monkeypatch):
    s, lg, tmp = world
    rows, pcns = [], []
    G.remit(s, trace="880000071", paid_on="2026-03-20",
            claims=[{"pcn": F.claim_id(7), "lines": [G.ln("99211", 30, 0.90, [("CO", "45", 29.10)])]}])
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s)
    obs = observe(s, TODAY, monkeypatch)
    return show("np4 never posted $0.90, no EMA claim for it", items=items(s), c4=c4_summary(s), **obs)


def explore_np4_tiny_unlinked(world, monkeypatch):
    return _np4_tiny_unlinked(world, monkeypatch)


def _np8_icn_nolines(s, rows, pcns):
    a = G.remit(s, trace="880000081", paid_on="2026-03-12",
                claims=[{"pcn": F.claim_id(81), "icn": "PAYERICN81001", "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace="880000082", paid_on="2026-03-30", plb=[("WO", "PAYERICN81001", 100)],
                claims=[{"pcn": F.claim_id(82), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    rows += [G.charge(F.link_no(82), cpt="99214", amount=400),
             G.pay(F.link_no(82), "880000082", 300, cpt="99214", posted=D(2026, 4, 2))]
    pcns += [82]
    return {"paid": a, "recouped_on": b}


def explore_np8_icn_recoupment_bill_with_no_ema_lines(world, monkeypatch):
    return _one_run(world, monkeypatch, _np8_icn_nolines, "np8(4) recouped by the payer's claim number, bill with no EMA lines")


def _np8_nolines(s, rows, pcns):
    a = G.remit(s, trace="880000083", paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(83), "lines": [G.ln("99213", 150, 75, [("CO", "45", 75)])]}])
    return {"paid": a}


def explore_np8_bill_with_no_ema_lines(world, monkeypatch):
    return _one_run(world, monkeypatch, _np8_nolines, "np8(1) a never-posted check paying a bill EMA has no lines for")


def explore_np5_age_out(world, monkeypatch, new_835=True):
    s, lg, tmp = world
    rows = []
    G.remit(s, trace="880000008", paid_on="2025-05-02",
            claims=[{"pcn": F.claim_id(8), "lines": [G.ln("99212", 90, 50, [("CO", "45", 40)], svc="2025-04-20")]}])
    rows += [G.charge(F.link_no(8), cpt="99212", amount=90, svc=D(2025, 4, 20), posted=D(2025, 4, 21)),
             G.pay(F.link_no(8), "880000008", 50, cpt="99212", svc=D(2025, 4, 20), posted=D(2025, 5, 4))]
    multi = G.remit(s, trace="880000011", paid_on="2025-05-10",
                    claims=[{"pcn": F.claim_id(1), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)], svc="2025-05-01")]},
                            {"pcn": F.claim_id(2), "lines": [G.ln("99212", 120, 70, [("CO", "45", 50)], svc="2025-05-01")]}])
    single = G.remit(s, trace="880000012", paid_on="2025-05-10",
                     claims=[{"pcn": F.claim_id(5), "lines": [G.ln("99213", 150, 85, [("CO", "45", 65)], svc="2025-05-01")]}])
    rows += [G.charge(F.link_no(1), svc=D(2025, 5, 1), posted=D(2025, 5, 2), status="Payment Pending"),
             G.charge(F.link_no(2), cpt="99212", amount=120, svc=D(2025, 5, 1), posted=D(2025, 5, 2), status="Payment Pending"),
             G.charge(F.link_no(5), svc=D(2025, 5, 1), posted=D(2025, 5, 2), status="Payment Pending")]
    G.remit(s, trace="880000033", paid_on="2026-04-20",
            claims=[{"pcn": F.claim_id(3), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)])]}])
    rows += [G.charge(F.link_no(3)), G.pay(F.link_no(3), "880000033", 60, posted=D(2026, 4, 28)), G.later()]
    G.load(s, lg, tmp, rows, G.pairs(1, 2, 3, 5, 8))
    G.run(s, today="2026-05-03")
    before = items(s)
    if new_835:
        G.remit(s, trace="880000044", paid_on="2026-05-12",
                claims=[{"pcn": F.claim_id(4), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)])]}])
    vanished = []
    real_van = sc.check_vanished

    def van(*a, **k):
        r = real_van(*a, **k)
        vanished.append({"n": r.get("n"), "info": r.get("info")})
        return r
    monkeypatch.setattr(sc, "check_vanished", van)
    G.run(s, today="2026-05-15")
    monkeypatch.setattr(sc, "check_vanished", real_van)
    obs = observe(s, "2026-05-15", monkeypatch)
    return show("np5 age-out", tks={"multi": multi, "single": single}, before=before, after=items(s), vanished=vanished,
         c4=c4_summary(s), **obs)


def explore_np9_stale_production(world, monkeypatch):
    """Production as_of 1 May; today 1 Jun (31 days): C4 lists nothing. The audit still judges with the old report."""
    s, lg, tmp = world
    rows, pcns = [], []
    p = G.remit(s, trace="880000051", paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(55), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])
    rows += [G.charge(F.link_no(55), status="Payment Pending")]
    pcns += [55]
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s, today="2026-06-01")
    return show("np9 stale production, first run while stale", tks={"p": p}, items=items(s), c4=c4_summary(s),
         **observe(s, "2026-06-01", monkeypatch))


def explore_np9_listed_then_stale(world, monkeypatch):
    """Listed while Production is fresh (3 May); a new 835 is read and Production goes stale (1 Jun)."""
    s, lg, tmp = world
    rows, pcns = [], []
    single = G.remit(s, trace="880000051", paid_on="2026-03-20",
                     claims=[{"pcn": F.claim_id(55), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])
    multi = G.remit(s, trace="880000052", paid_on="2026-03-21",
                    claims=[{"pcn": F.claim_id(56), "lines": [G.ln("99213", 150, 80, [("CO", "45", 70)])]},
                            {"pcn": F.claim_id(57), "lines": [G.ln("99212", 120, 60, [("CO", "45", 60)])]}])
    rows += [G.charge(F.link_no(55), status="Payment Pending"), G.charge(F.link_no(56), status="Payment Pending"),
             G.charge(F.link_no(57), cpt="99212", amount=120, status="Payment Pending")]
    pcns += [55, 56, 57]
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s, today=TODAY)
    before = items(s)
    G.remit(s, trace="880000058", paid_on="2026-05-20",
            claims=[{"pcn": F.claim_id(58), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)])]}])
    vanished = []
    real_van = sc.check_vanished

    def van(*a, **k):
        r = real_van(*a, **k)
        vanished.append({"n": r.get("n"), "info": r.get("info")})
        return r
    monkeypatch.setattr(sc, "check_vanished", van)
    G.run(s, today="2026-06-01")
    monkeypatch.setattr(sc, "check_vanished", real_van)
    return show("np9 listed, then Production stale", tks={"single": single, "multi": multi}, before=before, after=items(s),
         vanished=vanished, c4=c4_summary(s), **observe(s, "2026-06-01", monkeypatch))


def _p4_payment(s):
    return G.remit(s, trace="880000071", paid_on="2026-03-20", plb=[("WO", "RECOVERY 0001", 20)],
                   claims=[{"pcn": F.claim_id(101), "lines": [G.ln("99213", 150, 110, [("CO", "45", 60), ("CO", "45", -20)])]}])


def explore_np11_p4_done(world, monkeypatch):
    s, lg, tmp = world
    rows, pcns = [], []
    tk = _p4_payment(s)
    rows += [G.charge(F.link_no(101))]
    pcns += [101]
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s, today=TODAY)
    before = items(s)
    # EMA's next report: it posted the $90 the payer kept, under the check
    rows2 = [r for r in rows if r is not None] + [G.pay(F.link_no(101), "880000071", 90, posted=D(2026, 5, 2)),
                                                    G.later(posted=D(2026, 5, 3))]
    G.load(s, lg, tmp, rows2)
    G.run(s, today="2026-05-04")
    return show("np11 P4 done", tks={"p4": tk}, before=before, after=items(s), c4=c4_summary(s),
         **observe(s, "2026-05-04", monkeypatch))


def explore_np11_p4_done_unlinked(world, monkeypatch, conflict=False):
    """The map's own NP11 scenario: the same P4 payment, but no A/R row pairs its claim with EMA's. EMA's posting under the
    check links the bill all the same (method 'payment'); with `conflict`, that link is marked in conflict (as when two EMA
    claims vote for one bill), so ema_link_map does not vouch for it and the audit's check cap is what the check paid."""
    s, lg, tmp = world
    rows, pcns = [], []
    tk = _p4_payment(s)
    rows += [G.charge(F.link_no(101))]
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s, today=TODAY)
    before = items(s)
    rows2 = rows + [G.pay(F.link_no(101), "880000071", 90, posted=D(2026, 5, 2)), G.later(posted=D(2026, 5, 3))]
    G.load(s, lg, tmp, rows2)
    if conflict:
        # the link EMA's posting made is in conflict (two EMA claims vote for the bill): ema_link_map does not vouch for it
        s.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE bill = ?", (F.claim_id(101)[:-4],))
        s.conn.commit()
    vanished = []
    real_van = sc.check_vanished

    def van(*a, **k):
        r = real_van(*a, **k)
        vanished.append({"n": r.get("n"), "info": r.get("info")})
        return r
    monkeypatch.setattr(sc, "check_vanished", van)
    G.run(s, today="2026-05-04")
    monkeypatch.setattr(sc, "check_vanished", real_van)
    decisions = [tuple(r) for r in s.conn.execute(
        "SELECT step, kind, rule, change FROM item_decisions ORDER BY id")] if s.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'item_decisions'").fetchone() else None
    linked = [tuple(r) for r in s.conn.execute("SELECT method, COALESCE(conflict, 0) FROM ema_link_map WHERE bill = ?",
                                               (F.claim_id(101)[:-4],))]
    return show(f"np11 P4 done, no A/R pair{', link in conflict' if conflict else ''}", tks={"p4": tk}, before=before,
                after=items(s), linked=linked,
                vanished=vanished, decisions=decisions,
                c4=c4_summary(s), other=others(s), **observe(s, "2026-05-04", monkeypatch))


def explore_np11_worked_then_retired_by_an_offset(world, monkeypatch):
    s, lg, tmp = world
    rows, pcns = [], []
    e = G.remit(s, trace="880000042", paid_on="2026-03-25",
                claims=[{"pcn": F.claim_id(5), "lines": [G.ln("99213", 300, 250, [("CO", "45", 50)])]}])
    rows += [G.charge(F.link_no(5), amount=300, status="Payment Pending"), G.charge(F.link_no(4), cpt="99214", amount=400)]
    pcns += [4, 5]
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s, today=TODAY)
    before = items(s)
    fid = before[0]["fid"]
    s.conn.execute("UPDATE findings SET status='in_progress', status_changed_at='2026-05-03T15:00:00+00:00' WHERE finding_id=?", (fid,))
    s.conn.commit()
    # a check of the same payer, 15 days earlier, arrives, and EMA's next report shows it keyed twice
    d = G.remit(s, trace="880000041", paid_on="2026-03-10",
                claims=[{"pcn": F.claim_id(4), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    rows2 = rows + [G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 14)),
                    G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 15)), G.later(posted=D(2026, 5, 3))]
    G.load(s, lg, tmp, rows2)
    G.run(s, today="2026-05-04")
    return show("np11 worked, then retired by C4's 60-day offset", tks={"short": e, "over": d}, before=before, after=items(s),
         c4=c4_summary(s), **observe(s, "2026-05-04", monkeypatch))


def _np2_reused_other_payer(s, rows, pcns):
    """One paper number, two payers, both inside the span; EMA posted only the first payer's check."""
    a = G.remit(s, trace="PAPER0777", paid_on="2026-03-18", method="CHK",
                claims=[{"pcn": F.claim_id(11), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace="PAPER0777", paid_on="2026-03-26", method="CHK", payer="OTHERCARE PLAN TEST",
                claims=[{"pcn": F.claim_id(12), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
    rows += [G.charge(F.link_no(11)), G.charge(F.link_no(12), status="Payment Pending"),
             G.pay(F.link_no(11), "PAPER0777", 100, posted=D(2026, 3, 22))]
    pcns += [11, 12]
    return {"posted": a, "other_payer": b}


def explore_np2_reused_by_another_payer(world, monkeypatch):
    return _one_run(world, monkeypatch, _np2_reused_other_payer, "np2 a number two payers used, EMA posted one")


def _np6_before_box(s, rows, pcns):
    """A claim of 2025+ service older than Production's service box (the report starts 2 Mar 2026): EMA's lines for it are
    not in the report."""
    a = G.remit(s, trace="880000025", paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(25), "lines": [G.ln("99213", 150, 85, [("CO", "45", 65)], svc="2026-02-15")]}])
    return {"pay": a}


def explore_np6_service_before_the_box(world, monkeypatch):
    return _one_run(world, monkeypatch, _np6_before_box, "np6(b) a 2025+ service older than Production's box")


def explore_np11_worked_multi_claim_retired_then_new_input(world, monkeypatch):
    s, lg, tmp = world
    rows, pcns = [], []
    e = G.remit(s, trace="880000042", paid_on="2026-03-25",
                claims=[{"pcn": F.claim_id(5), "lines": [G.ln("99213", 300, 150, [("CO", "45", 150)])]},
                        {"pcn": F.claim_id(6), "lines": [G.ln("99213", 300, 100, [("CO", "45", 200)])]}])
    rows += [G.charge(F.link_no(5), amount=300, status="Payment Pending"), G.charge(F.link_no(6), amount=300, status="Payment Pending"),
             G.charge(F.link_no(4), cpt="99214", amount=400)]
    pcns += [4, 5, 6]
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s, today=TODAY)
    before = items(s)
    fid = before[0]["fid"]
    s.conn.execute("UPDATE findings SET status='in_progress', status_changed_at='2026-05-03T15:00:00+00:00' WHERE finding_id=?", (fid,))
    s.conn.commit()
    d = G.remit(s, trace="880000041", paid_on="2026-03-10",
                claims=[{"pcn": F.claim_id(4), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    rows2 = rows + [G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 14)),
                    G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 15)), G.later(posted=D(2026, 5, 3))]
    G.load(s, lg, tmp, rows2)
    vanished = []
    real_van = sc.check_vanished

    def van(*a, **k):
        r = real_van(*a, **k)
        vanished.append({"n": r.get("n"), "info": r.get("info")})
        return r
    monkeypatch.setattr(sc, "check_vanished", van)
    G.run(s, today="2026-05-04")
    monkeypatch.setattr(sc, "check_vanished", real_van)
    return show("np11 worked two-claim item, retired by C4's offset, new input", tks={"short": e, "over": d}, before=before,
         after=items(s), vanished=vanished, c4=c4_summary(s), **observe(s, "2026-05-04", monkeypatch))


def explore_np11_worked_multi_claim_ages_out(world, monkeypatch):
    s, lg, tmp = world
    rows = []
    G.remit(s, trace="880000008", paid_on="2025-05-02",
            claims=[{"pcn": F.claim_id(8), "lines": [G.ln("99212", 90, 50, [("CO", "45", 40)], svc="2025-04-20")]}])
    rows += [G.charge(F.link_no(8), cpt="99212", amount=90, svc=D(2025, 4, 20), posted=D(2025, 4, 21)),
             G.pay(F.link_no(8), "880000008", 50, cpt="99212", svc=D(2025, 4, 20), posted=D(2025, 5, 4))]
    multi = G.remit(s, trace="880000011", paid_on="2025-05-10",
                    claims=[{"pcn": F.claim_id(1), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)], svc="2025-05-01")]},
                            {"pcn": F.claim_id(2), "lines": [G.ln("99212", 120, 70, [("CO", "45", 50)], svc="2025-05-01")]}])
    rows += [G.charge(F.link_no(1), svc=D(2025, 5, 1), posted=D(2025, 5, 2), status="Payment Pending"),
             G.charge(F.link_no(2), cpt="99212", amount=120, svc=D(2025, 5, 1), posted=D(2025, 5, 2), status="Payment Pending")]
    G.remit(s, trace="880000033", paid_on="2026-04-20",
            claims=[{"pcn": F.claim_id(3), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)])]}])
    rows += [G.charge(F.link_no(3)), G.pay(F.link_no(3), "880000033", 60, posted=D(2026, 4, 28)), G.later()]
    G.load(s, lg, tmp, rows, G.pairs(1, 2, 3, 8))
    G.run(s, today="2026-05-03")
    before = items(s)
    s.conn.execute("UPDATE findings SET status='in_progress', status_changed_at='2026-05-03T15:00:00+00:00' WHERE finding_id=?",
                   (before[0]["fid"],))
    s.conn.commit()
    G.remit(s, trace="880000044", paid_on="2026-05-12",
            claims=[{"pcn": F.claim_id(4), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)])]}])
    G.run(s, today="2026-05-15")
    return show("np11 a worked two-claim item ages out", tks={"multi": multi}, before=before, after=items(s), c4=c4_summary(s),
         **observe(s, "2026-05-15", monkeypatch))


def explore_np11_dismissed_multi_claim_ages_out(world, monkeypatch):
    """The same, but a person let the item go (dismissed): f30b6717 lets a decided stale item hold its lines."""
    s, lg, tmp = world
    rows = []
    G.remit(s, trace="880000008", paid_on="2025-05-02",
            claims=[{"pcn": F.claim_id(8), "lines": [G.ln("99212", 90, 50, [("CO", "45", 40)], svc="2025-04-20")]}])
    rows += [G.charge(F.link_no(8), cpt="99212", amount=90, svc=D(2025, 4, 20), posted=D(2025, 4, 21)),
             G.pay(F.link_no(8), "880000008", 50, cpt="99212", svc=D(2025, 4, 20), posted=D(2025, 5, 4))]
    multi = G.remit(s, trace="880000011", paid_on="2025-05-10",
                    claims=[{"pcn": F.claim_id(1), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)], svc="2025-05-01")]},
                            {"pcn": F.claim_id(2), "lines": [G.ln("99212", 120, 70, [("CO", "45", 50)], svc="2025-05-01")]}])
    rows += [G.charge(F.link_no(1), svc=D(2025, 5, 1), posted=D(2025, 5, 2), status="Payment Pending"),
             G.charge(F.link_no(2), cpt="99212", amount=120, svc=D(2025, 5, 1), posted=D(2025, 5, 2), status="Payment Pending")]
    G.remit(s, trace="880000033", paid_on="2026-04-20",
            claims=[{"pcn": F.claim_id(3), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)])]}])
    rows += [G.charge(F.link_no(3)), G.pay(F.link_no(3), "880000033", 60, posted=D(2026, 4, 28)), G.later()]
    G.load(s, lg, tmp, rows, G.pairs(1, 2, 3, 8))
    G.run(s, today="2026-05-03")
    before = items(s)
    s.conn.execute("UPDATE findings SET status='dismissed', status_changed_at='2026-05-03T15:00:00+00:00' WHERE finding_id=?",
                   (before[0]["fid"],))
    s.conn.commit()
    G.remit(s, trace="880000044", paid_on="2026-05-12",
            claims=[{"pcn": F.claim_id(4), "lines": [G.ln("99213", 150, 60, [("CO", "45", 90)])]}])
    G.run(s, today="2026-05-15")
    return show("np11 a dismissed two-claim item ages out", tks={"multi": multi}, before=before, after=items(s), c4=c4_summary(s),
         **observe(s, "2026-05-15", monkeypatch))


def explore_heldas_caveat(world, monkeypatch):
    """A gap line of money to post names the state of an unrelated item on the same service (a short payment's)."""
    s, lg, tmp = world
    rows, pcns = [], []
    p = G.remit(s, trace="880000041", paid_on="2026-03-10",
                claims=[{"pcn": F.claim_id(4), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    b = G.remit(s, trace="880000042", paid_on="2026-03-25",
                claims=[{"pcn": F.claim_id(5), "lines": [G.ln("99213", 300, 250, [("CO", "45", 50)])]}])
    rows += [G.charge(F.link_no(4), cpt="99214", amount=400), G.charge(F.link_no(5), amount=300, status="Payment Pending"),
             G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 14)),
             G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 15))]
    pcns += [4, 5]
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s, today=TODAY)
    # an unrelated item RemitWatch set aside by itself on the same service (bill 5, its 99213): expired
    from tests.test_selfcheck import add_item
    add_item(s.conn, "f" * 24, signal="UNDERPAID", category="underpayment", patient_control_number=F.claim_id(5),
             service_date="2026-03-02", procedure_code="99213", work_state="expired", status="open")
    return show("held_as caveat", tks={"over": p, "short": b}, items=items(s), c4=c4_summary(s), **observe(s, TODAY, monkeypatch))


def explore_listed_by_an_unrelated_item(world, monkeypatch):
    """The reverse: an unrelated item in Work now on the same service holds the money to post as 'listed'."""
    s, lg, tmp = world
    rows, pcns = [], []
    p = G.remit(s, trace="880000041", paid_on="2026-03-10",
                claims=[{"pcn": F.claim_id(4), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    b = G.remit(s, trace="880000042", paid_on="2026-03-25",
                claims=[{"pcn": F.claim_id(5), "lines": [G.ln("99213", 300, 250, [("CO", "45", 50)])]}])
    rows += [G.charge(F.link_no(4), cpt="99214", amount=400), G.charge(F.link_no(5), amount=300, status="Payment Pending"),
             G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 14)),
             G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 15))]
    pcns += [4, 5]
    frame(s, rows, pcns)
    G.load(s, lg, tmp, rows, G.pairs(*sorted(set(pcns))))
    G.run(s, today=TODAY)
    from tests.test_selfcheck import add_item
    add_item(s.conn, "e" * 24, signal="UNDERPAID", category="underpayment", patient_control_number=F.claim_id(5),
             service_date="2026-03-02", procedure_code="99213", work_state="work_now", status="open")
    return show("listed by an unrelated item", tks={"over": p, "short": b}, items=items(s), c4=c4_summary(s),
         **observe(s, TODAY, monkeypatch))


def _np8_info_twin_same_group(s, rows, pcns):
    a = G.remit(s, trace="ADMIN0041", paid_on="2026-03-20", method="NON", deposit=0, plb=[("CS", "ADJ 0001", 10)],
                claims=[{"pcn": F.claim_id(71), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])
    b = G.remit(s, trace="880000042", paid_on="2026-03-21",
                claims=[{"pcn": F.claim_id(71), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])
    rows += [G.charge(F.link_no(71)), G.pay(F.link_no(71), "880000042", 90, posted=D(2026, 3, 25))]
    pcns += [71]
    return {"informational": a, "funded": b}


def explore_np8_informational_twin_same_group(world, monkeypatch):
    return _one_run(world, monkeypatch, _np8_info_twin_same_group, "np8(3) control: the same payer's informational copy")


def explore_np8_informational_wo(world, monkeypatch):
    return _one_run(world, monkeypatch, lambda s, r, p: _np8_info_twin(s, r, p, plb_reason="WO"),
             "np8(3) variant: the PLB is a recovery (WO)")


def explore_np8_informational_no_twin(world, monkeypatch):
    def build(s, rows, pcns):
        a = G.remit(s, trace="ADMIN0041", paid_on="2026-03-20", payer="TESTCARE ADMINISTRATORS", method="NON", deposit=0,
                    plb=[("CS", "ADJ 0001", 10)],
                    claims=[{"pcn": F.claim_id(71), "lines": [G.ln("99213", 150, 90, [("CO", "45", 60)])]}])
        rows += [G.charge(F.link_no(71), status="Payment Pending")]
        pcns += [71]
        return {"informational": a}
    return _one_run(world, monkeypatch, build, "np8(3) variant: no funded twin")


def _np3_offset_same_amount(s, rows, pcns):
    """EMA posted payment E's $250 under check D's number, on D's own claim (the wrong patient): a posting to move."""
    a = G.remit(s, trace="880000041", paid_on="2026-03-10",
                claims=[{"pcn": F.claim_id(4), "lines": [G.ln("99214", 400, 300, [("CO", "45", 100)])]}])
    b = G.remit(s, trace="880000042", paid_on="2026-03-25",
                claims=[{"pcn": F.claim_id(5), "lines": [G.ln("99213", 300, 250, [("CO", "45", 50)])]}])
    rows += [G.charge(F.link_no(4), cpt="99214", amount=400), G.charge(F.link_no(5), amount=300, status="Payment Pending"),
             G.pay(F.link_no(4), "880000041", 300, cpt="99214", posted=D(2026, 3, 14)),
             G.pay(F.link_no(4), "880000041", 250, cpt="99214", posted=D(2026, 3, 28))]
    pcns += [4, 5]
    return {"over": a, "short": b}


def explore_np3_offset_same_amount(world, monkeypatch):
    s, lg, tmp = world
    return _one_run(world, monkeypatch, _np3_offset_same_amount, "np3 variant: the over is the short payment's own amount")


def _big_check(s, rows, pcns):
    """A $10,000 check of 20 claims; EMA posted all of it but $40 of one claim (0.4% of the check)."""
    claims = [{"pcn": F.claim_id(200 + i), "lines": [G.ln("99214", 700, 500, [("CO", "45", 200)])]} for i in range(20)]
    a = G.remit(s, trace="880000200", paid_on="2026-03-20", claims=claims)
    for i in range(20):
        rows += [G.charge(F.link_no(200 + i), cpt="99214", amount=700),
                 G.pay(F.link_no(200 + i), "880000200", 460 if i == 0 else 500, cpt="99214", posted=D(2026, 3, 24))]
        pcns.append(200 + i)
    return {"check": a}


def explore_big_check_short_under_half_a_percent(world, monkeypatch):
    return _one_run(world, monkeypatch, _big_check, "a $10,000 check posted $40 short on one claim (under 0.5%)")


# ================================================================================================================ pins
# Each pin holds what the run at the head showed. A pin of a confirmed mechanism fails once that mechanism is fixed (then
# turn it round into the guard: the line is listed or explained). A pin named "refuted" or "control" holds a case where
# the money is accounted for today and must stay so.
def lk(n: int, svc: str = "2026-03-02", cpt: str = "99213") -> str:
    """The audit's line key: the EMA bill (the invented claim id without its sequence), the date of service, the code."""
    return f"{F.claim_id(n)[:-4]}|{svc}|{cpt}"


def gap(n: int, cents: int, reason: str = "check_not_posted", svc: str = "2026-03-02", cpt: str = "99213", fid=None):
    """One gap of the not_posted row, as audit_lists gives it: (key, reason, cents, the item it names)."""
    return (lk(n, svc, cpt), reason, cents, fid)


def ws(o: dict, key: str = "items") -> list[tuple]:
    return [(i["cents"], i["ws"], i["rule"], i["status"], i["stale"]) for i in o[key]]


def no_item(o: dict) -> bool:
    """Every gap line is held by nothing at all (gaps_by_holding: no_item only)."""
    return all(g["held_as"] == "no_item" for g in o["by_holding"] or [])


def test_np1_a_payment_older_than_365_days_is_on_no_list(world, monkeypatch):
    """C4 reads payments of the last 365 days only; the audit reads from Production's first posting (7 Mar 2025)."""
    o = explore_np1_old_payment(world, monkeypatch)
    assert ws(o) == [(8000, "work_now", "post_payment", "open", 0)]          # the control, paid 20 Mar 2026
    assert o["gaps"] == [gap(1, 9000, svc="2025-03-03")] and no_item(o)      # paid 20 Mar 2025, 409 days before
    assert {ln["key"]: ln["held_as"] for ln in o["lines"]} == {lk(1, "2025-03-03"): "no_item", lk(2): "listed"}


def test_np2_a_check_split_over_two_835s_ema_posted_one_of(world, monkeypatch):
    o = explore_np2_split(world, monkeypatch)
    assert o["items"] == [] and not o["c4"].get("n")
    assert o["gaps"] == [gap(2, 8000)] and no_item(o)


def test_np2_mirror_ema_posted_the_second_835_of_the_check(world, monkeypatch):
    o = explore_np2_split_mirror(world, monkeypatch)
    assert o["items"] == [] and not o["c4"].get("n")
    assert o["gaps"] == [gap(1, 10000, "posted_short")] and no_item(o)


def test_np2_a_number_two_payers_used_in_the_span(world, monkeypatch):
    o = explore_np2_reused_by_another_payer(world, monkeypatch)
    assert o["items"] == [] and not o["c4"].get("n")
    assert o["gaps"] == [gap(12, 7000)] and no_item(o)


def test_np3_an_over_posted_check_offsets_an_unrelated_unposted_one(world, monkeypatch):
    o = explore_np3_offset(world, monkeypatch)
    assert {k: o["c4"].get(k) for k in ("offset_n", "offset_cents", "over_n", "over_cents")} == {
        "offset_n": 1, "offset_cents": 25000, "over_n": 1, "over_cents": 30000}
    assert o["items"] == []
    assert o["gaps"] == [gap(5, 25000)] and no_item(o)


def test_np3_caveat_an_over_of_the_short_payments_own_amount(world, monkeypatch):
    """The fix's risk: EMA seems to have keyed E's $250 under D's number on D's claim. Today a credit balance on D's claim
    is listed ($150) and E's own line is a gap; an offset proven by the amount would be explained instead."""
    o = explore_np3_offset_same_amount(world, monkeypatch)
    assert (o["c4"].get("offset_cents"), o["c4"].get("over_cents")) == (25000, 25000)
    assert o["items"] == [] and o["gaps"] == [gap(5, 25000)]
    assert ("CREDIT_BALANCE", "work_now", 15000) in o["other"]


def test_np4_a_check_posted_15_dollars_short_is_on_no_list(world, monkeypatch):
    o = explore_np4_floor_posted_short(world, monkeypatch)
    assert o["items"] == [] and not o["c4"].get("n")
    assert o["gaps"] == [gap(2, 1500, "posted_short")] and no_item(o)


def test_np4_refuted_90_cents_never_posted_on_a_linked_bill_is_explained(world, monkeypatch):
    o = explore_np4_tiny_never_posted(world, monkeypatch)
    assert o["gaps"] == [] and o["row"].get("explained_cents") == 90


def test_np4_90_cents_never_posted_on_a_bill_with_no_ema_lines(world, monkeypatch):
    o = explore_np4_tiny_unlinked(world, monkeypatch)
    assert o["items"] == [] and o["gaps"] == [gap(7, 90, cpt="99211")] and no_item(o)


def test_np5_a_two_claim_item_leaves_once_its_payment_is_past_365_days_and_an_835_arrives(world, monkeypatch):
    o = explore_np5_age_out(world, monkeypatch)
    assert sorted(i["cents"] for i in o["before"]) == [8500, 16000]
    assert ws(o, "after") == [(8500, "work_now", "post_payment", "open", 0)]    # the one-claim item is kept
    assert o["vanished"][-1]["info"]["routes"] == {"facts_changed": 1}
    assert o["gaps"] == [gap(1, 9000, svc="2025-05-01"), gap(2, 7000, svc="2025-05-01", cpt="99212")] and no_item(o)


def test_np6_one_claim_outside_productions_box_drops_the_whole_payment(world, monkeypatch):
    o = explore_np6_claim_outside_box(world, monkeypatch)
    assert o["items"] == [] and o["gaps"] == [gap(52, 7000)] and no_item(o)


def test_np6b_the_audit_counts_a_service_older_than_productions_box(world, monkeypatch):
    """The reverse: the report cannot show EMA's lines for a service before its box; C4 stays silent, the audit counts."""
    o = explore_np6_service_before_the_box(world, monkeypatch)
    assert o["items"] == [] and o["gaps"] == [gap(25, 8500, svc="2026-02-15")] and no_item(o)


def test_np7_an_old_835_of_another_payer_under_the_same_number_keeps_a_gap(world, monkeypatch):
    o = explore_np7_reused_number(world, monkeypatch)
    assert o["items"] == [] and o["gaps"] == [gap(603, 5000, "posted_short", cpt="99212")]
    assert o["row"].get("unchecked_cents") == 8000                              # the old 835 itself


def test_np7_control_without_the_old_835_the_money_is_posted_elsewhere(world, monkeypatch):
    o = explore_np7_control(world, monkeypatch)
    assert o["gaps"] == [] and (o["elsewhere"].get("moved_n"), o["elsewhere"].get("moved_cents")) == (1, 5000)


def test_np8_1_refuted_a_bill_with_no_ema_lines_is_listed(world, monkeypatch):
    o = explore_np8_bill_with_no_ema_lines(world, monkeypatch)
    assert ws(o) == [(7500, "work_now", "post_payment", "open", 0)] and o["gaps"] == []


def test_np8_3_an_informational_remittance_of_another_payer_group_with_a_funded_twin(world, monkeypatch):
    o = explore_np8_informational_with_a_funded_twin(world, monkeypatch)
    assert (o["c4"].get("informational_n"), o["c4"].get("informational_cents")) == (1, 9000)
    assert o["items"] == [] and o["gaps"] == [gap(71, 9000)] and no_item(o)


def test_np8_3_control_the_same_payer_groups_copy_is_paid_twice(world, monkeypatch):
    o = explore_np8_informational_twin_same_group(world, monkeypatch)
    assert o["gaps"] == [] and o["row"].get("paid_twice_cents") == 9000


def test_np8_3_control_a_recovery_plb_is_listed(world, monkeypatch):
    o = explore_np8_informational_wo(world, monkeypatch)
    assert ws(o) == [(9000, "work_now", "post_payment", "open", 0)] and o["gaps"] == []


def test_np8_3_control_no_funded_twin_is_listed_as_never_arrived(world, monkeypatch):
    o = explore_np8_informational_no_twin(world, monkeypatch)
    assert ws(o) == [(9000, "work_now", "payment_never_arrived", "open", 0)] and o["gaps"] == []


def test_np8_4_refuted_a_recoupment_by_the_payers_claim_number_on_a_linked_bill(world, monkeypatch):
    o = explore_np8_recoupment_named_by_the_payers_claim_number(world, monkeypatch)
    assert o["c4"].get("accounted_cents") == 10000
    assert o["gaps"] == [] and o["row"].get("explained_cents") == 10000


def test_np8_4_a_recoupment_by_the_payers_claim_number_on_a_bill_with_no_ema_lines(world, monkeypatch):
    o = explore_np8_icn_recoupment_bill_with_no_ema_lines(world, monkeypatch)
    assert o["c4"].get("accounted_cents") == 10000 and o["items"] == []
    assert o["gaps"] == [gap(81, 10000)] and no_item(o)


def test_np9_while_production_is_stale_the_audit_counts_what_c4_cannot_judge(world, monkeypatch):
    o = explore_np9_stale_production(world, monkeypatch)
    assert not o["c4"].get("fresh") and o["items"] == []
    assert o["gaps"] == [gap(55, 9000)] and no_item(o)


def test_np9_a_two_claim_item_leaves_once_production_is_stale_and_an_835_arrives(world, monkeypatch):
    o = explore_np9_listed_then_stale(world, monkeypatch)
    assert sorted(i["cents"] for i in o["before"]) == [9000, 14000]
    assert ws(o, "after") == [(9000, "work_now", "post_payment", "open", 0)]
    assert o["vanished"][-1]["info"]["routes"] == {"facts_changed": 1}
    assert o["gaps"] == [gap(56, 8000), gap(57, 6000, cpt="99212")] and no_item(o)


def test_np10_an_835_with_no_trace_is_on_no_list(world, monkeypatch):
    o = explore_np10_no_trace(world, monkeypatch)
    assert o["items"] == [] and o["gaps"] == [gap(61, 9000)] and no_item(o)


def test_np11_refuted_a_p4_item_done_is_explained_by_the_audit(world, monkeypatch):
    o = explore_np11_p4_done(world, monkeypatch)
    assert ws(o, "after") == [(2000, "done", "posted_net_of_own_offset", "open", 0)]
    assert o["gaps"] == [] and o["row"].get("explained_cents") == 2000


def test_np11_control_a_worked_one_claim_item_retired_by_an_offset_is_put_back(world, monkeypatch):
    o = explore_np11_worked_then_retired_by_an_offset(world, monkeypatch)
    assert ws(o, "after") == [(25000, "work_now", "stale", "in_progress", 0)] and o["gaps"] == []


def test_np11_a_worked_two_claim_item_retired_by_an_offset_stays_stale(world, monkeypatch):
    o = explore_np11_worked_multi_claim_retired_then_new_input(world, monkeypatch)
    assert ws(o, "after") == [(25000, "done", "stale", "in_progress", 1)]
    assert o["vanished"][-1]["info"]["routes"] == {"same_service": 1, "facts_changed": 1}
    assert o["gaps"] == [gap(5, 15000), gap(6, 10000)] and no_item(o)


def test_np11_a_worked_two_claim_item_that_ages_out_stays_stale(world, monkeypatch):
    o = explore_np11_worked_multi_claim_ages_out(world, monkeypatch)
    assert ws(o, "after") == [(16000, "done", "stale", "in_progress", 1)]
    assert o["gaps"] == [gap(1, 9000, svc="2025-05-01"), gap(2, 7000, svc="2025-05-01", cpt="99212")] and no_item(o)


def test_np11_removed_by_f30b6717_a_dismissed_stale_item_holds_its_lines(world, monkeypatch):
    o = explore_np11_dismissed_multi_claim_ages_out(world, monkeypatch)
    assert ws(o, "after") == [(16000, "accepted", "person_let_go", "dismissed", 1)]
    assert o["gaps"] == [] and o["row"].get("held_cents") == 16000


def test_np12_a_check_posted_short_by_no_more_than_half_a_percent_is_called_posted_elsewhere(world, monkeypatch):
    """Not in the map: a $10,000 check EMA posted $40 short on one claim. C4 skips it (within max($1, 0.5%)); the audit
    calls the check full and moves the $40 to the note of money EMA posted to other lines of the check. EMA posted it
    nowhere; no item of this kind, and no gap is counted."""
    o = explore_big_check_short_under_half_a_percent(world, monkeypatch)
    assert o["items"] == [] and o["gaps"] == [] and o["lines"] == []
    assert (o["elsewhere"].get("moved_n"), o["elsewhere"].get("moved_cents")) == (1, 4000)


def test_caveat_a_gap_line_names_the_state_of_an_unrelated_item(world, monkeypatch):
    o = explore_heldas_caveat(world, monkeypatch)
    assert o["items"] == [] and o["gaps"] == [gap(5, 25000, fid="f" * 24)]
    assert [(ln["held_as"], ln["fid"]) for ln in o["lines"]] == [("expired", "f" * 24)]


def test_caveat_an_unrelated_work_now_item_makes_money_to_post_listed(world, monkeypatch):
    o = explore_listed_by_an_unrelated_item(world, monkeypatch)
    assert o["items"] == [] and o["gaps"] == [] and o["row"].get("listed_cents") == 25000


def test_np11_refuted_p4_with_no_ar_pair_the_posting_links_the_bill(world, monkeypatch):
    o = explore_np11_p4_done_unlinked(world, monkeypatch)
    assert o["linked"] == [("payment", 0)]
    assert ws(o, "after") == [(2000, "done", "posted_net_of_own_offset", "open", 0)]
    assert o["gaps"] == [] and o["row"].get("explained_cents") == 2000


def test_np11_a_p4_item_done_on_a_bill_whose_link_is_in_conflict_holds_a_gap(world, monkeypatch):
    """The map's P4 case: C4 nets the payer's own $20 recovery (PLB WO naming no claim, against the claim's -$20 CAS) and
    the item is done; the audit cannot place that PLB on a bill and, with no link it trusts, caps the check at what it paid."""
    o = explore_np11_p4_done_unlinked(world, monkeypatch, conflict=True)
    assert o["linked"] == [("payment", 1)]
    assert ws(o, "after") == [(2000, "done", "posted_net_of_own_offset", "open", 0)]
    assert [d[2] for d in o["decisions"]] == ["detect:remit_not_posted", "states:posted_net_of_own_offset"]
    fid = o["after"][0]["fid"]
    assert o["gaps"] == [gap(101, 2000, "posted_short", fid=fid)]
    assert [(ln["held_as"], ln["fid"]) for ln in o["lines"]] == [("done", fid)]


# ========================================================================================================== causes
# The cause of a confirmed mechanism, shown by moving only the constant it names (monkeypatched, never edited): the line
# then lands on a list or out of the gaps.
def test_np1_cause_c4s_365_day_horizon(world, monkeypatch):
    monkeypatch.setattr(ec, "UNPOSTED_DAYS", 800)
    o = explore_np1_old_payment(world, monkeypatch)
    assert sorted(i["cents"] for i in o["items"]) == [8000, 9000] and o["gaps"] == []


def test_np4_cause_c4s_25_dollar_floor(world, monkeypatch):
    monkeypatch.setattr(ec, "SHORT_MIN", 100)
    o = explore_np4_floor_posted_short(world, monkeypatch)
    assert [(i["cents"], i["ws"]) for i in o["items"]] == [(1500, "work_now")] and o["gaps"] == []


def test_np12_cause_the_half_a_percent_share(world, monkeypatch):
    monkeypatch.setattr(ec, "DIFF_SHARE", 0.0)
    monkeypatch.setattr(ec, "SHORT_MIN", 100)
    o = explore_big_check_short_under_half_a_percent(world, monkeypatch)
    assert [(i["cents"], i["ws"]) for i in o["items"]] == [(4000, "work_now")]
    assert o["elsewhere"].get("moved_cents") is None and o["row"].get("listed_cents") == 4000


def test_np3_cause_the_60_day_offset_of_shorts_that_touch_nothing(world, monkeypatch):
    """With no same-payer window, nothing offsets E (its 835 touches nothing of D's): C4 lists it. The 'near' loop
    (ema_checks.unposted_remits) is what drops it; touching shorts would still be offset by the loop above it."""
    monkeypatch.setattr(ec, "OFFSET_DAYS", 0)
    o = explore_np3_offset(world, monkeypatch)
    assert [(i["cents"], i["ws"], i["rule"]) for i in o["items"]] == [(25000, "work_now", "post_payment")]
    assert o["gaps"] == [] and not o["c4"].get("offset_n")


def test_np5_cause_the_feed_wide_fingerprint(world, monkeypatch):
    """The same age-out with no new 835 read: the remittance feed's fingerprint is unchanged, the two-claim item has no
    route, and the self-check puts it back: what lets it go is any new 835 anywhere (selfcheck._facts_of's `feed`)."""
    o = explore_np5_age_out(world, monkeypatch, new_835=False)
    assert sorted(i["cents"] for i in o["after"]) == [8500, 16000] and all(i["stale"] == 0 for i in o["after"])
    assert "facts_changed" not in (o["vanished"][-1]["info"] or {}).get("routes", {})
    assert o["gaps"] == []
