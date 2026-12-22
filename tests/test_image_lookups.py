"""The serverless image keeps two of the server's indexes (store.COMPACT_INDEXES): a lookup by any other column reads a whole table.
Deciding the items' states asked one for every item, a third of that host's analysis (22 Dec 2026). A run of many items reads the
exports once and keeps each patient's claims by the member id's core; the answers are the same to the row. Invented data only."""
import re
import sqlite3

import pytest

from remitwatch import states as S
from remitwatch.codes import register_member_core
from remitwatch.store import ddl
from tests import ema_fixtures as F

SQL = """SELECT c.patient_control_number, l.line_key, c.patient_id, c.patient_last, c.patient_first
         FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = c.transaction_key
         WHERE l.service_date >= ? AND l.service_date <= ? AND COALESCE(t.superseded, 0) = 0 AND rw_member_core(c.patient_id) = ?"""


def _store(compact: bool) -> sqlite3.Connection:
    """Forty invented patients, two of them a family on one member id, each with claims whose lines are filed out of order."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(ddl(compact))
    for t in ("T1", "T2"):
        conn.execute("INSERT INTO transactions (transaction_key, payer_name, payment_date, superseded) VALUES (?,?,?,?)",
                     (t, "PAYER TEST", "2026-05-01", int(t == "T2")))
    k = 0
    for rnd in range(3):
        for n in range(40):
            who = n - 1 if n == 7 else n                    # patients 6 and 7 share a member id: two people
            mid = f"W{800000000 + who}" if rnd != 1 else f"ABC W{800000000 + who}"
            for sub, txn in ((1, "T1"), (2, "T2")):
                k += 1
                conn.execute("INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, patient_id, patient_last, "
                             "patient_first) VALUES (?,?,?,?,?,?,?)",
                             (f"C{k}", txn, f"{70000 + n}{rnd:02d}{sub:02d}", "1", mid, f"LASTNAME{n}", f"FIRST{n}"))
                for i, day in enumerate(("2026-03-09", "2026-03-02", "2026-04-20")):
                    conn.execute("INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, service_date, paid_cents) VALUES (?,?,?,?,?,?)",
                                 (f"L{k}-{i}", f"C{k}", txn, "11102", day, 1000 * i))
    conn.commit()
    return conn


def _plan(conn, sql, params) -> str:
    return " ; ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + sql, params))


@pytest.mark.parametrize("compact", [True, False], ids=["image", "server"])
def test_a_patients_lines_are_the_same_rows_with_and_without_the_kept_claims(compact):
    conn = _store(compact)
    ask = [(f"C{k}", days) for k in range(1, 241) for days in (("2026-03-02", "2026-03-09"), ("2026-04-20", "2026-04-20"), ("2026-06-01", "2026-06-02"))]
    before = [S._same_patient_rows(conn, ck, SQL, days) for ck, days in ask]
    assert sum(map(len, before)) > 1000
    assert S._keep_persons(conn) is compact, "the server's store has the index: nothing is kept there"
    assert [S._same_patient_rows(conn, ck, SQL, days) for ck, days in ask] == before      # to the row, in the same order
    S._drop(conn, S.PERSONS)
    assert not conn.execute("SELECT 1 FROM sqlite_temp_master").fetchall()
    if compact:
        register_member_core(conn)
        assert re.search(r"SCAN (TABLE )?lines|SCAN l\b", _plan(conn, SQL, ("a", "b", "c"))), "the image reads every line without them"


def test_on_the_image_a_patients_own_claims_are_read_and_never_every_line():
    conn = _store(True)
    assert S._keep_persons(conn)
    asked = []
    conn.set_trace_callback(asked.append)
    S._same_patient_rows(conn, "C1", SQL, ("2026-03-02", "2026-03-09"))
    conn.set_trace_callback(None)
    big = [q for q in asked if "FROM lines l" in q]
    assert len(big) == 1
    plan = _plan(conn, big[0], ())
    assert "SCAN" not in plan.replace("SCAN temp", ""), plan


@pytest.mark.parametrize("many", [False, True], ids=["a_few_items", "a_run_of_items"])
@pytest.mark.parametrize("indexed", [False, True], ids=["image", "server"])
def test_the_exports_rows_of_each_bill_are_the_same_read_once_or_bill_by_bill(indexed, many, monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE ema_rows (family TEXT, claim_id TEXT, claim_status TEXT, claim_submission_date TEXT, denial_date TEXT, "
                 "service_date TEXT, cpt TEXT)")
    for rnd in range(3):
        for n in range(200):
            conn.execute("INSERT INTO ema_rows VALUES (?,?,?,?,?,?,?)",
                         ("claim_status" if n % 5 else "payments", F.claim_id(n, sub=rnd + 1) if n % 7 else None, f"S{rnd}", "2026-03-02 00:00",
                          None if rnd else "2026-03-20", "2026-03-01", "11102"))
    if indexed:
        conn.execute("CREATE INDEX ix_ema_claim ON ema_rows (claim_id)")
    items = [{"finding_id": f"f{n}", "patient_control_number": F.claim_id(n)} for n in range(150 if many else 1, 200 if many else 4)]
    items += [{"finding_id": "none", "patient_control_number": None}, {"finding_id": "twin", "patient_control_number": F.claim_id(1, sub=2)}]
    monkeypatch.setattr(S, "ONE_PASS", 10**9)
    by_bill = S._export_rows(conn, items)
    assert sum(map(len, by_bill.values())) >= (100 if many else 6)
    monkeypatch.setattr(S, "ONE_PASS", 5)
    asked = []
    conn.set_trace_callback(asked.append)
    assert S._export_rows(conn, items) == by_bill
    conn.set_trace_callback(None)
    reads = [q for q in asked if "FROM ema_rows e WHERE" in q]
    assert len(reads) == (1 if many and not indexed else 0), "one pass where there is no index and many bills, else bill by bill"


def test_a_payers_fee_days_are_read_once_a_run(monkeypatch):
    """K7 asked the whole provider-adjustment table and every remittance of the payer again for each fee item."""
    from remitwatch import settled
    conn = sqlite3.connect(":memory:")
    conn.executescript(ddl(True))
    for n, payer in enumerate(("PAYER A", "PAYER B", "PAYER C")):
        for m in range(1, 6 if n else 1):
            conn.execute("INSERT INTO transactions (transaction_key, payer_name, payment_date, superseded) VALUES (?,?,?,0)", (f"T{n}{m}", payer, f"2026-0{m}-15"))
        if n < 2:
            conn.execute("INSERT INTO plb (transaction_key, reason_code, amount_cents, payer_name, payment_date) VALUES ('T', 'AH', 500, ?, '2026-01-15')", (payer,))
    put = lambda *a: a                                      # noqa: E731
    items = [{"payer_name": p, "payer_group": (p or "").title()} for p in ("PAYER A", "PAYER B", "PAYER C", "PAYER D", None) for _ in range(4)]
    alone = [settled.fees_stopped({"item": f, "_conn": conn}, "2026-06-30", put) for f in items]
    assert [bool(x) for x in alone] == [False] * 4 + [True] * 4 + [False] * 12
    ctx, asked = {}, []
    conn.set_trace_callback(asked.append)
    assert [settled.fees_stopped({"item": f, "_conn": conn, "ctx": ctx}, "2026-06-30", put) for f in items] == alone
    conn.set_trace_callback(None)
    assert len([q for q in asked if "FROM plb" in q]) == 4, "once for each payer"


class _Plans:
    """A connection that keeps the plan of every SELECT it is asked, made at that moment (its temporary tables are there)."""
    def __init__(self, conn):
        self.conn, self.plans = conn, []

    def execute(self, sql, params=()):
        if sql.lstrip()[:6].upper() == "SELECT":
            self.plans.append((sql, _plan(self.conn, sql, params)))
        return self.conn.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self.conn, name)

    def of(self, words):
        got = [p for q, p in self.plans if words in q]
        assert got, words
        return got


def _claim_files(conn, n=900):
    """The claim files (837) of n invented claims, two lines each, filed in another order than their keys."""
    from remitwatch.x12_837 import ensure_schema
    ensure_schema(conn)
    for i in range(n):
        k = (i * 7) % n
        conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created) VALUES (?,?,?)", (f"K{k:04d}", F.claim_id(k), "2026-03-04"))
        for seq in (2, 1):
            conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, service_date, charge_cents, units) "
                         "VALUES (?,?,?,?,?,?,?,?)", (f"K{k:04d}-{seq}", f"K{k:04d}", F.claim_id(k), seq, f"1110{seq}", "2026-03-02", 100 * seq + k, 1))
    conn.commit()


@pytest.mark.parametrize("compact", [True, False], ids=["image", "server"])
def test_the_claim_files_lines_are_found_by_their_claim_and_never_by_reading_every_line(compact):
    from types import SimpleNamespace
    from remitwatch.detect import Detector
    conn = _Plans(_store(compact))
    _claim_files(conn.conn)
    ask = {f"K{k:04d}": F.claim_id(k) for k in range(0, 900, 2)}
    ask["K0001"] = F.claim_id(3)                            # a key under another claim's id is no line of it
    got = Detector._lines_837(SimpleNamespace(conn=conn), ask)
    assert {k: [x[:3] for x in v] for k, v in got.items()} == {
        f"K{k:04d}": [("11101", "2026-03-02", 100 + k), ("11102", "2026-03-02", 200 + k)] for k in range(0, 900, 2)}
    for plan in conn.of("lines_837 l"):
        assert "ix_l837_pcn" in plan and not re.search(r"SCAN (TABLE lines_837 AS )?l\b", plan), plan


@pytest.mark.parametrize("compact", [True, False], ids=["image", "server"])
def test_a_bills_lines_are_read_by_its_claims_and_never_by_reading_every_line(compact):
    from remitwatch import stakes
    conn = _Plans(_store(compact))
    conn.conn.execute("UPDATE lines SET patient_control_number = (SELECT c.patient_control_number FROM claims c WHERE c.claim_key = lines.claim_key), "
                      "modifiers = 'TC', allowed_cents = 500, charge_cents = 900")
    conn.conn.commit()
    pcn = conn.conn.execute("SELECT patient_control_number FROM claims WHERE claim_key = 'C1'").fetchone()[0]
    b = stakes._bill(pcn)
    want = conn.conn.execute("""SELECT l.line_key, t.payment_date FROM lines l JOIN claims c ON c.claim_key = l.claim_key
                                JOIN transactions t ON t.transaction_key = l.transaction_key
                                WHERE l.patient_control_number >= ? AND l.patient_control_number < ? AND COALESCE(t.superseded, 0) = 0
                                ORDER BY l.patient_control_number, l.rowid""", (b, b + "~")).fetchall()
    assert want
    assert [tuple(r) for r in stakes._bill_lines(conn, b, "l.line_key, t.payment_date")] == [tuple(r) for r in want]
    conn.plans.clear()
    assert stakes._part_followed(conn, "11102", "2026-03-02", "TC", [b])["how"] == "answer"
    conn.conn.execute("CREATE TABLE findings (finding_id, patient_control_number, procedure_code, modifiers, evidence, first_seen, status, stale)")
    assert stakes._part_followed(conn, "11103", "2026-03-02", "TC", [b]) is None            # a code the bill does not carry
    for plan in conn.of("JOIN lines l"):
        assert "ix_claims_pcn" in plan and "ix_lines_claim" in plan and "SCAN" not in plan, plan


@pytest.mark.parametrize("compact", [True, False], ids=["image", "server"])
def test_the_whole_service_answered_on_another_bill_is_found_by_the_claims(compact):
    """K7: an item about one part (26) of a code, whose whole service another bill of the patient was paid for."""
    from remitwatch import stakes
    conn = _Plans(_store(compact))
    c = conn.conn
    c.execute("UPDATE lines SET patient_control_number = (SELECT c.patient_control_number FROM claims c WHERE c.claim_key = lines.claim_key), "
              "allowed_cents = 0, paid_cents = 0, charge_cents = 9000")
    c.execute("UPDATE lines SET modifiers = '26' WHERE line_key = 'L1-1'")                 # the item's own line, denied
    other = c.execute("""SELECT l.line_key, c.claim_key, c.patient_control_number, c.transaction_key FROM lines l JOIN claims c ON c.claim_key = l.claim_key
                         JOIN claims me ON me.claim_key = 'C1' AND TRIM(me.patient_id) = TRIM(c.patient_id) AND me.patient_control_number <> c.patient_control_number
                         WHERE c.transaction_key = 'T1' AND l.service_date = '2026-03-02'""").fetchone()
    c.execute("UPDATE lines SET paid_cents = 4000, allowed_cents = 5000 WHERE line_key = ?", (other[0],))
    item = {"finding_id": "x", "signal": "DENIED_OTHER", "procedure_code": "11102", "service_date": "2026-03-02", "line_key": "L1-1",
            "patient_control_number": c.execute("SELECT patient_control_number FROM claims WHERE claim_key = 'C1'").fetchone()[0]}
    out = {"x": {}}
    stakes._global_facts(conn, [item], out)
    assert out["x"]["global"]["paid_cents"] == 4000 and out["x"]["global"]["line"] == other[0]
    # the payer's reversal of that answer, under another member id: read with the bill, it takes the answer back
    c.execute("INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, patient_id) VALUES ('R1','T1',?,'22','OTHER')", (other[2],))
    c.execute("INSERT INTO lines (line_key, claim_key, transaction_key, patient_control_number, procedure_code, service_date, paid_cents, allowed_cents, "
              "charge_cents) VALUES ('R1-1','R1','T1',?,'11102','2026-03-02',-4000,-5000,-9000)", (other[2],))
    conn.plans.clear()
    out = {"x": {}}
    stakes._global_facts(conn, [item], out)
    assert "global" not in out["x"]
    byb = [p for q, p in conn.plans if "patient_control_number >= ?" in q]
    assert byb
    for plan in byb:
        assert "ix_claims_pcn" in plan and "ix_lines_claim" in plan and "SCAN" not in plan, plan
