"""
A second payer never billed (SECONDARY_NOT_BILLED), more of the ways its money landed on no list, as the diagnosis of
10 Dec 2026 found them (plans/progress/money-gaps.md, the section on a second payer and an open balance; its ids in each
test's name), each turned into the behaviour the rules have now:

- NEW1: the second payer's own claim (REJECTED_PRE_PAYER or NOT_SENT for it) is never closed by the FIRST payer's
  payment, made before that claim was even sent. A claim item with no date of its own is dated from the day EMA's
  report read its status. An answer the first payer reversed since still makes the claim a next payer's: the first
  payer's new answer is its own money again (the review of the earlier builders' work). EMA's A/R showing the claim on
  the second payer's own coverage makes it a next payer's too, so the first payer's answer on an 835 dated after the
  report, or its payment only in EMA, never settles it, while the second payer's own payment after the first payer's
  answer does, whatever EMA's status day (round 3's review).
- SB10: a 'Patient' row EMA posted on the claim's own link flags EMA's line (flag 16), and the rule no longer drops it:
  only a product line (flag 1) has no second payer. The patient's payment there is in the line's patient money already.
- SB12 and OB4: another patient of the same keyed name, seen the same day for the same code and paid by another payer,
  no longer stops the rule: the patient's other EMA claims are found by name and date of birth (ema_lines.person).
- SB9 and OB6: where the link map pairs no EMA claim with the 835's bill (it keeps the claim only as a conflict), EMA's
  line is the one on which EMA posted this 835's own payment (its check, date, code and amount, under the patient's keyed
  name where EMA's row has one); for a crossover that names no carrier and whose payment no posting shows, the patient's
  one EMA line of the date and code.
- Found on the way: the item's title names the item's own code (it named the code of the last line the rule read).
- SB13: a line the first payer recoded (SVC06) is keyed by the code billed, as EMA holds it; the item keeps the code
  paid. Another payer's line naming the code paid answers it, and EMA's line of the code paid stands in where EMA holds
  none of the code billed, or only one it voided (no charge left), unless the first payer answered another service of
  that code or two services were paid as it.
- Other finding 7: every share the rule leaves out is counted under its reason, once, with the share it leaves out (meta
  ema:wiring, snb_*), never silent.
- SB18: a payment of the first payer's own group under another payer name is no other payer's answer; a true second
  policy with the same company is a sample question, left as it was.

Every row is invented (tests/ema_fixtures.py, the builders of tests/test_ema_wiring.py): ZZ00T bills, invented checks,
payers and patients. EMA's reports go through the real readers and the posting ledger, the Detector runs as the cycle
runs it, and each test runs on the server's file store, the compact in-memory store a serverless run works on, and that
store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import actions, ema_checks as ec, ema_ledger as el, ema_reports as er, selfcheck as sc, states
from remitwatch.detect import Detector
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_ema_wiring import Log, adj, charge, pay, remit

D = dt.date
P = F.PAYERS
SVC = D(2026, 3, 2)
S = SVC.isoformat()
SALT_HEX = "ab" * 32
SEC = "CIGNA TEST PLAN"             # a commercial second payer with a 90-day limit (codes: Cigna)
SUP = "TEST MEDIGAP LIFE"            # a Medicare supplement carrier (a year)
MED835 = "MEDICARE TEST REGION"      # Medicare's 835 payer name, the group EMA's Medicare name reads as
NEXT = ("secondary_not_billed", "open_balance_in_window")
CAN_SERIALIZE = hasattr(sqlite3.Connection, "serialize")
_N = iter(range(1, 100_000))


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_STATE_DIR", "REMITWATCH_TODAY"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    states._RESPONSE_CACHE.clear()
    states._RECOVERY_CACHE.clear()
    sc._GROUPS.clear()


class W:
    """One store of one kind with its ledger: the server's file store; the compact in-memory store a serverless run works
    on (EMA's reports read in full); or that store's image, saved and opened again before every run (the serverless
    host's next invocation)."""

    def __init__(self, kind, tmp_path, monkeypatch):
        self.kind, self.tmp = kind, tmp_path
        if kind == "file":
            self.s = Store(str(tmp_path / "store.sqlite"))
        else:
            monkeypatch.setenv("REMITWATCH_MODE", "serverless")
            monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
            self.s = Store(":memory:", compact=True)
        er.ensure_schema(self.s.conn)
        self.s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        self.s.conn.commit()
        actions.ensure_fax_tables(self.s.conn)
        self.lg = el.Ledger.open(str(tmp_path / f"ema_ledger_{kind}.sqlite"))

    @property
    def conn(self):
        return self.s.conn

    def load(self, rows, ar_rows=None):
        """EMA's A/R (when given) and a Production report. Each Production report holds every posting so far, as a newer
        export of the same span does (it replaces the older one's)."""
        if ar_rows is not None:
            p = F.write(str(self.tmp / f"ar{next(_N)}.xlsx"), F.ar_xlsx(ar_rows))
            r = er.ingest_file(self.s, p, via="test", log=Log())
            assert r["status"] == "current", r
        if rows:
            self.rows = getattr(self, "rows", []) + list(rows)
            p = F.write(str(self.tmp / f"prod{next(_N)}.csv"), F.production_csv(self.rows))
            r = er.ingest_file(self.s, p, via="test", ledger=self.lg, log=Log())
            assert r["status"] == "current", r
        el.refresh(self.s, self.lg, parts="AB", log=Log())

    def reopen(self):
        if self.kind == "image":
            data = self.s.to_bytes()
            self.s.close()
            self.s = Store.from_bytes(data)
            er.ensure_schema(self.s.conn)

    def run(self, today):
        self.reopen()
        det = Detector(self.s, run_id=f"r{next(_N)}", today=today)
        det.run()
        assert det.ema_errors == [], det.ema_errors
        return det

    def items(self, where="1=1", *args):
        self.conn.row_factory = None
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(findings)")]
        return [dict(zip(cols, r)) for r in self.conn.execute(f"SELECT * FROM findings WHERE {where} ORDER BY finding_id", args)]

    def snb(self):
        """The SECONDARY_NOT_BILLED items: (work_state, state_rule, status, stale, cents, procedure code, EMA claim)."""
        return [(f["work_state"], f["state_rule"], f["status"], int(f["stale"] or 0), f["shortfall_cents"], f["procedure_code"],
                 f["ema_link"]) for f in self.items("signal = 'SECONDARY_NOT_BILLED'")]

    def wiring(self):
        """The rule's counters in meta ema:wiring (snb_*)."""
        r = self.conn.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()
        got = json.loads(r[0]) if r else {}
        return {k: v for k, v in (got.get("counts") or {}).items() if str(k).startswith("snb_")}

    def audit(self, today):
        """The self-audit's lines of the two next-payer kinds: {list: [(key without bill, category, cents, held as)]}."""
        sc.self_audit(self.conn, today=today, force=True)
        out = {}
        for lst in ("gap", "listed", "held", "past_window"):
            got = []
            for x in sc.audit_lists(self.conn, lst, limit=10_000):
                if x["category"] not in NEXT:
                    continue
                how = "no_item"
                if x["finding_id"]:
                    r = self.conn.execute("SELECT work_state, signal FROM findings WHERE finding_id = ?", (x["finding_id"],)).fetchone()
                    how = tuple(r) if r else "gone"
                got.append((x["key"].split("|", 1)[1], x["category"], int(x["cents"]), how))
            out[lst] = sorted(got)
        return out

    def close(self):
        self.s.close()
        self.lg.close()


@pytest.fixture(params=["file", "compact", "image"])
def w(request, tmp_path, monkeypatch):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    got = W(request.param, tmp_path, monkeypatch)
    yield got
    got.close()


# ------------------------------------------------------------------------------------------------------------ the world
def first_payer(w, n, *, paid_on="2026-04-01", status="1", crossover=None, payer="BLUE CROSS TEST", lines=None, svc=S,
                trace=None, pcn=None, last="SAMPLE", first="DELTA"):
    """The first payer's 835: by default $90 paid of a $150 99213, CO-45 $30 and the patient's $30 coinsurance (PR-2)."""
    lines = lines or [(svc, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]
    return remit(w.s, trace=trace or F.check_no(100 + n), paid_on=paid_on, payer=payer, status=status,
                 claims=[{"pcn": pcn or F.claim_id(n), "last": last, "first": first, "crossover": crossover, "lines": lines}])


def ema_claim(n, *, second=SEC, posted=D(2026, 4, 3), paid=90, co45=30, svc=SVC, cpt="99213", amount=150, patient=2,
              primary=P["bcbs"], payer=P["bcbs"], check=None, allowed=None, **kw):
    """EMA's claim n: the charge, the first payer's payment and its CO-45 write-down, with `second` on file."""
    kk = dict(patient=patient, secondary=second, primary=primary, **kw)
    rows = [charge(F.link_no(n), cpt=cpt, amount=amount, svc=svc, **kk)]
    if paid is not None:
        extra = {"allowed": allowed} if allowed is not None else {}
        rows.append(pay(F.link_no(n), check or F.check_no(100 + n), paid, cpt=cpt, svc=svc, posted=posted, payer=payer, **kk, **extra))
    if co45:
        rows.append(adj(F.link_no(n), "CO-45", co45, cpt=cpt, svc=svc, posted=posted, contractual=True, payer=payer, **kk))
    return rows


def ema_medicare(n, *, second=SUP, posted=D(2026, 4, 3), paid=72, co45=60, **kw):
    return ema_claim(n, second=second, posted=posted, paid=paid, co45=co45, primary=P["medicare"], payer=P["medicare"], **kw)


def medicare_crossed(w, n, *, paid_on="2026-04-01", carrier=SUP, svc=S, status="19", lines=None, **kw):
    """Medicare paid $72 of a $150 99213 (CO-45 $60, the patient's $18 coinsurance) and crossed the claim over."""
    lines = lines or [(svc, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
    return first_payer(w, n, paid_on=paid_on, status=status, crossover=carrier, payer=MED835, lines=lines, **kw)


def ar(n, *, second=SEC, current=30, svc=SVC, primary=P["bcbs"], patient=2, aging=D(2026, 4, 3), **kw):
    return F.ar_row(claim=F.claim_id(n), link=F.link_no(n), status=kw.pop("status", "Payment Pending"), current=current,
                    aging=aging, svc=svc, patient=patient, primary=primary, secondary=second, **kw)


def second_ar(n, status, *, lines=(("99213", 30.0),), as_of=D(2026, 5, 8), second=SEC, patient=2):
    """EMA's A/R rows of the claim's Secondary coverage (the claim to the second payer) with this status."""
    return [F.ar_row(claim=F.claim_id(n), link=F.link_no(n), coverage="Secondary", status=status, current=c, aging=as_of,
                     patient=patient, svc=SVC, cpt=cpt, primary=P["bcbs"], secondary=second) for cpt, c in lines]


def late(day):
    """A later posting on another EMA claim (another patient, a 2024 visit no rule here reads): it carries Production's
    as_of up to `day`."""
    return charge(F.link_no(999), cpt="99212", patient=3, svc=D(2024, 12, 2), posted=day, status="Payment Pending")


def patient_paid(n, cents, *, on_link=False, cpt="99213", posted=D(2026, 4, 10), patient=2, svc=SVC, **kw):
    """The patient's own payment, posted off the claim (EMA joins it to the one line of the patient, day and code) or on
    the claim's link (a 'Patient' row on the claim: the line's flag 16)."""
    return F.production_row(link=F.link_no(n) if on_link else None, cpt=cpt, pat_paid=cents / 100, patient=patient, svc=svc,
                            posted=posted, payer="Patient", **kw)


def other_claim(n, *, payer=SEC, paid=30, contractual=120, patient=2, dob=None, cpt="99213", posted=D(2026, 4, 20), **kw):
    """EMA claim n for the same date and code: another claim of the patient's (or a namesake's), which `payer` paid."""
    pk = dict(patient=patient, primary=payer, **({"dob": dob} if dob else {}), **kw)
    return [charge(F.link_no(n), cpt=cpt, **pk),
            pay(F.link_no(n), f"PAPER-{n}", paid, cpt=cpt, posted=posted, payer=payer, **pk),
            adj(F.link_no(n), "CO-45", contractual, cpt=cpt, posted=posted, contractual=True, payer=payer, **pk)]


def claim_items(w, n=8):
    """The bill's items other than SECONDARY_NOT_BILLED, not stale: (signal, code, work_state, state_rule, payer group)."""
    return [(f["signal"], f["procedure_code"], f["work_state"], f["state_rule"], f["payer_group"]) for f in w.items(
        "patient_control_number LIKE ? AND signal <> 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0", F.bill_id(n) + "%")]


def forced_conflict(w, n):
    """The link map keeps EMA's claim n only as a conflict (the votes that make one are another test's): no conflict-free
    row pairs any bill with it, and EMA's lines carry no bill."""
    w.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE link = ?", (F.link_no(n),))
    w.conn.execute("UPDATE ema_lines SET bill = NULL WHERE link = ?", (F.link_no(n),))
    w.conn.execute("DELETE FROM meta WHERE key = 'ema:map_dirty'")
    w.conn.commit()


# ================================================================================ the base: listed, and the audit agrees
def test_control_a_second_payer_never_billed_is_listed_and_the_audit_holds_it(w):
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    assert [x[:5] for x in w.snb()] == [("work_now", "open", "open", 0, 3000)], w.snb()
    got = w.audit("2026-05-10")
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", 3000)], got


# ================================================================================ NEW1: the second payer's own claim
CLAIM_SIG = {"Rejected": "REJECTED_PRE_PAYER", "Batched for Printing": "NOT_SENT"}


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW1_the_first_payers_earlier_payment_never_closes_the_second_payers_claim(w, status):
    """EMA's A/R of May 8 shows the claim's Secondary coverage (the claim to Cigna) Rejected, or still in the print batch:
    ema_checks lists Cigna's claim (REJECTED_PRE_PAYER or NOT_SENT). The first payer's payment of Apr 1 (Blue Cross, status
    1), made before the claim to Cigna was even sent, is no answer of Cigna's: the item stays Work now. It used to be
    closed done 'paid_later_835' on that payment, the worst kind of mistake (the share on no list, held as done)."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == CLAIM_SIG[status]]
    assert [x[:3] + (x[4],) for x in got] == [(CLAIM_SIG[status], "99213", "work_now", "Cigna")], claim_items(w)
    assert got[0][3] != "paid_later_835", got
    basis = w.items("signal = ?", CLAIM_SIG[status])[0]["state_basis"] or ""
    assert "BLUE CROSS" not in basis.upper(), basis


def second_paid(w, n, paid, *, on="2026-05-09", payer="CIGNA TEST", status="2"):
    """The second payer's own 835 of claim n: it paid `paid` dollars of the $150 99213 after the first payer's $90 (OA-23)."""
    return remit(w.s, trace=F.check_no(200 + n), paid_on=on, payer=payer, status=status,
                 claims=[{"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA",
                          "lines": [(S, "99213", 150, paid, [("CO", "45", 30), ("OA", "23", 120 - paid)], {"allowed_cents": 12000})]}])


@pytest.mark.parametrize("paid,state", [(30, ("done", "paid_later_835")), (20, ("done", "paid_later_835")),
                                        (10, ("work_now", "open"))])
def test_NEW1_the_second_payers_own_payment_after_the_status_still_closes_its_claim(w, paid, state):
    """The control: Cigna's own 835 pays the claim as second payer (status 2) on May 9, after the A/R of May 8 showed its
    claim still in the print batch. The claim item is Cigna's, and Cigna's payment settles it (done, paid_later_835) once it
    reaches half of the $30 share the first payer's answer left to the patient: $30 or $20 does, $10 does not (the item
    stays listed). Half of what Cigna allowed ($60) would never be reached by a second payer's share."""
    first_payer(w, 8)
    second_paid(w, 8, paid)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, "Batched for Printing"))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == "NOT_SENT"]
    assert [(x[0], x[1], x[4]) for x in got] == [("NOT_SENT", "99213", "Cigna")], claim_items(w)
    assert [x[2:4] for x in got] == [state], claim_items(w)
    if state[0] == "done":
        assert "CIGNA" in (w.items("signal = 'NOT_SENT'")[0]["state_basis"] or "").upper()


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW1_the_first_payer_paying_again_later_is_no_answer_of_the_second_payers_claim(w, status):
    """Blue Cross answers the claim again on May 9, after the report of May 8 (its own reprocessing, status 1, $90 again):
    a first payer's payment, whatever its day, never answers the claim to Cigna. The item stays Work now."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-05-09", trace=F.check_no(300))
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == CLAIM_SIG[status]]
    assert [x[:3] + (x[4],) for x in got] == [(CLAIM_SIG[status], "99213", "work_now", "Cigna")], claim_items(w)


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW1_the_first_payer_left_all_to_the_deductible_and_paid_later(w, status):
    """Blue Cross put the whole $120 on the deductible (paid $0, PR-1) on Apr 1, so the claim to Cigna is a next payer's
    claim all the same. Blue Cross reprocessed and paid $90 on May 9: that is still the first payer's money, no answer of
    Cigna's claim, which stays Work now."""
    first_payer(w, 8, lines=[(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})])
    first_payer(w, 8, paid_on="2026-05-09", trace=F.check_no(300))
    w.load(ema_claim(8, paid=None) + [late(D(2026, 5, 8))], second_ar(8, status, lines=(("99213", 120.0),)))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == CLAIM_SIG[status]]
    assert [x[:3] + (x[4],) for x in got] == [(CLAIM_SIG[status], "99213", "work_now", "Cigna")], claim_items(w)


def first_reversed(w, n, *, on="2026-05-09"):
    """One remittance of the first payer's on `on`: it reverses its answer of Apr 1 to claim n (status 22: the $90 paid,
    CO-45 $30 and PR-2 $30 taken back) and answers the claim again as before (status 1, $90 paid, the $30 coinsurance)."""
    line = (S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})
    back = (S, "99213", -150, -90, [("CO", "45", -30), ("PR", "2", -30)], {"allowed_cents": -12000})
    remit(w.s, trace=F.check_no(300 + n), paid_on=on,
          claims=[{"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA", "status": "22", "lines": [back]},
                  {"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA", "status": "1", "lines": [line]}])


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW1_the_first_payers_answer_reversed_and_paid_again_after_the_status_is_no_answer_of_the_second_payers_claim(w, status):
    """Blue Cross paid on Apr 1, and on May 9, after the report of May 8, reversed that answer and paid the claim again
    (status 22, then 1, $90). The answer it reversed made the claim to Cigna a next payer's claim all the same: Blue Cross's
    new payment is its own money again, never Cigna's answer. The item stays Work now (it was closed done 'paid_later_835'
    on that payment: the answer that made the claim a next payer's no longer stood, so nothing marked it one)."""
    first_payer(w, 8)
    first_reversed(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == CLAIM_SIG[status]]
    assert [x[:3] + (x[4],) for x in got] == [(CLAIM_SIG[status], "99213", "work_now", "Cigna")], claim_items(w)


def test_NEW1_after_a_reversal_the_second_payers_own_payment_still_closes_its_claim(w):
    """The control: the same reversal and new answer from Blue Cross, and Cigna's own 835 then pays its $30 as second payer
    (May 11): Cigna's payment settles its claim (done, paid_later_835), its proof Cigna's."""
    first_payer(w, 8)
    first_reversed(w, 8)
    second_paid(w, 8, 30, on="2026-05-11")
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, "Batched for Printing"))
    w.run("2026-05-12")
    got = [x for x in claim_items(w) if x[0] == "NOT_SENT"]
    assert [x[:4] for x in got] == [("NOT_SENT", "99213", "done", "paid_later_835")], claim_items(w)
    assert "CIGNA" in (w.items("signal = 'NOT_SENT'")[0]["state_basis"] or "").upper()


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW1_a_second_payers_earlier_answer_makes_no_next_payers_claim_of_the_first_payers(w, status):
    """The claim to Blue Cross as primary (its own coverage Rejected, or in the print batch, on May 8); Cigna had answered
    as second payer on Apr 20 (status 2), and on May 9 Cigna paid the claim as primary (status 1). A second payer's answer
    is no first payer's: the claim to Blue Cross is not a next payer's claim, and Cigna's payment as primary after the
    report settles it as before (another payer paid as primary: rebilled to the right one and paid)."""
    second_paid(w, 8, 30, on="2026-04-20")
    first_payer(w, 8, payer="CIGNA TEST", paid_on="2026-05-09", trace=F.check_no(300))
    arr = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), coverage="Primary", status=status, current=120.0, aging=D(2026, 5, 8),
                    patient=2, svc=SVC, cpt="99213", primary=P["bcbs"], secondary=SEC)]
    w.load(ema_claim(8, paid=None, co45=0) + [late(D(2026, 5, 8))], arr)
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == CLAIM_SIG[status]]
    assert [x[:4] + (x[4],) for x in got] == [(CLAIM_SIG[status], "99213", "done", "paid_later_835", "Anthem / BCBS")], claim_items(w)


def _sent_to_cigna(w, status):
    """Day one: the claim to Cigna is listed, and a person marks it sent."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    f = w.items("signal = ?", CLAIM_SIG[status])
    assert [x["work_state"] for x in f] == ["work_now"], claim_items(w)
    assert actions.apply_status(w.conn, f[0]["finding_id"], "appealed", "Sent to Cigna", None, "Biller One",
                                at="2026-05-10T15:00:00+00:00")
    w.conn.commit()
    return f[0]["finding_id"]


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW1_emas_posting_of_the_first_payers_payment_never_shows_the_second_payers_claim_paid(w, status):
    """The person marked the claim to Cigna sent; the patient then paid the $30 share and EMA's line settled. EMA's
    posting of Blue Cross's $90 is no proof that Cigna paid: the item is never offered as 'Paid' on it (it used to say
    'Paid: EMA shows $90.00 paid by Blue Cross ...: mark it Paid', a recovery that never happened)."""
    fid = _sent_to_cigna(w, status)
    w.load([patient_paid(8, 3000, posted=D(2026, 5, 12), primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 12))])
    w.run("2026-05-14")
    f = w.items("finding_id = ?", fid)[0]
    assert (f["status"], f["work_state"]) == ("appealed", "waiting"), (f["status"], f["work_state"], f["state_basis"])
    assert "BLUE CROSS" not in (f["state_basis"] or "").upper() and "mark it paid" not in (f["state_basis"] or "").lower(), f["state_basis"]


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW1_emas_posting_of_the_second_payers_own_payment_still_shows_its_claim_paid(w, status):
    """The control: Cigna's own paper check of $30 (no 835) posted on May 12 settles EMA's line: the proof is Cigna's."""
    fid = _sent_to_cigna(w, status)
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load([pay(F.link_no(8), "PAPER-S8", 30, posted=D(2026, 5, 12), payer=SEC, **kk), late(D(2026, 5, 12))])
    w.run("2026-05-14")
    f = w.items("finding_id = ?", fid)[0]
    assert "paid by cigna" in (f["state_basis"] or "").lower() and "BLUE CROSS" not in (f["state_basis"] or "").upper(), f["state_basis"]


@pytest.mark.parametrize("paid,state", [(30, ("done", "paid_later_835")), (10, ("work_now", "open"))])
def test_NEW1_the_second_payers_own_payment_after_the_first_payers_answer_settles_its_claim_whatever_emas_status_day(w, paid, state):
    """A claim item with no date of its own (no remittance, no send on file) is dated from the day EMA's report read its
    status (May 8, the claim to Cigna still in EMA's print batch). Cigna's own 835 had paid the claim as second payer on Apr
    20, after Blue Cross's answer of Apr 1 (the claim reached Cigna, by a crossover or an earlier send; EMA never posted
    Cigna's payment). That payment is the claim's answer all the same: $30, the whole share Blue Cross left, settles it
    with Cigna's proof (the item said 'send it, or fix what holds it' with no word of Cigna's payment: a duplicate claim
    waiting to happen). $10, under half the share, does not: the item stays listed. Blue Cross's own payment never counts
    (test_NEW1_the_first_payers_earlier_payment_never_closes_the_second_payers_claim)."""
    first_payer(w, 8)
    second_paid(w, 8, paid, on="2026-04-20")
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, "Batched for Printing"))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == "NOT_SENT"]
    assert [x[:4] + (x[4],) for x in got] == [("NOT_SENT", "99213") + state + ("Cigna",)], claim_items(w)
    basis = w.items("signal = 'NOT_SENT'")[0]["state_basis"] or ""
    assert "BLUE CROSS" not in basis.upper(), basis
    if state[0] == "done":
        assert "$30.00 by CIGNA TEST on Apr 20, 2026" in basis, basis


@pytest.mark.parametrize("paid,state", [(30, ("done", "paid_later_835")), (10, ("work_now", "open"))])
def test_NEW1_with_the_first_payers_payment_only_in_ema_the_second_payers_earlier_835_settles_its_claim(w, paid, state):
    """The same with Blue Cross's payment only in EMA (a paper check EMA posted on Apr 3, no 835): Cigna's own 835 paid
    the claim as second payer on Apr 20, after that posting, while EMA's A/R of May 8 still shows the claim to Cigna in
    the print batch. EMA's posting of the first payer's payment dates the first answer: $30 settles the claim with Cigna's
    proof (it said 'send it' with no word of Cigna's payment), $10 does not."""
    second_paid(w, 8, paid, on="2026-04-20")
    w.load(ema_claim(8, check="PAPER-8") + [late(D(2026, 5, 8))], second_ar(8, "Batched for Printing"))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == "NOT_SENT"]
    assert [x[:4] + (x[4],) for x in got] == [("NOT_SENT", "99213") + state + ("Cigna",)], claim_items(w)
    basis = w.items("signal = 'NOT_SENT'")[0]["state_basis"] or ""
    # the first payer's payment is never the proof: where it is named at all, it is as the part before this one
    assert "BLUE CROSS" not in basis.upper() or (state[0] != "done" and "as first payer, and this is the part it left" in basis), basis
    if state[0] == "done":
        assert f"${paid}.00 by CIGNA TEST on Apr 20, 2026" in basis, basis


def test_NEW1_the_second_payers_payment_before_the_first_payers_answer_is_not_this_claims(w):
    """The guard: Cigna's 835 paid on Mar 25, before Blue Cross answered the claim (Apr 1), so it answered no claim to
    Cigna for the share Blue Cross left (that share did not exist yet). The claim to Cigna in the print batch on May 8
    stays listed."""
    first_payer(w, 8)
    second_paid(w, 8, 30, on="2026-03-25")
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], second_ar(8, "Batched for Printing"))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == "NOT_SENT"]
    assert [x[:4] + (x[4],) for x in got] == [("NOT_SENT", "99213", "work_now", "open", "Cigna")], claim_items(w)


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW1_the_first_payers_835_dated_after_emas_report_never_closes_the_second_payers_claim(w, status):
    """EMA posted Blue Cross's payment on Apr 20 from its paper notice; the 835 carries the transfer's own date, May 9,
    after the A/R of May 8 that shows the claim's Secondary coverage (the claim to Cigna) Rejected, or still in the print
    batch. EMA's A/R itself says the claim is Cigna's as second payer, so Blue Cross's answer is the first payer's money
    whatever its date: it never answers the claim to Cigna. The item stays Work now, its words never naming Blue Cross's
    payment (it was closed done 'Paid on a later remittance: $90.00 by BLUE CROSS TEST on May 9' until an A/R dated after
    May 9 arrived: the share on no list, held as done)."""
    first_payer(w, 8, paid_on="2026-05-09")
    w.load(ema_claim(8, posted=D(2026, 4, 20)) + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == CLAIM_SIG[status]]
    assert [x[:4] + (x[4],) for x in got] == [(CLAIM_SIG[status], "99213", "work_now", "open", "Cigna")], claim_items(w)
    basis = w.items("signal = ?", CLAIM_SIG[status])[0]["state_basis"] or ""
    assert "BLUE CROSS" not in basis.upper(), basis


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW1_the_first_payers_payment_only_in_ema_never_shows_the_second_payers_claim_paid(w, status):
    """Blue Cross paid on a paper check EMA posted (no 835 at all). The person marked the claim to Cigna sent; the patient
    then paid the $30 share and EMA's line settled. EMA's A/R says the claim is Cigna's as second payer, so EMA's posting
    of Blue Cross's $90 is no proof that Cigna paid: the item waits on Cigna, never offered as 'Paid' on Blue Cross's
    posting (it said 'Paid: EMA shows $90.00 paid by Blue Cross ...: mark it Paid', a recovery that never happened)."""
    first = ema_claim(8, check="PAPER-8")
    w.load(first + [late(D(2026, 5, 8))], second_ar(8, status))
    w.run("2026-05-10")
    f = w.items("signal = ?", CLAIM_SIG[status])
    assert [x["work_state"] for x in f] == ["work_now"], claim_items(w)
    assert actions.apply_status(w.conn, f[0]["finding_id"], "appealed", "Sent to Cigna", None, "Biller One",
                                at="2026-05-10T15:00:00+00:00")
    w.conn.commit()
    w.load([patient_paid(8, 3000, posted=D(2026, 5, 12), primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 12))])
    w.run("2026-05-14")
    f = w.items("finding_id = ?", f[0]["finding_id"])[0]
    assert (f["status"], f["work_state"]) == ("appealed", "waiting"), (f["status"], f["work_state"], f["state_basis"])
    assert "BLUE CROSS" not in (f["state_basis"] or "").upper() and "mark it paid" not in (f["state_basis"] or "").lower(), f["state_basis"]


@pytest.mark.parametrize("how", ["835", "ema"])
def test_NEW1_with_the_first_payers_payment_only_in_ema_the_second_payers_own_payment_still_closes_its_claim(w, how):
    """The control: Blue Cross's payment only in EMA (a paper check), the claim to Cigna in the print batch on May 8 and
    marked sent. Cigna then pays its $30 share on May 12, on its own 835 (status 2) or on a paper check EMA posted. Cigna's
    payment is offered as the claim's payment, the proof Cigna's: on the 835 the $30 reaches half of the $30 EMA's A/R
    shows the claim to Cigna holding, the share it bills (half of the $120 Cigna allowed would never be reached by a second
    payer's share: the item only said 'work its answer')."""
    w.load(ema_claim(8, check="PAPER-8") + [late(D(2026, 5, 8))], second_ar(8, "Batched for Printing"))
    w.run("2026-05-10")
    f = w.items("signal = 'NOT_SENT'")
    assert [x["work_state"] for x in f] == ["work_now"], claim_items(w)
    fid = f[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Sent to Cigna", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    w.conn.commit()
    if how == "835":
        second_paid(w, 8, 30, on="2026-05-12")
        w.load([late(D(2026, 5, 12))])
    else:
        kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
        w.load([pay(F.link_no(8), "PAPER-S8", 30, posted=D(2026, 5, 12), payer=SEC, **kk), late(D(2026, 5, 12))])
    w.run("2026-05-14")
    f = w.items("finding_id = ?", fid)[0]
    basis = f["state_basis"] or ""
    assert "cigna" in basis.lower() and "BLUE CROSS" not in basis.upper(), (f["status"], f["work_state"], f["state_rule"], basis)
    if how == "835":
        # the person's own work stands: the run offers Cigna's payment for a person to mark Paid
        assert "paid on a later remittance: $30.00 by cigna test" in basis.lower() and "mark it paid" in basis.lower(), basis


# ================================================================================ SB10: a 'Patient' row on the claim's link
def test_SB10_a_patient_row_on_the_claims_own_link_no_longer_hides_the_line(w):
    """The patient paid $10 of the $30 coinsurance and EMA posted it on the claim's own link (a 'Patient' row there, which
    carries the claim's payers): EMA's line is flagged 16. Only a product line (flag 1) has no second payer: the rule lists
    the $20 left, the patient's $10 read from the line's patient money (pat_paid_joined), and the audit holds the line."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [patient_paid(8, 1000, on_link=True, primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 8))],
           [ar(8, current=20)])
    line = w.conn.execute("SELECT balance, pat_paid_joined, flags FROM ema_lines WHERE link = ? AND cpt = '99213'",
                          (F.link_no(8),)).fetchone()
    assert tuple(line) == (2000, 1000, 16), tuple(line)
    w.run("2026-05-10")
    assert w.snb() == [("work_now", "open", "open", 0, 2000, "99213", F.link_no(8))], w.snb()
    ev = json.loads(w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["evidence"])
    assert ev["ema_patient_paid_cents"] == 1000 and ev["ema_balance_cents"] == 2000 and ev["ema_line_on_file"] is True
    got = w.audit("2026-05-10")
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", 2000)], got


def test_SB10_the_patient_paid_the_whole_share_on_the_link_nothing_is_listed(w):
    """The same 'Patient' row for the whole $30: the share is paid, nothing to bill (the flag no longer hides the line, and
    what the patient paid is read from it)."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [patient_paid(8, 3000, on_link=True, primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 8))],
           [ar(8, current=0)])
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB10_a_billed_items_answer_is_read_on_a_flagged_line(w):
    """A person billed the item (Mark billed); the second payer then paid its $20 on the flagged line (EMA's posting): the
    run closes the person's item as Paid with that posting as its proof, as on an unflagged line, instead of leaving it
    stale."""
    first_payer(w, 8)
    rows = ema_claim(8) + [patient_paid(8, 1000, on_link=True, primary=P["bcbs"], secondary=SEC)]
    w.load(rows + [late(D(2026, 5, 3))], [ar(8, current=20)])
    w.run("2026-05-04")
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    assert [(x["work_state"], x["shortfall_cents"]) for x in f] == [("work_now", 2000)], w.snb()
    assert actions.apply_status(w.conn, f[0]["finding_id"], "appealed", "Billed: Cigna", None, "Biller One",
                                at="2026-05-04T15:00:00+00:00")
    w.conn.commit()
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load([pay(F.link_no(8), "PAPER-S8", 20, posted=D(2026, 5, 12), payer=SEC, **kk), late(D(2026, 5, 13))])
    w.run("2026-05-14")
    got = [(x["status"], int(x["stale"] or 0), x["work_state"], x["recovered_cents"]) for x in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert got == [("resolved", 0, "done", 2000)], got


def test_SB10_a_product_line_flag_1_still_has_no_second_payer(w):
    """A product sold on the claim (EMA's flag 1: not a CPT or HCPCS code) is never a second payer's share, whatever an
    835 says of a line of that code: not listed, and counted."""
    lines = [(S, "SKINCARE1", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]
    first_payer(w, 8, lines=lines)
    w.load(ema_claim(8, cpt="SKINCARE1") + [late(D(2026, 5, 8))], [ar(8, cpt="SKINCARE1")])
    flags = w.conn.execute("SELECT flags FROM ema_lines WHERE link = ?", (F.link_no(8),)).fetchone()[0]
    assert flags & 1, flags
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def _billed_flagged(w):
    """Day one: the flagged line ($20 left after the patient's $10 on the link) is listed, and a person bills it."""
    first_payer(w, 8)
    rows = ema_claim(8) + [patient_paid(8, 1000, on_link=True, primary=P["bcbs"], secondary=SEC)]
    w.load(rows + [late(D(2026, 5, 3))], [ar(8, current=20)])
    w.run("2026-05-04")
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    assert [(x["work_state"], x["shortfall_cents"]) for x in f] == [("work_now", 2000)], w.snb()
    assert actions.apply_status(w.conn, f[0]["finding_id"], "appealed", "Billed: Cigna", None, "Biller One",
                                at="2026-05-04T15:00:00+00:00")
    w.conn.commit()
    return f[0]["finding_id"]


def test_SB10_the_second_payers_payment_on_the_patients_other_flagged_claim_answers_a_billed_item(w):
    """The second payer paid the $20 on another EMA claim of the patient's for the same date and code (a second claim EMA
    keeps apart), which carries a 'Patient' row of its own (flag 16): that posting is the billed item's answer, and the run
    closes it as Paid with it."""
    fid = _billed_flagged(w)
    kk = dict(patient=2, primary=SEC)
    rows = [charge(F.link_no(18), **kk), pay(F.link_no(18), "PAPER-18", 20, posted=D(2026, 5, 12), payer=SEC, **kk),
            adj(F.link_no(18), "CO-45", 130, posted=D(2026, 5, 12), contractual=True, payer=SEC, **kk),
            patient_paid(18, 0, on_link=True, primary=SEC), late(D(2026, 5, 13))]
    w.load(rows)
    assert w.conn.execute("SELECT flags FROM ema_lines WHERE link = ?", (F.link_no(18),)).fetchone()[0] & 16
    w.run("2026-05-14")
    f = w.items("finding_id = ?", fid)[0]
    assert (f["status"], int(f["stale"] or 0), f["work_state"], f["recovered_cents"]) == ("resolved", 0, "done", 2000), w.snb()
    assert json.loads(f["evidence"])["paid_later"]["ema_link"] == F.link_no(18)


def test_SB10_a_billed_item_whose_claim_the_map_no_longer_pairs_reads_its_flagged_line(w):
    """The link map keeps the bill's EMA claim only as a conflict since the item was billed; the second payer paid the $20
    on it. The item's own EMA claim is still read for that answer (flagged or not), and the run closes it as Paid."""
    fid = _billed_flagged(w)
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load([pay(F.link_no(8), "PAPER-S8", 20, posted=D(2026, 5, 12), payer=SEC, **kk), late(D(2026, 5, 13))])
    forced_conflict(w, 8)
    w.run("2026-05-14")
    f = w.items("finding_id = ?", fid)[0]
    assert (f["status"], int(f["stale"] or 0), f["work_state"], f["recovered_cents"]) == ("resolved", 0, "done", 2000), w.snb()


@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_SB10_with_NEW1_the_diagnosis_case_the_claim_and_the_share_both_stay_listed(w, status):
    """The diagnosis's own case (SB10 with NEW1): the patient's $10 posted on the claim's link flags EMA's line, on a claim
    of two lines, and the claim to Cigna is Rejected or still in the print batch. Neither the second payer's claim item
    nor the share is closed by the first payer's payment. The claim asks for the share: one row to work, the share waiting
    under it (the rejected claim since 24 Dec 2026, the one that never left EMA since 28 Dec 2026: $20.00 was listed twice)."""
    lines = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
             (S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})]
    first_payer(w, 8, lines=lines)
    kk = dict(primary=P["bcbs"], secondary=SEC)
    rows = (ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15) + [late(D(2026, 5, 8))]
            + [patient_paid(8, 1000, on_link=True, cpt="99213", **kk)])
    w.load(rows, second_ar(8, status, lines=(("99213", 20.0), ("G2211", 3.0))))
    w.run("2026-05-10")
    got = [x for x in claim_items(w) if x[0] == CLAIM_SIG[status]]
    assert [x[:3] for x in got] == [(CLAIM_SIG[status], "99213", "work_now")], claim_items(w)
    assert [x[:2] + (x[4],) for x in w.snb()] == [("waiting", "listed_under", 2000)], w.snb()
    kept = w.items(f"signal = '{CLAIM_SIG[status]}'")
    assert [x["shortfall_cents"] for x in kept] == [2000 if status == "Rejected" else 2300], kept


# ================================================================================ SB12 and OB4: a namesake's payment
NAMESAKE = dict(patient=F.PATIENTS[2][0], dob=D(1980, 5, 5))      # patient 2's name, another birth date: another person


def test_SB12_another_patient_of_the_same_name_paid_by_another_payer_no_longer_stops_the_rule(w):
    """Another person (patient 2's name, another birth date) was seen the same day for the same code, and Cigna paid that
    person's claim. The rule read the patient's other claims by the keyed name alone, took that payment for this line's
    second payer and made no item, while nobody paid the $30 share. The patient's other claims are found by name and
    date of birth: the line is listed, and the audit holds it."""
    first_payer(w, 8)
    w.load(ema_claim(8) + other_claim(18, **NAMESAKE) + [late(D(2026, 5, 8))], [ar(8)])
    ln = {r[0]: tuple(r[1:]) for r in w.conn.execute("SELECT link, name_key, person FROM ema_lines WHERE link IN (?, ?)",
                                                       (F.link_no(8), F.link_no(18)))}
    assert ln[F.link_no(8)][0] == ln[F.link_no(18)][0] and ln[F.link_no(8)][1] != ln[F.link_no(18)][1], "one name, two people"
    w.run("2026-05-10")
    assert w.snb() == [("work_now", "open", "open", 0, 3000, "99213", F.link_no(8))], w.snb()
    got = w.audit("2026-05-10")
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", 3000)], got


def test_SB12_the_patients_own_other_claim_paid_by_the_second_payer_still_answers_the_line(w):
    """The control (SB11's case): the same patient (name and birth date) has another EMA claim of the date and code,
    which Cigna paid: that is the second payer's answer, and the rule makes no item."""
    first_payer(w, 8)
    w.load(ema_claim(8) + other_claim(18) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


@pytest.mark.parametrize("dob", [None, D(1961, 7, 14)])
def test_SB12_with_no_birth_date_on_file_the_name_alone_never_answers_the_line(w, dob):
    """EMA's report carries no birth date for this line, so no other claim can be told to be the same patient's: a claim
    of the same name, date and code that Cigna paid is no answer of this line, which is listed (a person checks it). When
    only the other claim has no birth date (the line's own is on file), the same holds: two keys, two people."""
    first_payer(w, 8)
    me = dict(patient=F.PATIENTS[2][0], dob=None)
    w.load(ema_claim(8, **me) + other_claim(18, patient=F.PATIENTS[2][0], dob=dob) + [late(D(2026, 5, 8))],
           [ar(8, patient=F.PATIENTS[2][0])])
    assert w.conn.execute("SELECT person FROM ema_lines WHERE link = ?", (F.link_no(8),)).fetchone()[0] is None
    w.run("2026-05-10")
    assert [x[:5] for x in w.snb()] == [("work_now", "open", "open", 0, 3000)], w.snb()


def test_OB4_a_namesake_paid_by_a_supplement_no_longer_stops_the_crossover_chase(w):
    """Medicare crossed the claim over to the supplement on Apr 1 and nobody answered in 45 days; another person of the
    same name, seen that day for the same code, was paid by a supplement carrier. That payment is no answer of this
    line: the share is listed to chase (it used to be on no list)."""
    medicare_crossed(w, 10)
    w.load(ema_medicare(10) + other_claim(18, payer="AARP MEDICARE SUPPLEMENT TEST", paid=18, contractual=132, **NAMESAKE)
           + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert [x[:5] for x in w.snb()] == [("work_now", "open", "open", 0, 1800)], w.snb()


def test_OB4_the_supplement_paid_on_the_patients_own_other_claim_answers_the_crossover(w):
    """The control: the patient's own other EMA claim of the date and code, paid by the supplement: answered, no item."""
    medicare_crossed(w, 10)
    w.load(ema_medicare(10) + other_claim(18, payer=SUP, paid=18, contractual=132) + [late(D(2026, 5, 23))],
           [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert w.snb() == [], w.snb()


# ================================================================================ SB9 and OB6: the map holds no EMA claim of the bill
ME = F.x12_name(2)              # patient 2 as an 835 names the patient: EMA's patient of these claims


def no_map_row(w, n):
    """Whether the link map pairs no EMA claim with bill n free of conflict."""
    return not w.conn.execute("SELECT 1 FROM ema_link_map WHERE bill = ? AND COALESCE(conflict, 0) = 0", (F.bill_id(n),)).fetchone()


def found_by(w):
    return json.loads(w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["evidence"]).get("ema_line_found_by") or ""


def failing_checks(w, today):
    """The per-run item checks (selfcheck.run_checks: one state each, proof on every closure, nothing paid listed...) that
    do not pass. The feeds' own checks are left out: a test's store has no sync to date its feeds by."""
    return [(r["id"], r["status"], r["n"]) for r in sc.run_checks(w.conn, today=today)
            if r["id"] not in ("feed_835", "feed_ema") and r["status"] != "ok"]


def test_SB9_emas_posting_of_the_835s_payment_finds_the_line_the_map_holds_only_as_a_conflict(w):
    """The 835 for bill ZZ00T0028 paid the first payer's $90 on check 108, and EMA posted that check on its claim 8, whose
    A/R claim is ZZ00T0008. The payment votes for another bill than the A/R names, so the map keeps claim 8 under the A/R's
    bill as a conflict and pairs no EMA claim with bill ZZ00T0028: the rule found no EMA line and the $30 share was on no
    list. EMA's line is the one on which EMA posted this 835's own payment (its check, date, code and amount, and the
    patient's keyed name): the share is listed under the 835's bill, with EMA's claim 8 and how its line was found."""
    first_payer(w, 28, trace=F.check_no(108), last=ME[0], first=ME[1])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    m = w.conn.execute("SELECT bill, conflict FROM ema_link_map WHERE link = ?", (F.link_no(8),)).fetchone()
    assert tuple(m) == (F.bill_id(8), 1) and no_map_row(w, 28), tuple(m)
    w.run("2026-05-10")
    assert w.snb() == [("work_now", "open", "open", 0, 3000, "99213", F.link_no(8))], w.snb()
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]
    ev = json.loads(f["evidence"])
    assert f["patient_control_number"] == F.claim_id(28) and ev["ema_line_on_file"] is True and ev["ema_balance_cents"] == 3000
    assert "posted" in found_by(w), ev
    assert failing_checks(w, "2026-05-10") == []


def test_SB9_the_map_holds_the_835s_own_bill_only_as_a_conflict(w):
    """The 835 answered the A/R's own bill, and the map keeps it only as a conflict (forced here: the test above makes one
    from the votes). EMA's posting of the 835's payment finds the line: the share is listed and the audit holds it."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    forced_conflict(w, 8)
    w.run("2026-05-10")
    assert w.snb() == [("work_now", "open", "open", 0, 3000, "99213", F.link_no(8))], w.snb()
    got = w.audit("2026-05-10")
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", 3000)], got


def test_SB9_a_check_ema_posted_on_another_patients_claim_finds_no_line(w):
    """The 835 names another patient than EMA's claim on which EMA posted its check: a check posted to another patient's
    claim is no proof that the claim holds this service. Nothing is listed."""
    first_payer(w, 8)                       # SAMPLE DELTA: not EMA's patient of claim 8
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    forced_conflict(w, 8)
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB9_the_835s_corrected_name_is_the_patients_name(w):
    """The 835 names the patient as the claim was sent, misspelt, and gives the name the payer holds (NM1*74), the name EMA
    holds: EMA's posting of the 835's payment, under that name, is the patient's. The share is listed."""
    first_payer(w, 8, last="EXAMPEL", first=ME[1])
    w.conn.execute("UPDATE claims SET corrected_patient_last = ? WHERE patient_control_number = ?", (ME[0], F.claim_id(8)))
    w.conn.commit()
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    forced_conflict(w, 8)
    w.run("2026-05-10")
    assert w.snb() == [("work_now", "open", "open", 0, 3000, "99213", F.link_no(8))], w.snb()


def test_SB9_emas_posting_of_another_amount_on_the_check_finds_no_line(w):
    """EMA posted $80 of the check on its line, not the $90 the 835 paid for the service: not this payment's posting."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8, paid=80, co45=40) + [late(D(2026, 5, 8))], [ar(8)])
    forced_conflict(w, 8)
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB9_two_ema_claims_carrying_the_835s_payment_find_no_line(w):
    """EMA posted the 835's $90 for the date and code on two claims of the patient's: which one holds the service cannot be
    told, so neither is taken, never the share listed twice."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8) + ema_claim(18, check=F.check_no(108)) + [late(D(2026, 5, 8))], [ar(8), ar(18)])
    forced_conflict(w, 8)
    forced_conflict(w, 18)
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB9_a_line_the_map_pairs_with_another_bill_is_never_taken(w):
    """EMA's claim on which EMA posted the 835's payment is the map's for another bill, free of conflict: that bill's own
    remittance reads it. This one does not (one EMA line is never two bills' share)."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.conn.execute("UPDATE ema_link_map SET bill = ?, conflict = 0 WHERE link = ?", (F.bill_id(38), F.link_no(8)))
    w.conn.execute("UPDATE ema_lines SET bill = ? WHERE link = ?", (F.bill_id(38), F.link_no(8)))
    w.conn.execute("DELETE FROM meta WHERE key = 'ema:map_dirty'")
    w.conn.commit()
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB9_a_service_the_first_payer_did_not_cross_over_is_never_found_by_name(w):
    """EMA posted the first payer's payment on a paper check (no 835 trace) and the map holds the claim only as a
    conflict: the posting cannot find the line, and only a crossover that names no carrier is found by the patient, date
    and code. Nothing is listed."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8, check="PAPER-8") + [late(D(2026, 5, 8))], [ar(8)])
    forced_conflict(w, 8)
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def _crossed_no_carrier(w, *, check=None, extra=(), current=18):
    medicare_crossed(w, 10, carrier=None, last=ME[0], first=ME[1])
    w.load(ema_medicare(10, check=check) + list(extra) + [late(D(2026, 5, 23))],
           [ar(10, second=SUP, current=current, primary=P["medicare"])])
    forced_conflict(w, 10)
    w.run("2026-05-25")


def test_OB6_a_crossover_naming_no_carrier_finds_emas_line_by_its_posting(w):
    """Medicare crossed the claim over (status 19) and its 835 names no carrier (no NM1*TT); the map keeps EMA's claim only
    as a conflict. The rule found no EMA line and no carrier to name: the $18 share was on no list, and not counted. EMA's
    posting of Medicare's payment finds the line: the supplement on file is chased once 45 days passed, and the audit
    holds it."""
    _crossed_no_carrier(w)
    assert w.snb() == [("work_now", "open", "open", 0, 1800, "99213", F.link_no(10))], w.snb()
    assert "posted" in found_by(w)
    got = w.audit("2026-05-25")
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "open_balance_in_window", 1800)], got


def test_OB6_with_no_posting_of_the_835s_check_the_patient_date_and_code_find_the_line(w):
    """EMA posted Medicare's payment on a paper check the 835's trace does not match, so the posting cannot find the line.
    For a crossover that names no carrier, the patient's one EMA line of the date and code (the patient's keyed name, one
    person only) under Medicare is the line: the supplement on file is chased. (The trace reads the paper check's posting
    as activity since the remittance, which its rule shows: the item is on Work now either way. Since release 2's merge the
    check match pairs the paper check with Medicare's 835, so the CO-45 EMA posted with it is that 835's own pricing and
    holds nothing: hindsight._answers_posted.)"""
    _crossed_no_carrier(w, check="PAPER-10")
    assert [x[:1] + x[2:] for x in w.snb()] == [("work_now", "open", 0, 1800, "99213", F.link_no(10))], w.snb()
    assert "name" in found_by(w)
    assert failing_checks(w, "2026-05-25") == []


def test_OB6_the_pricing_posted_with_a_paper_check_the_check_match_pairs_with_the_835_is_that_answers():
    """The merge of release 2: EMA posted the first payer's payment on a paper check whose number no 835 carries, and the
    check match paired it with the item's own 835 (trace_835, as states._payer_answers_after reads it: that answer posted
    late). The CO-45 EMA posted with it the same day is that answer's own pricing, never work that holds the item 30 days.
    With no pairing, the same row is work on file."""
    from remitwatch import hindsight
    row = {"tk": "TX00001", "trace": "880000110", "date": "2026-04-01", "status": "19", "adj": [("CO", "45", 6000), ("PR", "2", 1800)]}
    pay_ = {"posted": "2026-04-03", "check": "PAPER-10", "trace_key": None, "trace_835": "TX00001", "cents": 7200}
    co45 = {"grp": "CO", "code": "45", "first": "2026-04-03", "last": "2026-04-03"}
    got = hindsight._answers_posted({"r835": {"rows": [row]}, "ema": {"pays": [pay_]}})
    assert got == {"2026-04-03": {("CO", "45"): 6000, ("PR", "2"): 1800}}, got
    assert hindsight._posting_of_answer(co45, 6000, got)
    none = hindsight._answers_posted({"r835": {"rows": [row]}, "ema": {"pays": [dict(pay_, trace_835=None)]}})
    assert none == {} and not hindsight._posting_of_answer(co45, 6000, none)


@pytest.mark.parametrize("payer", [P["medicare"], P["bcbs"]])
def test_OB6_a_namesake_with_a_line_of_the_date_and_code_makes_the_name_no_ones(w, payer):
    """Another person of the patient's name (another birth date) has an EMA line of the date and code, under Medicare or
    another payer: the name, date and code are two people's, so they find no line. Nothing is listed."""
    _crossed_no_carrier(w, check="PAPER-10", extra=other_claim(18, payer=payer, paid=72, contractual=60, **NAMESAKE))
    assert w.snb() == [], w.snb()


def test_OB6_a_crossover_naming_its_carrier_reads_the_patients_payment_on_the_line_its_posting_finds(w):
    """The control with the carrier named, the map holding EMA's claim only as a conflict: the remittance alone listed the
    $18 to chase, blind to the patient's payment. EMA's line, found by the posting of Medicare's payment, shows the
    patient paid the $18: nothing to chase."""
    medicare_crossed(w, 10, last=ME[0], first=ME[1])
    w.load(ema_medicare(10) + [patient_paid(10, 1800, primary=P["medicare"], secondary=SUP), late(D(2026, 5, 23))],
           [ar(10, second=SUP, current=0, primary=P["medicare"])])
    forced_conflict(w, 10)
    w.run("2026-05-25")
    assert w.snb() == [], w.snb()


def test_OB6_a_crossover_naming_its_carrier_is_listed_from_the_line_its_posting_finds(w):
    """The same, the patient paid nothing: the share is listed from EMA's line (its balance and patient money read)."""
    medicare_crossed(w, 10, last=ME[0], first=ME[1])
    w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    forced_conflict(w, 10)
    w.run("2026-05-25")
    assert w.snb() == [("work_now", "open", "open", 0, 1800, "99213", F.link_no(10))], w.snb()
    ev = json.loads(w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["evidence"])
    assert ev["ema_line_on_file"] is True and ev["ema_balance_cents"] == 1800 and ev["crossover"] is True, ev


def test_SB9_a_payment_another_payer_made_on_a_check_of_the_same_number_is_not_this_ones(w):
    """EMA's claim of the date and code is Testcare's, paid $90 by Testcare on a check whose number is the trace of Blue
    Cross's 835: one number, two payers' checks. EMA's line is no posting of Blue Cross's payment: nothing is listed."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8, primary=P["commercial"], payer=P["commercial"]) + [late(D(2026, 5, 8))], [ar(8, primary=P["commercial"])])
    forced_conflict(w, 8)
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB9_a_bill_the_map_pairs_with_a_claim_is_never_searched_by_posting(w):
    """Bill ZZ00T0008's 835 answers a 99213 and an 11102. The map pairs the bill with EMA's claim 8 (its A/R claim, the
    99213 only); EMA posted the 11102's payment on its claim 18, which the map keeps only as a conflict. The bill's line
    of the 11102 is the map's to find, and a missing one is not searched by posting: only the 99213 is listed."""
    lines = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
             (S, "11102", 200, 80, [("CO", "45", 100), ("PR", "2", 20)], {"allowed_cents": 10000})]
    first_payer(w, 8, lines=lines, last=ME[0], first=ME[1])
    w.load(ema_claim(8) + ema_claim(18, cpt="11102", amount=200, paid=80, co45=100, check=F.check_no(108)) + [late(D(2026, 5, 8))],
           [ar(8), ar(18, cpt="11102", current=20)])
    forced_conflict(w, 18)
    assert not no_map_row(w, 8)
    w.run("2026-05-10")
    assert [(x[4], x[5], x[6]) for x in w.snb()] == [(3000, "99213", F.link_no(8))], w.snb()


def _one_check_two_bills(w, n2):
    """One Blue Cross check pays the 99213 of the date twice, on bills ZZ00T0008 and ZZ00T00n2 (a claim sent twice); EMA
    posted it once, on its claim 8."""
    line = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]
    remit(w.s, trace=F.check_no(108), paid_on="2026-04-01", payer="BLUE CROSS TEST",
          claims=[{"pcn": F.claim_id(n), "last": ME[0], "first": ME[1], "lines": line} for n in (8, n2)])


def test_SB9_one_check_paying_two_bills_of_the_service_finds_no_line_for_either(w):
    """The map keeps EMA's claim 8 only as a conflict, so neither bill is the map's: the one posting answers two services,
    so it is neither's line, never the share listed twice."""
    _one_check_two_bills(w, 28)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    forced_conflict(w, 8)
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB9_a_line_the_map_reads_for_another_bill_is_never_found_again(w):
    """Bill ZZ00T0008 is the map's for EMA's claim 8, which the rule reads for it; bill ZZ00T0028, paid on the same check,
    has no claim, and the posting would find that same line: one share, listed once."""
    _one_check_two_bills(w, 28)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    assert not no_map_row(w, 8) and no_map_row(w, 28)
    w.run("2026-05-10")
    assert [(x[4], x[6]) for x in w.snb()] == [(3000, F.link_no(8))], w.snb()
    assert w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["patient_control_number"] == F.claim_id(8)


def test_SB9_the_surgery_centers_facility_claim_is_never_taken(w):
    """The EMA claim on which EMA posted the 835's payment is the map's facility claim (the surgery center's): never a
    professional service's line. Nothing is listed."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    forced_conflict(w, 8)
    w.conn.execute("UPDATE ema_link_map SET facility = 1 WHERE link = ?", (F.link_no(8),))
    w.conn.commit()
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB9_a_year_end_service_is_found_by_its_posting(w):
    """A visit on Dec 31, paid in January: the posting of the 835's payment finds the line across the year end. (Read 36
    days after the payment, past the 30 days the practice takes to bill a second payer, so that no wait for that billing
    holds the item off Work now.)"""
    dos = D(2025, 12, 31)
    lines = [(dos.isoformat(), "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]
    first_payer(w, 8, paid_on="2026-01-15", lines=lines, last=ME[0], first=ME[1])
    w.load(ema_claim(8, svc=dos, posted=D(2026, 1, 17)) + [late(D(2026, 2, 18))], [ar(8, svc=dos, aging=D(2026, 1, 17))])
    forced_conflict(w, 8)
    w.run("2026-02-20")
    assert [x[:1] + x[4:] for x in w.snb()] == [("work_now", 3000, "99213", F.link_no(8))], w.snb()


def test_OB6_a_crossover_naming_its_carrier_is_never_found_by_name(w):
    """A crossover whose 835 names the carrier, its payment on a paper check in EMA: the remittance alone lists it to chase
    the carrier it names, as before. The patient's name finds a line only where nothing else could list the share."""
    medicare_crossed(w, 10, last=ME[0], first=ME[1])
    w.load(ema_medicare(10, check="PAPER-10") + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    forced_conflict(w, 10)
    w.run("2026-05-25")
    assert [x[4:] for x in w.snb()] == [(1800, "99213", None)], w.snb()
    assert json.loads(w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["evidence"])["ema_line_on_file"] is False


def test_OB6_the_patients_own_other_claim_under_another_payer_does_not_hide_medicares_line(w):
    """The patient (one person) has another EMA claim of the date and code, billed to Blue Cross and unpaid: the line under
    Medicare, the first payer, is the one."""
    kk = dict(patient=2, primary=P["bcbs"])
    _crossed_no_carrier(w, check="PAPER-10", extra=[charge(F.link_no(18), **kk)])
    assert [x[4:] for x in w.snb()] == [(1800, "99213", F.link_no(10))], w.snb()


# ================================================================================ the item's title names its own code
def _another_bill_read_last(w):
    """Another patient's bill, paid in full by Blue Cross a day later (no share): an 11102 the rule reads after the item's
    own line."""
    remit(w.s, trace=F.check_no(109), paid_on="2026-04-02",
          claims=[{"pcn": F.claim_id(9), "lines": [(S, "11102", 200, 120, [("CO", "45", 80)], {"allowed_cents": 12000})]}])


@pytest.mark.parametrize("crossed", [False, True])
def test_the_items_title_names_its_own_code_never_the_last_line_the_rule_read(w, crossed):
    """Found on the way: the title of a SECONDARY_NOT_BILLED item named the code of whichever 835 line the rule read last
    (another patient's 11102 here), not the item's own 99213, for a share to bill and for a crossover to chase alike. The
    title names the item's own code."""
    if crossed:
        medicare_crossed(w, 10)
        _another_bill_read_last(w)
        w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
        w.run("2026-05-25")
    else:
        first_payer(w, 8)
        _another_bill_read_last(w)
        w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
        w.run("2026-05-10")
    got = [(f["procedure_code"], f["title"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert [(c, t.split(":")[0]) for c, t in got] == [("99213", "99213")], got


# ================================================================================ SB13: the code billed
LISTED = ("work_now", "waiting")


def recoded(w, n=8, *, billed="99213", paid_as="99212", svc=S, **kw):
    """The first payer paid bill n's line as a 99212 (SVC01) though it was billed as a 99213 (SVC06): $90 paid of $150,
    CO-45 $30, the patient's $30 coinsurance."""
    lines = [(svc, paid_as, 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000, "original_procedure_code": billed})]
    return first_payer(w, n, lines=lines, **kw)


def cigna_answer(w, code, billed=None, *, n=8, paid=30, on="2026-05-09", status="2"):
    """Cigna's own 835 of claim n, as second payer (status 2) or as if primary (status 1): its line names `code`, and
    `billed` beside it (SVC06) when given."""
    extra = {"allowed_cents": 12000, **({"original_procedure_code": billed} if billed else {})}
    remit(w.s, trace=F.check_no(200 + n), paid_on=on, payer="CIGNA TEST", status=status,
          claims=[{"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, code, 150, paid, [("CO", "45", 30), ("OA", "23", 120 - paid)], extra)]}])


def test_SB13_a_line_the_first_payer_recoded_is_read_on_emas_line_of_the_code_billed(w):
    """Blue Cross paid the 99213 as a 99212 (SVC06 names the 99213 billed) and left $30; EMA's claim 8 holds the 99213, as
    billed, with Cigna on file. The rule keyed the service by the code paid, found no EMA line of a 99212, and the share
    was on no list (the downcode item on the line hid it from the audit). Keyed by the code billed, it reads EMA's line:
    the $30 is listed, the item keeping the code paid and the code billed. It waits under the downcode item of the same
    line, Work now, while that item carries the line's money (the line's money worked once: once.listed_once)."""
    recoded(w)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    got = w.snb()
    assert [x[2:] for x in got] == [("open", 0, 3000, "99212", F.link_no(8))] and got[0][0] in LISTED, got
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]
    assert f["original_procedure_code"] == "99213" and json.loads(f["evidence"])["ema_line_on_file"] is True
    assert failing_checks(w, "2026-05-10") == []


def test_SB13_a_persons_decision_on_the_first_payers_downcode_leaves_the_second_payers_share_on_work_now(w):
    """A person dismissed the downcode item (Blue Cross's 99212 stands). The share Blue Cross left is Cigna's to pay all
    the same: the next run lists it Work now (it used to be on no list, the audit holding it through the downcode)."""
    recoded(w)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    down = w.items("signal = 'DOWNCODE_SVC06'")
    assert len(down) == 1, [(f["signal"], f["procedure_code"]) for f in w.items()]
    assert actions.apply_status(w.conn, down[0]["finding_id"], "dismissed", "The 99212 stands", None, "Biller One",
                                at="2026-05-10T15:00:00+00:00")
    w.run("2026-05-11")
    assert w.snb() == [("work_now", "open", "open", 0, 3000, "99212", F.link_no(8))], w.snb()


@pytest.mark.parametrize("status", ["2", "1"])
@pytest.mark.parametrize("code,billed", [("99213", None), ("99212", "99213"), ("99212", None)])
def test_SB13_the_second_payers_answer_under_either_code_answers_the_recoded_line(w, code, billed, status):
    """Cigna paid the claim on May 9, as second payer or as if primary: its line names the code billed, or the code Blue
    Cross paid with the code billed beside it, or the code Blue Cross paid alone. Each is Cigna's answer to the service:
    nothing listed."""
    recoded(w)
    cigna_answer(w, code, billed, status=status)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB13_a_second_payers_answer_of_another_service_billed_with_the_code_paid_is_not_this_ones(w):
    """Bill 8 also holds a 99212 billed as such, which Blue Cross paid in full. Cigna's line of a 99212 (no code billed
    beside it) answers that 99212, never the 99213 Blue Cross paid as a 99212: its $30 is still listed."""
    lines = [(S, "99212", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000, "original_procedure_code": "99213"}),
             (S, "99212", 100, 80, [("CO", "45", 20)], {"allowed_cents": 8000})]
    first_payer(w, 8, lines=lines)
    cigna_answer(w, "99212", paid=0)
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load(ema_claim(8) + [charge(F.link_no(8), cpt="99212", amount=100, **kk),
                           pay(F.link_no(8), F.check_no(108), 80, cpt="99212", posted=D(2026, 4, 3), **kk),
                           adj(F.link_no(8), "CO-45", 20, cpt="99212", posted=D(2026, 4, 3), contractual=True, **kk),
                           late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    got = w.snb()
    assert [x[2:] for x in got] == [("open", 0, 3000, "99212", F.link_no(8))] and got[0][0] in LISTED, got
    assert w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["original_procedure_code"] == "99213"


def test_SB13_emas_line_holding_the_code_paid_is_still_read(w):
    """EMA's charge holds the code Blue Cross paid (99212: the charge corrected in EMA after the answer). No EMA line of the
    code billed: the rule reads EMA's line of the code paid, as it did before it keyed the code billed. Listed."""
    recoded(w)
    w.load(ema_claim(8, cpt="99212") + [late(D(2026, 5, 8))], [ar(8, cpt="99212")])
    w.run("2026-05-10")
    got = w.snb()
    assert [x[2:] for x in got] == [("open", 0, 3000, "99212", F.link_no(8))] and got[0][0] in LISTED, got


def _voided_billed(w):
    """Blue Cross paid the 99213 as a 99212 (SVC06 names the 99213): $90 paid, CO-45 $30, the patient's $30 coinsurance.
    EMA corrected its charge after the answer the way EMA records a correction: the 99213 charge, its void (-$150, status
    Void) and a 99212 charge carrying Blue Cross's payment and write-down. EMA's line of the code billed nets to $0."""
    recoded(w)
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    rows = [charge(F.link_no(8), cpt="99213", amount=150, **kk),
            charge(F.link_no(8), cpt="99213", amount=-150, posted=D(2026, 4, 2), status="Void", **kk),
            charge(F.link_no(8), cpt="99212", amount=150, posted=D(2026, 4, 2), **kk),
            pay(F.link_no(8), F.check_no(108), 90, cpt="99212", posted=D(2026, 4, 3), **kk),
            adj(F.link_no(8), "CO-45", 30, cpt="99212", posted=D(2026, 4, 3), contractual=True, **kk),
            late(D(2026, 5, 8))]
    w.load(rows, [ar(8, cpt="99212")])
    line = w.conn.execute("SELECT charges, balance FROM ema_lines WHERE link = ? AND cpt = '99213'", (F.link_no(8),)).fetchone()
    assert tuple(line) == (0, 0), tuple(line)
    return kk


def test_SB13_emas_void_of_the_code_billed_leaves_its_line_of_the_code_paid_to_read(w):
    """EMA voided the 99213 and charged the 99212 Blue Cross paid. Its line of the code billed holds no charge: the rule
    reads EMA's line of the code paid, which holds the $30 Cigna was never billed for. Listed at $30 with EMA's balance of
    $30, never as a share 'EMA wrote off' read from the void line's $0 balance."""
    _voided_billed(w)
    w.run("2026-05-10")
    got = w.snb()
    assert [x[2:] for x in got] == [("open", 0, 3000, "99212", F.link_no(8))] and got[0][0] in LISTED, got
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]
    ev = json.loads(f["evidence"])
    assert (ev["ema_wrote_off_share"], ev["ema_balance_cents"]) == (False, 3000), ev
    assert "wrote the share off" not in f["title"], f["title"]


@pytest.mark.parametrize("split", [False, True])
def test_SB13_a_billed_line_whose_code_billed_emas_void_closes_on_the_second_payers_payment_on_the_code_paid(w, split):
    """The same void; a person billed Cigna for the $30. Cigna's $30 is posted on EMA's line of the code paid (the 99212),
    with the map still pairing the bill with EMA's claim, or no longer pairing it (a vote split: the item reads its own
    EMA claim's line). The item closes as Paid with Cigna's posting, $30 recovered (it stayed Sent with 'mark it Paid',
    read on the void line)."""
    kk = _voided_billed(w)
    w.run("2026-05-10")
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    w.conn.commit()
    w.load([pay(F.link_no(8), "CIGNA-8", 30, cpt="99212", posted=D(2026, 5, 20), payer=SEC, **kk), late(D(2026, 5, 22))])
    if split:
        forced_conflict(w, 8)
    w.run("2026-05-25")
    f = w.items("finding_id = ?", fid)[0]
    assert (f["status"], f["recovered_cents"]) == ("resolved", 3000) and f["auto_note"], \
        (f["status"], f["work_state"], f["state_rule"], f["recovered_cents"], f["state_basis"])
    assert failing_checks(w, "2026-05-25") == []


def test_SB13_a_recoded_line_a_person_billed_stays_one_item_when_the_first_payer_pays_it_again(w):
    """A person billed Cigna for the recoded line's share (Sent). Blue Cross then processed the claim again (a new 835 line
    of the service, paid as a 99212 again): the person's item stays the one item of the service, never a second beside
    it."""
    recoded(w)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    recoded(w, paid_on="2026-05-12", trace=F.check_no(300))
    w.load([late(D(2026, 5, 14))])
    w.run("2026-05-15")
    got = [(f["finding_id"] == fid, f["status"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")]
    assert got == [(True, "appealed")], got


def test_SB13_a_billed_recoded_line_closes_on_the_second_payers_payment_on_emas_line_of_the_code_paid(w):
    """EMA's charge holds the code paid; the share was listed and a person billed Cigna. Cigna's $30 is posted on EMA's
    line, and the map no longer pairs the bill with EMA's claim (a vote split): the item reads its own EMA claim's line of
    the code paid, where the code billed finds none, and closes as Paid with Cigna's posting as its proof."""
    recoded(w)
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load(ema_claim(8, cpt="99212") + [late(D(2026, 5, 8))], [ar(8, cpt="99212")])
    w.run("2026-05-10")
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    w.load([pay(F.link_no(8), "CIGNA-8", 30, cpt="99212", posted=D(2026, 5, 20), payer=SEC, **kk), late(D(2026, 5, 22))])
    forced_conflict(w, 8)
    w.run("2026-05-25")
    f = w.items("finding_id = ?", fid)[0]
    assert (f["status"], f["recovered_cents"]) == ("resolved", 3000) and f["auto_note"], (f["status"], f["recovered_cents"], f["auto_note"])
    assert failing_checks(w, "2026-05-25") == []


def test_SB13_a_recoded_line_whose_bill_the_map_holds_only_as_a_conflict_is_found_by_its_posting(w):
    """SB9 and SB13 together: the map keeps EMA's claim only as a conflict and Blue Cross paid the 99213 as a 99212. EMA's
    posting of the payment is on its line of the code billed, where the posting finds it: listed."""
    recoded(w, last=ME[0], first=ME[1])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    forced_conflict(w, 8)
    w.run("2026-05-10")
    got = w.snb()
    assert [x[2:] for x in got] == [("open", 0, 3000, "99212", F.link_no(8))] and got[0][0] in LISTED, got


def _two_paid_as_one(w):
    """Blue Cross paid a 99213 and a 99214 of bill 8 both as a 99212 (SVC06 names each code billed): $30 and $40 left."""
    lines = [(S, "99212", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000, "original_procedure_code": "99213"}),
             (S, "99212", 200, 100, [("CO", "45", 60), ("PR", "2", 40)], {"allowed_cents": 14000, "original_procedure_code": "99214"})]
    first_payer(w, 8, lines=lines)


def test_SB13_a_second_payers_line_of_a_code_two_recoded_services_were_paid_as_answers_neither(w):
    """Blue Cross paid the 99213 and the 99214 both as a 99212; Cigna's line of a 99212 (no code billed beside it) could
    answer either: it answers neither, and both shares stay listed from EMA's lines of the codes billed."""
    _two_paid_as_one(w)
    cigna_answer(w, "99212")
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load(ema_claim(8) + [charge(F.link_no(8), cpt="99214", amount=200, **kk),
                           pay(F.link_no(8), F.check_no(108), 100, cpt="99214", posted=D(2026, 4, 3), **kk),
                           adj(F.link_no(8), "CO-45", 60, cpt="99214", posted=D(2026, 4, 3), contractual=True, **kk),
                           late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    got = sorted((x[4], x[6]) for x in w.snb())
    assert got == [(3000, F.link_no(8)), (4000, F.link_no(8))], w.snb()
    assert sorted(f["original_procedure_code"] for f in w.items("signal = 'SECONDARY_NOT_BILLED'")) == ["99213", "99214"]


def test_SB13_emas_one_line_of_a_code_two_recoded_services_were_paid_as_is_neither_ones(w):
    """EMA's claim 8 holds one line, of the code Blue Cross paid both services as (99212): which service's it is cannot be
    told, so neither reads it (one EMA line is never two shares). Nothing is listed."""
    _two_paid_as_one(w)
    w.load(ema_claim(8, cpt="99212") + [late(D(2026, 5, 8))], [ar(8, cpt="99212")])
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB13_emas_line_of_the_code_paid_is_never_read_for_a_service_the_first_payer_answered_under_that_code(w):
    """Bill 8 holds a 99213 Blue Cross paid as a 99212, and a 99212 billed as such that Blue Cross paid in full. EMA holds
    the 99212 only (no line of the 99213): that line is the 99212's, never read for the 99213's share. Nothing is listed
    from it."""
    lines = [(S, "99212", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000, "original_procedure_code": "99213"}),
             (S, "99212", 100, 80, [("CO", "45", 20)], {"allowed_cents": 8000})]
    first_payer(w, 8, lines=lines)
    w.load(ema_claim(8, cpt="99212", amount=100, paid=80, co45=20) + [late(D(2026, 5, 8))], [ar(8, cpt="99212", current=0)])
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


def test_SB13_the_patients_payment_on_emas_line_of_the_code_paid_closes_a_billed_recoded_line_dated_by_that_line(w):
    """EMA's charge holds the code paid; the share was listed and a person billed Cigna. The patient then paid the $30 on
    the claim (EMA posted it on its line of the code paid): the item closes as paid by the patient, its proof dated by
    that line's newest posting (May 20)."""
    recoded(w)
    kk = dict(primary=P["bcbs"], secondary=SEC)
    w.load(ema_claim(8, cpt="99212") + [late(D(2026, 5, 8))], [ar(8, cpt="99212")])
    w.run("2026-05-10")
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    w.load([patient_paid(8, 3000, on_link=True, cpt="99212", posted=D(2026, 5, 20), **kk), late(D(2026, 5, 22))])
    w.run("2026-05-25")
    f = w.items("finding_id = ?", fid)[0]
    pl = json.loads(f["evidence"])["paid_later"]
    assert (f["status"], pl["how"], pl["payment_date"]) == ("resolved", "settled by the patient", "2026-05-20"), (f["status"], pl)


def test_SB13_a_billed_recoded_line_the_first_payer_took_back_reads_the_second_payers_answer_on_emas_line_of_the_code_paid(w):
    """EMA's charge holds the code paid; a person billed Cigna for the share. Blue Cross then took its payment back (status
    22), so no line of the service is the rule's candidate any more, and Cigna answered on EMA's line without paying
    (CO-96). The person's item is still read on EMA's line of the code paid, the code billed finding none: it stays
    listed with Cigna's answer to work."""
    recoded(w)
    kk = dict(patient=2, primary=P["bcbs"], secondary=SEC)
    w.load(ema_claim(8, cpt="99212") + [late(D(2026, 5, 8))], [ar(8, cpt="99212")])
    w.run("2026-05-10")
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    remit(w.s, trace=F.check_no(400), paid_on="2026-05-12", status="22",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, "99212", -150, -90, [("CO", "45", -30), ("PR", "2", -30)],
                              {"allowed_cents": -12000, "original_procedure_code": "99213"})]}])
    w.load([adj(F.link_no(8), "CO-96", 30, cpt="99212", posted=D(2026, 5, 20), payer=SEC, **kk), late(D(2026, 5, 22))])
    w.run("2026-05-25")
    f = w.items("finding_id = ?", fid)[0]
    ans = json.loads(f["evidence"]).get("second_answer") or {}
    assert (f["status"], int(f["stale"] or 0), ans.get("paid_cents")) == ("appealed", 0, 0) and "CO-96" in (ans.get("codes") or []), \
        (f["status"], f["stale"], ans)


def test_SB13_another_payers_line_naming_both_codes_answers_the_recoded_line_beside_a_service_of_the_code_paid(w):
    """Bill 8 holds a 99213 Blue Cross paid as a 99212, and a 99212 billed as such that Blue Cross paid in full. Cigna then
    paid as if primary (status 1), its line naming the 99212 it paid with the 99213 billed beside it (SVC06): that is its
    answer to the 99213, by the code billed, whatever the 99212 beside it. Nothing is listed."""
    lines = [(S, "99212", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000, "original_procedure_code": "99213"}),
             (S, "99212", 100, 80, [("CO", "45", 20)], {"allowed_cents": 8000})]
    first_payer(w, 8, lines=lines)
    cigna_answer(w, "99212", "99213", status="1")
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load(ema_claim(8) + [charge(F.link_no(8), cpt="99212", amount=100, **kk),
                           pay(F.link_no(8), F.check_no(108), 80, cpt="99212", posted=D(2026, 4, 3), **kk),
                           adj(F.link_no(8), "CO-45", 20, cpt="99212", posted=D(2026, 4, 3), contractual=True, **kk),
                           late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    assert w.snb() == [], w.snb()


# ================================================================================ other finding 7: every share left out is counted
def _left_out(w, case):
    """One share the rule leaves out, for `case`: (the counter that holds it in meta ema:wiring, the cents it counts: the
    share the first payer left, less what EMA shows the patient paid; the share where EMA's line is not on file)."""
    today, kk = "2026-05-10", dict(patient=2, secondary=SEC, primary=P["bcbs"])
    if case == "no_ema_line":
        first_payer(w, 8)                       # EMA holds no claim of bill 8, and Blue Cross crossed nothing over
        w.load(ema_claim(9, check="PAPER-9", second=None) + [late(D(2026, 5, 8))], [ar(9, second=None)])
        got = ("snb_no_ema_line", 3000)
    elif case == "no_second_payer":
        first_payer(w, 8)
        w.load(ema_claim(8, second=None) + [late(D(2026, 5, 8))], [ar(8, second=None)])
        got = ("snb_no_second_payer", 3000)
    elif case == "other_paid_ema":
        first_payer(w, 8)                       # Cigna paid its $30 on a paper check EMA posted on the line
        w.load(ema_claim(8) + [pay(F.link_no(8), "PAPER-S8", 30, posted=D(2026, 4, 20), payer=SEC, **kk), late(D(2026, 5, 8))],
               [ar(8, current=0)])
        got = ("snb_other_paid_ema", 3000)
    elif case == "answered_ema":
        first_payer(w, 8)                       # Cigna answered without paying (CO-27, coverage ended), posted in EMA
        w.load(ema_claim(8) + [adj(F.link_no(8), "CO-27", 30, posted=D(2026, 4, 20), payer=SEC, **kk), late(D(2026, 5, 8))],
               [ar(8, current=0)])
        got = ("snb_second_answered_ema", 3000)
    elif case in ("answered_835_as_second", "answered_835_paid_as_primary", "answered_835_nothing_after"):
        first_payer(w, 8)
        if case == "answered_835_as_second":    # Cigna's own 835 answers as second payer (status 2)
            second_paid(w, 8, 30, on="2026-04-20")
        elif case == "answered_835_paid_as_primary":
            second_paid(w, 8, 30, on="2026-04-20", status="1")      # Cigna paid the $30 as if primary: its payment stands
        else:                                   # Cigna answered as if primary after Blue Cross, paying $0 (its deductible)
            remit(w.s, trace=F.check_no(208), paid_on="2026-04-20", payer="CIGNA TEST",
                  claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, [("PR", "1", 30)])]}])
        w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
        got = ("snb_second_answered_835", 3000)
    elif case == "self_pay":
        first_payer(w, 8)
        w.load(ema_claim(8, second="SELF PAY") + [late(D(2026, 5, 8))], [ar(8, second="SELF PAY")])
        got = ("snb_self_pay", 3000)
    elif case == "same_payer":
        first_payer(w, 8)                       # EMA's second payer is Blue Cross's own group
        w.load(ema_claim(8, second=P["bcbs"]) + [late(D(2026, 5, 8))], [ar(8, second=P["bcbs"])])
        got = ("snb_same_payer", 3000)
    elif case == "patient_paid":
        first_payer(w, 8)                       # the patient paid $29.50 of the $30: 50 cents left, nothing to bill
        w.load(ema_claim(8) + [patient_paid(8, 2950, primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 8))], [ar(8, current=0.5)])
        got = ("snb_patient_paid", 50)
    elif case == "share_offset":
        # Blue Cross paid all it allowed, $120: the $30 coinsurance PR-2 put on the patient is set off again by PR-187 (the
        # patient's spending account paid it through the payer)
        first_payer(w, 8, lines=[(S, "99213", 150, 120, [("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -30)], {"allowed_cents": 12000})])
        w.load(ema_claim(8, paid=120) + [late(D(2026, 5, 8))], [ar(8, current=0)])
        got = ("snb_share_offset", 3000)
    elif case == "g2211":
        # the owner's G2211 question (SB8): its $3 share is never this rule's; the 99213's $30 is listed
        lines = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
                 (S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})]
        first_payer(w, 8, lines=lines)
        w.load(ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15) + [late(D(2026, 5, 8))], [ar(8, current=33)])
        got = ("snb_g2211_99024", 300)
    elif case == "g2211_answered_again":
        # Blue Cross answered the G2211 again on Apr 15 and left $2 of it: one share, the newest answer's
        lines = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
                 (S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})]
        first_payer(w, 8, lines=lines)
        first_payer(w, 8, paid_on="2026-04-15", trace=F.check_no(308),
                    lines=[(S, "G2211", 30, 13, [("CO", "45", 15), ("PR", "2", 2)], {"allowed_cents": 1500})])
        w.load(ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15) + [late(D(2026, 5, 8))], [ar(8, current=33)])
        got = ("snb_g2211_99024", 200)
    elif case == "crossover_wait":
        # Medicare crossed the claim over to the supplement 24 days ago: its usual time (45 days) has not passed
        medicare_crossed(w, 10, paid_on="2026-05-01")
        w.load(ema_medicare(10, posted=D(2026, 5, 3)) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
        today, got = "2026-05-25", ("snb_crossover_wait", 1800)
    elif case == "crossover_not_covered":
        # a 2024 crossover whose EMA line is not on file, before the dates of service EMA's Production report reaches
        medicare_crossed(w, 12, svc="2024-06-03", paid_on="2024-07-01",
                         lines=[("2024-06-03", "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
        w.load(ema_claim(8, check="PAPER-8", second=None) + [late(D(2026, 5, 8))], [ar(8, second=None)])
        today, got = "2024-09-01", ("snb_crossover_not_covered", 1800)
    else:
        raise AssertionError(case)
    w.run(today)
    return got


LEFT_OUT = ("no_ema_line", "no_second_payer", "other_paid_ema", "answered_ema", "answered_835_as_second", "answered_835_paid_as_primary",
            "answered_835_nothing_after", "self_pay", "same_payer", "patient_paid", "share_offset", "g2211", "g2211_answered_again",
            "crossover_wait", "crossover_not_covered")
COUNTERS = ("snb_no_ema_line", "snb_no_second_payer", "snb_other_paid_ema", "snb_second_answered_ema", "snb_second_answered_835",
            "snb_self_pay", "snb_same_payer", "snb_second_unknown", "snb_patient_paid", "snb_share_offset", "snb_g2211_99024",
            "snb_crossover_wait", "snb_crossover_not_covered")


@pytest.mark.parametrize("case", LEFT_OUT)
def test_finding7_every_share_the_rule_leaves_out_is_counted_with_its_cents(w, case):
    """Other finding 7: the rule's docstring promises that every line it leaves out is counted (meta ema:wiring), and the
    runs of the diagnosis showed no counter for most of them: no EMA line and no carrier named, no second payer on file,
    another payer's payment in EMA, self pay, the first payer's own group, the patient paid, the share set off by PR-187,
    a G2211 or 99024, a crossover inside its 45 days; another payer's payment on an 835 counted nothing either, and no
    reason counted its dollars. Each is counted under its reason, once, with the share it leaves out ({reason}_cents),
    under no other reason, and no item of the rule is made for it."""
    counter, cents = _left_out(w, case)
    got = w.wiring()
    assert (got.get(counter), got.get(counter + "_cents")) == (1, cents), got
    assert not {k: v for k, v in got.items() if v and k.split("_cents")[0] in COUNTERS and k.split("_cents")[0] != counter}, got
    if not case.startswith("g2211"):
        assert w.snb() == [], w.snb()
    else:
        assert [(x[4], x[5]) for x in w.snb()] == [(3000, "99213")], w.snb()


def test_finding7_a_listed_share_is_counted_under_no_reason_left_out(w):
    """The control: a share the rule lists is counted as listed (SECONDARY_NOT_BILLED), under none of the reasons a share is
    left out; nor is a G2211 Blue Cross paid in full (no share of it is left out)."""
    lines = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
             (S, "G2211", 30, 15, [("CO", "45", 15)], {"allowed_cents": 1500})]
    first_payer(w, 8, lines=lines)
    w.load(ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=15, co45=15) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    got = w.wiring()
    assert [x[:5] for x in w.snb()] == [("work_now", "open", "open", 0, 3000)], w.snb()
    assert not {k: v for k, v in got.items() if v and k.split("_cents")[0] in COUNTERS}, got


def test_finding7_a_share_listed_after_an_earlier_answer_the_account_paid_is_counted_under_no_reason(w):
    """Blue Cross's first answer set the coinsurance off with PR-187 (the patient's spending account paid it); its new answer
    of Apr 15 leaves the $30 coinsurance with no offset. The service's share is listed from the new answer, and nothing of
    it is counted as left out (the earlier answer's offset is not the service's last word)."""
    first_payer(w, 8, lines=[(S, "99213", 150, 120, [("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -30)], {"allowed_cents": 12000})])
    first_payer(w, 8, paid_on="2026-04-15", trace=F.check_no(308))
    w.load(ema_claim(8) + [late(D(2026, 5, 18))], [ar(8)])
    w.run("2026-05-20")
    assert [x[:5] for x in w.snb()] == [("work_now", "open", "open", 0, 3000)], w.snb()
    assert not {k: v for k, v in w.wiring().items() if v and k.split("_cents")[0] in COUNTERS}, w.wiring()


# ================================================================================ SB18: the first payer's group under another name
def test_SB18_the_first_payers_group_paying_the_line_again_under_another_name_is_no_second_payers_answer(w):
    """Blue Cross answered the 99213 twice, under two payer names of its group ('BLUE CROSS TEST' on Apr 1 and 'ANTHEM BLUE
    CROSS TEST' on Apr 10, $90 each: a payment made twice); EMA posted one. The rule read the other name's payment, which
    stands, as another payer's answer, and the $30 share Cigna owes was on no list. A payment of the first payer's own
    group is never the second payer's answer: the share is listed, and the audit holds it."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-10", payer="ANTHEM BLUE CROSS TEST", trace=F.check_no(408))
    assert sc._group_kind("ANTHEM BLUE CROSS TEST")[0] == sc._group_kind("BLUE CROSS TEST")[0]
    w.load(ema_claim(8) + [late(D(2026, 5, 18))], [ar(8)])
    w.run("2026-05-20")
    assert [x[:5] for x in w.snb()] == [("work_now", "open", "open", 0, 3000)], w.snb()
    assert not w.wiring().get("snb_second_answered_835"), w.wiring()
    got = w.audit("2026-05-20")
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", 3000)], got


def test_SB18_another_payer_groups_payment_still_answers_the_line(w):
    """The control: Testcare, another payer group, paid the 99213 as primary on Apr 10 (its payment stands): that is an
    answer from another payer, and nothing is listed; the share is counted as answered."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-10", payer="TESTCARE HEALTH", trace=F.check_no(408))
    w.load(ema_claim(8) + [late(D(2026, 5, 18))], [ar(8)])
    w.run("2026-05-20")
    assert w.snb() == [], w.snb()
    assert (w.wiring().get("snb_second_answered_835"), w.wiring().get("snb_second_answered_835_cents")) == (1, 3000), w.wiring()


def test_SB18_a_second_policy_with_the_first_payers_own_company_is_left_as_it_was(w):
    """A true second policy with the same company (EMA names Blue Cross's group as the second payer too) is a sample question,
    left as it was: the rule lists nothing for it, and counts it (snb_same_payer)."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-10", payer="ANTHEM BLUE CROSS TEST", trace=F.check_no(408))
    w.load(ema_claim(8, second=P["bcbs"]) + [late(D(2026, 5, 18))], [ar(8, second=P["bcbs"])])
    w.run("2026-05-20")
    assert w.snb() == [], w.snb()
    assert (w.wiring().get("snb_same_payer"), w.wiring().get("snb_same_payer_cents")) == (1, 3000), w.wiring()


# ------------------------------------------------------------------------------------------------- who is asked about a share
@pytest.mark.parametrize("today,state", [("2026-08-20", "waiting"), ("2026-09-20", "work_now")], ids=["before the follow-up day", "after it"])
def test_a_call_on_the_claim_is_followed_up_with_the_payer_that_owes_the_share(w, today, state):
    """1 Jan 2027: Medicare had paid its part, a supplement owed the coinsurance, and EMA's claim action said that the claim was in process. The page said to
    ask Medicare what came of the call."""
    from remitwatch import story
    medicare_crossed(w, 8)
    w.load(ema_medicare(8, action="Claim In Process") + [late(D(2026, 7, 8))])
    if state == "work_now":
        w.load([late(D(2026, 9, 18))])          # (a newer report, past the day the call's answer was due)
    w.run(today)
    (f,) = w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")
    assert f["work_state"] == state, (f["work_state"], f["state_rule"], f["state_basis"])
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        got = story.explain(w.conn, f["finding_id"], today=today)["next_step"]
    finally:
        w.conn.row_factory = was
    lead, steps = got["action"], " ".join(got["steps"])
    assert "TEST MEDIGAP LIFE" in lead and "MEDICARE TEST REGION's portal" not in steps and "sk MEDICARE" not in lead + steps, got
    assert "what MEDICARE TEST REGION does" not in lead, lead
    if state == "work_now":
        assert "EMA shows a call or portal check on the claim" in lead and "read the claim's notes" in lead, lead
        assert "$18.00" in lead and not lead.startswith("EMA"), lead
    assert "the payer's claim number" not in steps, steps
