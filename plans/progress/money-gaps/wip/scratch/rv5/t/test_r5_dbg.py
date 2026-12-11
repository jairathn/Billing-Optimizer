"""Scratch debug (fifth review only)."""
from __future__ import annotations

import pytest

from remitwatch import selfcheck as sc
from tests.test_audit_money_rules import _env, audit, gaps, kind, tk_of, usual  # noqa: F401
from tests.test_audit_more_takebacks import (ON, PAID_ON, TAKEN_ON, back, claim_number, line, remit, takeback_rows)

UMR = dict(payer="UNITED MEDICAL RESOURCES", payer_id="UMR01")
WAUSAU = dict(payer="WAUSAU", payer_id="WAUS1")


@pytest.mark.parametrize("kind", ["file"], indirect=True)
@pytest.mark.parametrize("who_recodes", ["umr", "umr_reversed_itself", "umr_nothing_after"])
def test_dbg_recode(kind, who_recodes, monkeypatch):
    c = kind.conn
    rev = UMR if who_recodes == "umr_reversed_itself" else WAUSAU
    claim_number(c, remit(c, PAID_ON, "ZZ00T0952C001", [line(c, "14301")], **UMR)[0], "PC300B")
    claim_number(c, remit(c, TAKEN_ON, "ZZ00T0952C001", [back(c, "14301")], status="22", **rev)[0], "PC300B")
    if who_recodes != "umr_nothing_after":
        claim_number(c, remit(c, "2026-05-20", "ZZ00T0952C001", [line(c, "14021")], **UMR)[0], "PC300C")
    orig = sc._replaced_payments
    def spy(rows, code, first, taker):
        out = orig(rows, code, first, taker)
        print("REPLACED", code, first, taker, [(n, [(r[0], r[1], r[2], r[3]) for r in rs]) for n, rs in out])
        return out
    monkeypatch.setattr(sc, "_replaced_payments", spy)
    orig_ws = sc._what_stands
    def spy2(rows, *a):
        out = orig_ws(rows, *a)
        print("STANDS", [(r[0], r[1], r[2], r[3], r[16]) for r in rows], out[0], out[1], len(out[3]))
        return out
    monkeypatch.setattr(sc, "_what_stands", spy2)
    a = audit(kind.conn, ON)
    print("RESULT", who_recodes, takeback_rows(kind.conn), a["rows"]["takebacks"])
