"""The rate book: what each payer allows, and what the practice actually collects, per unit of each procedure code.

Built from the store's 835 lines, rules only, for the Rates tab. One row per code, payer name and plan type (the claim's
filing indicator: PPO, HMO, Medicare Advantage, Medicaid ...), over the lines a primary payer paid at its full rate:

  allowed     the payer's own figure for the line (835 AMT*B6): the contract or fee-schedule price.
  collected   what the insurer paid plus what it put on the patient (every PR adjustment: deductible, coinsurance,
              copay). When the payer kept its word, collected equals allowed to the cent.
  gap         allowed minus collected, with the reason the remittance itself gives. Medicare's 2% sequestration
              (CO-253) and its quality-program adjustment (CO-144, which can add or take) are the law, not an
              underpayment; another reduction the remittance names is shown as named; what no adjustment explains is
              counted as unexplained, line by line, because that is money the payer kept without saying why.

Every line of the store is counted once, in the table or in exactly one reason it was left out; the reasons add up to
the store's lines and its paid dollars to the cent (rule 1), and the build refuses to save tables that do not. A remittance
the payer sent again (a later version with the same payer, trace and date, Store.mark_superseded) stands for the first: only
the copy that stands is read, as every other reader of the store's money reads it, and the hidden copies' lines and dollars
are named apart (info's copies_lines, copies_paid_cents), never dropped silently (review C-1).

Aggregates only: codes, payer names, plan types, counts and cents. No patient, claim or check is kept.
"""
from __future__ import annotations

import json
import sqlite3
import statistics
from datetime import datetime, timezone

VERSION = "3"                   # bump when the tables or the way they are filled change; they are then rebuilt
INFO_KEY = "ratebook:info"
ERROR_KEY = "ratebook:error"
MIN_LINES = 3                   # fewer lines for a code, payer and plan say too little to call it the payer's rate

DDL = """
CREATE TABLE IF NOT EXISTS rate_book (
    code TEXT NOT NULL, payer TEXT NOT NULL, plan TEXT NOT NULL,
    lines INTEGER NOT NULL,
    allowed_avg_cents INTEGER NOT NULL, allowed_median_cents INTEGER NOT NULL,
    collected_avg_cents INTEGER NOT NULL, paid_avg_cents INTEGER NOT NULL, patient_avg_cents INTEGER NOT NULL,
    year_lines INTEGER NOT NULL, year_allowed_median_cents INTEGER,
    law_gap_cents INTEGER NOT NULL,            -- sequestration and quality-program adjustments, summed
    named_gap_cents INTEGER NOT NULL,          -- other reductions the remittance names, summed
    unexplained_lines INTEGER NOT NULL, unexplained_cents INTEGER NOT NULL,
    PRIMARY KEY (code, payer, plan)
);
CREATE TABLE IF NOT EXISTS rate_book_recon (
    bucket TEXT PRIMARY KEY, ord INTEGER NOT NULL, lines INTEGER NOT NULL, paid_cents INTEGER NOT NULL
);
"""
TABLES = ("rate_book", "rate_book_recon")

PLAN = {"11": "Other non-federal", "12": "PPO", "13": "POS", "14": "EPO", "15": "Indemnity", "16": "Medicare Advantage",
        "17": "Dental", "AM": "Auto", "BL": "Blue Cross Blue Shield", "CH": "Tricare", "CI": "Commercial", "DS": "Disability",
        "HM": "HMO", "LM": "Liability", "MA": "Medicare Part A", "MB": "Medicare Part B", "MC": "Medicaid",
        "OF": "Other federal", "TV": "Title V", "VA": "VA", "WC": "Workers' comp", "ZZ": "Unknown"}
MEDICARE_PLAN = PLAN["MB"]      # the yardstick commercial contracts are written against
# modifiers under which a payer pays a set share of its rate (bilateral, multiple procedure, reduced or stopped service,
# surgical care only, postoperative care only, preoperative care only, return to the operating room, co-surgeon, assistant): such a line says nothing about the rate itself
REDUCING = {"50", "51", "52", "53", "54", "55", "56", "62", "73", "74", "78", "80", "81", "82", "AS"}
REDUCING_CARC = {"59"}       # the payer applied its own multiple-procedure or concurrent-care cut, with or without a modifier
LAW = {"253", "144"}            # CARC 253 sequestration, 144 incentive (quality program) adjustment
CONTRACTUAL = "45"              # charge above the allowed amount: the write-off, not part of allowed

BUCKETS = ("In the table",
           "Paid as second payer, reversed, or denied",
           "Primary payer paid nothing (denied, or all to the patient)",
           "Paid at a reduced share (modifier 50 to 56, 62, 73, 74, 78, 80 to 82, AS, or the payer's own multiple-procedure cut, CARC 59)",
           f"Fewer than {MIN_LINES} lines for that code, payer and plan",
           "Paid, but the remittance gives no allowed amount",
           "No procedure code")


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    if info(conn).get("version") not in (None, VERSION):
        for t in TABLES:
            conn.execute(f"DROP TABLE IF EXISTS {t}")
    conn.executescript(DDL)


def info(conn: sqlite3.Connection) -> dict:
    try:
        r = conn.execute("SELECT value FROM meta WHERE key=?", (INFO_KEY,)).fetchone()
        return json.loads(r[0]) if r else {}
    except (sqlite3.Error, ValueError):
        return {}


def stale(conn: sqlite3.Connection) -> bool:
    """True when the store holds lines and the rate book was never built or was built by an older version."""
    try:
        if conn.execute("SELECT 1 FROM lines LIMIT 1").fetchone() is None:
            return False
    except sqlite3.Error:
        return False
    return info(conn).get("version") != VERSION


def _mods(raw: str | None) -> set[str]:
    if not raw:
        return set()
    try:
        got = json.loads(raw)
        return {str(m).strip().upper() for m in got} if isinstance(got, list) else set()
    except ValueError:
        return {m.strip().upper() for m in str(raw).replace(",", " ").split() if m.strip()}


def _avg(xs) -> int:
    return round(sum(xs) / len(xs)) if xs else 0


def build(conn: sqlite3.Connection, log=print) -> dict:
    """Rebuild the rate book from the store. Raises if the reconciliation does not close (nothing is saved then)."""
    ensure_schema(conn)
    adj: dict[str, list[int]] = {}      # line_key -> [patient share, law adjustments, other named reductions]
    cut: set[str] = set()               # lines the payer cut by its own multiple-procedure rule
    for key, group, reason, cents in conn.execute("SELECT line_key, group_code, reason_code, amount_cents FROM adjustments"):
        a = adj.setdefault(key, [0, 0, 0])
        if reason in REDUCING_CARC:
            cut.add(key)
        cents = cents or 0
        if group == "PR":
            a[0] += cents
        elif reason in LAW:
            a[1] += cents
        elif reason != CONTRACTUAL:
            a[2] += cents
    year_row = conn.execute("SELECT MAX(substr(service_date,1,4)) FROM lines WHERE service_date GLOB '[12][0-9][0-9][0-9]*'").fetchone()
    year = year_row[0] if year_row else None
    groups: dict[tuple[str, str, str], list[tuple]] = {}
    counts = {b: [0, 0] for b in BUCKETS}
    total_lines = total_paid = 0
    # the copies that stand: a remittance the payer sent again hides its first version (transactions.superseded), whose
    # claims are all on the later one; a line whose transaction is not on file is read, never dropped (rule 1)
    q = """SELECT l.line_key, l.procedure_code, UPPER(TRIM(COALESCE(l.payer_name, ''))), COALESCE(k.claim_filing_indicator, ''),
                  COALESCE(l.allowed_cents, 0), COALESCE(l.paid_cents, 0), l.paid_units, l.modifiers, l.claim_status_code,
                  substr(l.service_date, 1, 4)
           FROM lines l LEFT JOIN claims k ON k.claim_key = l.claim_key
           LEFT JOIN transactions t ON t.transaction_key = l.transaction_key
           WHERE COALESCE(t.superseded, 0) = 0"""
    for key, code, payer, fi, allowed, paid, units, mods, status, yr in conn.execute(q):
        total_lines += 1
        total_paid += paid
        if not code:
            bucket = BUCKETS[6]
        elif str(status) not in ("1", "19"):       # processed as primary (19: and forwarded to the next payer)
            bucket = BUCKETS[1]
        elif paid <= 0:
            bucket = BUCKETS[2]
        elif allowed <= 0:
            bucket = BUCKETS[5]
        elif _mods(mods) & REDUCING or key in cut:
            bucket = BUCKETS[3]
        else:
            u = units if units and units > 0 else 1
            pr, law, named = adj.get(key, (0, 0, 0))
            gap = allowed - paid - pr
            if abs(gap) <= 1:
                kind = "match"
            elif abs(gap - law) <= 2:
                kind = "law"
            elif abs(gap - law - named) <= 2:
                kind = "named"
            elif gap < 0:
                kind = "over"           # collected more than allowed: nothing kept from the practice
            else:
                kind = "unexplained"
            plan = PLAN.get(fi, fi or "Unknown")
            groups.setdefault((code.strip().upper(), payer or "UNKNOWN", plan), []).append(
                (allowed / u, (paid + pr) / u, paid / u, pr / u, yr, paid, kind, gap, law))
            continue
        counts[bucket][0] += 1
        counts[bucket][1] += paid
    rows = []
    for (code, payer, plan), v in groups.items():
        if len(v) < MIN_LINES:
            counts[BUCKETS[4]][0] += len(v)
            counts[BUCKETS[4]][1] += sum(x[5] for x in v)
            continue
        counts[BUCKETS[0]][0] += len(v)
        counts[BUCKETS[0]][1] += sum(x[5] for x in v)
        this_year = [x[0] for x in v if x[4] == year]
        un = [x for x in v if x[6] == "unexplained"]
        rows.append((code, payer, plan, len(v), _avg([x[0] for x in v]), round(statistics.median(x[0] for x in v)),
                     _avg([x[1] for x in v]), _avg([x[2] for x in v]), _avg([x[3] for x in v]),
                     len(this_year), round(statistics.median(this_year)) if this_year else None,
                     sum(x[8] for x in v if x[6] in ("law", "named")),
                     sum(x[7] - x[8] for x in v if x[6] == "named"),
                     len(un), sum(x[7] for x in un)))
    lines_in = sum(c[0] for c in counts.values())
    paid_in = sum(c[1] for c in counts.values())
    # the hidden copies, counted on their own: the standing lines and these together are every line of the store, which the
    # check below counts apart, so a line read twice or missed fails the build
    copies = conn.execute("""SELECT COUNT(*), COALESCE(SUM(l.paid_cents), 0) FROM lines l
                             JOIN transactions t ON t.transaction_key = l.transaction_key WHERE COALESCE(t.superseded, 0) <> 0""").fetchone()
    store_lines, store_paid = conn.execute("SELECT COUNT(*), COALESCE(SUM(paid_cents), 0) FROM lines").fetchone()
    if lines_in != total_lines or paid_in != total_paid or total_lines + copies[0] != store_lines or total_paid + copies[1] != store_paid:
        raise ValueError(f"rate book does not reconcile: {lines_in} of {total_lines} lines, {paid_in} of {total_paid} cents; "
                         f"{total_lines} standing and {copies[0]} hidden of {store_lines} lines")
    conn.execute("DELETE FROM rate_book")
    conn.execute("DELETE FROM rate_book_recon")
    conn.executemany("INSERT INTO rate_book VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.executemany("INSERT INTO rate_book_recon VALUES (?,?,?,?)",
                     [(b, i, counts[b][0], counts[b][1]) for i, b in enumerate(BUCKETS)])
    meta = {"version": VERSION, "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "year": year,
            "lines": total_lines, "paid_cents": total_paid, "rows": len(rows),
            "copies_lines": copies[0], "copies_paid_cents": copies[1],
            "last_payment": (conn.execute("SELECT MAX(payment_date) FROM lines").fetchone() or [None])[0]}
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (INFO_KEY, json.dumps(meta)))
    log(f"rate book: {len(rows)} rows from {counts[BUCKETS[0]][0]} of {total_lines} lines")
    return {"rows": len(rows), "lines": counts[BUCKETS[0]][0]}


def refresh(conn: sqlite3.Connection, log=print) -> dict:
    """Rebuild without ever failing the run that asked for it; an error is kept for the tab to show."""
    from . import runlog
    try:
        out = build(conn, log=log)
        conn.execute("DELETE FROM meta WHERE key=?", (ERROR_KEY,))
        conn.commit()
        return out
    except Exception as exc:        # noqa: BLE001  (the remittance analysis must not be lost to a fault here)
        runlog.caught(exc, "ratebook")
        try:
            conn.rollback()
            conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (ERROR_KEY, type(exc).__name__))
            conn.commit()
        except sqlite3.Error as exc2:
            runlog.caught(exc2, "ratebook")
        return {"error": type(exc).__name__}


def read(conn: sqlite3.Connection) -> dict:
    """What the Rates tab shows: the rows, the reconciliation, Medicare's rate per code for the latest year, and status."""
    meta = info(conn)
    try:
        err = conn.execute("SELECT value FROM meta WHERE key=?", (ERROR_KEY,)).fetchone()
        rows = [list(r) for r in conn.execute(
            "SELECT code, payer, plan, lines, allowed_avg_cents, allowed_median_cents, collected_avg_cents, paid_avg_cents, "
            "patient_avg_cents, year_lines, year_allowed_median_cents, law_gap_cents, named_gap_cents, unexplained_lines, "
            "unexplained_cents FROM rate_book ORDER BY code, lines DESC, payer, plan")]
        recon = [list(r) for r in conn.execute("SELECT bucket, lines, paid_cents FROM rate_book_recon ORDER BY ord")]
    except sqlite3.Error:
        err, rows, recon = None, [], []
    medicare: dict[str, list[int]] = {}
    for r in rows:      # the Part B lines of every Medicare contractor, pooled, latest year
        if r[2] == MEDICARE_PLAN and r[10] is not None:
            medicare.setdefault(r[0], []).append((r[10], r[9]))
    bench = {c: max(v, key=lambda t: t[1])[0] for c, v in medicare.items()}
    return {"ready": meta.get("version") == VERSION, "info": meta, "error": err[0] if err else None,
            "columns": ["code", "payer", "plan", "lines", "allowed_avg_cents", "allowed_median_cents", "collected_avg_cents",
                        "paid_avg_cents", "patient_avg_cents", "year_lines", "year_allowed_median_cents", "law_gap_cents",
                        "named_gap_cents", "unexplained_lines", "unexplained_cents"],
            "rows": rows, "recon": recon, "medicare": bench}
