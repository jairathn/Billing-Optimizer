"""Second review probe R (scratch, never committed): one payer's number used for a payment paid just before Production's
first posting (EMA posted it after it, inside the span) and again for a payment inside the span that EMA posted short."""
from __future__ import annotations

import datetime as dt

from tests import ema_fixtures as F
import tests.test_guard_unposted_claims as G
from tests.test_audit_unposted_more import (  # noqa: F401
    OTHER, TODAY, World, _env, c4, frame, gap, held, items, lk, moved, observe, one_run, world,
)

D = dt.date


def reused_soon(s, rows, pcns):
    """BLUE CROSS TEST paid claim 701 $100 on PAPER0881 on 5 Mar 2026 (before Production's first posting, 8 Mar); EMA
    posted it on 9 Mar. It used PAPER0881 again on 1 Apr for claim 702, $70, which EMA posted $40 short ($30): $40 to post.
    EMA's two postings under the number and payer are one row of ema_checks ($130), which the ledger gives the newest 835."""
    old = G.remit(s, trace="PAPER0881", paid_on="2026-03-05", method="CHK",
                  claims=[{"pcn": F.claim_id(701), "lines": [G.ln("99213", 150, 100, [("CO", "45", 50)])]}])
    new = G.remit(s, trace="PAPER0881", paid_on="2026-04-01", method="CHK",
                  claims=[{"pcn": F.claim_id(702), "lines": [G.ln("99213", 150, 70, [("CO", "45", 80)])]}])
    rows += [G.charge(F.link_no(701)), G.charge(F.link_no(702)),
             G.pay(F.link_no(701), "PAPER0881", 100, posted=D(2026, 3, 9)),
             G.pay(F.link_no(702), "PAPER0881", 30, posted=D(2026, 4, 3))]
    pcns += [701, 702]
    return {"old": old, "new": new}


def test_r_reused_soon(world, monkeypatch):
    o = one_run(world, monkeypatch, reused_soon)
    r = world.s.conn.execute("SELECT trace_key, ins_paid, first_posted FROM ema_checks WHERE check_no = 'PAPER0881'").fetchall()
    print("\nema_checks:", [(x[0] == o["tks"]["new"], x[1], x[2]) for x in r])
    print(f"[R] items={o.get('items')} gaps={o['gaps']} lines={held(o)} row={o['row']} elsewhere={o['elsewhere']} c4={c4(world)}")
    assert [(g[0], g[2]) for g in o["gaps"]] + [(k, c) for k, c, h in held(o) if h == "listed"] == [(lk(702), 4000)]
