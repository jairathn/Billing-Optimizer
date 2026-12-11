"""Probe of the short-payment merge: the figures each merged group counts apart (NOTE_FIGURES) land in their own rows and
in the totals in one audit, each once. Invented data only."""
from __future__ import annotations

import json
import os

from remitwatch import selfcheck as sc
from tests.test_audit_money_rules import SP_TODAY, audit, gaps, kind, usual  # noqa: F401  (kind: a fixture)
from tests.test_audit_more_short_payments import _key, _rate, _visit
from tests.test_audit_more_writeoffs import BC, _env, written_off  # noqa: F401  (_env: autouse)


def test_p6_a_void_write_off_and_a_short_payment_on_a_thin_rate_in_one_audit(kind):
    c = kind.conn
    usual(c, code="11102", paid=100, charge=200, **BC)
    written_off(c, 721, code="11102", reasons=(("CO", "18", "duplicate"),), charges=20000, written=20000, status_class="void")
    _rate(c, "17110", 100, 15, start=400, charge=180)
    _visit(c, 31, "17110", 80, charge=180)
    kind.reopen()
    a = audit(kind.conn, SP_TODAY)
    d, s, t = a["rows"]["denials"], a["rows"]["short_payments"], a["totals"]
    got = {"denials": {f: d.get(f) for f in sc.NOTE_FIGURES if d.get(f)},
           "short_payments": {f: s.get(f) for f in sc.NOTE_FIGURES if s.get(f)},
           "totals": {f: t.get(f) for f in sc.NOTE_FIGURES if t.get(f)},
           "gaps": sorted((x["key"], x["category"], x["cents"]) for x in gaps(kind.conn))}
    rows = {x["key"]: x["notes"] for x in sc.money_table(kind.conn, SP_TODAY)["latest"]["rows"]}
    print(f"\nPROBE p6 [{os.path.basename(os.environ['RW_TREE'])}]: {json.dumps(got)}")
    assert (d["voided_n"], d["voided_cents"]) == (1, 10000), d
    assert (s["thin_rate_n"], s["thin_rate_cents"]) == (1, 2000), s
    assert (t["voided_n"], t["thin_rate_n"]) == (1, 1), t
    assert not [g for g in got["gaps"] if g[0] in ("ZZ00T0721|2026-03-02|11102", _key(31, "17110"))], got
    assert any("voided" in w for w in rows["denials"]) and any("fewer than 20" in w for w in rows["short_payments"]), rows
