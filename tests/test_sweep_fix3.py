"""
Sweep fix 3 (the sweep of every listed item for work already on file, December 2026): items the billers' Work now list
showed that were already worked, paid or settled, by patterns the rules missed.

  A   A second payer's takeback EMA never posted, beside the first payer's own reversal on another check: EMA's credit is
      a posting to fix, never a refund to decide. A PLB is one takeback with a reversal only when the same payer company
      made both; EMA's takebacks are summed per posting day, or in total, before a PLB reads as unposted.
  P3  A reversal filed under another payer group of the same company cancels the answer with its own claim number.
  D   A supplement's answer to Medicare's crossover of a claim Medicare denied as filed late is no work of its own.
  P5  A denial whose payer's own reversed answer put all of it on the deductible is the patient's share: done when the
      patient's money covers it, else the patient's to bill (a share EMA's posting rule wrote off is still to collect).
  P2  A credit only a charge posted off the claim's link makes is no credit.
  P4  A later procedure paid the policy share of its plan product's own full rate is no multiple-procedure excess.
  B   A second payer's denial is worth the share the first payer left, never its own primary rate.

Work or a decision already on file after the answer (an appeal, a corrected claim, a billing note) holds a P5 or B item
as today's rules for work in flight say: never back on Work now for work done. Controls stay listed as before. Every
patient, claim, payer and amount is invented (tests/ema_fixtures.py); each test runs on the server's file store and on
the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json

import pytest

from remitwatch import actions, ema_checks as ec, ema_ledger as el, ema_reports as er, states
from remitwatch.detect import Detector
from remitwatch.store import Store
from tests import ema_fixtures as F

D = dt.date
P = F.PAYERS
SALT_HEX = "ab" * 32
SUPP_835 = "TESTGAP SUPPLEMENT"            # a Medicare supplement carrier (codes: Medicare Supplement carriers)
SUPP_EMA = "Testgap Supplement"
MCR_835 = "MEDICARE TEST"

_N = itertools.count(1)
_TX = itertools.count(1)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "MODMED_CLIENT_ID"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    states._RESPONSE_CACHE.clear()
    states._RECOVERY_CACHE.clear()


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
    s = Store(str(tmp_path / "store.sqlite")) if kind == "file" else Store(":memory:", compact=True)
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
def ln(code="99213", charge=150, paid=0, adj=(), *, svc, allowed=None, rmk=(), mods=None, units=1):
    """One 835 service line: money in dollars, adjustments as (group, reason, dollars)."""
    return {"svc": svc, "code": code, "charge": charge, "paid": paid, "adj": list(adj), "allowed": allowed, "rmk": list(rmk),
            "mods": mods, "units": units}


def remit(store, *, trace, paid_on, claims, payer="BLUE CROSS TEST", payer_id=None, plb=()) -> str:
    """One 835 payment written straight into the store. claims: dicts with pcn, lines (ln(...)), and optionally status,
    freq, icn (the payer's claim number, CLP07), received, crossover, corrected_payer, cfi, contract_class, claim_adj
    [(group, reason, dollars)], crmk, npi. plb: (reason, reference, dollars), the deposit less their sum. Returns the
    payment's key."""
    c = store.conn
    tk = f"SF3X{next(_TX):05d}"
    paid_of = [round(sum(x["paid"] for x in cl["lines"]) * 100) for cl in claims]
    total = sum(paid_of)
    plb_c = sum(round(a * 100) for _r, _ref, a in plb)
    c.execute("INSERT INTO transactions (transaction_key, trace_number, payment_date, payer_name, payer_id, superseded, payment_method, "
              "claim_paid_total_cents, payment_amount_cents, plb_total_cents) VALUES (?,?,?,?,?,0,'ACH',?,?,?)",
              (tk, trace, paid_on, payer, payer_id, total, total - plb_c, plb_c))
    for i, (cl, cpaid) in enumerate(zip(claims, paid_of)):
        ck = f"{tk}-{i}"
        lines = cl["lines"]
        st = cl.get("status", "1")
        c.execute("""INSERT INTO claims (claim_key, transaction_key, patient_control_number, patient_last, patient_first, patient_id,
                     payment_date, trace_number, statement_from, claim_status_code, charge_cents, paid_cents, payer_name, payer_id,
                     claim_filing_indicator, claim_frequency_code, payer_claim_control_number, received_date, crossover_carrier_name,
                     corrected_payer_name, contract_class, rendering_provider_npi)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (ck, tk, cl["pcn"], "TESTPATIENT", "ALPHA", "MEMBER-TEST-1", paid_on, trace, lines[0]["svc"], st,
                   sum(round(x["charge"] * 100) for x in lines), cpaid, payer, payer_id, cl.get("cfi", "12"), cl.get("freq", "1"),
                   cl.get("icn"), cl.get("received"), cl.get("crossover"), cl.get("corrected_payer"), cl.get("contract_class"),
                   cl.get("npi")))
        for g, r, amt in cl.get("claim_adj", ()):
            c.execute("INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents) "
                      "VALUES (?,?,?,?,?,?,?)", (tk, ck, None, "claim", g, r, round(amt * 100)))
        for code in cl.get("crmk", ()):
            c.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code) VALUES (?,?,?,?,?,?)",
                      (tk, ck, None, "claim", "MOA", code))
        for j, x in enumerate(lines):
            lk = f"{ck}-{j}"
            c.execute("""INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, modifiers, service_date, charge_cents,
                         paid_cents, allowed_cents, paid_units, patient_control_number, payment_date, payer_name, payer_id,
                         claim_status_code, rendering_provider_npi) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (lk, ck, tk, x["code"], x["mods"], x["svc"], round(x["charge"] * 100), round(x["paid"] * 100),
                       None if x["allowed"] is None else round(x["allowed"] * 100), x["units"], cl["pcn"], paid_on, payer, payer_id,
                       st, cl.get("npi")))
            for g, r, amt in x["adj"]:
                c.execute("INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents) "
                          "VALUES (?,?,?,?,?,?,?)", (tk, ck, lk, "line", g, r, round(amt * 100)))
            for code in x["rmk"]:
                c.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code) VALUES (?,?,?,?,?,?)",
                          (tk, ck, lk, "line", "HE", code))
    for reason, ref, amt in plb:
        c.execute("INSERT INTO plb (transaction_key, reason_code, reference, amount_cents, payer_name, payment_date, trace_number) "
                  "VALUES (?,?,?,?,?,?,?)", (tk, reason, ref, round(amt * 100), payer, paid_on, trace))
    c.commit()
    return tk


def charge(link, cpt, amount, *, svc, posted=None, **kw):
    return F.production_row(link=link, cpt=cpt, charges=amount, svc=svc, posted=posted or svc, **kw)


def pay(link, check, amount, cpt, *, svc, posted, payer=P["bcbs"], **kw):
    return F.production_row(link=link, cpt=cpt, ins_paid=amount, check=check, svc=svc, posted=posted, payer=payer, **kw)


def later(svc, posted):
    """A charge on another claim that carries Production's as_of to `posted` (EMA's report reaches that day)."""
    return charge(F.link_no(99), "99212", 90, svc=svc, posted=posted, patient=3, status="Payment Pending")


def load(store, ledger, tmp_path, rows, ar_rows=None):
    """Read an A/R (when given) and a Production file through the real readers, refresh the summaries, as a cycle does."""
    if ar_rows:
        p = F.write(str(tmp_path / f"ar{next(_N)}.xlsx"), F.ar_xlsx(ar_rows))
        r = er.ingest_file(store, p, via="test", log=Log())
        assert r["status"] == "current", r
    p = F.write(str(tmp_path / f"prod{next(_N)}.csv"), F.production_csv(rows))
    r = er.ingest_file(store, p, via="test", ledger=ledger, log=Log())
    assert r["status"] == "current", r
    el.refresh(store, ledger, parts="AB", log=Log())


def run(store, today):
    det = Detector(store, run_id=f"r{next(_N)}", today=today)
    det.run()
    assert det.ema_errors == [], det.ema_errors
    return det


def items(store, signal=None):
    store.conn.row_factory = None
    cols = [r[1] for r in store.conn.execute("PRAGMA table_info(findings)")]
    rows = [dict(zip(cols, r)) for r in store.conn.execute("SELECT * FROM findings WHERE COALESCE(stale, 0) = 0")]
    return [r for r in rows if signal is None or r["signal"] == signal]


def brief(rows):
    return [(r["signal"], r["procedure_code"], r["shortfall_cents"], r["work_state"], r["state_rule"]) for r in rows]


def one(store, signal, **match):
    got = [r for r in items(store, signal) if all(r.get(k) == v for k, v in match.items())]
    assert len(got) == 1, brief(items(store))
    return got[0]


def state_now(store, f, today):
    store.conn.row_factory = None
    return states.state_of(store.conn, f, today=today)


# ============================================================================ A: a second payer's takeback EMA never posted
SVC_A = D(2026, 1, 12)
LINES_A = (("17311", 900.00), ("17312", 400.00), ("99213", 150.00))
# Medicare's first answer (status 19, crossed over to the supplement) and its reprocessing after the reversal: (paid,
# CO-45, PR-2) per line. The supplement pays the PR-2 each time.
MCR_FIRST = ((400.00, 400.00, 100.00), (100.00, 275.00, 25.00), (54.21, 82.20, 13.59))        # $554.21 paid, $138.59 PR
MCR_AGAIN = ((520.00, 250.00, 130.00), (125.00, 243.75, 31.25), (59.41, 75.69, 14.90))        # $704.41 paid, $176.15 PR


def a_world(store, lg, tmp_path, *, n, supp_takeback=True, mcr_plb=False, mcr_plb_later=False, ema_negatives=(), ema_extra=0.0,
            ema_reversal=False, supp_returned=False):
    """One bill of three lines. Medicare pays $554.21 on check 1 (status 19, crossed over), the supplement pays the
    $138.59 coinsurance on check 2 (status 2, its claim number SUPCLM..A). Medicare reverses its answer on check 3 (status
    22) and pays $704.41 again; the supplement's replacement (frequency 7, SUPCLM..B) pays $176.15 on check 4 and, with
    supp_takeback, takes its first $138.59 back there (PLB WO naming its first claim number). EMA posted every payment and
    no takeback: a credit of $138.59. mcr_plb: no supplement replacement; Medicare's check 3 carries its own PLB WO for the
    $554.21 it reversed, which EMA never posted (ema_reversal False: EMA holds both Medicare payments); mcr_plb_later: that
    PLB comes on a later Medicare check paying another patient's claim (the balance carried forward). ema_negatives:
    (dollars, code, posted) takebacks EMA posted under the supplement. ema_extra: dollars of supplement money EMA holds on
    17311 that no 835 carries (a hand-keyed payment). supp_returned: the supplement gives its takeback back on a later check
    (a PLB WO of -$138.59 naming the same claim number)."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_A.isoformat()
    sup_a, sup_b, mcn = f"SUPCLM{n:03d}0A", f"SUPCLM{n:03d}0B", f"MCRCLM{n:03d}0A"
    after = lambda d: (SVC_A + dt.timedelta(days=d)).isoformat()      # noqa: E731
    first = [ln(c, ch, p, [("CO", "45", co), ("PR", "2", pr)], svc=day, allowed=p + pr) for (c, ch), (p, co, pr) in zip(LINES_A, MCR_FIRST)]
    remit(store, trace=f"8831{n:02d}101", paid_on=after(14), payer=MCR_835, claims=[
        {"pcn": cid, "status": "19", "icn": mcn, "received": after(3), "crossover": SUPP_835, "cfi": "MB", "lines": first}])
    supp_first = MCR_FIRST if not mcr_plb else MCR_AGAIN
    remit(store, trace=f"8831{n:02d}102", paid_on=after(30), payer=SUPP_835, claims=[
        {"pcn": cid, "status": "2", "icn": sup_a, "received": after(16), "cfi": "CI",
         "lines": [ln(c, ch, pr, [("OA", "23", ch - pr)], svc=day) for (c, ch), (_p, _co, pr) in zip(LINES_A, supp_first)]}])
    rev = [ln(c, -ch, -p, [("CO", "45", -co), ("PR", "2", -pr)], svc=day, allowed=-(p + pr)) for (c, ch), (p, co, pr) in zip(LINES_A, MCR_FIRST)]
    again = [ln(c, ch, p, [("CO", "45", co), ("PR", "2", pr)], svc=day, allowed=p + pr) for (c, ch), (p, co, pr) in zip(LINES_A, MCR_AGAIN)]
    remit(store, trace=f"8831{n:02d}103", paid_on=after(60), payer=MCR_835,
          plb=[("WO", mcn, 554.21)] if mcr_plb and not mcr_plb_later else (),
          claims=[{"pcn": cid, "status": "22", "icn": mcn, "received": after(3), "cfi": "MB", "lines": rev},
                  {"pcn": cid, "status": "1", "icn": f"MCRCLM{n:03d}0B", "received": after(3), "cfi": "MB", "lines": again}])
    if supp_returned:
        remit(store, trace=f"8831{n:02d}106", paid_on=after(95), payer=SUPP_835, plb=[("WO", sup_a, -138.59)],
              claims=[{"pcn": F.claim_id(n + 50), "status": "1", "cfi": "CI", "lines": [ln("99212", 90, 60, [("CO", "45", 30)], svc=after(40))]}])
    if mcr_plb_later:
        remit(store, trace=f"8831{n:02d}105", paid_on=after(75), payer=MCR_835, plb=[("WO", mcn, 554.21)],
              claims=[{"pcn": F.claim_id(n + 50), "status": "1", "cfi": "MB", "lines": [ln("99212", 90, 60, [("CO", "45", 30)], svc=after(40))]}])
    if not mcr_plb:
        remit(store, trace=f"8831{n:02d}104", paid_on=after(80), payer=SUPP_835,
              plb=[("WO", sup_a, 138.59)] if supp_takeback else (),
              claims=[{"pcn": cid, "status": "2", "freq": "7", "icn": sup_b, "received": after(66), "cfi": "CI",
                       "lines": [ln(c, ch, pr, [("OA", "23", ch - pr)], svc=day) for (c, ch), (_p, _co, pr) in zip(LINES_A, MCR_AGAIN)]}])
    rows = [charge(link, c, ch, svc=SVC_A, contractual=co) for (c, ch), (_p, co, _pr) in zip(LINES_A, MCR_AGAIN)]
    for (c, _ch), (p1, _co1, _pr1), (p2, _co2, pr2) in zip(LINES_A, MCR_FIRST, MCR_AGAIN):
        rows.append(pay(link, f"8831{n:02d}101", p1, c, svc=SVC_A, posted=SVC_A + dt.timedelta(days=16), payer=P["medicare"]))
        if mcr_plb and not ema_reversal:
            rows.append(pay(link, f"8831{n:02d}103", p2, c, svc=SVC_A, posted=SVC_A + dt.timedelta(days=62), payer=P["medicare"]))
        else:
            rows.append(pay(link, f"8831{n:02d}103", round(p2 - p1, 2), c, svc=SVC_A, posted=SVC_A + dt.timedelta(days=62), payer=P["medicare"]))
        if mcr_plb:
            rows.append(pay(link, f"8831{n:02d}102", pr2, c, svc=SVC_A, posted=SVC_A + dt.timedelta(days=32), payer=SUPP_EMA))
        else:
            rows.append(pay(link, f"8831{n:02d}102", dict(zip((x[0] for x in LINES_A), (y[2] for y in MCR_FIRST)))[c], c, svc=SVC_A,
                            posted=SVC_A + dt.timedelta(days=32), payer=SUPP_EMA))
            rows.append(pay(link, f"8831{n:02d}104", pr2, c, svc=SVC_A, posted=SVC_A + dt.timedelta(days=82), payer=SUPP_EMA))
    for dollars, code, posted in ema_negatives:
        rows.append(pay(link, f"8831{n:02d}104", -dollars, code, svc=SVC_A, posted=posted, payer=SUPP_EMA))
    if ema_extra:
        rows.append(pay(link, f"HANDKEY{n:03d}", ema_extra, "17311", svc=SVC_A, posted=SVC_A + dt.timedelta(days=84), payer=SUPP_EMA))
    rows.append(later(SVC_A, SVC_A + dt.timedelta(days=100)))
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_A, current=0, aging=SVC_A + dt.timedelta(days=90),
                                              primary=P["medicare"], secondary=SUPP_EMA)])
    return cid, link


def credit_of(store, link):
    got = [r for r in items(store, "CREDIT_BALANCE") if json.loads(r["evidence"]).get("ema_link") == link]
    assert len(got) == 1, brief(items(store, "CREDIT_BALANCE"))
    return got[0]


TODAY_A = "2026-04-28"


def test_a_a_second_payers_takeback_ema_never_posted_is_a_posting_beside_the_first_payers_own_reversal(world, tmp_path):
    """The pattern (14 items on Work now as refunds to decide, $1,072.68): Medicare reversed and repaid its answer on its
    own check; the supplement took its first $138.59 back on the check of its replacement (PLB WO naming its first claim
    number). EMA posted both supplement payments and never the takeback, so it shows a credit of $138.59. That is a
    posting to fix: nothing is owed back, no refund decision, no Medicare 60 days."""
    store, lg = world
    _cid, link = a_world(store, lg, tmp_path, n=31)
    run(store, TODAY_A)
    r = credit_of(store, link)
    assert json.loads(r["evidence"])["credit_cents"] == 13859
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_unposted_takeback"), (r["state_rule"], r["state_basis"])
    assert "$138.59" in r["state_basis"] and "nothing is owed back" in r["state_basis"], r["state_basis"]
    assert "Medicare expects it back" not in r["state_basis"] and "decide refund" not in r["state_basis"], r["state_basis"]
    st = state_now(store, r, TODAY_A)
    assert st["credit_cents"] == 0 and st["takeback"]["cents"] == 13859, (st["credit_cents"], st["takeback"])
    assert any(e.get("source") == "835" and "$138.59" in e.get("text", "") for e in st["evidence"]), st["evidence"]
    from remitwatch import story
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY_A)["next_step"]
    assert nxt["route"] == "post" and nxt["expected_cents"] == 0, (nxt["route"], nxt["expected_cents"])
    assert "Nothing is owed back" in nxt["action"], nxt["action"]
    # the steps say how this takeback is posted: a negative payment under the check that took it back, as the 835's
    # provider-level adjustment names it (there is no reversal of the supplement's claim on any 835 to post)
    assert any("$138.59" in s and "provider-level adjustment WO" in s and "ending 1104" in s for s in nxt["steps"]), nxt["steps"]
    assert not [s for s in nxt["steps"] if s.startswith("Post the reversal")], nxt["steps"]
    assert "carriers's" not in nxt["action"] + r["state_basis"], (nxt["action"], r["state_basis"])


def test_a_control_a_payers_own_plb_of_its_reversal_on_the_same_check_is_one_takeback(world, tmp_path):
    """Control (today's behaviour): Medicare's check 3 reverses its $554.21 and carries its own PLB WO of $554.21 naming
    the claim; EMA posted neither. The reversal and the PLB are one takeback of $554.21, never $1,108.42."""
    store, lg = world
    _cid, link = a_world(store, lg, tmp_path, n=32, mcr_plb=True)
    run(store, TODAY_A)
    r = credit_of(store, link)
    assert json.loads(r["evidence"])["credit_cents"] == 55421
    assert r["state_rule"] == "credit_unposted_takeback", (r["state_rule"], r["state_basis"])
    st = state_now(store, r, TODAY_A)
    assert st["takeback"]["cents"] == 55421, st["takeback"]
    assert "$1,108.42" not in r["state_basis"], r["state_basis"]
    from remitwatch import story
    store.conn.row_factory = None
    steps = story.explain(store.conn, r["finding_id"], today=TODAY_A)["next_step"]["steps"]
    # a reversal on the 835 is posted as the 835 shows it (the steps of today)
    assert steps and steps[0].startswith("Post the reversal as the 835 shows it"), steps
    assert not [s for s in steps if "provider-level adjustment" in s], steps


def test_a_control_a_payers_reversal_recouped_on_a_later_check_is_one_takeback(world, tmp_path):
    """Control: Medicare reverses its $554.21 on check 3 and recoups that amount on a later check (PLB WO naming the
    claim); EMA posted neither. One takeback of $554.21: the same company's recoupment of its own reversal."""
    store, lg = world
    _cid, link = a_world(store, lg, tmp_path, n=35, mcr_plb=True, mcr_plb_later=True)
    run(store, TODAY_A)
    r = credit_of(store, link)
    assert r["state_rule"] == "credit_unposted_takeback", (r["state_rule"], r["state_basis"])
    assert state_now(store, r, TODAY_A)["takeback"]["cents"] == 55421


def test_a_control_a_takeback_the_payer_gave_back_is_no_takeback(world, tmp_path):
    """Control: the supplement took its $138.59 back and gave it back on a later check (PLB WO of -$138.59): nothing is
    taken back, so EMA's $138.59 credit is the supplement's double payment, its own to ask for (24 Dec 2026)."""
    store, lg = world
    _cid, link = a_world(store, lg, tmp_path, n=36, supp_returned=True)
    run(store, TODAY_A)
    r = credit_of(store, link)
    assert (r["work_state"], r["state_rule"]) == ("done", "insurer_has_to_ask"), (r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 13859 and not state_now(store, r, TODAY_A).get("takeback"), r["shortfall_cents"]


def forward_world(store, lg, tmp_path, *, n):
    """Medicare paid 99213 $80.00 on check 1, reversed it on check 3 with nothing else paid there (its negative balance
    carried forward, PLB FB) and paid $90.00 again on check 4; it recouped the $80.00 forwarded on two later checks of other
    patients' claims (PLB WO $50.00 and $30.00 naming the claim). EMA posted the payments and the reversal, and holds a
    $41.62 hand-keyed insurer payment no 835 carries: a credit of $21.62 (the patient's $20.00 still open) that is no
    takeback."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_A.isoformat()
    after = lambda d: (SVC_A + dt.timedelta(days=d)).isoformat()      # noqa: E731
    mcn = f"MCRCLM{n:03d}0A"
    remit(store, trace=f"8832{n:02d}101", paid_on=after(14), payer=MCR_835, claims=[
        {"pcn": cid, "icn": mcn, "received": after(3), "cfi": "MB", "lines": [ln("99213", 150, 80, [("CO", "45", 50), ("PR", "2", 20)], svc=day)]}])
    remit(store, trace=f"8832{n:02d}103", paid_on=after(45), payer=MCR_835, plb=[("FB", mcn, -80.00)], claims=[
        {"pcn": cid, "status": "22", "icn": mcn, "received": after(3), "cfi": "MB",
         "lines": [ln("99213", -150, -80, [("CO", "45", -50), ("PR", "2", -20)], svc=day)]}])
    remit(store, trace=f"8832{n:02d}104", paid_on=after(52), payer=MCR_835, claims=[
        {"pcn": cid, "icn": f"MCRCLM{n:03d}0B", "received": after(3), "cfi": "MB",
         "lines": [ln("99213", 150, 90, [("CO", "45", 40), ("PR", "2", 20)], svc=day)]}])
    for k, (d, amt) in enumerate(((60, 50.00), (67, 30.00))):
        remit(store, trace=f"8832{n:02d}11{k}", paid_on=after(d), payer=MCR_835, plb=[("WO", mcn, amt)],
              claims=[{"pcn": F.claim_id(n + 50 + k), "cfi": "MB", "lines": [ln("99212", 90, 60, [("CO", "45", 30)], svc=after(30))]}])
    rows = [charge(link, "99213", 150, svc=SVC_A, contractual=40),
            pay(link, f"8832{n:02d}101", 80, "99213", svc=SVC_A, posted=SVC_A + dt.timedelta(days=16), payer=P["medicare"]),
            pay(link, f"8832{n:02d}103", -80, "99213", svc=SVC_A, posted=SVC_A + dt.timedelta(days=47), payer=P["medicare"]),
            pay(link, f"8832{n:02d}104", 90, "99213", svc=SVC_A, posted=SVC_A + dt.timedelta(days=54), payer=P["medicare"]),
            pay(link, f"HANDKEY{n:03d}", 41.62, "99213", svc=SVC_A, posted=SVC_A + dt.timedelta(days=58), payer=P["medicare"]),
            later(SVC_A, SVC_A + dt.timedelta(days=100))]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_A, current=0, aging=SVC_A + dt.timedelta(days=90),
                                              primary=P["medicare"])])
    return link


def test_a_control_a_reversals_balance_recouped_in_parts_on_later_checks_is_no_takeback_of_its_own(world, tmp_path):
    """Control (the shape of 12 credits the narrow 'same check' rule would have misread): Medicare's reversal carried its
    negative balance forward and the recoupment came in two parts on later checks, $50.00 and $30.00 naming the claim.
    EMA posted the reversal, so those PLBs are that reversal's own money, never a takeback EMA missed: the $21.62 credit
    stays a refund to decide."""
    store, lg = world
    link = forward_world(store, lg, tmp_path, n=37)
    run(store, TODAY_A)
    r = credit_of(store, link)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_refund"), (r["state_rule"], r["state_basis"])
    st = state_now(store, r, TODAY_A)
    assert not st.get("takeback") and st["credit_cents"] == 2162, (st.get("takeback"), st["credit_cents"])


def test_a_a_takeback_ema_posted_as_four_rows_on_one_day_is_posted_and_the_rest_is_the_supplements_to_ask_for(world, tmp_path):
    """EMA posted the supplement's $138.59 takeback as four negative rows on one day ($40.00, $40.00, $40.00, $18.59, on
    three lines) and holds $60.00 of supplement money no 835 carries: the takeback reads as posted, and the $60.00 credit
    left is the supplement's own money, which it has to ask for (24 Dec 2026)."""
    store, lg = world
    posted = SVC_A + dt.timedelta(days=86)
    _cid, link = a_world(store, lg, tmp_path, n=33, ema_extra=60.0,
                         ema_negatives=((40.00, "17311", posted), (40.00, "17311", posted), (40.00, "17312", posted), (18.59, "99213", posted)))
    run(store, TODAY_A)
    r = credit_of(store, link)
    assert json.loads(r["evidence"])["credit_cents"] == 6000
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("done", "insurer_has_to_ask", 6000), (r["state_rule"], r["state_basis"])
    st = state_now(store, r, TODAY_A)
    assert st["credit_cents"] == 6000 and not st.get("takeback"), (st["credit_cents"], st.get("takeback"))
    assert "never posted" not in r["state_basis"], r["state_basis"]


def test_a_the_credit_closes_on_emas_posting_of_the_takeback(world, tmp_path):
    """What brings it back, or takes it off: EMA posts the supplement's takeback ($138.59 on one day, a later Production
    report). The credit clears, so the next analysis no longer lists the item, and the decision log says the run took it
    off on EMA's new postings (never silently)."""
    store, lg = world
    _cid, link = a_world(store, lg, tmp_path, n=34)
    run(store, TODAY_A)
    fid = credit_of(store, link)["finding_id"]
    posted = SVC_A + dt.timedelta(days=104)
    lines = dict(zip((x[0] for x in LINES_A), (y[2] for y in MCR_FIRST)))
    load(store, lg, tmp_path, [pay(link, f"8831{34:02d}104", -lines[c], c, svc=SVC_A, posted=posted, payer=SUPP_EMA) for c in lines]
         + [later(SVC_A, SVC_A + dt.timedelta(days=106))])
    run(store, "2026-05-02")
    assert not [r for r in items(store, "CREDIT_BALANCE") if json.loads(r["evidence"]).get("ema_link") == link
                and r["work_state"] == "work_now"], brief(items(store, "CREDIT_BALANCE"))
    store.conn.row_factory = None
    gone = store.conn.execute("SELECT kind, rule FROM item_decisions WHERE finding_id = ? ORDER BY rowid DESC LIMIT 1", (fid,)).fetchone()
    assert gone is not None and gone[0] in ("gone", "stale", "closed"), gone


# ================================================== P3: a reversal filed under another payer group of the same company
def _rec(key, date, status, adj, *, payer, pccn="PCNX7", pcn=None, charge=145.78, code="99213", paid=0):
    return {"line_key": key, "claim_key": key, "pcn": pcn or F.claim_id(7), "status": status, "payer": payer, "date": date, "code": code,
            "charge": round((charge if status != "22" else -charge) * 100), "paid": paid, "adj": [(g, c, round(a * 100)) for g, c, a in adj],
            "pccn": pccn, "received": None, "cfi": "12"}


def p3_recs(*, again_b10=False, other_pccn=None):
    """Wausau's first answer of a bundled 99213-25 (PI-B10); later, under UMR (another payer group of the same company), a
    reversal of the same claim number, claim id and charge, and a new answer (on the deductible, or PI-B10 again)."""
    first = _rec("A", "2026-03-01", "1", [("PI", "B10", 145.78)], payer="WAUSAU")
    rev = _rec("R", "2026-05-15", "22", [("PI", "B10", -145.78)], payer="UMR", pccn=other_pccn or "PCNX7")
    new = _rec("B", "2026-05-15", "1", [("PI", "B10", 145.78)] if again_b10 else [("PR", "1", 74.97), ("CO", "45", 70.81)],
               payer="UMR", pccn=other_pccn or "PCNX7")
    return first, rev, new


@pytest.mark.parametrize("pair", ["states", "results"])
def test_p3_a_reversal_under_another_group_of_the_company_cancels_the_answer_with_its_claim_number(pair):
    """The pattern's root (7 items): the reversal names the first answer's payer claim number, claim id and charge, but
    comes under UMR while the first answer came under Wausau (two payer groups). It cancels that first answer, never the
    new answer on its own remittance. states and Results pair alike."""
    from remitwatch import results
    first, rev, new = p3_recs()
    recs = [first, rev, new]
    if pair == "states":
        states._pair_reversals(recs)
    else:
        results._pair_group({x["line_key"]: x for x in recs})
    assert rev["reverses"] == "A" and first["reversed_by"] == "R" and new["reversed_by"] is None, (rev["reverses"], new["reversed_by"])


@pytest.mark.parametrize("pair", ["states", "results"])
def test_p3_an_earlier_answer_beats_the_new_answer_on_the_reversals_own_remittance(pair):
    """The new answer is PI-B10 again: the reversal's reasons mirror both answers and both paid nothing; the answer dated
    before the reversal is the one it cancels, never the one on its own remittance."""
    from remitwatch import results
    first, rev, new = p3_recs(again_b10=True)
    recs = [first, rev, new]
    (states._pair_reversals(recs) if pair == "states" else results._pair_group({x["line_key"]: x for x in recs}))
    assert rev["reverses"] == "A" and new["reversed_by"] is None, (rev["reverses"], new["reversed_by"])


@pytest.mark.parametrize("pair", ["states", "results"])
def test_p3_control_another_claim_number_or_another_claim_id_never_pairs_across_groups(pair):
    """Controls: under another payer claim number, or another claim id, a reversal of another group finds no answer: two payers reusing one
    number format are never paired by it, and the new answer of its own group beside it is not the one it undoes (1 Jan 2027)."""
    from remitwatch import results
    for kw in ({"other_pccn": "PCNZ9"},):
        first, rev, new = p3_recs(**kw)
        recs = [first, rev, new]
        (states._pair_reversals(recs) if pair == "states" else results._pair_group({x["line_key"]: x for x in recs}))
        assert first["reversed_by"] is None and rev["reverses"] is None, (first["reversed_by"], rev["reverses"])
    first, rev, new = p3_recs()
    first["pcn"] = F.claim_id(7, sub=2)
    recs = [first, rev, new]
    (states._pair_reversals(recs) if pair == "states" else results._pair_group({x["line_key"]: x for x in recs}))
    assert first["reversed_by"] is None, rev["reverses"]


SVC_P3 = D(2026, 2, 9)


def p3_world(store, lg, tmp_path, *, n, again="pr", second_icn=None, same_day=False, twice=False):
    """Claim n: 99213-25 and 17000 answered under the payer name Wausau (claim number PCNX..): the visit PI-B10 (bundled,
    $145.78), 17000 on the deductible (PR-1 $54.58). A later remittance under the name UMR reverses the visit's answer
    (status 22, the same claim number, claim id and charge) and answers it again: again='pr' allowed $74.97, all on the
    deductible (PR-1 $74.97, CO-45 $70.81), paid $0; again='b10' PI-B10 again. same_day: that remittance comes the same
    day as the first. twice: a third remittance reverses UMR's own answer and answers again the same way. EMA: the patient
    paid $74.97 for the visit and $54.58 for 17000, the visit's $70.81 written down: balance $0."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_P3.isoformat()
    icn = f"PCNX{n:03d}"
    after = lambda d: (SVC_P3 + dt.timedelta(days=d)).isoformat()      # noqa: E731
    remit(store, trace=f"8841{n:02d}101", paid_on=after(20), payer="WAUSAU", claims=[{"pcn": cid, "icn": icn, "lines": [
        ln("99213", 145.78, 0, [("PI", "B10", 145.78)], svc=day, mods='["25"]'),
        ln("17000", 54.58, 0, [("PR", "1", 54.58)], svc=day, allowed=54.58)]}])
    pr = [("PR", "1", 74.97), ("CO", "45", 70.81)]
    new = lambda: [ln("99213", 145.78, 0, pr, svc=day, mods='["25"]', allowed=74.97)] if again == "pr" else \
        [ln("99213", 145.78, 0, [("PI", "B10", 145.78)], svc=day, mods='["25"]')]       # noqa: E731
    remit(store, trace=f"8841{n:02d}102", paid_on=after(20 if same_day else 75), payer="UMR", claims=[
        {"pcn": cid, "status": "22", "icn": second_icn or icn, "lines": [ln("99213", -145.78, 0, [("PI", "B10", -145.78)], svc=day, mods='["25"]')]},
        {"pcn": cid, "icn": second_icn or icn, "lines": new()}])
    if twice:
        remit(store, trace=f"8841{n:02d}103", paid_on=after(90), payer="UMR", claims=[
            {"pcn": cid, "status": "22", "icn": icn, "lines": [ln("99213", -145.78, 0, [(g, c, -a) for g, c, a in pr], svc=day, mods='["25"]',
                                                                  allowed=-74.97)]},
            {"pcn": cid, "icn": icn, "lines": new()}])
    rows = [charge(link, "99213", 145.78, svc=SVC_P3, contractual=70.81, payer="Umr", primary="Umr"),
            charge(link, "17000", 54.58, svc=SVC_P3, payer="Umr", primary="Umr"),
            F.production_row(payer="Patient", link=None, cpt="99213", svc=SVC_P3, posted=SVC_P3 + dt.timedelta(days=80), pat_paid=74.97),
            F.production_row(payer="Patient", link=None, cpt="17000", svc=SVC_P3, posted=SVC_P3 + dt.timedelta(days=30), pat_paid=54.58),
            later(SVC_P3, SVC_P3 + dt.timedelta(days=110))]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_P3, current=0, aging=SVC_P3 + dt.timedelta(days=100),
                                              primary="Umr")])
    return cid


TODAY_P3 = "2026-06-10"


def p3_item(store, cid):
    got = [r for r in items(store, "EM_BUNDLED_MOD25") if r["patient_control_number"] == cid]
    assert len(got) == 1, brief(items(store))
    return got[0]


def test_p3_a_bundling_denial_the_payer_reversed_under_its_other_name_and_moved_to_the_patient_is_settled(world, tmp_path):
    """The pattern (7 items listed under 'appeal it, or refund the patient'): the payer reversed its PI-B10 answer under
    its other payer name and answered again, putting the whole $74.97 allowed on the deductible; EMA shows the patient
    paid it, balance $0. Done (moved to the patient), with the reversal, the new answer and EMA's payment as proof."""
    store, lg = world
    cid = p3_world(store, lg, tmp_path, n=41)
    run(store, TODAY_P3)
    r = p3_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("done", "moved_to_patient"), (r["state_rule"], r["state_basis"])
    st = state_now(store, r, TODAY_P3)
    said = " ".join(e.get("text", "") for e in st["evidence"])
    assert st["evidence"] and all(e.get("source") in ("835", "production") for e in st["evidence"]), st["evidence"]
    assert "reversed" in said and "$74.97" in said and "deductible" in said and "patient paid" in said, said


@pytest.mark.parametrize("variant", ["same_day", "twice"])
def test_p3_edges_the_same_day_and_two_reversals_of_one_claim_number(world, tmp_path, variant):
    """Edges: the reversal and the new answer come the same day as the first answer (no received dates to tell them
    apart); and the payer reverses its own new answer once more and answers the same way again. Both settle."""
    store, lg = world
    cid = p3_world(store, lg, tmp_path, n=42, same_day=variant == "same_day", twice=variant == "twice")
    run(store, TODAY_P3)
    r = p3_item(store, cid)
    assert r["work_state"] == "done" and r["state_rule"] in ("moved_to_patient", "paid_by_patient_after_first_payer"), \
        (r["state_rule"], r["state_basis"])
    assert "$74.97" in r["state_basis"], r["state_basis"]


def test_p3_control_a_new_bundling_denial_stays_listed(world, tmp_path):
    """Control: the new answer is PI-B10 again (the payer still says the visit is bundled: the patient's payment is for the practice's denial). It
    stays 'appeal it, or refund the patient'."""
    store, lg = world
    cid = p3_world(store, lg, tmp_path, n=43, again="b10")
    run(store, TODAY_P3)
    # the new PI-B10 answer is an item of its own, the newest: the first answer's item waits under it (listed once)
    listed = [r for r in items(store, "EM_BUNDLED_MOD25") if r["patient_control_number"] == cid and r["work_state"] == "work_now"]
    assert [r["state_rule"] for r in listed] == ["patient_paid_co"], brief(items(store))


def test_p3_the_payers_new_answer_under_another_claim_number_of_its_own_settles_it_too(world, tmp_path):
    """The reversal and the new answer come under another of the payer's claim numbers. The new answer puts the whole $74.97 on the deductible and EMA
    shows the patient paid it: done. (Until 1 Jan 2027 the reversal was read as undoing the new answer printed beside it, so the page still said to
    appeal, or to refund a deductible the patient owed.)"""
    store, lg = world
    cid = p3_world(store, lg, tmp_path, n=43, second_icn="PCNZ043")
    run(store, TODAY_P3)
    r = p3_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("done", "moved_to_patient"), (r["state_rule"], r["state_basis"])
    assert "$74.97" in r["state_basis"], r["state_basis"]


# ================================================= D: a crossover payer's answer after Medicare's own final $0 denial
SVC_D = D(2024, 3, 4)


def d_world(store, *, n, medicare_paid=False, early=False, kept=False, reason="29"):
    """Medicare paid 14061 ($560.00 of $700.00 allowed, PR-2 $140.00) and crossed the claim over to Blue Cross, which paid
    the $140.00. A year and a half later Medicare reversed its payment and denied the line again (CO-B12); the practice sent
    a new claim, received 553 days after the service, which Medicare denied as filed late (CO-29, status 19: crossed over to
    Blue Cross again). Blue Cross answered that crossover with $0 (OA-23) and later denied it (CO-16 N693), reversing its
    own $140.00. medicare_paid: Medicare then paid the service again on a third claim (status 19, crossed over), and Blue
    Cross's CO-16 answers that one: it owes the coinsurance. early: nothing after Blue Cross's $0 answer (the analysis runs
    while Medicare's own window is still open). kept: Medicare never reversed its first payment (it still stands). reason:
    Medicare's reason on the new claim (CO-29 filed late; CO-50 medical necessity)."""
    cid, day = F.claim_id(n), SVC_D.isoformat()
    after = lambda d: (SVC_D + dt.timedelta(days=d)).isoformat()      # noqa: E731
    paid_line = lambda: ln("14061", 800, 560, [("CO", "45", 100), ("PR", "2", 140)], svc=day, allowed=700)      # noqa: E731
    remit(store, trace=f"8851{n:02d}101", paid_on=after(20), payer=MCR_835, claims=[
        {"pcn": cid, "status": "19", "icn": f"MCR{n:03d}A", "received": after(8), "crossover": "BLUE CROSS TEST", "cfi": "MB", "lines": [paid_line()]}])
    remit(store, trace=f"8851{n:02d}102", paid_on=after(40), payer="BLUE CROSS TEST", claims=[
        {"pcn": cid, "status": "2", "icn": f"BCB{n:03d}A", "received": after(30), "lines": [ln("14061", 800, 140, [("OA", "23", 660)], svc=day)]}])
    if not kept:
        remit(store, trace=f"8851{n:02d}103", paid_on=after(546), payer=MCR_835, claims=[
            {"pcn": cid, "status": "22", "icn": f"MCR{n:03d}A", "received": after(8), "cfi": "MB",
             "lines": [ln("14061", -800, -560, [("CO", "45", -100), ("PR", "2", -140)], svc=day, allowed=-700)]},
            {"pcn": cid, "status": "1", "icn": f"MCR{n:03d}B", "received": after(539), "cfi": "MB", "crmk": ["MA01"],
             "lines": [ln("14061", 800, 0, [("CO", "B12", 800)], svc=day, rmk=["N199"])]}])
    remit(store, trace=f"8851{n:02d}104", paid_on=after(557), payer=MCR_835, claims=[
        {"pcn": F.claim_id(n, sub=2), "status": "19", "icn": f"MCR{n:03d}C", "received": after(553), "crossover": "BLUE CROSS TEST",
         "cfi": "MB", "crmk": ["MA18"], "lines": [ln("14061", 800, 0, [("CO", reason, 800)], svc=day, rmk=["N211"] if reason == "29" else [])]}])
    remit(store, trace=f"8851{n:02d}105", paid_on=after(564), payer="BLUE CROSS TEST", claims=[
        {"pcn": F.claim_id(n, sub=2), "status": "1", "icn": f"BCB{n:03d}B", "received": after(561), "lines": [ln("14061", 800, 0, [("OA", "23", 800)], svc=day)]}])
    last = F.claim_id(n, sub=3 if medicare_paid else 2)
    if medicare_paid:
        remit(store, trace=f"8851{n:02d}107", paid_on=after(600), payer=MCR_835, claims=[
            {"pcn": last, "status": "19", "icn": f"MCR{n:03d}D", "received": after(590), "crossover": "BLUE CROSS TEST", "cfi": "MB",
             "lines": [paid_line()]}])
    if early:
        return cid
    remit(store, trace=f"8851{n:02d}106", paid_on=after(696), payer="BLUE CROSS TEST", claims=[
        {"pcn": last, "status": "1", "icn": f"BCB{n:03d}C", "received": after(603 if medicare_paid else 561),
         "lines": [ln("14061", 800, 0, [("CO", "16", 800)], svc=day, rmk=["N693"])]},
        {"pcn": cid, "status": "22", "icn": f"BCB{n:03d}A", "received": after(30), "lines": [ln("14061", -800, -140, [("OA", "23", -660)], svc=day)]}])
    return cid


TODAY_D = "2026-11-24"


def test_d_a_supplements_answer_after_medicares_own_late_filing_denial_is_no_work_and_the_item_expires(world):
    """The pattern (2 items, $856.73): the supplement's crossover answers after Medicare's own final $0 denial were read
    as an answer to work (Blue Cross's two-year window). A supplement pays only on what Medicare allowed, so the item is
    decided on Medicare's own answer and window: Medicare's windows have closed, so it expired, with Medicare's CO-29 answer
    (and the day Medicare received the claim) and the closed window as proof."""
    store, _lg = world
    cid = d_world(store, n=51)
    run(store, TODAY_D)
    got = [r for r in items(store, "DENIED_TIMELY_FILING") if r["patient_control_number"] == F.claim_id(51, sub=2)]
    assert len(got) == 1, brief(items(store))
    r = got[0]
    assert r["work_state"] == "expired" and r["state_rule"] in ("expired", "filed_late"), (r["state_rule"], r["state_basis"])
    assert "work its answer" not in (r["state_basis"] or ""), r["state_basis"]
    st = state_now(store, r, TODAY_D)
    said = " ".join(e.get("text", "") for e in st["evidence"])
    assert "CO-29" in said and "received" in said and "closed" in said, st["evidence"]


def test_d_control_after_medicare_paid_the_service_again_the_supplements_answer_is_not_closed_on_medicares_window(world):
    """Control: after its CO-29, Medicare paid the service on a newer claim (crossed over), and Blue Cross denied that one
    CO-16: Blue Cross owes the coinsurance. Medicare's newest answer paid, so the CO-29 item is never expired on Medicare's
    own window by this rule."""
    store, _lg = world
    d_world(store, n=52, medicare_paid=True)
    run(store, TODAY_D)
    got = [r for r in items(store, "DENIED_TIMELY_FILING") if r["patient_control_number"] == F.claim_id(52, sub=2)]
    assert len(got) == 1, brief(items(store))
    assert got[0]["work_state"] != "expired", (got[0]["state_rule"], got[0]["state_basis"])


def test_d_control_while_medicares_window_is_open_the_item_is_medicares_own_denial(world):
    """Control: run while Medicare's own window for its CO-29 is still open (Blue Cross's $0 answer to the crossover on
    file): the item is worked as Medicare's own denial, as before, never closed and never 'work its answer'."""
    store, _lg = world
    d_world(store, n=53, early=True)
    today = (SVC_D + dt.timedelta(days=600)).isoformat()
    run(store, today)
    got = [r for r in items(store, "DENIED_TIMELY_FILING") if r["patient_control_number"] == F.claim_id(53, sub=2)]
    assert len(got) == 1, brief(items(store))
    assert (got[0]["work_state"], got[0]["state_rule"]) == ("work_now", "medicare_open"), (got[0]["state_rule"], got[0]["state_basis"])


def test_d_control_a_medicare_payment_that_still_stands_keeps_the_crossover_as_work(world):
    """Control: Medicare's first payment of the service still stands (never reversed); a resend it denied as filed late
    (CO-29) crossed over to Blue Cross, which answered $0 and then CO-16. Medicare paid the service, so Blue Cross may owe
    its coinsurance: the crossover is not set aside (crossover_moot refuses) and the item is never expired by this rule."""
    store, _lg = world
    d_world(store, n=54, kept=True)
    run(store, TODAY_D)
    got = [r for r in items(store, "DENIED_TIMELY_FILING") if r["patient_control_number"] == F.claim_id(54, sub=2)]
    assert len(got) == 1, brief(items(store))
    store.conn.row_factory = None
    fx = states.facts_of(store.conn, [got[0]], today=TODAY_D)[got[0]["finding_id"]]
    assert states.crossover_moot(fx) is None
    assert not (got[0]["work_state"] == "expired" and "crossed the claim over" in (got[0]["state_basis"] or "")), got[0]["state_basis"]


def test_d_control_after_medicares_medical_necessity_denial_the_supplements_own_reason_is_still_worked(world):
    """Control (the owner's 29 Nov rule, K6): Medicare's own newest answer is a medical-necessity denial (CO-50), not a
    late filing; Blue Cross answered the crossover with a reason of its own (CO-16): that answer is worked while Blue
    Cross's own window is open, never expired on Medicare's window."""
    store, _lg = world
    d_world(store, n=55, reason="50")
    run(store, TODAY_D)
    got = [r for r in items(store) if r["patient_control_number"] == F.claim_id(55, sub=2) and r["payer_group"] == "Medicare (other)"]
    assert len(got) == 1, brief(items(store))
    assert (got[0]["work_state"], got[0]["state_rule"]) == ("work_now", "work_answered"), (got[0]["state_rule"], got[0]["state_basis"])


# ========================== P5: a denial sized at the payer's rate when its own reversed answer put the service on the deductible
SVC_P5 = D(2026, 3, 16)


def p5_world(store, lg, tmp_path, *, n, first_paid=0.0, reversed_=True, other_number=False, ema_open=False, paid_later=False,
             noncovered=False, reason="129", payer="BLUE CROSS TEST", patient_paid=False, person_writeoff=False, action=None,
             group="CO", denial_reversed=False):
    """Claim n (88305, $190.00 charged), its payer claim number PCNY..: the payer's first answer allowed $98.00 and put all
    of it on the deductible (PR-1 $98.00, CO-45 $92.00, paid $0); first_paid: it paid that much instead (PR-1 the rest);
    noncovered: $50.00 of it went on the patient as not covered (PR-96), $48.00 on the deductible.
    reversed_: later the payer reversed that answer (status 22) and denied the claim (status 4, CO-129 MA67); else it
    denied the claim the same way with the first answer standing. other_number: the reversal and the denial carry another
    payer claim number. EMA posted the denial's remittance: its $0 answer and the CO-129 $190.00 as an adjustment under its
    check, balance $0; ema_open: EMA posted the $0 answer and nothing else, $190.00 open. paid_later: the payer then paid
    the service $60.00 on a new answer. reason: the denial's reason (CO-129; CO-22, another plan pays first). payer: the
    payer's name on every 835 (a state Medicaid plan's for the Medicaid control). patient_paid: EMA posted the first
    answer (its $0 and the CO-45 $92.00 under its check) and the patient paid the $98.00, then the denial's $0: nothing
    open, nothing written off at the denial's posting. person_writeoff: EMA posted the denial's $0 and nothing else, and a
    person wrote the $190.00 off two weeks later, on a day no remittance was posted ("remit_day": the same day as a $0
    posting under another check). action: the A/R's claim action on the line (work on file after the denial). group: the
    denial's group (CO; PR, an answer that puts the charge on the patient, as PR-227). denial_reversed: the payer then
    reversed the denial too (a status 22 answer on Jul 28, under the check EMA posts $0 from on the "remit_day"), so none
    of the item's own answers stands."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_P5.isoformat()
    icn = f"PCNY{n:03d}"
    after = lambda d: (SVC_P5 + dt.timedelta(days=d)).isoformat()      # noqa: E731
    pr = 98.00 - first_paid
    # the payer's usual rate for 88305 on other patients' claims ($150.00): what the release sized the denial at
    remit(store, trace=f"8861{n:02d}100", paid_on=after(10), payer=payer, claims=[
        {"pcn": F.claim_id(n * 100 + i), "lines": [ln("88305", 190, 150, [("CO", "45", 40)], svc=after(-5), allowed=150)]} for i in range(25)])
    first = ([("PR", "1", 48), ("PR", "96", 50), ("CO", "45", 92)] if noncovered else
             [("PR", "1", pr), ("CO", "45", 92)] if pr else [("CO", "45", 92)])
    remit(store, trace=f"8861{n:02d}101", paid_on=after(20), payer=payer, claims=[
        {"pcn": cid, "icn": icn, "received": after(4), "lines": [ln("88305", 190, first_paid, first, svc=day, allowed=98)]}])
    num = f"PCNZ{n:03d}" if other_number else icn
    claims = [{"pcn": cid, "status": "4", "icn": num, "received": after(50), "claim_adj": [(group, reason, 190)],
               "crmk": ["MA67"] if reason == "129" else [],
               "lines": [ln("88305", 190, 0, [(group, reason, 190)], svc=day, rmk=["MA67"] if reason == "129" else [])]}]
    if reversed_:
        claims.insert(0, {"pcn": cid, "status": "22", "icn": num, "received": after(4), "lines": [
            ln("88305", -190, -first_paid, [(g, c, -a) for g, c, a in first], svc=day, allowed=-98)]})
    remit(store, trace=f"8861{n:02d}102", paid_on=after(60), payer=payer, claims=claims)
    if denial_reversed:
        remit(store, trace=f"8861{n:02d}104", paid_on=after(74), payer=payer, claims=[
            {"pcn": cid, "status": "22", "icn": num, "received": after(50), "claim_adj": [(group, reason, -190)],
             "lines": [ln("88305", -190, 0, [(group, reason, -190)], svc=day)]}])
    if paid_later:
        remit(store, trace=f"8861{n:02d}103", paid_on=after(90), payer=payer, claims=[
            {"pcn": F.claim_id(n, sub=2), "icn": f"PCNW{n:03d}", "received": after(70), "lines": [
                ln("88305", 190, 60, [("PR", "1", 38), ("CO", "45", 92)], svc=day, allowed=98)]}])
    rows = [charge(link, "88305", 190, svc=SVC_P5, posted=SVC_P5 + dt.timedelta(days=2), payer=P["bcbs"]),
            pay(link, f"8861{n:02d}102", 0, "88305", svc=SVC_P5, posted=SVC_P5 + dt.timedelta(days=62))]
    if patient_paid:
        rows += [pay(link, f"8861{n:02d}101", 0, "88305", svc=SVC_P5, posted=SVC_P5 + dt.timedelta(days=22)),
                 F.production_row(link=link, cpt="88305", svc=SVC_P5, posted=SVC_P5 + dt.timedelta(days=22), payer=P["bcbs"],
                                  reason="CO-45", contractual=92, check=f"8861{n:02d}101"),
                 F.production_row(link=link, cpt="88305", svc=SVC_P5, posted=SVC_P5 + dt.timedelta(days=40), payer="Patient",
                                  pat_paid=98)]
    elif person_writeoff:
        rows.append(F.production_row(link=link, cpt="88305", svc=SVC_P5, posted=SVC_P5 + dt.timedelta(days=76), payer=P["bcbs"],
                                     reason="CO-45", contractual=190))
        if person_writeoff == "remit_day":
            # a $0 posting under another check the same day: guard A's staff write-off reads that day as a remittance's
            rows.append(pay(link, f"8861{n:02d}104", 0, "88305", svc=SVC_P5, posted=SVC_P5 + dt.timedelta(days=76)))
    elif not ema_open:
        rows.append(F.production_row(link=link, cpt="88305", svc=SVC_P5, posted=SVC_P5 + dt.timedelta(days=62), payer=P["bcbs"],
                                     reason=f"CO-{reason}", noncontractual=190, check=f"8861{n:02d}102"))
    rows.append(later(SVC_P5, SVC_P5 + dt.timedelta(days=100)))
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_P5, current=190 if ema_open else 0,
                                              aging=SVC_P5 + dt.timedelta(days=90), cpt="88305", action=action)])
    return cid


TODAY_P5 = "2026-07-01"


def p5_items(store, cid):
    return [r for r in items(store) if r["patient_control_number"] in (cid, F.claim_id(int(cid[5:9]), sub=2))
            and r["category"] in ("denial", "bundling")]


def p5_item(store, cid):
    got = p5_items(store, cid)
    assert len(got) == 1, brief(items(store))
    return got[0]


def test_p5_a_contractual_denial_that_stands_is_never_billed_to_the_patient_and_is_worth_the_share(world, tmp_path):
    """The pattern (6 items, $1,045.37 listed): the payer's first answer allowed $98.00 and put all of it on the
    deductible; it reversed that answer when the claim came again and denied it (CO-129 MA67), and EMA's posting rule wrote
    the $190.00 off the day the denial's remittance posted. Once the payer processes the claim again as its first answer
    did it owes nothing for the service: the work is worth the $98.00 share, never the payer's $150.00. But the denial that
    stands is a contractual one, and under a CO answer the patient owes nothing: the patient is never billed (the mend of
    3 Dec 2026; on the real data every bill P5 made stood under a CO denial). The work is the payer's, decided by today's
    rules (open: read the reason), sized at the share, with the share's own words as its basis."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=61)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["work_state"] == "work_now" and r["state_rule"] != "bill_patient", (r["state_rule"], r["state_basis"])
    assert r["appeal_block"] != "patient_share" and "bill the patient" not in (r["state_basis"] or ""), (r["appeal_block"], r["state_basis"])
    assert r["shortfall_cents"] == 9800, r["shortfall_cents"]
    from remitwatch import story
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY_P5)["next_step"]
    assert nxt["route"] != "bill_patient" and not nxt["action"].startswith("Bill the patient"), (nxt["route"], nxt["action"])
    assert nxt["expected_cents"] == 9800 and nxt["expected_basis"].startswith("the share the payer's own first answer"), (
        nxt["expected_cents"], nxt["expected_basis"])
    assert "while its denial stands the patient owes nothing" in nxt["expected_basis"], nxt["expected_basis"]


def test_p5_with_the_payers_standing_answer_on_the_patient_the_share_written_off_by_emas_posting_rule_is_given_up(world, tmp_path):
    """The same reversed first answer ($98.00 all on the deductible), and the answer that stands puts the claim on the
    patient (PR-204: their plan does not cover it), yet EMA's posting rule wrote the $190.00 off the day
    the remittance posted (CO-204). Nobody decided it and the patient paid nothing: the $98.00 was the patient's to collect.
    Until 8 Dec 2026 the item stayed "bill the patient", its step putting the share back on the line first; the owner's order
    of that day (tests/test_bill_patient_in_ema.py) bills the patient only while EMA holds the money on the insurance side,
    so a share EMA's posting rule wrote off is not Work now: done, sized at the $98.00, counted with the money given up
    without a decision (the owner's rule 2), EMA's postings first and then the reversed answer and the reversal as proof;
    its next step says how to collect it (reverse the write-off in EMA and bill the patient)."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=57, group="PR", reason="204")
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("done", "share_written_off_in_ema"), (r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 9800, r["shortfall_cents"]
    assert r["written_off_when"] == "at_posting" and r["written_off_cents"] >= 9800, (r["written_off_cents"], r["written_off_when"])
    assert "$98.00" in r["state_basis"] and "CO-204" in r["state_basis"] and "given up without a decision" in r["state_basis"], r["state_basis"]
    st = state_now(store, r, TODAY_P5)
    kinds = [e.get("kind") for e in st["evidence"]]
    assert "write_off" in kinds and "answer" in kinds and "reversal" in kinds and "ema" in kinds, st["evidence"]
    assert any("PR-1" in e["text"] and "$98.00" in e["text"] for e in st["evidence"] if e["kind"] == "answer"), st["evidence"]
    from remitwatch import story
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY_P5)["next_step"]
    assert nxt["route"] == "nothing" and nxt["action"].startswith("Nothing to do: EMA's posting rule wrote the patient's $98.00 off"), nxt
    assert any("reverse that write-off in EMA and bill the patient" in x for x in nxt["steps"]), nxt["steps"]


@pytest.mark.parametrize("reason", ["129", "96"])
def test_p5_a_patient_who_paid_the_share_under_a_contractual_denial_never_closes_the_item(world, tmp_path, reason):
    """EMA posted the first answer (the CO-45 $92.00 under its check) and the patient paid the $98.00 the payer put on the
    deductible; then the denial that stands (CO-129; CO-96, not covered) put the service on the practice, so the patient
    owed nothing under it. The patient's money never closes the item (the mend of 3 Dec 2026): today's rules decide
    (patient_paid_co: appeal it, or refund the patient), worth the $98.00 share at stake, never the payer's $150.00."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n={"129": 67, "96": 78}[reason], reason=reason, patient_paid=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "patient_paid_co"), (r["work_state"], r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 9800, r["shortfall_cents"]


def test_p5_when_the_patient_paid_the_share_the_payers_standing_answer_put_on_them_the_item_is_done_with_its_proof(world, tmp_path):
    """Settled: EMA posted the first answer (the CO-45 $92.00 under its check) and the patient paid the $98.00 the payer put
    on the deductible; the answer that stands puts the claim on the patient (PR-204) and its posting took nothing off.
    Nothing is open and the patient's money covers the share: done, with the reversed answer, the reversal and EMA's
    postings as proof."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=58, group="PR", reason="204", patient_paid=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("done", "payer_share_was_patients"), (r["state_rule"], r["state_basis"])
    assert "$98.00" in r["state_basis"] and "deductible" in r["state_basis"], r["state_basis"]
    st = state_now(store, r, TODAY_P5)
    kinds = [e.get("kind") for e in st["evidence"]]
    assert "answer" in kinds and "reversal" in kinds and "ema" in kinds, st["evidence"]
    assert any("$98.00 paid by the patient" in e["text"] for e in st["evidence"] if e["kind"] == "ema"), st["evidence"]


def test_p5_a_persons_later_write_off_goes_to_the_owners_list_never_closed_by_the_rule(world, tmp_path):
    """A person wrote the $190.00 off two weeks after the denial's posting, on a day no remittance was posted, and the
    patient paid nothing: that person's decision, on the owner's list of staff write-offs (guard A, rule 2), never closed
    by this rule as settled and never billed."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=68, person_writeoff=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("accepted", "staff_writeoff"), (r["work_state"], r["state_rule"], r["state_basis"])


def test_p5_a_write_off_of_a_charge_a_contractual_denial_left_on_the_practice_is_never_read_as_the_share_taken_off(world, tmp_path):
    """A person wrote the $190.00 off after the day EMA posted the denial, the same day EMA posted $0 under another check:
    guard A's staff write-off reads that day as a remittance's and leaves it. The denial that stands (CO-129) leaves the
    charge on the practice, so that write-off is no patient's share taken off: P5 steps aside (the mend of 3 Dec 2026) and
    today's rules decide (worked since the answer: appeal at the next level), worth the share, never closed by P5."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=70, person_writeoff="remit_day")
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["state_rule"] != "payer_share_was_patients" and r["work_state"] in ("work_now", "waiting"), (
        r["work_state"], r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 9800, r["shortfall_cents"]


def test_p5_a_later_write_off_after_the_payer_reversed_its_denial_too_is_the_share_taken_off(world, tmp_path):
    """The payer reversed its denial too (nothing of the item's own answers stands: the real data's Anthem item, whose
    denial was reversed when the claim was processed again), and a person wrote the $190.00 off in EMA on the day EMA
    posted that reversal's remittance: guard A's staff write-off reads the day as a remittance's and leaves it, but EMA's own
    reading holds (a write-off posted after the payer's answer is a person's doing). The share was taken off by a person:
    done, with the write-off as proof, never billed to the patient and never back on Work now."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=59, person_writeoff="remit_day", denial_reversed=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("done", "payer_share_was_patients"), (r["work_state"], r["state_rule"], r["state_basis"])
    assert "a person took it off" in r["state_basis"], r["state_basis"]
    st = state_now(store, r, TODAY_P5)
    assert any(e["kind"] == "write_off" for e in st["evidence"]), st["evidence"]


@pytest.mark.parametrize("decision", ["to_do", "pursue", "switch_off", "batch", "work_after"])
def test_p5_a_later_write_off_never_closes_the_item_where_guard_as_exits_hold(world, tmp_path, monkeypatch, decision):
    """The same reversed denial and later write-off, and one of guard A's exits (settled.staff_writeoff) holds: the owner
    set the item back to To do after the write-off; chose Pursue for its pattern on the Write-off policy page ('the items
    stay in the work queue'); switched staff write-offs off; EMA shows the same reason posted that day on eleven other
    patients' lines, part of each charge (a bulk posting: nobody's decision on the item); or the A/R note says the appeal
    went to the payer after the write-off (the work reopened it). EMA's reading of the write-off as a person's decides
    nothing then (the mend of 3 Dec 2026, review B1 and B2): the item stays in the work queue, worth the share."""
    store, lg = world
    extra, ar = [], None
    if decision == "batch":
        for i in range(1, 12):
            lk, sv = F.link_no(300 + i), SVC_P5 + dt.timedelta(days=i)
            extra += [charge(lk, "88305", 150, svc=sv, posted=sv + dt.timedelta(days=2), patient=i % 4, dob=dt.date(1950, 1, i + 1)),
                      F.production_row(link=lk, cpt="88305", svc=sv, posted=SVC_P5 + dt.timedelta(days=76), payer=P["bcbs"],
                                       reason="CO-45", contractual=40, patient=i % 4, dob=dt.date(1950, 1, i + 1))]
    if decision == "work_after":
        ar = {"Last Billing Note": "06/05 appeal sent to payer with records"}
    orig = globals()["load"]

    def load_also(store_, ledger, tp, own_rows, ar_rows=None):
        if ar and ar_rows:
            ar_rows = [dict(x, **ar) for x in ar_rows]
        return orig(store_, ledger, tp, list(own_rows) + extra, ar_rows)
    monkeypatch.setitem(globals(), "load", load_also)
    cid = p5_world(store, lg, tmp_path, n=60, person_writeoff="remit_day", denial_reversed=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    if decision in ("to_do", "pursue", "switch_off"):
        assert (r["work_state"], r["state_rule"]) == ("done", "payer_share_was_patients"), (r["work_state"], r["state_rule"], r["state_basis"])
        at = "2026-06-20T15:00:00+00:00"            # after the write-off of May 31, before today
        if decision == "to_do":
            actions.apply_status(store.conn, r["finding_id"], "open", actor="Owner Test", at=at)
        elif decision == "pursue":
            from remitwatch.ema_checks import _pattern
            assert actions.apply(store.conn, {"kind": "ema_policy", "pattern": _pattern(r, "CO-45"), "decision": "pursue", "at": at})
        else:
            assert actions.apply(store.conn, {"kind": "owner_switch", "name": "staff_writeoffs", "on": False, "actor": "Owner Test",
                                              "at": at})
        store.conn.commit()
        run(store, TODAY_P5)
        r = p5_item(store, cid)
    assert r["state_rule"] != "payer_share_was_patients", (decision, r["work_state"], r["state_rule"], r["state_basis"])
    assert r["work_state"] in ("work_now", "waiting"), (decision, r["work_state"], r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 9800, (decision, r["shortfall_cents"])
    if decision == "to_do":
        assert r["work_state"] == "work_now", (r["work_state"], r["state_rule"], r["state_basis"])
    if decision == "work_after":
        assert (r["work_state"], r["state_rule"]) == ("waiting", "work_waiting"), (r["work_state"], r["state_rule"], r["state_basis"])


def test_p5_an_appeal_already_on_file_holds_the_item_sized_at_the_patients_share(world, tmp_path):
    """Worked: EMA's A/R shows the appeal sent after the denial. The item is not put back on Work now to bill the patient
    while the payer's answer to that work is due: it waits as today's rules say for work in flight, and is worth the
    patient's $98.00 the payer's own answer named, never the payer's rate."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=69, ema_open=True, action="Appeal Sent")
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("waiting", "work_waiting"), (r["work_state"], r["state_rule"], r["state_basis"])
    assert "Appeal Sent" in r["state_basis"], r["state_basis"]
    assert r["shortfall_cents"] == 9800, r["shortfall_cents"]
    # the panel says what that worth is, never "the payer's usual rate"
    from remitwatch import story
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY_P5)["next_step"]
    assert nxt["expected_cents"] == 9800 and nxt["expected_basis"].startswith("the share the payer's own first answer"), (
        nxt["expected_cents"], nxt["expected_basis"])


def test_p5_with_the_patients_share_open_in_ema_under_a_contractual_denial_the_work_is_never_billing_the_patient(world, tmp_path):
    """EMA still shows the line open and the denial that stands is contractual (CO-129): the patient owes nothing under it,
    so the work is never billing the patient (the mend of 3 Dec 2026). Today's rules decide it (open), worth the $98.00
    share, never the payer's $150.00."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=62, ema_open=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["work_state"] == "work_now" and r["state_rule"] != "bill_patient", (r["state_rule"], r["state_basis"])
    assert r["appeal_block"] != "patient_share", r["appeal_block"]
    assert r["shortfall_cents"] == 9800, r["shortfall_cents"]
    from remitwatch import story
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY_P5)["next_step"]
    assert nxt["route"] != "bill_patient" and not nxt["action"].startswith("Bill the patient"), (nxt["route"], nxt["action"])


def test_p5_with_the_patients_share_still_open_in_ema_the_work_is_billing_the_patient_never_the_payer(world, tmp_path):
    """EMA still shows the line open and the answer that stands puts the claim on the patient (PR-204): the work is billing
    the patient the $98.00 the payer's first answer put on the deductible, sized at that share (never the payer's $150.00
    nor the $190.00 the PR-204 answer named), kept out of every appeal."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=56, group="PR", reason="204", ema_open=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"], r["appeal_block"]) == ("work_now", "bill_patient", "patient_share"), (r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 9800, r["shortfall_cents"]
    # the next step a person reads says the same: bill the patient the $98.00 (never $0, never the payer's rate), and take the
    # rest of EMA's $190.00 off as the contractual reduction the payer's first answer named
    from remitwatch import story
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY_P5)["next_step"]
    assert (nxt["route"], nxt["expected_cents"]) == ("bill_patient", 9800), (nxt["route"], nxt["expected_cents"], nxt["action"])
    assert nxt["action"].startswith("Bill the patient $98.00") and "deductible" in nxt["action"], nxt["action"]
    assert "reversed" in nxt["expected_basis"] and "Medicaid" not in nxt["expected_basis"], nxt["expected_basis"]


@pytest.mark.parametrize("ema_open", [False, True], ids=["written off at posting", "open in EMA"])
@pytest.mark.parametrize("group", ["CO", "PR"])
@pytest.mark.parametrize("reason", ["227", "22"])
def test_p5_an_answer_that_only_asks_for_something_stands_for_nothing_whatever_its_group(world, tmp_path, reason, group, ema_open):
    """The payer took its first answer back and now only waits for the patient's answer (227), or says that another plan pays first (22). That puts
    the claim on nobody, whichever group it is filed under: the patient is not billed, no write-off closes it, and the work is the payer's (the
    owner's decision of 24 Dec 2026, and 30 Dec 2026 for the group). Worth the $98.00 it left the first time where it only waits; where another
    plan pays first, this one's first answer is no measure, and it is worth the usual $150.00."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=57, group=group, reason=reason, ema_open=ema_open)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["work_state"] == "work_now" and r["state_rule"] not in ("bill_patient", "bill_patient_denial"), (r["state_rule"], r["state_basis"])
    assert (r["appeal_block"], r["shortfall_cents"]) == {"227": ("check_first", 9800), "22": ("cob", 15000)}[reason]


@pytest.mark.parametrize("reason", ["97", "45"])
def test_p5_a_bundling_or_whole_charge_contractual_answer_that_stands_is_never_billed_to_the_patient(world, tmp_path, reason):
    """The real data's other two bills: a bundling denial (CO-97) and a contractual reduction of the whole charge (CO-45)
    standing after the reversed first answer, EMA's line open. Under either the patient owes nothing: never a bill, the
    work the payer's, worth the $98.00 share."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n={"97": 66, "45": 74}[reason], reason=reason, ema_open=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["work_state"] == "work_now" and r["state_rule"] != "bill_patient", (r["state_rule"], r["state_basis"])
    assert r["appeal_block"] != "patient_share", r["appeal_block"]
    assert r["shortfall_cents"] == 9800, r["shortfall_cents"]


def test_p5_with_nothing_of_the_payers_own_standing_the_patient_is_never_billed_on_a_guess(world, tmp_path):
    """The payer reversed its denial too (it will process the claim again) and EMA shows the line open: no answer that
    stands puts the share on the patient, so no bill; today's rules decide, worth the $98.00 share."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=79, ema_open=True, denial_reversed=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["work_state"] == "work_now" and r["state_rule"] != "bill_patient", (r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 9800, r["shortfall_cents"]


def test_p5_control_a_medicaid_plans_reversed_answer_never_makes_a_bill_to_its_member(world, tmp_path):
    """Control: the same reversed deductible answer from a state Medicaid plan, the line still open in EMA. A Medicaid member
    is not billed beyond the plan's copay, so the rule never makes it a bill to the patient: today's rules decide."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=65, ema_open=True, payer="KENTUCKY MEDICAID TEST")
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["payer_kind"] == "medicaid", (r["payer_group"], r["payer_kind"])
    assert r["state_rule"] not in ("bill_patient", "payer_share_was_patients"), (r["state_rule"], r["state_basis"])


@pytest.mark.parametrize("variant", ["first_paid", "noncovered", "standing", "other_number"])
def test_p5_controls_payer_money_a_standing_answer_or_another_claim_number_keep_todays_rules(world, tmp_path, variant):
    """Controls: the first answer paid $50.00 (the payer's money is not $0: the item keeps it); it put $50.00 of the
    allowed on the patient as not covered (PR-96), not all on the deductible; no reversal, the first answer standing (the
    existing rule settles it: applied_to_patient_share); the reversal and the denial under another payer claim number (no
    tie to the first answer: today's 'open')."""
    store, lg = world
    kw = {"first_paid": {"first_paid": 50}, "noncovered": {"noncovered": True}, "standing": {"reversed_": False},
          "other_number": {"other_number": True}}[variant]
    cid = p5_world(store, lg, tmp_path, n=63, **kw)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    want = {"first_paid": ("work_now", "open"), "noncovered": ("work_now", "open"), "standing": ("done", "applied_to_patient_share"),
            "other_number": ("work_now", "open")}[variant]
    assert (r["work_state"], r["state_rule"]) == want, (r["state_rule"], r["state_basis"])


def test_p5_a_later_payment_by_the_payer_brings_it_back_to_todays_rules(world, tmp_path):
    """What brings it back: the payer then paid the service ($60.00 on a new answer). The rule no longer applies: no item
    says the payer's share was the patient's."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=64, paid_later=True)
    run(store, TODAY_P5)
    assert not [r for r in p5_items(store, cid) if r["state_rule"] == "payer_share_was_patients"], brief(p5_items(store, cid))


# ============== P2: a credit made by joining patient money to a claim line whose charge was posted without the claim's link
SVC_P2 = D(2024, 2, 29)                 # a leap day


def p2_world(store, lg, tmp_path, *, n, reason=("PR", "200"), paid=125.00, adj=98.65, unlinked_charge=223.65, twin=False,
             payer_paid=0.0, cfi=None):
    """EMA claim n holds 99214 and G2211 with only the payer's $0 answer rows (no charge, no money on the claim's link).
    The same patient's postings with no claim link carry the charges and the patient's side: 99214 charged $223.65, the
    patient paid $125.00 and $98.65 was taken off their balance; G2211 charged $29.19, all taken off. On the 835 the payer
    denied both lines with `reason` for the whole charge (a list of (group, reason, dollars): 99214's mixed answer, and
    G2211's whole charge under the first). twin: a second EMA claim of the same patient holds the same date and codes (the
    patient's money cannot be tied to one claim). payer_paid: what the 835 paid on 99214 (`reason` for the rest; EMA
    posted none of it). cfi: the 835 claim's filing indicator (MC: a Medicaid plan)."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_P2.isoformat()
    after = lambda d: SVC_P2 + dt.timedelta(days=d)      # noqa: E731
    mixed = isinstance(reason, list)
    adj99 = list(reason) if mixed else [(reason[0], reason[1], round(223.65 - payer_paid, 2))]
    g2 = reason[0][:2] if mixed else reason
    claim = {"pcn": cid, "icn": f"PCNP{n:03d}", "received": after(5).isoformat(), "lines": [
        ln("99214", 223.65, payer_paid, adj99, svc=day), ln("G2211", 29.19, 0, [(g2[0], g2[1], 29.19)], svc=day)]}
    if cfi:
        claim["cfi"] = cfi
    remit(store, trace=f"8871{n:02d}101", paid_on=after(20).isoformat(), payer="BLUE CROSS TEST", claims=[claim])
    rows = [pay(link, f"8871{n:02d}101", 0, "99214", svc=SVC_P2, posted=after(22)),
            pay(link, f"8871{n:02d}101", 0, "G2211", svc=SVC_P2, posted=after(22)),
            F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC_P2, posted=after(1), charges=unlinked_charge),
            F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC_P2, posted=after(30), pat_paid=paid),
            F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC_P2, posted=after(31), pat_adj=adj),
            F.production_row(payer="Patient", link=None, cpt="G2211", svc=SVC_P2, posted=after(1), charges=29.19),
            F.production_row(payer="Patient", link=None, cpt="G2211", svc=SVC_P2, posted=after(31), pat_adj=29.19)]
    if twin:
        rows += [pay(F.link_no(n + 50), f"8871{n:02d}101", 0, code, svc=SVC_P2, posted=after(22)) for code in ("99214", "G2211")]
    rows.append(later(SVC_P2, after(60)))
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_P2, current=0, aging=after(50), cpt="99214")])
    return link


TODAY_P2 = "2024-06-03"


def p2_credit(store, link):
    return [r for r in items(store, "CREDIT_BALANCE") if json.loads(r["evidence"]).get("ema_link") == link]


def test_p2_a_credit_made_only_by_a_charge_posted_off_the_claim_is_no_credit(world, tmp_path):
    """The pattern (7 items, $1,664.33 of credits listed as refunds): EMA holds the service's charge and the patient's
    payments on postings without the claim's link, so the claim's line shows no charge and the patient's $223.65 as a
    credit. The charge less the patient's payments and adjustments is $0, and the payer's 835 put the service on the
    patient (PR-200): there is no credit. Done, with the postings that reconcile it as proof (a leap-day service)."""
    store, lg = world
    link = p2_world(store, lg, tmp_path, n=71)
    run(store, TODAY_P2)
    got = p2_credit(store, link)
    assert all(r["work_state"] != "work_now" for r in got), brief(got)
    if got:
        r = got[0]
        assert (r["work_state"], r["state_rule"]) == ("done", "credit_settled_off_claim"), (r["state_rule"], r["state_basis"])
        assert "$223.65" in r["state_basis"] and "$125.00" in r["state_basis"] and "$98.65" in r["state_basis"], r["state_basis"]
        st = state_now(store, r, TODAY_P2)
        said = " ".join(e.get("text", "") for e in st["evidence"])
        assert "PR-200" in said and "$29.19" in said, st["evidence"]


@pytest.mark.parametrize("variant", ["co_denial", "nets_negative", "twin"])
def test_p2_controls_a_patient_who_may_be_owed_a_refund_stays_listed(world, tmp_path, variant):
    """Controls: the payer denied the line CO-97 (the patient paid for the practice's denial); the patient paid $150.00 on
    a $100.00 charge (the group nets to -$50.00: a real credit); a second EMA claim holds the same date and codes (the
    patient's money cannot be tied to one claim: nothing is joined, untouched). None is closed by this rule. (PR-22 only,
    held for another payer, was a control here until the owner's decision of 4 Dec 2026, #677: the patient's payment
    settles it, test_677_... below.)"""
    store, lg = world
    kw = {"co_denial": {"reason": ("CO", "97")},
          "nets_negative": {"unlinked_charge": 100.00, "paid": 150.00, "adj": 0.0}, "twin": {"twin": True}}[variant]
    link = p2_world(store, lg, tmp_path, n=72, **kw)
    run(store, TODAY_P2)
    assert not [r for r in p2_credit(store, link) if r["state_rule"] in ("credit_settled_off_claim", "credit_settled_by_patient")], \
        brief(p2_credit(store, link))
    if variant in ("co_denial", "nets_negative"):
        assert [r["work_state"] for r in p2_credit(store, link)] == ["work_now"], brief(p2_credit(store, link))


@pytest.mark.parametrize("reason", [("CO", "109"), ("PR", "22"), ("OA", "22"), ("CO", "96")], ids=lambda r: "-".join(r))
def test_677_a_credit_the_patient_paid_after_a_not_ours_or_not_covered_answer_is_settled_by_the_patient(world, tmp_path, reason):
    """#677, the owner's decision of 4 Dec 2026: close these "the way the app already closes denials the patient paid in
    full" (settled.settled_by_patient). The payer paid nothing and said the claim is not its own (CO-109; 22, held for
    another payer) or the service is not covered (CO-96); the patient paid $125.00 of the $223.65 charge on postings
    without the claim's link and $98.65 was taken off their balance. Before: a refund to the patient in Work now (the
    world's 24 such credits). Now done, settled by the patient in the denial side's words, the payer's answer and EMA's
    postings as proof."""
    store, lg = world
    link = p2_world(store, lg, tmp_path, n=73, reason=reason)
    run(store, TODAY_P2)
    got = p2_credit(store, link)
    assert got and all(r["work_state"] != "work_now" for r in got), brief(got)
    r = got[0]
    assert (r["work_state"], r["state_rule"]) == ("done", "credit_settled_by_patient"), (r["state_rule"], r["state_basis"])
    b = r["state_basis"]
    assert b.startswith("Settled by the patient") and f"{reason[0]}-{reason[1]}" in b, b
    assert "$125.00 of the $223.65 charge" in b and "$98.65 was taken off the patient's balance" in b, b
    st = state_now(store, r, TODAY_P2)
    kinds = [e.get("kind") for e in st["evidence"]]
    said = " ".join(e.get("text", "") for e in st["evidence"])
    assert "answer" in kinds and "off_claim" in kinds and "paid nothing on 99214" in said and "$29.19" in said, st["evidence"]
    # the payer's denial of the same service is the same money: it never lists a refund, an appeal or a bill beside the
    # credit's "no refund is due" (on the world copy 4 Medicare CO-109 denials said "appeal it, or refund the patient")
    cols = ("signal", "status", "work_state", "state_rule", "state_basis")
    den = [dict(zip(cols, x)) for x in store.conn.execute(
        f"SELECT {', '.join(cols)} FROM findings WHERE COALESCE(stale,0)=0 AND signal != 'CREDIT_BALANCE' AND procedure_code='99214'")]
    assert reason == ("PR", "22") or den, "the world lost its denial"
    for d in den:
        assert (d["work_state"], d["state_rule"]) == ("waiting", "listed_under"), (d["signal"], d["work_state"], d["state_basis"])
        assert f"({r['finding_id']}), settled there" in d["state_basis"] and "no refund is due" in d["state_basis"], d["state_basis"]


@pytest.mark.parametrize("variant", ["co45", "co16", "mixed", "medicaid", "switch_off", "payer_paid"])
def test_677_controls_a_patient_who_may_be_owed_a_refund_stays_listed(world, tmp_path, variant):
    """Controls of #677: the payer put the service on the practice (CO-45, CO-16: the patient may be owed what they paid);
    a mixed answer (CO-45 beside PR-96 on 99214, PR short of the patient's payment); a Medicaid plan's claim (what its
    member paid is a refund question); the owner's switch patient_paid_settles off; the payer paid $50.00 of the line
    (CO-109 for the rest: the credit may hold the payer's money). None is settled by the patient."""
    store, lg = world
    kw = {"co45": {"reason": ("CO", "45")}, "co16": {"reason": ("CO", "16")},
          "mixed": {"reason": [("CO", "45", 100.00), ("PR", "96", 123.65)]},
          "medicaid": {"reason": ("CO", "109"), "cfi": "MC"}, "switch_off": {"reason": ("CO", "109")},
          "payer_paid": {"reason": ("CO", "109"), "payer_paid": 50.00}}[variant]
    if variant == "switch_off":
        actions.apply(store.conn, {"kind": "owner_switch", "name": "patient_paid_settles", "on": False, "actor": "Owner"})
    link = p2_world(store, lg, tmp_path, n=74, **kw)
    run(store, TODAY_P2)
    got = p2_credit(store, link)
    assert not [r for r in got if r["state_rule"] in ("credit_settled_by_patient", "credit_settled_off_claim")], brief(got)
    if variant != "payer_paid":
        assert [r["work_state"] for r in got] == ["work_now"], brief(got)


def test_p5_control_a_coordination_of_benefits_denial_stays_a_task_to_find_the_first_payer(world, tmp_path):
    """Control (C13 of the money review, tests/test_story.py): the same reversed deductible answer, but the denial says
    another plan pays first (CO-22): finding that plan is a task of its own, whatever EMA shows. Not closed by this rule."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=65, reason="22")
    run(store, TODAY_P5)
    assert not [r for r in p5_items(store, cid) if r["state_rule"] in ("payer_share_was_patients", "bill_patient")], brief(p5_items(store, cid))


def test_p5_a_coordination_refusal_of_a_share_the_patient_paid_is_done(world, tmp_path):
    """The payer first put its whole price ($98.00) on the patient, who paid it; a year later it took that answer back and said that
    another plan pays first (CO-22), taking no money. The practice holds its price: nothing to chase (the read of the whole list,
    24 Dec 2026). What another plan would pay is the patient's, and the page says so."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=66, reason="22", patient_paid=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("done", "payer_share_was_patients"), (r["work_state"], r["state_rule"], r["state_basis"])
    assert "$98.00 paid by them" in r["state_basis"] and "that money is the patient's" in r["state_basis"] and len(r["state_basis"]) <= 300, r["state_basis"]


def test_p2_a_store_summarized_before_the_charge_off_the_link_was_kept_is_summarized_again_once(world, tmp_path):
    """On release: a store whose lines were summarized by the previous build (no pat_charge_joined, keep rule 2) and whose
    ledger has not changed is summarized again at the next refresh, so the rule reads the charge at once; then not again."""
    from remitwatch import ema_ledger as el_
    store, lg = world
    link = p2_world(store, lg, tmp_path, n=73)
    store.conn.execute("UPDATE ema_lines SET pat_charge_joined = NULL")
    store.conn.execute("UPDATE meta SET value = '2' WHERE key = 'ema:keep_rule'")
    store.conn.commit()
    out = el_.refresh(store, lg, parts="auto", log=Log())
    assert out["part_a"], out
    got = dict(store.conn.execute("SELECT cpt, pat_charge_joined FROM ema_lines WHERE link = ?", (link,)).fetchall())
    assert got == {"99214": 22365, "G2211": 2919}, got
    assert not el_.refresh(store, lg, parts="auto", log=Log())["part_a"]


# ==================================== P4: a second procedure paid at the policy share of its plan product's own full rate
SVC_P4 = D(2026, 3, 9)
MA = ("HUMANA", "61101")             # a Medicare Advantage plan (filing indicator 16): Humana Medicare Advantage


def p4_world(store, *, n, allowed=24.53, cls="C", own_lines=40, npi=None, half_lines=0):
    """A Medicare Advantage plan's 17000: allowed at full $58.26 on 300 one-unit lines (contract classes A and B), and
    $49.06 on `own_lines` lines of contract class C (that product's own full rate); half_lines: $24.53 (its half rate) on
    that many class C lines billed alone. Its 11102 usually $69.88. The item's claim (contract class `cls`, no clinician
    named on the 835 unless `npi`): 11102 allowed $69.88 (the first procedure) and 17000 allowed `allowed` (the second)."""
    day = SVC_P4.isoformat()
    after = lambda d: (SVC_P4 + dt.timedelta(days=d)).isoformat()      # noqa: E731
    base = []
    for i in range(300):
        base.append({"pcn": F.claim_id(9000 + i), "cfi": "16", "contract_class": "A" if i % 2 else "B",
                     "lines": [ln("17000", 90, 58.26, [("CO", "45", 31.74)], svc=after(-30), allowed=58.26)]})
    for i in range(own_lines):
        base.append({"pcn": F.claim_id(9400 + i), "cfi": "16", "contract_class": "C",
                     "lines": [ln("17000", 90, 49.06, [("CO", "45", 40.94)], svc=after(-30), allowed=49.06)]})
    for i in range(half_lines):
        base.append({"pcn": F.claim_id(9600 + i), "cfi": "16", "contract_class": "C",
                     "lines": [ln("17000", 90, 24.53, [("CO", "45", 65.47)], svc=after(-30), allowed=24.53)]})
    for i in range(30):
        base.append({"pcn": F.claim_id(9500 + i), "cfi": "16", "contract_class": "A",
                     "lines": [ln("11102", 150, 69.88, [("CO", "45", 80.12)], svc=after(-30), allowed=69.88)]})
    remit(store, trace=f"8881{n:02d}100", paid_on=after(-10), payer=MA[0], payer_id=MA[1], claims=base)
    cut = round(90 - allowed, 2)
    remit(store, trace=f"8881{n:02d}101", paid_on=after(20), payer=MA[0], payer_id=MA[1], claims=[
        {"pcn": F.claim_id(n), "cfi": "16", "contract_class": cls, "npi": npi, "lines": [
            ln("11102", 150, 69.88, [("CO", "45", 80.12)], svc=day, allowed=69.88),
            ln("17000", 90, allowed, [("CO", "59", round(cut - 40.94, 2)), ("CO", "45", 40.94)] if cut > 40.94 else [("CO", "45", cut)],
               svc=day, allowed=allowed)]}])
    return F.claim_id(n)


TODAY_P4 = "2026-06-01"


def mppr(store, cid):
    return [r for r in items(store, "MPPR_EXCESS") if r["patient_control_number"] == cid]


def test_p4_a_second_procedure_paid_half_of_its_plan_products_own_full_rate_is_paid_as_the_policy_says(world):
    """The pattern (6 items listed as multiple-procedure underpayments): 17000 as the second procedure allowed $24.53, 50%
    of $49.06, the full rate this plan's product (contract class C) allows it on 40 lines, 84% of the payer's usual $58.26.
    Paid as the payer's policy says: no item; the run counts it (mppr_own_product_rate) with its dollars."""
    store, _lg = world
    cid = p4_world(store, n=81)
    det = run(store, TODAY_P4)
    assert not mppr(store, cid), brief(mppr(store, cid))
    assert det.ema_counts["mppr_own_product_rate"] == 1 and det.ema_counts["mppr_own_product_rate_cents"] > 0, dict(det.ema_counts)


@pytest.mark.parametrize("variant", ["quarter", "few_lines", "other_class"])
def test_p4_controls_a_deeper_cut_a_thin_record_or_another_product_stay_listed(world, variant):
    """Controls: allowed $12.27 (25%: $24.54 is the product's half rate, billed alone on 30 lines, never a full rate: under
    80% of the yardstick);
    the product has only 3 lines at $49.06 (under 10); the claim is of class A, whose full rate is $58.26. All stay
    multiple-procedure underpayments."""
    store, _lg = world
    kw = {"quarter": {"allowed": 12.27, "half_lines": 30}, "few_lines": {"own_lines": 3}, "other_class": {"cls": "A"}}[variant]
    cid = p4_world(store, n=82, **kw)
    run(store, TODAY_P4)
    assert [r["work_state"] for r in mppr(store, cid)] == ["work_now"], brief(items(store))


# ============== B: a second payer's denial priced at its own primary rate when the first payer's payment is in EMA only
SVC_B = D(2026, 2, 2)


def b_world(store, lg, tmp_path, *, n, second=True, first_835=False, paid_later=False, last=("226", "N706"), action=None, note=None, ends=140):
    """Bill n (99214 $281.76 and 17110 $200.00, $481.76) went first to Cigna, whose payments EMA posted ($72.52 and $50.00,
    $122.52, under a check no 835 carries) with its write-downs ($159.24 and $111.95, $271.19); the patient paid $40.00.
    Blue Cross (its usual rates $150.00 and $111.65 on other patients' claims) processed it as second payer (status 2 on
    17110, OA-23), then denied the claim CO-252 MA04 naming Cigna as the payer that pays first, then CO-226 N706. EMA
    shows Blue Cross's $3.10 write-off (CO-253) between the two and $44.95 open. (EMA keeps write-downs by reason code,
    not by payer: one under the first payer's own reason code would count as the first payer's.) second=False: Blue Cross is EMA's primary, it answered
    the claim as primary (status 1) and denied it the same way, and Cigna paid nothing. first_835: Cigna's payment came on
    an 835 (the archive's rule reads it). paid_later: Blue Cross then paid its $48.05 as second payer. last: the reason and
    remark of Blue Cross's newest denial (CO-226 N706; CO-50 with no remark, a denial of its own that asks for nothing).
    action: the A/R's claim action on the line (work on file after the denial); note: its last billing note; ends: the day after the
    service EMA's Production report runs to."""
    cid, link = F.claim_id(n), F.link_no(n)
    after = lambda d: SVC_B + dt.timedelta(days=d)      # noqa: E731
    day = SVC_B.isoformat()
    rates = [{"pcn": F.claim_id(n * 100 + i), "lines": [ln("99214", 281.76, 150, [("CO", "45", 131.76)], svc=after(-40).isoformat(), allowed=150),
                                                        ln("17110", 200, 111.65, [("CO", "45", 88.35)], svc=after(-40).isoformat(), allowed=111.65)]}
             for i in range(25)]
    remit(store, trace=f"8891{n:02d}100", paid_on=after(-20).isoformat(), claims=rates)
    if first_835:
        remit(store, trace="CIGNAEMA01", paid_on=after(18).isoformat(), payer="CIGNA", claims=[
            {"pcn": cid, "icn": f"CIG{n:03d}A", "received": after(5).isoformat(), "lines": [
                ln("99214", 281.76, 72.52, [("CO", "45", 159.24), ("PR", "1", 50.00)], svc=day, allowed=122.52),
                ln("17110", 200, 50.00, [("CO", "45", 111.95), ("PR", "2", 38.05)], svc=day, allowed=88.05)]}])
    if paid_later:
        remit(store, trace=f"8891{n:02d}104", paid_on=after(135).isoformat(), claims=[
            {"pcn": cid, "status": "2", "icn": f"BCB{n:03d}D", "received": after(125).isoformat(),
             "lines": [ln("99214", 281.76, 48.05, [("OA", "23", 233.71)], svc=day), ln("17110", 200, 0, [("OA", "23", 200)], svc=day)]}])
    if second:
        remit(store, trace=f"8891{n:02d}101", paid_on=after(42).isoformat(), claims=[
            {"pcn": cid, "status": "2", "icn": f"BCB{n:03d}A", "received": after(28).isoformat(),
             "lines": [ln("17110", 200, 0, [("OA", "23", 200)], svc=day)]}])
    remit(store, trace=f"8891{n:02d}102", paid_on=after(77).isoformat(), claims=[
        {"pcn": cid, "status": "4", "icn": f"BCB{n:03d}B", "received": after(60).isoformat(), "corrected_payer": "CIGNA" if second else None,
         "claim_adj": [("CO", "252", 481.76)], "crmk": ["MA04"], "lines": [ln("99214", 281.76, 0, [("CO", "252", 281.76)], svc=day),
                                                                         ln("17110", 200, 0, [("CO", "252", 200)], svc=day)]}])
    remit(store, trace=f"8891{n:02d}103", paid_on=after(119).isoformat(), claims=[
        {"pcn": cid, "status": "4", "icn": f"BCB{n:03d}C", "received": after(100).isoformat(),
         "claim_adj": [("CO", last[0], 481.76)], "crmk": [x for x in last[1:] if x],
         "lines": [ln("99214", 281.76, 0, [("CO", last[0], 281.76)], svc=day, rmk=[x for x in last[1:] if x]),
                   ln("17110", 200, 0, [("CO", last[0], 200)], svc=day, rmk=[x for x in last[1:] if x])]}])
    first, second_payer = ("Cigna", P["bcbs"]) if second else (P["bcbs"], "Cigna")
    rows = [charge(link, "99214", 281.76, svc=SVC_B, primary=first, secondary=second_payer),
            charge(link, "17110", 200.00, svc=SVC_B, primary=first, secondary=second_payer),
            F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC_B, posted=after(30), pat_paid=40.00)]
    if second:
        pp = {"primary": first, "secondary": second_payer}
        rows += [pay(link, "CIGNAEMA01", 72.52, "99214", svc=SVC_B, posted=after(20), payer="Cigna", **pp),
                 pay(link, "CIGNAEMA01", 50.00, "17110", svc=SVC_B, posted=after(20), payer="Cigna", **pp),
                 F.production_row(link=link, cpt="99214", svc=SVC_B, posted=after(20), payer="Cigna", reason="CO-45", contractual=159.24, **pp),
                 F.production_row(link=link, cpt="17110", svc=SVC_B, posted=after(20), payer="Cigna", reason="CO-45", contractual=111.95, **pp),
                 F.production_row(link=link, cpt="17110", svc=SVC_B, posted=after(80), payer=P["bcbs"], reason="CO-253", noncontractual=3.10, **pp)]
    rows.append(later(SVC_B, after(ends)))
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_B, current=44.95, aging=after(130), cpt="99214",
                                              primary=first, secondary=second_payer, action=action, note=note)])
    return cid


TODAY_B = "2026-07-01"


def b_items(store, cid):
    return [r for r in items(store) if r["patient_control_number"] == cid and r["category"] in ("denial", "bundling")]


def test_b_a_second_payers_denial_is_worth_the_share_the_first_payer_left_never_its_own_rate(world, tmp_path):
    """The pattern (2 items listed at $286.61 where a second payer could owe $48.05): Cigna paid first ($122.52, in EMA
    only) and wrote down $271.19; the patient paid $40.00. Blue Cross processed the bill as second payer, then asked for the
    primary's payment (CO-252 MA04, naming Cigna) and denied it again (CO-226 N706). What it can owe is the share Cigna
    left, $48.05 ($481.76 - $122.52 - $271.19 - $40.00), never its own primary rates ($261.65): work now, sized at that
    share, the next step a corrected claim with Cigna's EOB."""
    store, lg = world
    cid = b_world(store, lg, tmp_path, n=91)
    run(store, TODAY_B)
    listed = [r for r in b_items(store, cid) if r["work_state"] == "work_now"]
    assert len(listed) == 1, brief(b_items(store, cid))
    r = listed[0]
    assert (r["state_rule"], r["shortfall_cents"]) == ("second_payer_share", 4805), (r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert "Cigna" in r["state_basis"] and "EOB" in r["state_basis"], r["state_basis"]
    from remitwatch import story
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY_B)["next_step"]
    assert nxt["route"] == "corrected", nxt["route"]
    # the next step a person reads: the claim again with the first payer's EOB, worth the share it left (never the rate)
    assert nxt["action"].startswith("Send Anthem / BCBS the claim again with Cigna's EOB attached"), nxt["action"]
    assert "$48.05" in nxt["action"], nxt["action"]
    assert nxt["expected_cents"] == 4805 and nxt["expected_basis"].startswith("the share the first payer left"), (
        nxt["expected_cents"], nxt["expected_basis"])


def test_b_control_a_payer_that_is_emas_primary_keeps_its_own_sizing(world, tmp_path):
    """Control: Blue Cross is EMA's primary and answered the claim as primary (status 1); nobody else paid. Its denial
    keeps today's sizing (its own rates), never the second-payer share."""
    store, lg = world
    cid = b_world(store, lg, tmp_path, n=92, second=False)
    run(store, TODAY_B)
    assert not [r for r in b_items(store, cid) if r["state_rule"] == "second_payer_share"], brief(b_items(store, cid))


def test_b_control_a_second_payers_denial_for_a_reason_of_its_own_keeps_todays_rules(world, tmp_path):
    """Control: Blue Cross processed the bill as second payer, then denied it for a reason of its own (CO-50, no remark),
    which asks for no payment information of the first payer. Sending the claim again with Cigna's EOB is not its step:
    the rule leaves it to today's rules."""
    store, lg = world
    cid = b_world(store, lg, tmp_path, n=94, last=("50", None))
    run(store, TODAY_B)
    got = b_items(store, cid)
    assert got and not [r for r in got if r["state_rule"] == "second_payer_share"], brief(got)


def test_b_a_corrected_claim_already_on_file_holds_the_item_sized_at_the_share(world, tmp_path):
    """Worked: EMA's A/R shows the corrected claim sent after Blue Cross's denial. The item is not put back on Work now to
    send the claim again: it waits as today's rules say for work in flight, and is worth the share Cigna left ($48.05),
    never Blue Cross's own rates."""
    store, lg = world
    cid = b_world(store, lg, tmp_path, n=96, action="Corrected Claim Sent")
    run(store, TODAY_B)
    got = b_items(store, cid)
    assert not [r for r in got if r["work_state"] == "work_now"], brief(got)
    r = next(r for r in got if r["work_state"] == "waiting")
    assert r["state_rule"] == "work_waiting" and "Corrected Claim Sent" in r["state_basis"], (r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 4805, r["shortfall_cents"]
    from remitwatch import story
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY_B)["next_step"]
    assert nxt["expected_cents"] == 4805 and nxt["expected_basis"].startswith("the share the first payer left"), (
        nxt["expected_cents"], nxt["expected_basis"])


def test_b_a_persons_decision_on_file_is_never_overwritten_by_the_rule(world, tmp_path):
    """Decided: EMA's billing note records that a person reviewed the denial and decided not to appeal it. The rule never
    puts the item back on Work now to send the claim again over that decision: today's rules for a recorded decision
    decide it (decided_no_appeal), worth the share Cigna left if it is listed."""
    store, lg = world
    cid = b_world(store, lg, tmp_path, n=97, note="Test note: reviewed, decided not to appeal")
    run(store, TODAY_B)
    got = b_items(store, cid)
    assert got and not [r for r in got if r["state_rule"] == "second_payer_share"], brief(got)
    r = got[0]
    assert r["state_rule"] == "decided_no_appeal", (r["state_rule"], r["state_basis"])
    if r["work_state"] in ("work_now", "waiting"):
        assert r["shortfall_cents"] == 4805, r["shortfall_cents"]


@pytest.mark.parametrize("variant", ["first_835", "paid_later"])
def test_b_controls_a_first_payment_on_an_835_or_the_second_payer_paying_since_keep_todays_rules(world, tmp_path, variant):
    """Controls: Cigna's payment came on an 835 (the archive's own rule, other_payer_paid_first, reads such payments: a
    reviewed item of this kind is right as listed today); and Blue Cross paid its $48.05 as second payer since (its own
    answer decides). Neither is sized by this rule."""
    store, lg = world
    cid = b_world(store, lg, tmp_path, n=93, **{variant: True})
    run(store, TODAY_B)
    assert not [r for r in b_items(store, cid) if r["state_rule"] == "second_payer_share"], brief(b_items(store, cid))
