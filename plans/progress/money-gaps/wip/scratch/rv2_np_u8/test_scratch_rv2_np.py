"""Second review probes (scratch, never committed). Invented data only."""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import selfcheck as sc
from tests import ema_fixtures as F
import tests.test_guard_unposted_claims as G
from tests.test_audit_unposted_more import (  # noqa: F401
    OTHER, TODAY, World, _env, c4, frame, gap, held, items, lk, moved, observe, one_run, world, ema_row, paid_on_check,
)
from tests.test_audit_money_rules import kind  # noqa: F401

D = dt.date


def show(tag, o, w=None):
    print(f"\n[{tag}] items={o.get('items')} gaps={o['gaps']} lines={held(o)} row={o['row']} elsewhere={o['elsewhere']}"
          + (f" c4={c4(w)}" if w is not None else ""))


# ---------------------------------------------------------------- Q1: NP7, EMA's payer is one 835's family, not its exact group
def two_payers_family_match(s, rows, pcns, *, payer_835="SMALLCO HEALTH MEDICARE ADVANTAGE",
                            ema_payer="Smallco Medicare Advantage"):
    """SMALLCO's MA plan paid claim 27 $100 on PAPER0791 (18 Mar); OTHERPLAN paid claim 28 $70 under the same number
    (26 Mar). EMA posted the $100 on claim 27 under the number, naming SMALLCO's plan under another spelling: the same
    company's MA plan by family, another payer group by exact name, so the ledger chooses by date alone (OTHERPLAN's, the
    newest). OTHERPLAN's $70 was never posted: money to post."""
    a = G.remit(s, trace="PAPER0791", paid_on="2026-03-18", method="CHK", payer=payer_835,
                claims=[{"pcn": F.claim_id(27), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = G.remit(s, trace="PAPER0791", paid_on="2026-03-26", method="CHK", payer=OTHER,
                claims=[{"pcn": F.claim_id(28), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
    rows += [G.charge(F.link_no(27), primary=ema_payer), G.charge(F.link_no(28), status="Payment Pending"),
             G.pay(F.link_no(27), "PAPER0791", 100, posted=D(2026, 3, 22), payer=ema_payer, primary=ema_payer)]
    pcns += [27, 28]
    return {"posted": a, "other_payer": b}


def test_q1_np7_family_match_exact_mismatch(world, monkeypatch):
    o = one_run(world, monkeypatch, two_payers_family_match)
    r = world.s.conn.execute("SELECT trace_key, payer_group FROM ema_checks WHERE check_no = 'PAPER0791'").fetchone()
    print("ema_checks trace_key is OTHERPLAN's:", r[0] == o["tks"]["other_payer"], "group:", r[1])
    show("Q1", o, world)
    assert [(g[0], g[2]) for g in o["gaps"]] == [(lk(28), 7000)], "claim 28's $70 is never posted: money to post"


def test_q1_control_the_same_spelling(world, monkeypatch):
    o = one_run(world, monkeypatch, lambda s, r, p: two_payers_family_match(s, r, p, ema_payer="SMALLCO HEALTH MEDICARE ADVANTAGE"))
    show("Q1 control", o, world)
    assert [(g[0], g[2]) for g in o["gaps"]] == [(lk(28), 7000)]


def test_q1b_hand_built(kind):
    c = kind.conn
    mine = paid_on_check(c, "PAPER0971", 971, 100, payer="SMALLCO HEALTH MEDICARE ADVANTAGE")
    theirs = paid_on_check(c, "PAPER0971", 972, 70, payer=OTHER)
    ema_row(c, "PAPER0971", "Smallco Medicare Advantage", 10000, group="Smallco Medicare Advantage", trace_key=theirs)
    kind.reopen()
    of, checks = sc._whole_checks(kind.conn, [mine, theirs], "2026-08-01")
    print("\nQ1b", of, checks)


# ---------------------------------------------------------------- Q2: NP8 (3) review, the copy paid days after its funded twin
def copy_later(s, rows, pcns, *, copy_on="2026-03-25", funded_on="2026-03-20", on_191=150.0):
    """The payer's NON copy of its funded check comes five days later under the same number: the ledger takes the newest 835
    of the number (the copy). EMA posted the funded check ($150 on claim 191; claim 192's $50 is on claim 191)."""
    out = {"funded": G.remit(s, trace="880000391", paid_on=funded_on,
                             claims=[{"pcn": F.claim_id(391), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]},
                                     {"pcn": F.claim_id(392), "lines": [G.ln("99212", 120, 50, [("CO", "45", 70)])]}]),
           "copy": G.remit(s, trace="880000391", paid_on=copy_on, method="NON", deposit=0,
                           claims=[{"pcn": F.claim_id(391), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]},
                                   {"pcn": F.claim_id(392), "lines": [G.ln("99212", 120, 50, [("CO", "45", 70)])]}])}
    rows += [G.charge(F.link_no(391)), G.charge(F.link_no(392), cpt="99212", amount=120),
             G.pay(F.link_no(391), "880000391", on_191, posted=D(2026, 3, 27))]
    pcns += [391, 392]
    return out


@pytest.mark.parametrize("on_191,want_gap,want_moved", [(150.0, [], 5000), (100.0, [(lk(392, cpt="99212"), 5000)], None)],
                         ids=["posted_in_full", "posted_short"])
def test_q2_np8_3_copy_paid_later(world, monkeypatch, on_191, want_gap, want_moved):
    o = one_run(world, monkeypatch, lambda s, r, p: copy_later(s, r, p, on_191=on_191))
    tk = world.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = '880000391'").fetchone()[0]
    print("trace_key is the copy:", tk == o["tks"]["copy"])
    show("Q2", o, world)
    assert [(g[0], g[2]) for g in o["gaps"]] == want_gap and moved(o)[1] == want_moved
    assert not o["row"].get("paid_twice_cents")


@pytest.mark.parametrize("payer_835,ema_payer", [("TESTCARE HEALTH MEDICARE ADVANTAGE", "Testcare Medicare Advantage")],
                         ids=["testcare_spelt_apart"])
def test_q1c_np7_family_match_testcare_names(world, monkeypatch, payer_835, ema_payer):
    o = one_run(world, monkeypatch, lambda s, r, p: two_payers_family_match(s, r, p, payer_835=payer_835, ema_payer=ema_payer))
    r = world.s.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = 'PAPER0791'").fetchone()
    show("Q1c", o, world)
    assert r[0] == o["tks"]["other_payer"]
    assert o["gaps"] == [gap(28, 7000, "posted_short")] and not moved(o)[0]
