"""Helpers kept for reading: invented 835 worlds for the short-payment gap diagnosis (short_vs_payer_rate).

Builds real 835 files with the tests' own segment builders (tests/test_remitwatch.remit, tests/test_sizes_and_rates.sv),
ingests them into a store of one kind (the server's file store, the serverless compact store, or that store's image saved
and opened again), runs the real Detector, then the weekly self-audit (selfcheck.self_audit, force=True), and reads back:
the audit's short_vs_payer_rate lines (list, key, cents, finding id, how a gap is held), the summary's gaps_by_holding,
the items detection made (signal, work_state, state_rule, status, claim id, date, code) and its counters.

Invented data only: claim ids ZZ00T....C001, invented payers, NPIs and member numbers."""
from __future__ import annotations

import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector, ensure_schema  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.test_remitwatch import remit as remit_bytes  # noqa: E402
from tests.test_sizes_and_rates import sv  # noqa: E402

CAN_SERIALIZE = hasattr(sqlite3.Connection, "serialize")
DOC = "1555555551"          # invented physician
DOC2 = "1555555552"         # a second invented physician
NP = "1666666661"           # an invented nurse practitioner
DR, DR2, NR = "1*DOCTOR*ONE", "1*DOCTOR*TWO", "1*NURSE*PRAC"
SALT_HEX = "5e1fc0ffee" * 6 + "0123"


def pcn(i: int, sfx: str = "C001") -> str:
    """An invented EMA-shaped claim id: ZZ00T + four digits + its submission suffix (bill ZZ00T....)."""
    return f"ZZ00T{i:04d}{sfx}"


def bill(i: int) -> str:
    return f"ZZ00T{i:04d}"


def claim(i: int, lines: str, charge: str, paid: str, *, pat: int | None = None, npi: str = DOC, prov: str = DR, cfi: str = "12",
          dos: str = "20260401", pos: str | None = "11", group: str | None = None, cls: str | None = None, status: str = "1",
          sfx: str = "C001", pr: str = "0.00") -> str:
    """Claim `i` (CLP), its patient (each claim its own invented member unless `pat`), the clinician (NM1*82), an employer
    group (REF*1L), a contract class (REF*CE), the place of service (CLP08) and the statement date."""
    pat = i if pat is None else pat
    refs = (f"REF*1L*{group}~" if group else "") + (f"REF*CE*{cls}~" if cls else "")
    return (f"CLP*{pcn(i, sfx)}*{status}*{charge}*{paid}*{pr}*{cfi}*PZ{i:07d}" + (f"*{pos}" if pos else "") + "~"
            f"NM1*QC*1*PATIENT*P{pat:05d}****MI*M{pat:08d}~NM1*82*{prov}****XX*{npi}~{refs}DTM*232*{dos}~{lines}")


def visit(i: int, code: str, charge: str, allowed: str, *, mods: str = "", dos: str = "20260401", **kw) -> str:
    """One line paid in full at `allowed` (AMT*B6 = allowed = paid; the rest CO-45)."""
    co = f"{float(charge) - float(allowed):.2f}"
    return claim(i, sv(code, charge, allowed, allowed, "1", f"CAS*CO*45*{co}~", dos, mods), charge, allowed, dos=dos, **kw)


def many(start: int, n: int, code: str, charge: str, allowed: str, **kw) -> list[str]:
    return [visit(start + k, code, charge, allowed, **kw) for k in range(n)]


def reversal(i: int, code: str, charge: str, allowed: str, *, dos: str = "20260401", **kw) -> str:
    """The payer's reversal (CLP02 22) of claim i's payment at `allowed`."""
    co = f"{float(charge) - float(allowed):.2f}"
    line = f"SVC*HC:{code}*-{charge}*-{allowed}**-1~DTM*472*{dos}~CAS*CO*45*-{co}~"
    return claim(i, line, f"-{charge}", f"-{allowed}", dos=dos, status="22", **kw)


class World:
    """One invented store of a kind: 'file' (the server), 'compact' (the serverless image in memory), 'image' (the compact
    store saved and opened again between detection and the audit, as cloud.load_raw does)."""

    def __init__(self, tmp_path, kind: str):
        self.tmp, self.kind, self.n = tmp_path, kind, 0
        self.store = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
        ensure_schema(self.store.conn)
        self.store.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        self.store.conn.commit()

    @property
    def conn(self) -> sqlite3.Connection:
        return self.store.conn

    def remit(self, claims: list[str], pay_date: str, payer: str = "ANTHEM", payer_id: str = "ANTTEST") -> None:
        for i in range(0, len(claims), 40):
            self.n += 1
            p = self.tmp / f"r{self.n:04d}.RMT"
            p.write_bytes(remit_bytes("".join(claims[i:i + 40]), "100.00", payer=payer, payer_id=payer_id, seg_count=99,
                                      isa_ctrl=f"{self.n:09d}", pay_date=pay_date))
            self.store.ingest_835_paths([str(p)])

    def detect(self, today: str) -> Detector:
        det = Detector(self.store, run_id=f"run{self.n}", today=today)
        det.run()
        return det

    def reopen(self) -> None:
        if self.kind == "image":
            data = self.store.to_bytes()
            self.store.close()
            self.store = Store.from_bytes(data)
            ensure_schema(self.store.conn)

    def close(self) -> None:
        self.store.close()


def items(conn: sqlite3.Connection, where: str = "1=1") -> list[dict]:
    out = []
    conn.row_factory = None
    for r in conn.execute(f"""SELECT finding_id, signal, category, work_state, state_rule, status, COALESCE(stale, 0),
                                     patient_control_number, service_date, procedure_code, allowed_cents, expected_cents,
                                     shortfall_cents, auto_note, evidence, appeal_deadline, line_key
                              FROM findings WHERE ({where}) ORDER BY signal, patient_control_number"""):
        ev = json.loads(r[14]) if r[14] else {}
        out.append({"fid": r[0], "signal": r[1], "category": r[2], "work_state": r[3], "state_rule": r[4], "status": r[5],
                    "stale": r[6], "pcn": r[7], "svc": r[8], "code": r[9], "allowed": r[10], "expected": r[11],
                    "shortfall": r[12], "auto_note": r[13], "deadline": r[15], "line_key": r[16],
                    "ev_line_keys": len(ev.get("line_keys") or []), "ev_claims": len(ev.get("claims") or []),
                    "basis": ev.get("basis")})
    return out


def meta(conn: sqlite3.Connection, key: str) -> dict:
    r = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    try:
        return json.loads(r[0]) if r and r[0] else {}
    except ValueError:
        return {}


def audit(w: World, today: str, cats=("short_vs_payer_rate",)) -> dict:
    """The weekly self-audit run now; its lines of the categories asked for, each gap with how it is held."""
    c = w.conn
    c.row_factory = None
    summ = sc.self_audit(c, today=today, force=True, why="measure")
    aid = summ["audit_id"]
    idx = sc._item_index(c)
    lines = []
    for lst, key, fid, cat, cents, dl in c.execute(
            "SELECT list, key, finding_id, category, cents, deadline FROM selfcheck_audit_items WHERE audit_id = ? ORDER BY list, key",
            (aid,)):
        if cat not in cats:
            continue
        held_as = sc._held_as(sc._line_entries(idx, {"key": key, "category": cat}))[0] if lst == "gap" else None
        lines.append({"list": lst, "key": key, "fid": fid, "category": cat, "cents": cents, "held_as": held_as, "deadline": dl})
    return {"summary": summ, "lines": lines, "gaps": [x for x in lines if x["list"] == "gap"],
            "by_holding": summ.get("gaps_by_holding"), "covered": (summ.get("covered_by_category") or {}).get("short_vs_payer_rate")}


def yard(w: World, today: str, pcns: list[str]) -> list[dict]:
    """Detection's yardstick for these claims' lines, read on a fresh Detector (load and baselines only; nothing saved):
    usual_rate's rate, basis and its evidence (share, n, plan_unknown, later_year), and whether _backed accepts it."""
    det = Detector(w.store, run_id="yard", today=today)
    det.load()
    det.build_baselines()
    det._tier_from_837()
    out = []
    for l in det.lines:
        if l.get("patient_control_number") not in pcns or l.get("claim_status_code") not in ("1", "19"):
            continue
        code = l.get("procedure_code")
        rate, basis, r = det.usual_rate(l, code)
        out.append({"pcn": l.get("patient_control_number"), "code": code, "allowed": l.get("allowed_cents"), "pos": l.get("pos"),
                    "rate": rate, "basis": basis,
                    "r": None if r is None else {k: r.get(k) for k in ("share", "n", "plan_unknown", "later_year", "mode", "np_unknown")},
                    "backed": None if not r else det._backed(r)})
    return out


def short_lines(conn: sqlite3.Connection) -> list[tuple]:
    """The lines the audit's short-pay rule reads (SHORT_PAY_SQL), for a look at what it judged: beside the tables it reads
    (the allowed amounts, the places of service and the later procedures), built as the rule builds them
    (_short_pay_tables) and dropped after."""
    from remitwatch import codes
    sc._short_pay_tables(conn, codes.MPPR_CODES)
    try:
        return conn.execute(sc.SHORT_PAY_SQL, (sc.SERVICE_FROM,)).fetchall()
    finally:
        for tb in sc.SHORT_PAY_TABLES:
            conn.execute(f"DROP TABLE IF EXISTS temp.{tb}")


def show(name: str, kind: str, a: dict, its: list[dict], extra: dict | None = None) -> str:
    """One observation, as a JSON line (printed with -s, and appended to the scratch results file)."""
    obs = {"scenario": name, "kind": kind,
           "gap_lines": [(g["key"], g["cents"], g["held_as"], g["fid"]) for g in a["gaps"]],
           "gap_n": len(a["gaps"]), "gap_cents": sum(g["cents"] for g in a["gaps"]),
           "other_lines": [(x["list"], x["key"], x["cents"], x["fid"]) for x in a["lines"] if x["list"] != "gap"],
           "by_holding": a["by_holding"], "covered": a["covered"],
           "items": [{k: v for k, v in i.items() if k not in ("fid",)} for i in its]}
    if extra:
        obs.update(extra)
    s = json.dumps(obs, default=str)
    print(s)
    out = os.environ.get("GAPDIAG_OUT")
    if out:
        with open(out, "a") as fh:
            fh.write(s + "\n")
    return s
