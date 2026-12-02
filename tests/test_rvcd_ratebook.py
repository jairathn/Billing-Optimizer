"""
The Rates tab's figures (remitwatch.ratebook), review C of the catch-up (findings C-1 to C-4): a remittance the payer sent
twice is counted once, Medicare's yardstick compares like with like, a line's units are read as detection reads them,
and one misdated line does not empty this year's column. On both store kinds (the server's file store and the compact
in-memory image the serverless cycle builds). Every remittance, payer name and number here is made up.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ratebook  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.test_activity import clp, svc  # noqa: E402
from tests.test_remitwatch import remit  # noqa: E402

D = "20260302"


def compact_store() -> Store:
    blank = Store(":memory:", compact=True)
    image = blank.to_bytes()
    blank.close()
    return Store.from_bytes(image)


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    s = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else compact_store()
    yield s
    s.close()


def _claims(n0: int, count: int, code="99213", paid="70.00", allowed="90.00", cas="CAS*CO*45*60.00~CAS*PR*2*20.00~", units=1,
            cfi="12", dos=D, who="ann") -> str:
    return "".join(clp(n0 + i, svc(code, "150.00", paid, allowed, dos, lcn=f"L{n0 + i}", cas=cas, units=units), cfi=cfi, who=who)
                   for i in range(count))


def _write(tmp_path, name: str, claims: str, payer: str, pay_date: str, ctrl: str) -> str:
    p = tmp_path / name
    p.write_bytes(remit(claims, "100.00", payer=payer, payer_id=payer[:5].replace(" ", "X"), seg_count=99, isa_ctrl=ctrl, pay_date=pay_date))
    return str(p)


def _rows(d: dict) -> dict:
    return {(r[0], r[1]): dict(zip(d["columns"], r)) for r in d["rows"]}


# --------------------------------------------------------------------------- C-1: a remittance sent twice is counted once

def test_a_remittance_the_payer_sent_again_is_counted_once(store, tmp_path):
    """A payer sends a remittance, then a version of it with a claim added (same payer, trace number and payment date).
    The store keeps both and hides the first (transactions.superseded, Store.mark_superseded): its claims are on the
    second. Every other reader of the store's money counts only the copy that stands; so does the rate book. A code with
    2 paid lines is too few for a rate (not 4), 99213 shows its 3 services (not 5), and the footer's total is the paid
    dollars of the copies that stand. The hidden copy's lines and dollars are named apart, never dropped silently."""
    first = _claims(100, 2) + _claims(200, 2, code="99214", paid="60.00")
    again = first + _claims(300, 1)
    one = remit(first, "320.00", payer="ALPHA HEALTH PLAN", payer_id="ALPHA", seg_count=99, isa_ctrl="000000001", pay_date="20260320")
    two = remit(again, "400.00", payer="ALPHA HEALTH PLAN", payer_id="ALPHA", seg_count=99, isa_ctrl="000000001", pay_date="20260320")
    two = two.replace(b"*260904*0909*", b"*260905*0910*")      # the same remittance, sent later with a claim added
    paths = []
    for i, data in enumerate((one, two)):
        p = tmp_path / f"r{i}.RMT"
        p.write_bytes(data)
        paths.append(str(p))
    assert store.ingest_835_paths(paths)["errors"] == 0
    store.mark_superseded()
    assert store.conn.execute("SELECT COUNT(*) FROM transactions WHERE superseded=1").fetchone()[0] == 1
    ratebook.build(store.conn, log=lambda *a: None)
    d = ratebook.read(store.conn)
    rows = {r[0]: dict(zip(d["columns"], r)) for r in d["rows"]}
    assert "99214" not in rows, rows.get("99214")              # 2 lines of 99214: too few for a rate
    assert rows["99213"]["lines"] == 3, rows["99213"]
    standing = store.conn.execute("""SELECT COUNT(*), SUM(l.paid_cents) FROM lines l JOIN transactions t ON t.transaction_key = l.transaction_key
                                     WHERE t.superseded = 0""").fetchone()
    hidden = store.conn.execute("""SELECT COUNT(*), SUM(l.paid_cents) FROM lines l JOIN transactions t ON t.transaction_key = l.transaction_key
                                   WHERE t.superseded = 1""").fetchone()
    assert (d["info"]["lines"], d["info"]["paid_cents"]) == tuple(standing)
    assert sum(r[1] for r in d["recon"]) == standing[0] and sum(r[2] for r in d["recon"]) == standing[1]
    assert (d["info"]["copies_lines"], d["info"]["copies_paid_cents"]) == tuple(hidden) == (4, 26000)
