"""Second review: the self-audit's whole-check reading of a bonus EMA posted beside a claim it posted short (invented)."""
from __future__ import annotations

from tests.test_audit_money_rules import AFTER, SVC2, _env, audit, check, ema_check, gaps, kind  # noqa: F401
from tests.test_selfcheck import ema_line
from tests.test_unposted_bonus_audit import bonus_claim, span


def test_probe_audit_bonus_ema_posted_beside_a_claim_posted_short(kind):
    """A check pays bill 951's 99213 $90, bill 952's 99212 $60 and a $40 bonus. EMA posted $130 on bill 951 (its $90 and
    the bonus) and $30 of bill 952: EMA lacks $30 of what the check paid."""
    c = kind.conn
    span(c)
    tk = check(c, "2026-09-01", [("ZZ00T0951", SVC2, "99213", 90), ("ZZ00T0952", SVC2, "99212", 60)])
    bonus_claim(c, tk, "QUALITYBONUS", 40)
    ema_check(c, "CHK-951", "2026-09-05", "2026-09-05", trace_key=tk, cents=16000)
    ema_line(c, 951, svc=SVC2, cpt="99213", bill="ZZ00T0951", charges=15000, ins_charges=15000, ins_paid=13000, balance=2000,
             status_class="pending")
    ema_line(c, 952, svc=SVC2, cpt="99212", bill="ZZ00T0952", charges=20000, ins_charges=20000, ins_paid=3000, balance=17000,
             status_class="pending")
    kind.reopen()
    a = audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert sum(x[2] for x in got) == 3000, (got, a["rows"]["not_posted"], a["rows"].get("posted_elsewhere"))
