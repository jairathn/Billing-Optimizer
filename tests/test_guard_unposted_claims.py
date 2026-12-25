"""
K8 of the review of the top 600 Work now items (2026-12-01): REMIT_NOT_POSTED ("Post the payment") listed 18 payments
EMA had posted, or that nobody had to post. C4 (ema_checks.unposted_remits) compared a payment's claims paid (CLP04) with
EMA's net posting under its trace, the trace as one sum. It is now judged claim by claim: what the payer finally kept of
the payment on each claim (less the payer's later reversals and recoupments naming it, and a later answer of the claim
that cut it), against EMA's postings on that claim under the payment's check; then under another check number no 835
carries, net of the payer's fee; then a payment the same payer made twice, EMA holding one. The patterns:

  1. a recoupment of another claim (PLB WO or FB) EMA posted as a negative row under the check: EMA equals the deposit;
  2. the deposit, less a payment vendor's fee, posted under another check number;
  3. a payment the payer took back later (a recoupment naming the claim, a reversal and a $0 answer, a later answer that
     says the claim was worth less and paid before), which EMA posted and backed out;
  4. a payment made twice (a paper check and an ACH), or a supplement's payment EMA posted from its own paper before the
     835 came, with EMA holding one.

Controls: a payment EMA never posted stays listed for its whole amount; only the claims missing are listed; a second
payer's payment is never covered by the first payer's paper check; a recoupment of part of a claim leaves the rest
listed. Every row is invented (tests/ema_fixtures.py); both store kinds run the same detection.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json

import pytest

from remitwatch import ema_checks as ec, ema_ledger as el, ema_reports as er
from remitwatch.detect import Detector
from remitwatch.store import Store
from tests import ema_fixtures as F

D = dt.date
P = F.PAYERS
SVC = D(2026, 3, 2)
S = SVC.isoformat()
SALT_HEX = "ab" * 32
TODAY = "2026-05-03"

_N = itertools.count(1)
_TX = itertools.count(1)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()


@pytest.fixture(params=["file", "compact"])
def kind(request, monkeypatch):
    if request.param == "compact":
        # the serverless host: the store image in memory, the EMA reports read there too
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
    return request.param


@pytest.fixture
def world(tmp_path, kind):
    from remitwatch import detect
    if kind == "file":
        s = Store(str(tmp_path / "store.sqlite"))
    else:
        s = Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    yield s, lg
    lg.close()
    s.close()


class Log(list):
    def __call__(self, *a):
        self.append(" ".join(str(x) for x in a))


# ------------------------------------------------------------------------------------------------------- builders
def ln(code="99213", charge=150, paid=0, adj=(), *, svc=S):
    """One 835 service line: money in dollars, adjustments as (group, reason, dollars)."""
    return {"svc": svc, "code": code, "charge": charge, "paid": paid, "adj": list(adj)}


def remit(store, *, trace, paid_on, claims, payer="BLUE CROSS TEST", method="ACH", plb=(), deposit=None) -> str:
    """One 835 payment written straight into the store. claims: dicts with pcn, lines (ln(...)), and optionally status,
    paid (the claim's CLP04 when it is not its lines' sum), claim_adj [(group, reason, dollars)], freq, last, first, icn
    (the payer's claim number, CLP07).
    plb: (reason, reference, dollars). The deposit is the claims paid less the PLB amounts unless given."""
    c = store.conn
    tk = f"TX{next(_TX):05d}"
    paid_of = [round((cl["paid"] if "paid" in cl else sum(x["paid"] for x in cl["lines"])) * 100) for cl in claims]
    total = sum(paid_of)
    dep = round(deposit * 100) if deposit is not None else total - sum(round(a * 100) for _r, _ref, a in plb)
    c.execute("INSERT INTO transactions (transaction_key, trace_number, payment_date, payer_name, superseded, payment_method, "
              "claim_paid_total_cents, payment_amount_cents, plb_total_cents) VALUES (?,?,?,?,0,?,?,?,?)",
              (tk, trace, paid_on, payer, method, total, dep, sum(round(a * 100) for _r, _ref, a in plb)))
    for i, (cl, cpaid) in enumerate(zip(claims, paid_of)):
        ck = f"{tk}-{i}"
        lines = cl["lines"]
        st = cl.get("status", "1")
        c.execute("""INSERT INTO claims (claim_key, transaction_key, patient_control_number, patient_last, patient_first, patient_id,
                     payment_date, trace_number, statement_from, claim_status_code, charge_cents, paid_cents, payer_name,
                     claim_filing_indicator, claim_frequency_code, payer_claim_control_number) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (ck, tk, cl["pcn"], cl.get("last", "TESTPATIENT"), cl.get("first", "ALPHA"), "MEMBER-TEST-1", paid_on, trace,
                   lines[0]["svc"], st, sum(round(x["charge"] * 100) for x in lines), cpaid, payer, cl.get("cfi", "12"),
                   cl.get("freq", "1"), cl.get("icn")))
        for g, r, amt in cl.get("claim_adj", ()):
            c.execute("INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents) "
                      "VALUES (?,?,?,?,?,?,?)", (tk, ck, None, "claim", g, r, round(amt * 100)))
        for j, x in enumerate(lines):
            lk = f"{ck}-{j}"
            c.execute("""INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, service_date, charge_cents, paid_cents,
                         patient_control_number, payment_date, payer_name, claim_status_code) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                      (lk, ck, tk, x["code"], x["svc"], round(x["charge"] * 100), round(x["paid"] * 100), cl["pcn"], paid_on,
                       payer, st))
            for g, r, amt in x["adj"]:
                c.execute("INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents) "
                          "VALUES (?,?,?,?,?,?,?)", (tk, ck, lk, "line", g, r, round(amt * 100)))
    for reason, ref, amt in plb:
        c.execute("INSERT INTO plb (transaction_key, reason_code, reference, amount_cents, payer_name, payment_date, trace_number) "
                  "VALUES (?,?,?,?,?,?,?)", (tk, reason, ref, round(amt * 100), payer, paid_on, trace))
    c.commit()
    return tk


def charge(link, cpt="99213", amount=150, patient=0, svc=SVC, posted=None, **kw):
    return F.production_row(link=link, cpt=cpt, charges=amount, patient=patient, svc=svc, posted=posted or svc, **kw)


def pay(link, check, amount, cpt="99213", patient=0, svc=SVC, posted=D(2026, 3, 31), payer=P["bcbs"], **kw):
    return F.production_row(link=link, cpt=cpt, ins_paid=amount, check=check, patient=patient, svc=svc, posted=posted,
                            payer=payer, **kw)


def later(link=99, posted=D(2026, 5, 1)):
    """A charge on another claim that carries Production's as_of to `posted` (EMA's report reaches that day)."""
    return charge(F.link_no(link), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=posted, status="Payment Pending")


def pairs(*ns, patient=0):
    """A/R rows pairing claim n with EMA claim n (a $0 balance: the A/R only names the pair)."""
    return [F.ar_row(claim=F.claim_id(n), link=F.link_no(n), patient=patient, svc=SVC, current=0, aging=D(2026, 4, 25))
            for n in ns]


def load(store, ledger, tmp_path, rows, ar_rows=None):
    if ar_rows:
        p = F.write(str(tmp_path / f"ar{next(_N)}.xlsx"), F.ar_xlsx(ar_rows))
        r = er.ingest_file(store, p, via="test", log=Log())
        assert r["status"] == "current", r
    p = F.write(str(tmp_path / f"prod{next(_N)}.csv"), F.production_csv(rows))
    r = er.ingest_file(store, p, via="test", ledger=ledger, log=Log())
    assert r["status"] == "current", r
    el.refresh(store, ledger, parts="AB", log=Log())


def run(store, today=TODAY):
    det = Detector(store, run_id=f"r{next(_N)}", today=today)
    det.run()
    assert det.ema_errors == [], det.ema_errors
    return det


def unposted(store, tk=None):
    store.conn.row_factory = None
    cols = [r[1] for r in store.conn.execute("PRAGMA table_info(findings)")]
    got = [dict(zip(cols, r)) for r in store.conn.execute(
        "SELECT * FROM findings WHERE signal = 'REMIT_NOT_POSTED' AND COALESCE(stale, 0) = 0 ORDER BY finding_id")]
    return [f for f in got if tk is None or f["transaction_key"] == tk]


def summary(store):
    return json.loads(store.conn.execute("SELECT value FROM meta WHERE key = ?", (ec.UNPOSTED_KEY,)).fetchone()[0])


# ------------------------------------------------------------------------------------------------ the tests that fail today
def test_a_recoupment_of_another_claim_ema_posted_under_the_check_is_not_money_to_post(world, tmp_path):
    """Pattern 1 (the cluster's test 1). Claims paid $100, $200 and $300; a PLB WO of $50 recovers an earlier payment of
    another claim; the deposit is $550. EMA posts the three claims in full and the $50 recoupment as a negative row on
    that other claim under the same check: EMA equals the deposit, nothing is left to post (it used to read '$50 short')."""
    store, lg = world
    remit(store, trace="880000009", paid_on="2026-03-10",
          claims=[{"pcn": F.claim_id(9), "lines": [ln("99212", 90, 50, [("CO", "45", 40)])]}])
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", plb=[("WO", F.claim_id(9), 50)],
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 400, 100, [("CO", "45", 300)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 400, 200, [("CO", "45", 200)])]},
                       {"pcn": F.claim_id(3), "lines": [ln("99213", 400, 300, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(n), amount=400) for n in (1, 2, 3)] + [charge(F.link_no(9), cpt="99212", amount=90)]
    rows += [pay(F.link_no(9), "880000009", 50, cpt="99212", posted=D(2026, 3, 12)),
             pay(F.link_no(1), F.check_no(1), 100), pay(F.link_no(2), F.check_no(1), 200), pay(F.link_no(3), F.check_no(1), 300),
             pay(F.link_no(9), F.check_no(1), -50, cpt="99212"), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2, 3, 9))
    run(store)
    assert unposted(store, tk) == [], [(f["title"], f["shortfall_cents"]) for f in unposted(store, tk)]
    s = summary(store)
    assert s["accounted_n"] == 1 and s["accounted_cents"] == 5000 and s["short_n"] == 0


def test_a_deposit_less_a_vendor_fee_posted_under_another_number_is_not_money_to_post(world, tmp_path):
    """Pattern 2 (the cluster's test 2). A claim paid $296.30; the payment vendor's fee (PLB CS, naming no claim) is $7.32;
    the deposit is $288.98. No EMA check carries the trace: EMA posted $288.98 on the claim under a paper number 19 days
    later. That is the payment, posted (it used to read 'not posted in EMA')."""
    store, lg = world
    tk = remit(store, trace="ZELIS0001", paid_on="2026-03-20", plb=[("CS", "VENDOR FEE 0001", 7.32)],
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 75.06, [("CO", "45", 74.94)]),
                                                         ln("11102", 300, 221.24, [("CO", "45", 78.76)])]}])
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102", amount=300),
            pay(F.link_no(1), "PAPER-0001", 75.06, posted=D(2026, 4, 8)),
            pay(F.link_no(1), "PAPER-0001", 213.92, cpt="11102", posted=D(2026, 4, 8)), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert unposted(store, tk) == [], [(f["title"], f["shortfall_cents"]) for f in unposted(store, tk)]
    s = summary(store)
    assert s["n"] == 0 and s["elsewhere_n"] == 1 and s["elsewhere_cents"] == 29630


def test_a_payment_the_payer_recouped_naming_the_claim_and_ema_backed_out_is_not_money_to_post(world, tmp_path):
    """Pattern 3. The payment paid claim 1 $801.39 and claim 2 $65.31; EMA posted both, and backed out claim 1's money when
    the payer recouped all of it on a later payment (PLB WO naming the claim). EMA's check is $801.39 short of the claims
    paid, and that is right: the payer kept nothing of claim 1."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("88305", 900, 801.39, [("CO", "45", 98.61)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 65.31, [("CO", "45", 84.69)])]}])
    remit(store, trace="880000077", paid_on="2026-04-20", plb=[("WO", f"{F.claim_id(1)} 7770001", 801.39)],
          claims=[{"pcn": F.claim_id(7), "lines": [ln("99212", 900, 850, [("CO", "45", 50)])]}])
    rows = [charge(F.link_no(1), cpt="88305", amount=900), charge(F.link_no(2)), charge(F.link_no(7), cpt="99212", amount=900),
            pay(F.link_no(1), F.check_no(1), 801.39, cpt="88305"), pay(F.link_no(2), F.check_no(1), 65.31),
            pay(F.link_no(1), F.check_no(1), -801.39, cpt="88305", posted=D(2026, 4, 24)),
            pay(F.link_no(7), "880000077", 850, cpt="99212", posted=D(2026, 4, 22)), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2, 7))
    run(store)
    assert unposted(store, tk) == [], [(f["title"], f["shortfall_cents"]) for f in unposted(store, tk)]


def test_a_payment_reversed_and_answered_again_at_nothing_is_not_money_to_post(world, tmp_path):
    """Pattern 3. A paper check paid claim 1 $133.84. The payer later reversed the claim (status 22) and answered it again
    paying nothing (CO-96). EMA posted the check and backed it out: the payer's last word on the claim is $0, so nothing of
    this payment is left to post."""
    store, lg = world
    tk = remit(store, trace="CHK0001", paid_on="2026-03-28", method="CHK",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 250, 133.84, [("CO", "45", 116.16)])]}])
    remit(store, trace="880000055", paid_on="2026-04-20",
          claims=[{"pcn": F.claim_id(1), "status": "22", "lines": [ln("99213", -250, -133.84, [("CO", "45", -116.16)])]},
                  {"pcn": F.claim_id(1), "lines": [ln("99213", 250, 0, [("CO", "96", 250)])]},
                  {"pcn": F.claim_id(8), "lines": [ln("99212", 300, 133.84, [("CO", "45", 166.16)])]}])
    rows = [charge(F.link_no(1), amount=250), charge(F.link_no(8), cpt="99212", amount=300),
            pay(F.link_no(1), "CHK0001", 133.84), pay(F.link_no(1), "CHK0001", -133.84, posted=D(2026, 4, 24)),
            pay(F.link_no(8), "880000055", 133.84, cpt="99212", posted=D(2026, 4, 22)), later()]
    load(store, lg, tmp_path, rows, pairs(1, 8))
    run(store)
    assert unposted(store, tk) == [], [(f["title"], f["shortfall_cents"]) for f in unposted(store, tk)]


def test_a_later_answer_that_values_the_claim_lower_and_says_it_was_paid_before_is_not_money_to_post(world, tmp_path):
    """Pattern 3. The payment paid 17312 $656.15 and 17311 $545.69. Months later the payer answered the claim again: 17311
    now at $272.85 (the second procedure's share), 17312 the same, $0 paid with CO-B13 'previously paid' of $929.00 at the
    claim. EMA posted the $1,201.84 and then took $272.84 off: its $929.00 is what the payer now says the claim is worth."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("17312", 800, 656.15, [("CO", "45", 143.85)]),
                                                         ln("17311", 700, 545.69, [("CO", "45", 154.31)])]}])
    remit(store, trace="NON0001", paid_on="2026-04-25", method="NON", deposit=0,
          claims=[{"pcn": F.claim_id(1), "paid": 0, "claim_adj": [("CO", "B13", 929.00)],
                   "lines": [ln("17311", 700, 272.85, [("CO", "45", 427.15)]), ln("17312", 800, 656.15, [("CO", "45", 143.85)])]}])
    rows = [charge(F.link_no(1), cpt="17312", amount=800), charge(F.link_no(1), cpt="17311", amount=700),
            pay(F.link_no(1), F.check_no(1), 656.15, cpt="17312"), pay(F.link_no(1), F.check_no(1), 545.69, cpt="17311"),
            pay(F.link_no(1), F.check_no(1), -272.84, cpt="17311", posted=D(2026, 4, 28)), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert unposted(store, tk) == [], [(f["title"], f["shortfall_cents"]) for f in unposted(store, tk)]


def test_a_payment_made_twice_with_ema_holding_one_is_not_money_to_post(world, tmp_path):
    """Pattern 4. A paper check paid two claims $135.41 each; a week later the same payer adjudicated both again, under new
    claim numbers of its own, and paid them by ACH, line for line. EMA posted the ACH and nothing under the paper check: the
    claims are paid once in EMA. The second payment is never money to post; it is counted on its own, and (C04 of the review
    of 2026-12-01) its item says it was paid too much, never "post it". A commercial plan's own money (24 Dec 2026): the plan
    has to ask for it, so the item is done, where it waited for the plan to take it back and then was a refund to decide. (The same adjudication sent twice, a paper check and the vendor's EFT of it, is one payment: see
    tests/test_guard_b_ema_side.py.)"""
    store, lg = world
    tk = remit(store, trace="PAPER7777", paid_on="2026-03-20", method="CHK", payer="TPA TEST ADMINISTRATORS",
               claims=[{"pcn": F.claim_id(1), "icn": "ICN-TEST-1001",
                        "lines": [ln("99214", 224.58, 135.41, [("CO", "131", 64.17), ("PR", "3", 25)])]},
                       {"pcn": F.claim_id(2), "icn": "ICN-TEST-1002",
                        "lines": [ln("99214", 224.58, 135.41, [("CO", "131", 64.17), ("PR", "3", 25)])]}])
    remit(store, trace="880000031", paid_on="2026-03-27", payer="TPA TEST ADMINISTRATORS",
          claims=[{"pcn": F.claim_id(1), "icn": "ICN-TEST-2001",
                   "lines": [ln("99214", 224.58, 135.41, [("CO", "131", 64.17), ("PR", "3", 25)])]},
                  {"pcn": F.claim_id(2), "icn": "ICN-TEST-2002",
                   "lines": [ln("99214", 224.58, 135.41, [("CO", "131", 64.17), ("PR", "3", 25)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=224.58), charge(F.link_no(2), cpt="99214", amount=224.58, patient=1),
            pay(F.link_no(1), "880000031", 135.41, cpt="99214", posted=D(2026, 3, 29)),
            pay(F.link_no(2), "880000031", 135.41, cpt="99214", patient=1, posted=D(2026, 3, 29)), later()]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    got = unposted(store, tk)
    assert [(f["state_rule"], f["work_state"], f["shortfall_cents"]) for f in got] == [("insurer_has_to_ask", "done", 27082)], \
        [(f["title"], f["state_rule"]) for f in got]
    assert json.loads(got[0]["evidence"])["overpaid_how"] == ["twice"] and got[0]["title"].startswith("Overpaid $270.82")
    s = summary(store)
    assert s["twice_n"] == 1 and s["twice_cents"] == 27082 and s["overpaid_n"] == 1 and s["n"] == 0 and s["short_n"] == 0


def test_a_supplements_payment_ema_posted_from_its_own_paper_is_not_money_to_post(world, tmp_path):
    """Pattern 4. Medicare paid the claim as primary; the supplement's 835 paid its $177.42 as the second payer. EMA posted
    the supplement's $177.42 from the carrier's own paper (a number no 835 carries, 16 days before the 835's date), then
    posted the 835 and backed it out. The money is posted once: nothing to post."""
    store, lg = world
    remit(store, trace="880000040", paid_on="2026-03-12", payer="MEDICARE OF KENTUCKY",
          claims=[{"pcn": F.claim_id(1), "status": "19", "lines": [ln("77280", 900, 709.46, [("PR", "2", 177.42), ("CO", "45", 13.12)])]}])
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer="SUPPLEMENT TEST LIFE",
               claims=[{"pcn": F.claim_id(1), "status": "2", "lines": [ln("77280", 900, 177.42, [("OA", "23", 722.58)])]}])
    rows = [charge(F.link_no(1), cpt="77280", amount=900, primary=P["medicare"], secondary="Supplement Test Life"),
            pay(F.link_no(1), "880000040", 709.46, cpt="77280", payer=P["medicare"], posted=D(2026, 3, 14),
                primary=P["medicare"], secondary="Supplement Test Life"),
            pay(F.link_no(1), "SUPPAPER1", 177.42, cpt="77280", payer="Supplement Test Life", posted=D(2026, 3, 12),
                primary=P["medicare"], secondary="Supplement Test Life"),
            pay(F.link_no(1), F.check_no(1), 177.42, cpt="77280", payer="Supplement Test Life", posted=D(2026, 3, 30),
                primary=P["medicare"], secondary="Supplement Test Life"),
            pay(F.link_no(1), F.check_no(1), -177.42, cpt="77280", payer="Supplement Test Life", posted=D(2026, 4, 20),
                primary=P["medicare"], secondary="Supplement Test Life"), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert unposted(store, tk) == [], [(f["title"], f["shortfall_cents"]) for f in unposted(store, tk)]


# --------------------------------------------------------------------------------------------------------- controls
def test_a_payment_ema_never_posted_stays_listed_for_its_whole_amount(world, tmp_path):
    """The review's right items: no EMA posting on any claim, no recoupment, no reversal. Listed for every dollar."""
    store, lg = world
    tk = remit(store, trace="UNSEEN0001", paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 95.50, [("CO", "45", 54.50)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99214", 220, 120, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(1), status="Payment Pending"), charge(F.link_no(2), cpt="99214", amount=220, status="Payment Pending"),
            later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    got = unposted(store, tk)
    assert [(f["shortfall_cents"], f["work_state"]) for f in got] == [(21550, "work_now")]


def test_only_the_claims_ema_is_missing_are_listed(world, tmp_path):
    """EMA posted claim 1 under the check and nothing of claim 2: the item is claim 2's money, as before."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 45.68, [("CO", "45", 104.32)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99214", 220, 120, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), cpt="99214", amount=220, status="Payment Pending"),
            pay(F.link_no(1), F.check_no(1), 45.68), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    assert [f["shortfall_cents"] for f in unposted(store, tk)] == [12000]


def test_the_first_payers_paper_check_never_covers_the_second_payers_payment(world, tmp_path):
    """The second payer's 835 paid $30 and EMA never posted it. EMA holds the first payer's $150 from its paper check (no
    835): that is the first payer's money, not the second payer's. Still listed."""
    store, lg = world
    tk = remit(store, trace="SECOND001", paid_on="2026-03-28", payer="SUPPLEMENT TEST LIFE",
               claims=[{"pcn": F.claim_id(1), "status": "2", "lines": [ln("99214", 220, 30, [("OA", "23", 190)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=220, primary=P["commercial"], secondary="Supplement Test Life"),
            pay(F.link_no(1), "PRIMARYPAPER", 150, cpt="99214", payer=P["commercial"], posted=D(2026, 3, 15),
                primary=P["commercial"], secondary="Supplement Test Life"), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert [f["shortfall_cents"] for f in unposted(store, tk)] == [3000]


def test_a_recoupment_of_part_of_a_claim_leaves_the_rest_to_post(world, tmp_path):
    """The payment paid the claim $100 and the payer later took back $40 of it naming the claim. EMA posted nothing: $60 of
    the payment still stands and is listed; the $40 the payer took is not money to post."""
    store, lg = world
    tk = remit(store, trace="UNSEEN0002", paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 100, [("CO", "45", 120)])]}])
    remit(store, trace="880000066", paid_on="2026-04-15", plb=[("WO", F.claim_id(1), 40)],
          claims=[{"pcn": F.claim_id(6), "lines": [ln("99212", 200, 140, [("CO", "45", 60)])]}])
    rows = [charge(F.link_no(1), cpt="99214", amount=220, status="Payment Pending"), charge(F.link_no(6), cpt="99212", amount=200),
            pay(F.link_no(6), "880000066", 140, cpt="99212", posted=D(2026, 4, 17)), later()]
    load(store, lg, tmp_path, rows, pairs(1, 6))
    run(store)
    assert [f["shortfall_cents"] for f in unposted(store, tk)] == [6000]
