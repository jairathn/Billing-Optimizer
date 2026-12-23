"""
Tests for the rate book (remitwatch.ratebook) and the Rates tab's route: what each payer allows per unit of each code,
what is actually collected (the insurer's payment plus the patient's share), the gap and its reason, the lines left out
and why, and the reconciliation to the cent. On both store kinds (the server's file store and the compact in-memory
image the serverless cycle builds), through the API, and in the dashboard's copy. Every remittance, payer name and
number here is made up.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ratebook  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.test_activity import clp, svc, write_files  # noqa: E402

PW = "correct-horse-battery-7"
D = "20260302"


def three(n0: int, code: str, charge: str, paid: str, allowed: str, cas: str, *, cfi: str = "12", status: str = "1", units: int = 1) -> list[str]:
    return [clp(n0 + i, svc(code, charge, paid, allowed, D, lcn=f"L{n0 + i}", cas=cas, units=units), cfi=cfi, status=status) for i in range(3)]


FILES = [
    ("20260320", "ALPHA HEALTH PLAN", (
        # kept its word: 70 paid + 20 patient = 90 allowed
        three(100, "99213", "150.00", "70.00", "90.00", "CAS*CO*45*60.00~CAS*PR*2*20.00~")
        # short by 10 with no reason: 60 paid + 20 patient against 90 allowed
        + three(200, "99214", "150.00", "60.00", "90.00", "CAS*CO*45*60.00~CAS*PR*2*20.00~")
        # short by 10, and the remittance names why (CARC 59)
        + three(300, "99212", "150.00", "60.00", "90.00", "CAS*CO*45*60.00~CAS*CO*97*10.00~CAS*PR*2*20.00~")
        # the payer's own multiple-procedure cut (CARC 59) with no modifier, and a return to the operating room (78): left out
        + three(350, "11105", "150.00", "35.00", "45.00", "CAS*CO*45*60.00~CAS*CO*59*45.00~CAS*PR*2*10.00~")
        + three(360, "11106:78", "150.00", "35.00", "45.00", "CAS*CO*45*105.00~CAS*PR*2*10.00~")
        # two units: 140 paid + 40 patient = 180 allowed, 90 a unit
        + three(400, "17110", "300.00", "140.00", "180.00", "CAS*CO*45*120.00~CAS*PR*2*40.00~", units=2)
        # paid above allowed: nothing kept from the practice
        + three(500, "11102", "150.00", "95.00", "90.00", "CAS*CO*45*55.00~")
        # left out: a reduced share (modifier 51), paid as second payer, paid nothing, only two lines of a code
        + three(600, "11104:51", "150.00", "30.00", "45.00", "CAS*CO*45*105.00~CAS*PR*2*15.00~")
        + three(700, "99213", "150.00", "15.00", "90.00", "CAS*CO*45*60.00~CAS*PR*2*75.00~", status="2")
        + three(800, "99215", "250.00", "0.00", "0.00", "CAS*CO*197*250.00~")
        + three(900, "11300", "150.00", "70.00", "90.00", "CAS*CO*45*60.00~CAS*PR*2*20.00~")[:2])),
    ("20260321", "MEDICARE PART B CONTRACTOR", (
        # sequestration: 78.40 paid + 20 patient + 1.60 CO-253 = 100 allowed
        three(1000, "99213", "150.00", "78.40", "100.00", "CAS*CO*45*50.00~CAS*CO*253*1.60~CAS*PR*2*20.00~", cfi="MB"))),
]


def build_store(store: Store, tmp_path) -> Store:
    stats = store.ingest_835_paths(write_files(tmp_path, FILES))
    assert stats["errors"] == 0
    return store


def compact_store() -> Store:
    blank = Store(":memory:", compact=True)
    image = blank.to_bytes()
    blank.close()
    return Store.from_bytes(image)


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    s = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else compact_store()
    build_store(s, tmp_path)
    yield s
    s.close()


def row(d: dict, code: str, payer: str) -> dict:
    hits = [dict(zip(d["columns"], r)) for r in d["rows"] if r[0] == code and r[1] == payer]
    assert len(hits) == 1, (code, payer, hits)
    return hits[0]


def test_collected_allowed_and_the_gap_with_its_reason(store):
    ratebook.build(store.conn, log=lambda *a: None)
    d = ratebook.read(store.conn)
    assert d["ready"] is True and d["error"] is None
    kept = row(d, "99213", "ALPHA HEALTH PLAN")
    assert (kept["plan"], kept["lines"], kept["collected_avg_cents"], kept["allowed_avg_cents"]) == ("PPO", 3, 9000, 9000)
    assert (kept["paid_avg_cents"], kept["patient_avg_cents"], kept["unexplained_lines"], kept["named_gap_cents"]) == (7000, 2000, 0, 0)
    short = row(d, "99214", "ALPHA HEALTH PLAN")
    assert (short["collected_avg_cents"], short["allowed_avg_cents"], short["unexplained_lines"], short["unexplained_cents"]) == (8000, 9000, 3, 3000)
    named = row(d, "99212", "ALPHA HEALTH PLAN")
    assert (named["unexplained_lines"], named["named_gap_cents"], named["law_gap_cents"]) == (0, 3000, 0)
    units = row(d, "17110", "ALPHA HEALTH PLAN")
    assert (units["allowed_avg_cents"], units["collected_avg_cents"], units["year_allowed_median_cents"]) == (9000, 9000, 9000)
    over = row(d, "11102", "ALPHA HEALTH PLAN")
    assert (over["collected_avg_cents"], over["unexplained_lines"], over["unexplained_cents"]) == (9500, 0, 0)
    med = row(d, "99213", "MEDICARE PART B CONTRACTOR")
    assert (med["plan"], med["collected_avg_cents"], med["allowed_avg_cents"], med["law_gap_cents"], med["unexplained_lines"]) == \
        ("Medicare Part B", 9840, 10000, 480, 0)
    assert d["medicare"] == {"99213": 10000}            # the yardstick: Part B's median allowed this year
    for code in ("11104", "11105", "11106", "99215", "11300"):     # reduced share (modifier, CARC 59, 78), paid nothing, too few lines
        assert not [r for r in d["rows"] if r[0] == code], code


def test_a_payer_that_gives_what_it_paid_as_allowed_is_read_as_detection_reads_it(tmp_path):
    """99213 at 150.00: 60.00 off, 70.00 paid and 20.00 on the patient is a price of 90.00, whether the remittance says 90.00 was
    allowed or repeats the 70.00. The Rates tab said 70.00 for the second, and the worklist and the Insurers page 90.00."""
    from remitwatch.detect import Detector
    echo = "CAS*CO*45*60.00~CAS*PR*2*20.00~"
    files = [("20260320", "BETA HEALTH PLAN", three(100, "99213", "150.00", "70.00", "70.00", echo)
              # nothing on the patient: the 90.00 allowed and paid is the price
              + three(200, "99214", "150.00", "90.00", "90.00", "CAS*CO*45*60.00~")
              # a patient's share taken back beside the payment is no share
              + three(300, "99212", "150.00", "90.00", "90.00", "CAS*CO*45*60.00~CAS*PR*2*-5.00~")
              # the adjustments leave less than what was paid: never below it
              + three(400, "99215", "150.00", "70.00", "70.00", "CAS*CO*45*90.00~CAS*PR*2*20.00~"))]
    for store in (Store(str(tmp_path / "s.sqlite")), compact_store()):
        assert store.ingest_835_paths(write_files(tmp_path, files))["errors"] == 0
        ratebook.build(store.conn, log=lambda *a: None)
        d = ratebook.read(store.conn)
        got = {code: row(d, code, "BETA HEALTH PLAN") for code in ("99213", "99214", "99212", "99215")}
        assert {code: r["allowed_avg_cents"] for code, r in got.items()} == {"99213": 9000, "99214": 9000, "99212": 9000, "99215": 7000}
        assert (got["99213"]["collected_avg_cents"], got["99213"]["unexplained_lines"]) == (9000, 0)
        det = Detector(store)
        det.load()
        assert {l["procedure_code"]: l["allowed_cents"] for l in det.lines} == {code: r["allowed_avg_cents"] for code, r in got.items()}
        store.close()


def test_every_line_and_every_cent_is_accounted_for(store):
    ratebook.build(store.conn, log=lambda *a: None)
    d = ratebook.read(store.conn)
    lines, paid = store.conn.execute("SELECT COUNT(*), SUM(paid_cents) FROM lines").fetchone()
    assert sum(r[1] for r in d["recon"]) == lines and sum(r[2] for r in d["recon"]) == paid
    by = {b: (n, c) for b, n, c in d["recon"]}
    assert by[ratebook.BUCKETS[0]][0] == 18
    assert by[ratebook.BUCKETS[1]] == (3, 4500)         # paid as second payer
    assert by[ratebook.BUCKETS[2]] == (3, 0)            # paid nothing
    assert by[ratebook.BUCKETS[3]] == (9, 30000)        # modifier 51, CARC 59, modifier 78
    assert by[ratebook.BUCKETS[4]] == (2, 14000)        # two lines of a code only
    assert d["info"]["lines"] == lines and d["info"]["paid_cents"] == paid


def test_a_reconciliation_that_does_not_close_saves_nothing_and_never_fails_the_run(store, monkeypatch):
    ratebook.build(store.conn, log=lambda *a: None)
    before = store.conn.execute("SELECT COUNT(*) FROM rate_book").fetchone()[0]
    orig = ratebook._mods
    monkeypatch.setattr(ratebook, "_mods", lambda raw: (_ for _ in ()).throw(ValueError("boom")) if raw and "51" in raw else orig(raw))
    out = ratebook.refresh(store.conn, log=lambda *a: None)
    assert out == {"error": "ValueError"}
    assert store.conn.execute("SELECT COUNT(*) FROM rate_book").fetchone()[0] == before
    assert ratebook.read(store.conn)["error"] == "ValueError"


def test_nothing_about_a_patient_is_kept(store):
    ratebook.build(store.conn, log=lambda *a: None)
    text = json.dumps(ratebook.read(store.conn)).upper()
    assert not re.search(r"PATIENT\d|CB\d|M\d{6}|PC\d|L\d{3}", text)


def test_stale_until_built_and_rebuilt_on_a_new_version(store, monkeypatch):
    assert ratebook.stale(store.conn) is True
    ratebook.build(store.conn, log=lambda *a: None)
    assert ratebook.stale(store.conn) is False
    monkeypatch.setattr(ratebook, "VERSION", "99")
    assert ratebook.stale(store.conn) is True


def test_route_detection_and_the_dashboard_copy(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import api, cloud
    from remitwatch.detect import run_detection
    db = str(tmp_path / "s.sqlite")
    build_store(Store(db), tmp_path).close()
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    tc, auth = TestClient(api.app), ("oda", PW)
    assert tc.get("/api/ratebook").status_code == 401
    assert tc.get("/api/ratebook", auth=auth).json()["ready"] is False
    run_detection(db)                                   # the rate book is built with the provider tables
    got = tc.get("/api/ratebook", auth=auth).json()
    assert got["ready"] is True and len(got["rows"]) == 6 and got["medicare"] == {"99213": 10000}
    store = Store(db)
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(store.conn, path)
    copy = sqlite3.connect(path)
    assert ratebook.read(copy)["rows"] == got["rows"] and ratebook.read(copy)["recon"] == got["recon"]
    copy.close()
    store.close()
    empty = str(tmp_path / "empty.sqlite")
    cloud.empty_serving(empty)
    assert ratebook.read(sqlite3.connect(empty))["rows"] == []
