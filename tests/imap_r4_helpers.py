"""Helpers for the insurer map's round 4 tests (invented data only, built as tests/test_imap_r3_*.py build theirs): the
network's fees, a plan's lines paid a share of them, the 837s' SBR03 group numbers, the id the release before gave a
routine-rate review, and an upgrade's first step: the review the release before saved for the same remittances, under the
id its own key gave it (the class's label in the payer's base), alone or kept beside the map's review as 43dea2f's upgrade
left it."""
from __future__ import annotations

import json

from remitwatch import insurer_key as ik
from remitwatch.detect import _fid
from remitwatch.x12_837 import DDL as DDL_837, ensure_schema
from tests.test_plan_rates import DR, many, pcn, types
from tests.test_sizes_and_rates import DOC, World

# the network's fees of an invented payer group: a biopsy, a visit, a destruction
NET = (("11102", "150.00", "112.74"), ("99213", "156.66", "76.15"), ("17000", "90.00", "73.45"))
BASE = "Anthem / BCBS"


def world(tmp_path, kind: str) -> World:
    """A store of either kind with the Medicare visits that type the invented physician."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    return w


def network(start: int, n: int = 20, **kw) -> list[str]:
    """`n` claims of each of the three codes paid the network's fees, numbered from `start`, `start` + 100, `start` + 200."""
    out = []
    for j, (code, charge, fee) in enumerate(NET):
        out += many(start + 100 * j, n, code, charge, fee, **kw)
    return out


def at_share(start: int, per_code, share, **kw) -> list[str]:
    """Claims numbered from `start` on: per_code[j] of the j-th code, each paid `share` of the network's fee (one share for
    every code, or one share per code)."""
    shares = share if isinstance(share, (tuple, list)) else (share,) * len(NET)
    out, k = [], 0
    for (code, charge, fee), n, s in zip(NET, per_code, shares):
        out += many(start + k, n, code, charge, f"{float(fee) * s:.2f}", **kw)
        k += n
    return out


def thirds(n: int) -> tuple[int, int, int]:
    return n // 3, n - 2 * (n // 3), n // 3


def sbr03(w: World, numbers, group: str, payer: str = "ANTHEM") -> None:
    """The 837s of these claims, sent to `payer`, name employer group `group` (SBR03); no remittance carries it."""
    c = w.store.conn
    c.executescript(DDL_837)
    ensure_schema(c)
    for i in numbers:
        c.execute("INSERT OR REPLACE INTO claims_837 (claim_837_key, patient_control_number, payer_name, place_of_service, "
                  "service_date, sbr_group_number) VALUES (?, ?, ?, '11', '2026-04-01', ?)", (f"k837-{i}", pcn(i), payer, group))
    c.commit()


def release_id(plan: str, amount: int = 4264, code: str = "99213", base: str = BASE) -> str:
    """The id the release before (fix7c) gave a plan's routine-rate review: its key carries the contract class's label."""
    return _fid("SECOND_RATE", "SECOND_RATE", base, "2026", code, f"full plan {ik.split_label('c', plan)}", "office", amount)


def reviews(w: World, amount: int | None = None) -> list[dict]:
    """The routine-rate reviews on the list (not stale), at one routine amount if given."""
    return [r for r in w.rows("signal = 'SECOND_RATE'") if amount is None or r["ev"]["key_parts"][6] == amount]


def claims_of(r: dict) -> set:
    return {x[0] for x in r["ev"].get("claims") or []}


def work_now(w: World) -> tuple[int, int]:
    """How many routine-rate reviews Work now lists, and their dollars."""
    rows = [r for r in w.rows("signal = 'SECOND_RATE' AND status = 'open'") if r.get("work_state") == "work_now"]
    return len(rows), sum(int(r["shortfall_cents"] or 0) for r in rows)


def as_the_release_saved(w: World, review: dict, plan: str, base: str = BASE) -> str:
    """The upgrade's first step: the store as the release before left it, its review of these claims saved under the id
    the release's key gave it (the contract class's label, in the payer's base), with its history. Returns that id."""
    old = release_id(plan, review["ev"]["key_parts"][6], review["procedure_code"], base)
    if old == review["finding_id"]:
        return old
    ev = dict(review["ev"])
    kp = list(ev["key_parts"])
    kp[1], kp[4] = base, f"full plan {ik.split_label('c', plan)}"
    ev["key_parts"] = kp
    c = w.store.conn
    c.execute("UPDATE findings SET finding_id = ?, evidence = ?, first_seen = '2026-05-01T00:00:00+00:00' WHERE finding_id = ?",
              (old, json.dumps(ev), review["finding_id"]))
    c.execute("UPDATE finding_events SET finding_id = ? WHERE finding_id = ?", (old, review["finding_id"]))
    c.commit()
    return old


def kept_beside(w: World, review: dict, plan: str, claims: int | None = None, base: str = BASE) -> str:
    """The store as an upgrade to 43dea2f left it: the release's review kept by the self-check beside the map's review of
    the same claims (a copy of its row under the id the release's key gave it, listed, with the self-check's note), or of
    its first `claims` claims only. Returns that id."""
    from remitwatch.selfcheck import KEPT_HINT
    old = release_id(plan, review["ev"]["key_parts"][6], review["procedure_code"], base)
    c = w.store.conn
    cols = [d[1] for d in c.execute("PRAGMA table_info(findings)")]
    rec = dict(zip(cols, c.execute("SELECT * FROM findings WHERE finding_id = ?", (review["finding_id"],)).fetchone()))
    ev = dict(review["ev"])
    kp = list(ev["key_parts"])
    kp[1], kp[4] = base, f"full plan {ik.split_label('c', plan)}"
    ev["key_parts"] = kp
    if claims is not None:
        ev["line_keys"], ev["claims"] = ev["line_keys"][:claims], ev["claims"][:claims]
    rec.update(finding_id=old, evidence=json.dumps(ev), first_seen="2026-05-01T00:00:00+00:00", hint=KEPT_HINT)
    c.execute(f"INSERT INTO findings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [rec[k] for k in cols])
    c.commit()
    return old


def heir_of(w: World, old: str) -> str | None:
    got = w.store.conn.execute("SELECT new_id FROM finding_heirs WHERE old_id = ?", (old,)).fetchone()
    return got[0] if got else None


def folded_ids(r: dict) -> list[str]:
    return [x.get("finding_id") for x in r["ev"].get("folded") or [] if isinstance(x, dict)]
