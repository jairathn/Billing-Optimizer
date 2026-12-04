"""Review C (rates): failing tests for the Rates tab's figures. Invented data only, both store kinds."""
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


def _claims(n0: int, count: int, code="99213", paid="70.00", allowed="90.00", cas="CAS*CO*45*60.00~CAS*PR*2*20.00~", units=1, cfi="12"):
    return "".join(clp(n0 + i, svc(code, "150.00", paid, allowed, D, lcn=f"L{n0 + i}", cas=cas, units=units), cfi=cfi) for i in range(count))


def test_a_remittance_delivered_twice_is_counted_once(store, tmp_path):
    """A payer sends a remittance, then a version of it with a claim added (same payer, trace number and payment date).
    The store keeps both and hides the first (transactions.superseded, Store.mark_superseded): its claims are on the
    second. Every other reader of the store counts only standing copies; the rate book must count those lines and dollars
    once too (rule 1: the tab's footer says the buckets add up to the store's paid dollars to the cent)."""
    first = _claims(100, 2) + _claims(200, 2, code="99214", paid="60.00")
    again = first + _claims(300, 1)
    one = remit(first, "320.00", payer="ALPHA HEALTH PLAN", payer_id="ALPHA", seg_count=99, isa_ctrl="000000001", pay_date="20260320")
    two = remit(again, "400.00", payer="ALPHA HEALTH PLAN", payer_id="ALPHA", seg_count=99, isa_ctrl="000000001", pay_date="20260320")
    two = two.replace(b"*260904*0909*", b"*260905*0910*")      # sent later
    paths = []
    for i, data in enumerate((one, two)):
        p = tmp_path / f"r{i}.RMT"
        p.write_bytes(data)
        paths.append(str(p))
    assert store.ingest_835_paths(paths)["errors"] == 0
    store.mark_superseded()
    hidden = store.conn.execute("SELECT COUNT(*) FROM transactions WHERE superseded=1").fetchone()[0]
    assert hidden == 1, "the first version is hidden by the store's own rule"
    ratebook.build(store.conn, log=lambda *a: None)
    d = ratebook.read(store.conn)
    rows = {r[0]: dict(zip(d["columns"], r)) for r in d["rows"]}
    # 3 lines of 99213 were paid (2 + the claim added), not 5; the 2 lines of 99214 are too few for a rate, not 4
    assert "99214" not in rows, rows.get("99214")
    assert rows["99213"]["lines"] == 3, rows["99213"]
    standing_paid = store.conn.execute("""SELECT SUM(l.paid_cents) FROM lines l JOIN transactions t ON t.transaction_key = l.transaction_key
                                          WHERE t.superseded = 0""").fetchone()[0]
    assert d["info"]["paid_cents"] == standing_paid, (d["info"]["paid_cents"], standing_paid)


def _write(tmp_path, name: str, claims: str, payer: str, pay_date: str, ctrl: str) -> str:
    p = tmp_path / name
    p.write_bytes(remit(claims, "100.00", payer=payer, payer_id=payer[:5].replace(" ", "X"), seg_count=99, isa_ctrl=ctrl, pay_date=pay_date))
    return str(p)


def _medicare(n0: int, count: int, allowed: str, who: str) -> str:
    """Medicare Part B visits of 99213 paid at `allowed` (80 percent paid, 20 percent the patient's) by one clinician."""
    a = float(allowed)
    cas = f"CAS*CO*45*{150 - a:.2f}~CAS*PR*2*{a * 0.2:.2f}~"
    return "".join(clp(n0 + i, svc("99213", "150.00", f"{a * 0.8:.2f}", allowed, D, lcn=f"M{n0 + i}", cas=cas), cfi="MB", who=who)
                   for i in range(count))


def test_the_medicare_yardstick_does_not_move_with_who_saw_the_patients(store, tmp_path):
    """Medicare Part B pays 99213 at $100.00 to a physician and $85.00 (its 85 percent) to a nurse practitioner. A PPO
    pays its physician $100.00 on three visits: exactly Medicare's rate for the code. The tab's 'vs Medicare' takes the
    median of every Medicare line of the code, whoever billed it. With 4 physician visits and 3 NP visits it reads $100.00
    (the PPO at 100 percent); with one more NP visit than physician visits it reads $85.00 and the same PPO, paying the
    same, reads 118 percent (green, 'over 110 percent'). On the private copy the yardstick is Medicare's PA/NP amount for
    9 of the 25 busiest codes (99213, 99212, 99203, 17000, 17004, 17110, G2211 ...) and the fee schedule for the rest."""
    ppo = _claims(10, 3, paid="80.00", allowed="100.00", cas="CAS*CO*45*50.00~CAS*PR*2*20.00~")
    paths = [_write(tmp_path, "p.RMT", ppo, "BRAVO PPO PLAN", "20260320", "000000101"),
             _write(tmp_path, "m1.RMT", _medicare(100, 4, "100.00", "ann") + _medicare(200, 3, "85.00", "bob"),
                    "MEDICARE PART B CONTRACTOR", "20260321", "000000102")]
    assert store.ingest_835_paths(paths)["errors"] == 0
    ratebook.build(store.conn, log=lambda *a: None)
    before = ratebook.read(store.conn)["medicare"]["99213"]
    assert store.ingest_835_paths([_write(tmp_path, "m2.RMT", _medicare(300, 2, "85.00", "bob"), "MEDICARE PART B CONTRACTOR",
                                          "20260322", "000000103")])["errors"] == 0
    ratebook.build(store.conn, log=lambda *a: None)
    after = ratebook.read(store.conn)["medicare"]["99213"]
    assert (before, after) == (10000, 10000), (before, after)


def test_allowed_per_unit_counts_the_units_billed_where_the_remittance_leaves_svc05_empty(store, tmp_path):
    """Three destructions of three lesions each (17003 x 3): the payer allowed $54.00 a line, $18.00 a lesion, and left
    SVC05 (units paid) empty, giving the units billed in SVC07. Detection reads such a line as three units
    (Detector.paid_units_of, the owner's rule on units); the rate book divides by SVC05 only and shows $54.00 a unit,
    three times the payer's rate (on the private copy: 162 lines in 44 of the tab's rows, some rows overstated 1.6 to 3
    times)."""
    from tests.test_sizes_and_rates import sv
    lines = "".join(clp(400 + i, sv("17003", "90.00", "43.20", "54.00", units="", billed_units="3",
                                    cas="CAS*CO*45*36.00~CAS*PR*2*10.80~", dos=D)) for i in range(3))
    assert store.ingest_835_paths([_write(tmp_path, "u.RMT", lines, "ALPHA HEALTH PLAN", "20260320", "000000201")])["errors"] == 0
    assert store.conn.execute("SELECT COUNT(*) FROM lines WHERE procedure_code='17003' AND paid_units IS NULL AND original_units=3").fetchone()[0] == 3
    ratebook.build(store.conn, log=lambda *a: None)
    d = ratebook.read(store.conn)
    rows = {r[0]: dict(zip(d["columns"], r)) for r in d["rows"]}
    assert rows["17003"]["allowed_avg_cents"] == 1800, rows["17003"]


def test_one_misdated_line_does_not_empty_this_years_column(store, tmp_path):
    """The rate book's 'this year' is the newest year of any service date in the store. The store keeps a date as the
    remittance wrote it (detect.real_day: a remittance can carry a date no calendar has); one line dated 2099 (a payer's
    typing error) makes 2099 'this year': every row's year median becomes None ('none this year') and the Medicare
    comparison disappears from the whole tab."""
    ok = _claims(10, 3) + "".join(clp(20 + i, svc("99213", "150.00", "78.40", "100.00", D, lcn=f"N{i}",
                                                  cas="CAS*CO*45*50.00~CAS*CO*253*1.60~CAS*PR*2*20.00~"), cfi="MB") for i in range(3))
    odd = clp(30, svc("99212", "90.00", "40.00", "50.00", "20990301", lcn="Z1", cas="CAS*CO*45*40.00~CAS*PR*2*10.00~"))
    assert store.ingest_835_paths([_write(tmp_path, "y.RMT", ok + odd, "ALPHA HEALTH PLAN", "20260320", "000000301")])["errors"] == 0
    ratebook.build(store.conn, log=lambda *a: None)
    d = ratebook.read(store.conn)
    assert d["info"]["year"] == "2026", d["info"]["year"]
    assert all(r[10] is not None for r in d["rows"]), [(r[0], r[10]) for r in d["rows"]]


# ---------------------------------------------------------------- added with the fixes: the edges of the three rules above


def _lesions(n0: int, count: int, cas: str = "CAS*CO*45*36.00~CAS*PR*2*10.80~") -> str:
    """17003 lines allowed $54.00 with SVC05 and SVC07 both empty."""
    from tests.test_sizes_and_rates import sv
    return "".join(clp(n0 + i, sv("17003", "90.00", "43.20", "54.00", units="", cas=cas, dos=D)) for i in range(count))


def test_allowed_per_unit_reads_the_units_the_837_billed_where_the_remittance_gives_none(store, tmp_path):
    """The same lines with neither SVC05 nor SVC07: each claim's 837 billed the 17003 at three units. Where the line's
    adjustments account for its whole charge (the payer answered every unit billed), it is three units, $18.00 a unit, as
    detection reads it; where $10.80 of the charge is not accounted for, nothing says so, and it is one unit, as before."""
    from tests.test_837_sends import send
    from tests.test_fx_837 import clm837
    assert store.ingest_835_paths([_write(tmp_path, "a.RMT", _lesions(400, 3), "ALPHA HEALTH PLAN", "20260320", "000000401"),
                                   _write(tmp_path, "b.RMT", _lesions(500, 3, cas="CAS*CO*45*36.00~"), "BRAVO PPO PLAN", "20260320",
                                          "000000402")])["errors"] == 0
    send(store, tmp_path, [clm837(f"CB{n:07d}C017", [("17003", "90.00", D, "", 3)]) for n in (400, 401, 402, 500, 501, 502)],
         "20260303")
    ratebook.build(store.conn, log=lambda *a: None)
    d = ratebook.read(store.conn)
    rows = {(r[0], r[1]): dict(zip(d["columns"], r)) for r in d["rows"]}
    assert rows[("17003", "ALPHA HEALTH PLAN")]["allowed_avg_cents"] == 1800, rows[("17003", "ALPHA HEALTH PLAN")]
    assert rows[("17003", "BRAVO PPO PLAN")]["allowed_avg_cents"] == 5400, rows[("17003", "BRAVO PPO PLAN")]


def _mb(n0: int, count: int, code: str, allowed: str, who: str) -> str:
    """Medicare Part B lines of `code` allowed `allowed` (80 percent paid, 20 percent the patient's), billed by `who`."""
    a = float(allowed)
    cas = f"CAS*CO*45*{150 - a:.2f}~CAS*PR*2*{a * 0.2:.2f}~"
    return "".join(clp(n0 + i, svc(code, "150.00", f"{a * 0.8:.2f}", allowed, D, lcn=f"M{n0 + i}", cas=cas), cfi="MB", who=who)
                   for i in range(count))


def test_the_medicare_yardstick_leaves_out_only_the_pa_np_share(store, tmp_path):
    """Only an amount at 85 percent of another of Medicare's for the code is the PA/NP rate. Two amounts that are not (a
    physician's $100.00 on 4 visits, $90.00 on 5) are both Medicare's own: the yardstick is their median, $90.00, as before.
    A code only a nurse practitioner billed to Medicare keeps her amount: nothing on file gives the physician's."""
    m = _mb(100, 4, "99213", "100.00", "ann") + _mb(200, 5, "99213", "90.00", "bob") + _mb(300, 3, "99212", "85.00", "bob")
    assert store.ingest_835_paths([_write(tmp_path, "m.RMT", m, "MEDICARE PART B CONTRACTOR", "20260321", "000000501")])["errors"] == 0
    ratebook.build(store.conn, log=lambda *a: None)
    assert ratebook.read(store.conn)["medicare"] == {"99213": 9000, "99212": 8500}
