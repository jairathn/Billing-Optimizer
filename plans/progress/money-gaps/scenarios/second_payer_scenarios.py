"""
Scratch diagnosis (never committed): the ways a second payer's share and a crossover's open balance land on no list in the
weekly self-audit (selfcheck._cov_secondary, categories secondary_not_billed and open_balance_in_window), each verified on
invented data with the real analysis: EMA's reports read through the real readers and the posting ledger, the Detector
run as the cycle runs it (so every item, its work_state and its state_rule come from the code), then the self-audit.

Each test names the mechanism it checks (SB1..SB21, OB1..OB8 of the reader's map) and asserts what the run showed at the
branch head 0c2e56d2. Invented data only (tests/ema_fixtures.py, the builders of tests/test_ema_wiring.py).
"""
from __future__ import annotations

import datetime as dt
import json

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
NEXT = ("secondary_not_billed", "open_balance_in_window")
SEC = "CIGNA TEST PLAN"             # a commercial second payer with a 90-day limit (codes: Cigna, no 'cob')
_N = iter(range(1, 10_000))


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
    """One store of one kind with its ledger: the server's file store, or the compact in-memory store a serverless run
    works on (EMA's reports read in full)."""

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
        if ar_rows is not None:
            p = F.write(str(self.tmp / f"ar{next(_N)}.xlsx"), F.ar_xlsx(ar_rows))
            r = er.ingest_file(self.s, p, via="test", log=Log())
            assert r["status"] == "current", r
        if rows:
            p = F.write(str(self.tmp / f"prod{next(_N)}.csv"), F.production_csv(rows))
            r = er.ingest_file(self.s, p, via="test", ledger=self.lg, log=Log())
            assert r["status"] == "current", r
        el.refresh(self.s, self.lg, parts="AB", log=Log())

    def run(self, today):
        det = Detector(self.s, run_id=f"r{next(_N)}", today=today)
        det.run()
        assert det.ema_errors == [], det.ema_errors
        return det

    def items(self, where="1=1", *args):
        self.conn.row_factory = None
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(findings)")]
        return [dict(zip(cols, r)) for r in self.conn.execute(f"SELECT * FROM findings WHERE {where} ORDER BY finding_id", args)]

    def snb(self):
        return [(f["work_state"], f["state_rule"], f["status"], int(f["stale"] or 0), f["shortfall_cents"], f["appeal_deadline"],
                 f["legal_deadline"]) for f in self.items("signal = 'SECONDARY_NOT_BILLED'")]

    def audit(self, today):
        """The self-audit, and its lines of the two next-payer kinds: {list: [(key without bill, category, reason, cents,
        held as: (work_state, state_rule) of the line's item or 'no_item')]}, and the summary."""
        summ = sc.self_audit(self.conn, today=today, force=True)
        out = {}
        for lst in ("gap", "listed", "held", "past_window"):
            got = []
            for x in sc.audit_lists(self.conn, lst, limit=10_000):
                if x["category"] not in NEXT:
                    continue
                how = "no_item"
                if x["finding_id"]:
                    r = self.conn.execute("SELECT work_state, state_rule, signal FROM findings WHERE finding_id = ?",
                                          (x["finding_id"],)).fetchone()
                    how = tuple(r) if r else "gone"
                got.append((x["key"].split("|", 1)[1], x["category"], x["reason"], int(x["cents"]), how))
            out[lst] = sorted(got)
        return out, summ

    def close(self):
        self.s.close()
        self.lg.close()


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch):
    got = W(request.param, tmp_path, monkeypatch)
    yield got
    got.close()


@pytest.fixture
def wf(tmp_path, monkeypatch):
    got = W("file", tmp_path, monkeypatch)
    yield got
    got.close()


def first_payer(w, n, *, paid_on="2026-04-01", status="1", crossover=None, payer="BLUE CROSS TEST", lines=None, svc=S,
                trace=None):
    """The first payer's 835: by default $90 paid of a $150 99213, CO-45 $30 and the patient's $30 coinsurance (PR-2)."""
    lines = lines or [(svc, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]
    return remit(w.s, trace=trace or F.check_no(100 + n), paid_on=paid_on, payer=payer, status=status,
                 claims=[{"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA", "crossover": crossover, "lines": lines}])


def ema_claim(n, *, second=SEC, posted=D(2026, 4, 3), paid=90, co45=30, svc=SVC, cpt="99213", amount=150, patient=2,
              primary=P["bcbs"], payer=P["bcbs"], check=None, **kw):
    """EMA's claim n: the charge, the first payer's payment and its CO-45 write-down, with `second` on file."""
    kk = dict(patient=patient, secondary=second, primary=primary, **kw)
    rows = [charge(F.link_no(n), cpt=cpt, amount=amount, svc=svc, **kk)]
    if paid is not None:
        rows.append(pay(F.link_no(n), check or F.check_no(100 + n), paid, cpt=cpt, svc=svc, posted=posted, payer=payer, **kk))
    if co45:
        rows.append(adj(F.link_no(n), "CO-45", co45, cpt=cpt, svc=svc, posted=posted, contractual=True, payer=payer, **kk))
    return rows


def ar(n, *, second=SEC, current=30, svc=SVC, primary=P["bcbs"], patient=2, aging=D(2026, 4, 3), **kw):
    return F.ar_row(claim=F.claim_id(n), link=F.link_no(n), status=kw.pop("status", "Payment Pending"), current=current,
                    aging=aging, svc=svc, patient=patient, primary=primary, secondary=second, **kw)


def late(day):
    """A later posting on another EMA claim (another patient, a 2024 visit the audit never reads): it carries Production's
    as_of up to `day`."""
    return charge(F.link_no(999), cpt="99212", patient=3, svc=D(2024, 12, 2), posted=day, status="Payment Pending")


# =========================================================================================== control: the base listed
def test_control_a_second_payer_never_billed_is_listed_and_the_audit_agrees(w):
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    got, summ = w.audit("2026-05-10")
    print(w.snb(), got)
    assert len(w.snb()) == 1


def holding(summ):
    """The summary's gaps by holding: {held_as: (lines, cents)} over every kind of money (the scenarios hold one gap)."""
    return {h["held_as"]: (h["n"], h["cents"]) for h in summ["gaps_by_holding"]}


def wiring(w):
    r = w.conn.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()
    got = json.loads(r[0]) if r else {}
    return {k: v for k, v in (got.get("counts") or {}).items() if str(k).startswith(("snb_", "SECONDARY"))}


# =========================================================================================== SB1: C22, the second payer's day
def test_SB1_c22_the_audit_counts_the_second_payers_day_from_emas_posting_detection_from_the_date_of_service(w):
    """CIGNA's 90-day rule has no 'cob': detection's last day is DOS + 90 (2026-05-31, C22), the audit's EMA's posting
    of the first payer's payment + 90 (2026-07-02). Between them the line is a gap: held as expired, then (30 days past
    detection's limit) retired with no item."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 6, 12))], [ar(8)])
    w.run("2026-06-15")
    assert w.snb() == [("expired", "expired", "open", 0, 3000, "2026-05-31", None)], w.snb()
    got, summ = w.audit("2026-06-15")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, ("expired", "expired", "SECONDARY_NOT_BILLED"))], got
    assert got["listed"] == [] and got["past_window"] == []
    gap_row = [x for x in sc.audit_lists(w.conn, "gap") if x["category"] == "secondary_not_billed"][0]
    assert gap_row["deadline"] == "2026-07-02"         # EMA's posting (Apr 3) + 90, not the 835's Apr 1
    assert holding(summ) == {"expired": (1, 3000)}, summ["gaps_by_holding"]


def test_SB1_after_detections_grace_the_line_is_retired_and_is_a_gap_with_no_item(w):
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")                                 # listed while in its window
    assert [x[0] for x in w.snb()] == ["work_now"]
    w.load([late(D(2026, 6, 28))])
    det = w.run("2026-07-01")                           # 2026-05-31 < 2026-07-01 - 30: retired, the unworked item dropped
    assert w.snb() == [], w.snb()
    assert det.ema_counts["snb_past_limit"] == 1 and det.ema_counts["snb_past_limit_cents"] == 3000
    got, summ = w.audit("2026-07-01")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got
    assert holding(summ) == {"no_item": (1, 3000)}, summ["gaps_by_holding"]


def test_SB1_a_later_ema_posting_moves_the_audits_day_later_still(wf):
    """EMA posted the first payer's payment 19 days after its 835: the audit's day moves with the posting."""
    first_payer(wf, 8)
    wf.load(ema_claim(8, posted=D(2026, 4, 20)) + [late(D(2026, 7, 12))], [ar(8, aging=D(2026, 4, 20))])
    wf.run("2026-07-15")
    got, _ = wf.audit("2026-07-15")
    row = [x for x in sc.audit_lists(wf.conn, "gap") if x["category"] == "secondary_not_billed"]
    assert [x["deadline"] for x in row] == ["2026-07-19"], row       # 2026-04-20 + 90
    assert got["gap"][0][4] == "no_item"                              # detection retired it at 2026-07-01


def test_SB1_fix_sketch_second_limit_in_the_audit_puts_the_line_past_its_window(wf, monkeypatch):
    """The proposed audit fix (stakes.second_limit on codes.second_claim_window's result): the line is counted past its
    window, never a gap, and the in-window control is unchanged."""
    from remitwatch import codes, stakes

    def fixed(conn, second, svc, first_paid, first_group):
        sgrp, skind = er.payer_group_of(conn, second)
        rule = codes.filing_rule(sgrp, skind, payer_name=second)
        safe, last, how = codes.second_claim_window(rule, svc, str(first_paid or "")[:10] or None, first_payer=first_group)
        safe, last, how = stakes.second_limit(rule, safe, last, how)
        return last or safe
    monkeypatch.setattr(sc, "_second_end", fixed)
    first_payer(wf, 8)
    wf.load(ema_claim(8) + [late(D(2026, 6, 12))], [ar(8)])
    wf.run("2026-06-15")
    got, summ = wf.audit("2026-06-15")
    assert got["gap"] == [] and got["past_window"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000,
                                                        ("expired", "expired", "SECONDARY_NOT_BILLED"))], got


def test_SB1_a_cob_remit_payer_keeps_its_remittance_day_on_both_sides_but_the_audit_dates_it_by_emas_posting(wf):
    """Ambetter (cob 'remit', 90 days, its own limit 180 days from the first payer's remittance): detection counts from
    the 835's day (Apr 1: last day Sep 28), the audit from EMA's posting (Apr 20: Oct 17). The band is the posting lag."""
    first_payer(wf, 8)
    wf.load(ema_claim(8, second="AMBETTER TEST PLAN", posted=D(2026, 4, 20)) + [late(D(2026, 10, 8))],
            [ar(8, second="AMBETTER TEST PLAN", aging=D(2026, 4, 20))])
    wf.run("2026-10-10")
    assert wf.snb() == [("expired", "expired", "open", 0, 3000, "2026-06-30", "2026-09-28")], wf.snb()
    got, _ = wf.audit("2026-10-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, ("expired", "expired", "SECONDARY_NOT_BILLED"))], got
    assert [x["deadline"] for x in sc.audit_lists(wf.conn, "gap") if x["category"] in NEXT] == ["2026-10-17"]


# =========================================================================================== SB2 / OB2: the second payer's $0 answer
def other_items(w, n=8, code="99213"):
    """The items other than SECONDARY_NOT_BILLED on bill n's service: (signal, work_state, state_rule, payer)."""
    return [(f["signal"], f["work_state"], f["state_rule"], f["payer_group"]) for f in w.items(
        "patient_control_number LIKE ? AND procedure_code = ? AND signal <> 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0",
        F.bill_id(n) + "%", code)]


@pytest.mark.parametrize("status,adjs", [("4", [("CO", "27", 30)]), ("1", [("PR", "1", 30)]), ("23", [("OA", "23", 30)]),
                                         ("22", [("CO", "27", 30)])])
def test_SB2_the_second_payers_zero_answer_in_a_status_the_audit_ignores(w, status, adjs):
    """The second payer's own 835 answered the share with $0 (status 4, 1, 19, 23 or 22) after the first payer paid;
    EMA posted nothing of it. Detection: answered (snb_second_answered_835), no item. The audit: a gap."""
    first_payer(w, 8)
    remit(w.s, trace=F.check_no(208), paid_on="2026-04-15", payer="CIGNA TEST", status=status,
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, adjs)]}])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    det = w.run("2026-05-10")
    assert w.snb() == [] and det.ema_counts["snb_second_answered_835"] == 1
    assert other_items(w) == [], other_items(w)        # no item for the second payer's denial either (DN7)
    got, summ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got
    assert holding(summ) == {"no_item": (1, 3000)}
    # every kind's lines on the service: the second payer's $0 denial is counted under no other kind (DN7)
    every = sorted((x["list"] if "list" in x else lst, x["category"], x["reason"], int(x["cents"]))
                   for lst in ("gap", "listed", "held", "past_window") for x in sc.audit_lists(w.conn, lst, limit=10_000)
                   if x["key"].endswith("|99213"))
    print("SB2 every", status, every)
    assert [e[1] for e in every] == ["secondary_not_billed"], every


def test_SB2_a_second_payers_status_19_makes_the_audit_read_the_line_as_a_crossover_and_a_denial_item_holds_it(w):
    """The second payer's own $0 answer with status 19 (CO-22): the audit reads any status 19 on the service as a
    crossover (waits 45 days, then open_balance_in_window); detection raises DENIED_OTHER for that payer, which holds the
    line (any listed item on the service holds a next payer's line)."""
    first_payer(w, 8)
    remit(w.s, trace=F.check_no(208), paid_on="2026-04-15", payer="CIGNA TEST", status="19",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, [("CO", "22", 30)])]}])
    w.load(ema_claim(8) + [late(D(2026, 5, 18))], [ar(8)])
    det = w.run("2026-05-20")
    assert w.snb() == [] and det.ema_counts["snb_second_answered_835"] == 1
    assert other_items(w) == [("DENIED_OTHER", "work_now", "open", "Cigna")], other_items(w)
    got, summ = w.audit("2026-05-10")
    assert got == {"gap": [], "listed": [], "held": [], "past_window": []}, got          # under 45 days: skipped
    got, summ = w.audit("2026-05-20")
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 3000)]
    assert got["listed"][0][4][2] == "DENIED_OTHER", got


MED835 = "MEDICARE TEST REGION"      # Medicare's 835 payer name: group Medicare (other), as EMA's P["medicare"] reads
SUP = "TEST MEDIGAP LIFE"            # a Medicare supplement carrier (group Medicare Supplement carriers, 1 year)


def medicare_crossed(w, n, *, paid_on="2026-04-01", carrier=SUP, svc=S, status="19", lines=None):
    """Medicare paid $72 of a $150 99213 (CO-45 $60, the patient's $18 coinsurance) and crossed the claim over."""
    lines = lines or [(svc, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
    return first_payer(w, n, paid_on=paid_on, status=status, crossover=carrier, payer=MED835, lines=lines)


def ema_medicare(n, *, second=SUP, posted=D(2026, 4, 3), paid=72, co45=60, **kw):
    return ema_claim(n, second=second, posted=posted, paid=paid, co45=co45, primary=P["medicare"], payer=P["medicare"], **kw)


@pytest.mark.parametrize("status,adjs", [("4", [("CO", "27", 18)]), ("1", [("PR", "1", 18)])])
def test_OB2_the_supplements_zero_answer_after_a_crossover(w, status, adjs):
    medicare_crossed(w, 10)
    remit(w.s, trace=F.check_no(210), paid_on="2026-04-20", payer=SUP, status=status,
          claims=[{"pcn": F.claim_id(10), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, adjs)]}])
    w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    det = w.run("2026-05-25")
    assert w.snb() == [] and det.ema_counts["snb_second_answered_835"] == 1, (w.snb(), wiring(w))
    assert other_items(w, 10) == [], other_items(w, 10)
    got, summ = w.audit("2026-05-25")
    assert got["gap"] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800, "no_item")], got


def test_OB_control_a_crossover_nobody_answered_is_listed_after_45_days(w):
    medicare_crossed(w, 10)
    w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert [x[:2] for x in w.snb()] == [("work_now", "open")], w.snb()
    got, _ = w.audit("2026-05-25")
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800)]


# =========================================================================================== SB3: EMA's payment, no 835
def test_SB3_the_first_payers_payment_is_in_ema_with_no_835_basis_ema(w):
    """No 835 answers the service: EMA posted the first payer's $90 on a paper check and its CO-45. Detection has no
    candidate (it needs the first payer's 835 line); the audit counts EMA's balance (basis 'ema')."""
    w.load(ema_claim(8, check="PAPER-8") + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, summ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got
    assert [x.get("basis") for x in sc.audit_lists(w.conn, "gap")] in ([None], [None]), "basis is not stored"


def test_SB3_without_its_write_down_ema_posted_the_audit_counts_the_write_down_too(wf):
    """EMA posted the paper check's $90 but not its CO-45 $30: EMA's balance is $60, and the audit counts all of it."""
    wf.load(ema_claim(8, check="PAPER-8", co45=0) + [late(D(2026, 5, 8))], [ar(8, current=60)])
    wf.run("2026-05-10")
    assert wf.snb() == []
    got, _ = wf.audit("2026-05-10")
    assert [x[:4] for x in got["gap"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 6000)], got


# =========================================================================================== SB4: CO/OA-209
LINES_209 = [(S, "99213", 150, 90, [("CO", "45", 30), ("OA", "209", 30)], {"allowed_cents": 12000})]


@pytest.mark.parametrize("second", ["AETNA TEST PLAN", "AETNA BETTER HEALTH TEST PLAN", "UHC COMMUNITY PLAN TEST",
                                    "MOLINA HEALTHCARE TEST"])
def test_SB4_money_the_payer_put_on_209_with_emas_balance_written_off(wf, second):
    """The first payer paid $90 and put $30 on OA-209 (the patient cannot be billed; a next payer may be). EMA wrote the $30
    off. No rule of detection lists 209; the audit counts it (reason 209_to_second_payer), Medicaid brands included."""
    first_payer(wf, 8, lines=LINES_209)
    rows = ema_claim(8, second=second) + [adj(F.link_no(8), "OA-209", 30, posted=D(2026, 4, 3), patient=2, secondary=second,
                                              primary=P["bcbs"])]
    wf.load(rows + [late(D(2026, 5, 8))], [ar(8, second=second, current=0)])
    wf.run("2026-05-10")
    assert wf.snb() == [] and other_items(wf) == [], (wf.snb(), other_items(wf))
    got, _ = wf.audit("2026-05-10")
    print(second, er.payer_group_of(wf.conn, second), sc._group_kind(second))
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "209_to_second_payer", 3000, "no_item")], got


def test_SB4_209_on_a_line_ema_still_holds(w):
    first_payer(w, 8, lines=LINES_209)
    w.load(ema_claim(8, second="AETNA TEST PLAN") + [late(D(2026, 5, 8))], [ar(8, second="AETNA TEST PLAN")])
    w.run("2026-05-10")
    assert w.snb() == [] and other_items(w) == []
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


def test_SB4_a_medicaid_second_payer_the_audits_words_name_is_skipped(wf):
    """The control: a second payer whose name the audit's test reads as Medicaid is never counted."""
    first_payer(wf, 8, lines=LINES_209)
    second = "MEDICAID TEST STATE"
    rows = ema_claim(8, second=second) + [adj(F.link_no(8), "OA-209", 30, posted=D(2026, 4, 3), patient=2, secondary=second,
                                              primary=P["bcbs"])]
    wf.load(rows + [late(D(2026, 5, 8))], [ar(8, second=second, current=0)])
    wf.run("2026-05-10")
    got, _ = wf.audit("2026-05-10")
    assert got == {"gap": [], "listed": [], "held": [], "past_window": []}, got


# =========================================================================================== SB5 / OB3: paid on the claim's other line
TWO_LINES = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
             (S, "11102", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]


def test_SB5_the_second_payer_paid_the_whole_claims_share_on_its_other_line(w):
    """The second payer paid $60 (both lines' coinsurance) in one posting on the 11102 line: that line's credit covers the
    99213's $30 and the claim nets to $0. Detection lists the 99213 and the state closes it done (second_payer_paid); the
    audit reads the 99213 line alone and counts it."""
    first_payer(w, 16, lines=TWO_LINES)
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    rows = ema_claim(16) + ema_claim(16, cpt="11102") + [
        pay(F.link_no(16), "PAPER-C16", 60, cpt="11102", posted=D(2026, 4, 20), payer=SEC, **kk)]
    w.load(rows + [late(D(2026, 5, 8))], [ar(16, current=0)])
    w.run("2026-05-10")
    snb = [(f["procedure_code"], f["work_state"], f["state_rule"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert snb == [("99213", "done", "second_payer_paid")], snb
    got, summ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, ("done", "second_payer_paid", "SECONDARY_NOT_BILLED"))], got
    assert holding(summ) == {"done": (1, 3000)}


def test_OB3_the_supplements_lump_on_the_claims_other_line_after_a_crossover(w):
    lines = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000}),
             (S, "11102", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
    medicare_crossed(w, 17, lines=lines)
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"])
    rows = ema_medicare(17) + ema_medicare(17, cpt="11102") + [
        pay(F.link_no(17), "PAPER-C17", 36, cpt="11102", posted=D(2026, 4, 20), payer=SUP, **kk)]
    w.load(rows + [late(D(2026, 5, 23))], [ar(17, second=SUP, current=0, primary=P["medicare"])])
    w.run("2026-05-25")
    snb = [(f["procedure_code"], f["work_state"], f["state_rule"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert snb == [("99213", "done", "second_payer_paid")], snb
    got, _ = w.audit("2026-05-25")
    assert got["gap"] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800, ("done", "second_payer_paid", "SECONDARY_NOT_BILLED"))], got


def patient_paid(n, cents, *, on_link=False, cpt="99213", posted=D(2026, 4, 10), patient=2, svc=SVC, **kw):
    """The patient's own payment, posted off the claim (EMA joins it to the one line of the patient, day and code) or on
    the claim's link (a 'Patient' row on the claim: the line's flag 16)."""
    return F.production_row(link=F.link_no(n) if on_link else None, cpt=cpt, pat_paid=cents / 100, patient=patient, svc=svc,
                            posted=posted, payer="Patient", **kw)


# =========================================================================================== SB6: the patient paid the share
def test_SB6_the_patient_paid_the_share_but_ema_never_posted_the_first_payers_write_down(w):
    """EMA posted the first payer's $90 but not its CO-45 $30, and the patient's $30 (joined to the line): EMA's balance is
    the $30 write-down. Detection: owed = PR - patient paid = $0, no item. The audit: min(PR, balance) = $30, a gap."""
    first_payer(w, 8)
    w.load(ema_claim(8, co45=0) + [patient_paid(8, 3000), late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    line = w.conn.execute("SELECT balance, pat_paid_joined, flags FROM ema_lines WHERE link = ?", (F.link_no(8),)).fetchone()
    assert tuple(line) == (3000, 3000, 0), tuple(line)
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


def test_SB6_control_the_patient_paid_part_of_the_share_both_sides_see_the_rest(wf):
    first_payer(wf, 8)
    wf.load(ema_claim(8) + [patient_paid(8, 1000), late(D(2026, 5, 8))], [ar(8, current=20)])
    wf.run("2026-05-10")
    assert [(x[0], x[4]) for x in wf.snb()] == [("work_now", 2000)], wf.snb()
    got, _ = wf.audit("2026-05-10")
    assert got["gap"] == [] and [x[3] for x in got["listed"]] == [2000], got


# =========================================================================================== SB10: EMA's line flagged
def test_SB10_a_patient_row_on_the_claims_link_hides_the_line_from_detection(w):
    """The patient paid $10 of the $30 coinsurance and EMA posted it on the claim's link (a 'Patient' row there: the line's
    flag 16). Detection's EMA join drops flagged lines, so no item; the audit counts the $20 left."""
    first_payer(w, 8)
    # a posting on the claim carries the claim's payers, as every row EMA posts on it does
    w.load(ema_claim(8) + [patient_paid(8, 1000, on_link=True, primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 8))],
           [ar(8, current=20)])
    w.run("2026-05-10")
    line = w.conn.execute("SELECT balance, pat_paid_joined, flags FROM ema_lines WHERE link = ? AND cpt = '99213'",
                          (F.link_no(8),)).fetchone()
    assert tuple(line) == (2000, 1000, 16), tuple(line)
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 2000, "no_item")], got


# =========================================================================================== SB7, SB15, SB16: who the second payer is
@pytest.mark.parametrize("second", ["BLUE CROSS TEST PLAN", "ANTHEM BLUE CROSS TEST"])
def test_SB7_the_second_payer_on_file_is_the_first_payers_own_company(w, second):
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    w.run("2026-05-10")
    assert er.payer_group_of(w.conn, second)[0] == "Anthem / BCBS"
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


@pytest.mark.parametrize("second", ["SELF PAY", "PATIENT RESPONSIBILITY", "CASH"])
def test_SB15_self_pay_or_the_patient_named_as_the_second_payer(w, second):
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    w.run("2026-05-10")
    assert w.snb() == [] and other_items(w) == []
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


def test_SB16_medicaid_by_the_owners_ema_payer_alias_only_detection_reads(w, monkeypatch):
    monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps({"Invented State Plan": "Medicaid KY"}))
    second = "INVENTED STATE PLAN"
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    det = w.run("2026-05-10")
    assert er.payer_group_of(w.conn, second) == ("Medicaid KY", "medicaid")
    assert sc._group_kind(second) == ("Invented State Plan", "other")
    assert w.snb() == [] and det.ema_counts["snb_medicaid_second"] == 1 and det.ema_counts["snb_medicaid_second_cents"] == 3000
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


# =========================================================================================== SB14: PR-187
def test_SB14_the_spending_account_paid_the_share_through_the_first_payer(w):
    """The 835 put $30 coinsurance on the patient and took it off again with PR-187 (paid $120); EMA posted only the plan's
    $90. Detection: the share nets to $0, no item. The audit sums PR 1-3 only: a gap of $30."""
    first_payer(w, 8, lines=[(S, "99213", 150, 120, [("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -30)], {"allowed_cents": 12000})])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, summ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got
    print("all gaps", [(x["key"].split("|", 1)[1], x["category"], x["cents"]) for x in sc.audit_lists(w.conn, "gap")])


# =========================================================================================== SB8 / OB5: G2211
def test_SB8_g2211s_coinsurance_has_no_item_of_its_own(w):
    lines = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
             (S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})]
    first_payer(w, 8, lines=lines)
    w.load(ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15) + [late(D(2026, 5, 8))], [ar(8, current=33)])
    w.run("2026-05-10")
    snb = [(f["procedure_code"], f["work_state"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert snb == [("99213", "work_now")], snb
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|G2211", "secondary_not_billed", "second_payer", 300, "no_item")], got
    assert [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)]


def test_OB5_g2211_after_a_crossover(wf):
    lines = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000}),
             (S, "G2211", 30, 12.8, [("CO", "45", 14), ("PR", "2", 3.2)], {"allowed_cents": 1600})]
    medicare_crossed(wf, 10, lines=lines)
    wf.load(ema_medicare(10) + ema_medicare(10, cpt="G2211", amount=30, paid=12.8, co45=14) + [late(D(2026, 5, 23))],
            [ar(10, second=SUP, current=21.2, primary=P["medicare"])])
    wf.run("2026-05-25")
    snb = [(f["procedure_code"], f["work_state"]) for f in wf.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert snb == [("99213", "work_now")], snb
    got, _ = wf.audit("2026-05-25")
    assert got["gap"] == [("2026-03-02|G2211", "open_balance_in_window", "crossover_no_answer", 320, "no_item")], got


# =========================================================================================== SB13: recoded by the first payer
def test_SB13_a_line_the_first_payer_recoded_keys_detection_to_the_paid_code(w):
    """SVC01 99212 (SVC06 99213): detection keys the candidate by the adjudicated 99212 and EMA holds 99213, so its EMA join
    finds no line and no item is made. The audit keys the 835 by the billed code and counts the share."""
    first_payer(w, 8, lines=[(S, "99212", 150, 70, [("CO", "45", 50), ("PR", "2", 30)],
                              {"allowed_cents": 10000, "original_procedure_code": "99213"})])
    w.load(ema_claim(8, paid=70, co45=50) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    snb = w.items("signal = 'SECONDARY_NOT_BILLED'")
    others = [(f["signal"], f["procedure_code"], f["original_procedure_code"], f["work_state"])
              for f in w.items("patient_control_number LIKE ? AND COALESCE(stale, 0) = 0 AND signal <> 'SECONDARY_NOT_BILLED'",
                               F.bill_id(8) + "%")]
    print("SB13 items", others)
    assert snb == []
    got, _ = w.audit("2026-05-10")
    print("SB13 audit", got)
    assert [x[:4] for x in got["gap"] + got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)], got


def test_SB13_a_persons_decision_on_the_first_payers_downcode_holds_the_second_payers_share(wf):
    """The same recoded line: a person lets the downcode go (dismissed). Its decision now holds the next payer's line too
    ('reason'), though it says nothing about the second payer: the share is on no list and the audit calls it held."""
    first_payer(wf, 8, lines=[(S, "99212", 150, 70, [("CO", "45", 50), ("PR", "2", 30)],
                               {"allowed_cents": 10000, "original_procedure_code": "99213"})])
    wf.load(ema_claim(8, paid=70, co45=50) + [late(D(2026, 5, 8))], [ar(8)])
    wf.run("2026-05-10")
    dc = wf.items("signal = 'DOWNCODE_SVC06'")
    assert len(dc) == 1
    assert actions.apply_status(wf.conn, dc[0]["finding_id"], "dismissed", "Recode accepted", None, "Biller One",
                                at="2026-05-10T15:00:00+00:00")
    wf.conn.commit()
    wf.run("2026-05-11")
    got, summ = wf.audit("2026-05-11")
    assert got["gap"] == [] and [x[:4] for x in got["held"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)], got
    assert got["held"][0][4][2] == "DOWNCODE_SVC06"
    assert wf.items("signal = 'SECONDARY_NOT_BILLED'") == []


# =========================================================================================== SB11, SB12 / OB4: the patient's other EMA claim
def other_claim(n, *, payer=SEC, paid=30, contractual=120, patient=2, dob=None, cpt="99213", posted=D(2026, 4, 20), **kw):
    """EMA claim n for the same date and code: the second payer's own claim, which it paid."""
    pk = dict(patient=patient, primary=payer, **({"dob": dob} if dob else {}), **kw)
    return [charge(F.link_no(n), cpt=cpt, **pk),
            pay(F.link_no(n), f"PAPER-{n}", paid, cpt=cpt, posted=posted, payer=payer, **pk),
            adj(F.link_no(n), "CO-45", contractual, cpt=cpt, posted=posted, contractual=True, payer=payer, **pk)]


def test_SB11_the_second_payer_paid_on_the_patients_other_ema_claim(w):
    first_payer(w, 8)
    w.load(ema_claim(8) + other_claim(18) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    ln = {r[0]: tuple(r[1:]) for r in w.conn.execute("SELECT link, name_key, person, balance FROM ema_lines WHERE link IN (?, ?)",
                                                       (F.link_no(8), F.link_no(18)))}
    assert ln[F.link_no(8)][:2] == ln[F.link_no(18)][:2], ln          # one person (name and birth date)
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


def test_SB12_another_patient_of_the_same_name_paid_by_another_payer_that_day_stops_detection(w):
    """Another person (same name, another birth date) seen the same day for the same code, paid by another payer: detection
    joins the patient's other claims by the keyed name alone, so it reads that payment as this line's second payer and
    makes no item. The audit counts the share, which nobody paid."""
    first_payer(w, 8)
    w.load(ema_claim(8) + other_claim(18, patient=F.PATIENTS[2][0], dob=D(1980, 5, 5)) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    ln = {r[0]: tuple(r[1:]) for r in w.conn.execute("SELECT link, name_key, person FROM ema_lines WHERE link IN (?, ?)",
                                                       (F.link_no(8), F.link_no(18)))}
    assert ln[F.link_no(8)][0] == ln[F.link_no(18)][0] and ln[F.link_no(8)][1] != ln[F.link_no(18)][1], ln
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


def test_SB12_control_another_patient_of_another_name_does_not_stop_detection(wf):
    first_payer(wf, 8)
    wf.load(ema_claim(8) + other_claim(18, patient=3) + [late(D(2026, 5, 8))], [ar(8)])
    wf.run("2026-05-10")
    assert [x[0] for x in wf.snb()] == ["work_now"], wf.snb()


def test_OB4_the_supplement_paid_on_the_patients_other_ema_claim(wf):
    medicare_crossed(wf, 10)
    wf.load(ema_medicare(10) + other_claim(18, payer=SUP, paid=18, contractual=132) + [late(D(2026, 5, 23))],
            [ar(10, second=SUP, current=18, primary=P["medicare"])])
    wf.run("2026-05-25")
    assert wf.snb() == []
    got, _ = wf.audit("2026-05-25")
    assert got["gap"] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800, "no_item")], got


def test_OB4_another_patient_of_the_same_name_paid_by_a_supplement(wf):
    medicare_crossed(wf, 10)
    wf.load(ema_medicare(10) + other_claim(18, payer="AARP MEDICARE SUPPLEMENT TEST", paid=18, contractual=132,
                                           patient=F.PATIENTS[2][0], dob=D(1980, 5, 5)) + [late(D(2026, 5, 23))],
            [ar(10, second=SUP, current=18, primary=P["medicare"])])
    wf.run("2026-05-25")
    assert wf.snb() == []
    got, _ = wf.audit("2026-05-25")
    assert got["gap"] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800, "no_item")], got


# =========================================================================================== SB9 / OB6: the claim map
def test_SB9_a_link_the_map_holds_only_as_a_conflict_natural(w):
    """EMA's claim 8 (the A/R names claim ZZ00T0008C001) carries the first payer's payment on a check whose 835 answered
    bill ZZ00T0028 for the same patient, date and code: the payment's vote names another bill than the A/R, so the map
    keeps link 8 under the A/R's bill as a conflict. Detection's join needs a map row with no conflict for the 835's bill:
    no EMA line, no item. The audit keys EMA's line by the conflicted map row (the A/R's bill) and counts it."""
    remit(w.s, trace=F.check_no(108), paid_on="2026-04-01", payer="BLUE CROSS TEST",
          claims=[{"pcn": F.claim_id(28), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]}])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    m = w.conn.execute("SELECT bill, conflict, method FROM ema_link_map WHERE link = ?", (F.link_no(8),)).fetchone()
    lb = w.conn.execute("SELECT bill FROM ema_lines WHERE link = ?", (F.link_no(8),)).fetchone()
    print("SB9 natural map", tuple(m) if m else None, tuple(lb) if lb else None)
    print("SB9 items", [(f["signal"], f["patient_control_number"], f["work_state"]) for f in w.items("COALESCE(stale,0)=0")])
    got, _ = w.audit("2026-05-10")
    print("SB9 audit", got)
    assert tuple(m) == (F.bill_id(8), 1, "ar") and lb[0] is None
    assert w.items("signal = 'SECONDARY_NOT_BILLED'") == []
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


def test_SB9_a_link_the_map_holds_only_as_a_conflict_on_the_835s_own_bill(w):
    """The reader's case: the 835 answered the A/R's own bill, and the map row for it is a conflict (forced here: the votes
    that make one are another test's). Detection finds no EMA line; the audit keys the line to that bill and counts it."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE link = ?", (F.link_no(8),))
    w.conn.execute("UPDATE ema_lines SET bill = NULL WHERE link = ?", (F.link_no(8),))
    w.conn.execute("DELETE FROM meta WHERE key = 'ema:map_dirty'")
    w.conn.commit()
    w.run("2026-05-10")
    m = w.conn.execute("SELECT bill, conflict FROM ema_link_map WHERE link = ?", (F.link_no(8),)).fetchone()
    assert tuple(m) == (F.bill_id(8), 1)
    assert w.items("signal = 'SECONDARY_NOT_BILLED'") == [], w.snb()
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


# =========================================================================================== SB17 / OB7: the waits
def test_SB17_a_status_1_claim_that_names_a_carrier_waits_45_days_in_detection_30_in_the_audit(w):
    first_payer(w, 8, crossover="TEST SUPPLEMENT CO")
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    assert w.snb() == []                                   # forwarded: 39 days from the 835 (Apr 1) < 45
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got
    w.load([late(D(2026, 5, 15))])
    w.run("2026-05-17")
    assert [x[0] for x in w.snb()] == ["work_now"], w.snb()
    got, _ = w.audit("2026-05-17")
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer")]


def test_OB7_the_45_day_wait_from_emas_posting_when_a_reprocessing_ema_never_posted_is_newer(w):
    medicare_crossed(w, 10)
    first_payer(w, 10, paid_on="2026-05-15", status="22", crossover=SUP, payer=MED835, trace=F.check_no(310),
                lines=[(S, "99213", -150, -72, [("CO", "45", -60), ("PR", "2", -18)], {"allowed_cents": -9000})])
    first_payer(w, 10, paid_on="2026-05-15", status="19", crossover=SUP, payer=MED835, trace=F.check_no(310),
                lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert w.snb() == [], w.snb()                          # 10 days from the newest 835
    got, _ = w.audit("2026-05-25")                         # 52 days from EMA's posting of the first
    assert got["gap"] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800, "no_item")], got
    w.load([late(D(2026, 6, 28))])
    w.run("2026-06-30")
    assert [x[0] for x in w.snb()] == ["work_now"], w.snb()
    got, _ = w.audit("2026-06-30")
    assert got["gap"] == [], got


# =========================================================================================== OB1: C22 on a crossover
def test_OB1_c22_on_a_crossover_the_supplements_year_from_emas_posting_against_the_date_of_service(w):
    svc = "2025-11-10"
    medicare_crossed(w, 10, paid_on="2025-12-01", svc=svc)
    w.load(ema_medicare(10, svc=D(2025, 11, 10), posted=D(2025, 12, 5)) + [late(D(2026, 11, 20))],
           [ar(10, second=SUP, current=18, primary=P["medicare"], svc=D(2025, 11, 10), aging=D(2025, 12, 5))])
    w.run("2026-11-22")
    assert w.snb() == [("expired", "expired", "open", 0, 1800, "2026-11-10", None)], w.snb()
    got, _ = w.audit("2026-11-22")
    assert got["gap"] == [("2025-11-10|99213", "open_balance_in_window", "crossover_no_answer", 1800,
                           ("expired", "expired", "SECONDARY_NOT_BILLED"))], got
    assert [x["deadline"] for x in sc.audit_lists(w.conn, "gap") if x["category"] in NEXT] == ["2026-12-05"]


# =========================================================================================== SB18: the same group under another payer id
def test_SB18_the_first_payers_group_paid_the_line_again_under_another_name(w):
    """The first payer's group answered the service twice under two payer names (a duplicate payment, $90 each); EMA posted
    one. Detection reads the other name's standing payment as another payer's: no item. The audit, by group, counts it."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-10", payer="ANTHEM BLUE CROSS TEST", trace=F.check_no(408))
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    assert sc._group_kind("ANTHEM BLUE CROSS TEST")[0] == sc._group_kind("BLUE CROSS TEST")[0] == "Anthem / BCBS"
    print("SB18 items", [(f["signal"], f["procedure_code"], f["work_state"], f["state_rule"]) for f in w.items("COALESCE(stale,0)=0")])
    assert w.snb() == []
    got, _ = w.audit("2026-05-10")
    print("SB18 audit", got)
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


# =========================================================================================== SB19: the second payer's claim item
def test_SB19_with_the_first_payers_835_the_g2211_is_a_gap_beside_the_listed_99213(w):
    """With the first payer's 835 the second payer's Rejected claim item is closed by it (NEW1); the 99213 has its own
    listed item; the G2211 (no item of its own, SB8) is a gap."""
    lines = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
             (S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})]
    first_payer(w, 8, lines=lines)
    rows = ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15) + [late(D(2026, 5, 8))]
    # the A/R of May 8: the claim's Secondary coverage rows, Rejected (a status at most 14 days old is read)
    a = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), coverage="Secondary", status="Rejected", current=c, aging=D(2026, 5, 8),
                  patient=2, svc=SVC, cpt=cpt, primary=P["bcbs"], secondary=SEC) for cpt, c in (("99213", 30.0), ("G2211", 3.0))]
    w.load(rows, a)
    w.run("2026-05-10")
    made = [(f["signal"], f["procedure_code"], f["work_state"], f["state_rule"]) for f in w.items("COALESCE(stale,0)=0")]
    print("SB19 items", made)
    print("SB19 meta", w.conn.execute("SELECT value FROM meta WHERE key='ema:rejected_answered'").fetchone())
    got, _ = w.audit("2026-05-10")
    print("SB19 audit", got)
    assert [x[:4] for x in got["gap"]] == [("2026-03-02|G2211", "secondary_not_billed", "second_payer", 300)], got


def test_NEW1_the_second_payers_rejected_claim_is_closed_done_by_the_first_payers_own_earlier_payment(w):
    """Found while building SB19: EMA's A/R shows the claim's Secondary coverage Rejected (the claim to the second payer
    never reached it). ema_checks.rejected_claims makes REJECTED_PRE_PAYER for the second payer (Cigna), and the state
    closes it done, 'paid_later_835', on the FIRST payer's payment of Apr 1 (Blue Cross, status 1), which came before the
    second payer's claim was even sent. With EMA's line flagged (no SECONDARY_NOT_BILLED item: SB10), the share is then on
    no list, held as done."""
    first_payer(w, 8)
    rows = ema_claim(8) + [patient_paid(8, 1000, on_link=True, primary=P["bcbs"], secondary=SEC), late(D(2026, 5, 8))]
    a = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), coverage="Secondary", status="Rejected", current=20.0, aging=D(2026, 5, 8),
                  patient=2, svc=SVC, cpt="99213", primary=P["bcbs"], secondary=SEC)]
    w.load(rows, a)
    w.run("2026-05-10")
    rj = w.items("signal = 'REJECTED_PRE_PAYER'")
    assert [(f["payer_group"], f["procedure_code"], f["work_state"], f["state_rule"]) for f in rj] == [("Cigna", "99213", "done", "paid_later_835")], rj
    print("NEW1 basis", rj[0]["state_basis"])
    assert "BLUE CROSS TEST" in (rj[0]["state_basis"] or "") or "Blue Cross" in (rj[0]["state_basis"] or ""), rj[0]["state_basis"]
    assert w.items("signal = 'SECONDARY_NOT_BILLED'") == []
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 2000, ("done", "paid_later_835", "REJECTED_PRE_PAYER"))], got


@pytest.mark.parametrize("status", ["Batched for Printing", "Rejected"])
def test_NEW1_the_same_closure_with_both_lines_flagged(w, status):
    """The same with the claim's two lines (99213 $30, G2211 $3) and EMA's lines flagged (no SECONDARY_NOT_BILLED item):
    the second payer's claim item (NOT_SENT or REJECTED_PRE_PAYER) is closed done by the first payer's 835 payment, so
    the 99213 is a gap held as done and the G2211 a gap with no item."""
    lines = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
             (S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})]
    first_payer(w, 8, lines=lines)
    kk = dict(primary=P["bcbs"], secondary=SEC)
    rows = (ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15) + [late(D(2026, 5, 8))]
            + [patient_paid(8, 0, on_link=True, cpt=c, **kk) for c in ("99213", "G2211")])
    a = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), coverage="Secondary", status=status, current=c, aging=D(2026, 5, 8),
                  patient=2, svc=SVC, cpt=cpt, primary=P["bcbs"], secondary=SEC) for cpt, c in (("99213", 30.0), ("G2211", 3.0))]
    w.load(rows, a)
    w.run("2026-05-10")
    made = [(f["signal"], f["procedure_code"], f["work_state"], f["state_rule"]) for f in w.items("COALESCE(stale,0)=0")]
    sig = "NOT_SENT" if status.startswith("Batched") else "REJECTED_PRE_PAYER"
    assert made == [(sig, "99213", "done", "paid_later_835")], made
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, ("done", "paid_later_835", sig)),
                          ("2026-03-02|G2211", "secondary_not_billed", "second_payer", 300, "no_item")], got


@pytest.mark.parametrize("status", ["Batched for Printing", "Rejected"])
def test_SB19_a_listed_claim_item_for_the_second_payers_claim_holds_only_the_line_it_names(w, status):
    """No 835 (the first payer paid by paper check, as SB3), so nothing closes the second payer's claim item: NOT_SENT or
    REJECTED_PRE_PAYER is listed, names the claim's largest line (99213) and lists both in its evidence. The audit holds
    the 99213 by it; the G2211 of the same claim is a gap with no item."""
    kk = dict(primary=P["bcbs"], secondary=SEC)
    rows = (ema_claim(8, check="PAPER-8") + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15, check="PAPER-8")
            + [late(D(2026, 5, 8))])
    a = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), coverage="Secondary", status=status, current=c, aging=D(2026, 5, 8),
                  patient=2, svc=SVC, cpt=cpt, primary=P["bcbs"], secondary=SEC) for cpt, c in (("99213", 30.0), ("G2211", 3.0))]
    w.load(rows, a)
    w.run("2026-05-10")
    sig = "NOT_SENT" if status.startswith("Batched") else "REJECTED_PRE_PAYER"
    made = w.items("COALESCE(stale,0)=0")
    assert [(f["signal"], f["procedure_code"], f["work_state"]) for f in made] == [(sig, "99213", "work_now")], made
    assert [x[0] for x in json.loads(made[0]["evidence"])["lines"]] == ["99213", "G2211"]
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|G2211", "secondary_not_billed", "second_payer", 300, "no_item")], got
    assert [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)], got


# =========================================================================================== SB20: other automatic closures
def hints(w, n=8):
    """The archive hints detection put on the bill's items: (signal, code, hint's rule, state hint, strength)."""
    out = []
    for f in w.items("patient_control_number LIKE ? AND COALESCE(stale, 0) = 0", F.bill_id(n) + "%"):
        ev = json.loads(f["evidence"]) if f.get("evidence") else {}
        h = ev.get("archive") or ev.get("archive_hint") or {}
        if isinstance(h, list):
            h = h[0] if h else {}
        out.append((f["signal"], f["procedure_code"], h.get("reclass") or h.get("rule"), h.get("state_hint"), h.get("strength")))
    return out


def test_SB20_the_second_payers_payment_under_another_code_on_another_claim_of_the_bill_closes_nothing(w):
    """The reader's scenario: Cigna paid $30 as second payer (status 2) under 99214 on another claim of the bill (C002).
    Detection keys answers by (bill, date, code), and the archive's other_payer_paid_first reads only zero-paid items (an
    item of this kind carries the first payer's payment): the 99213's item stays listed and the audit holds the line.
    REFUTED: nothing closes it."""
    first_payer(w, 8)
    remit(w.s, trace=F.check_no(208), paid_on="2026-04-15", payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8, 2), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, "99214", 150, 30, [("CO", "45", 120)])]}])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    print("SB20a", [(x["work_state"], x["state_rule"], x["paid_cents"], x["category"]) for x in f], hints(w))
    assert [x[:2] for x in w.snb()] == [("work_now", "open")], w.snb()
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)], got


def test_SB20_no_archive_hint_reaches_a_second_payer_item_the_archive_rules_run_before_it_is_made(w):
    """The first payer answered the 99213 twice on two remittances (no reversal), $45 each, each with the patient's $30
    coinsurance: the archive's same_payer_paid_before would read that as 'paid before' on a denial or short payment. But
    the archive rules run at step 9 (hook_archive_rules), before run_more_rules makes this kind's items, so no archive
    hint is ever on one: the item stays listed and the audit holds it. REFUTED for this kind (the archive 'done' path)."""
    lines = [(S, "99213", 150, 45, [("CO", "45", 75), ("PR", "2", 30)], {"allowed_cents": 12000})]
    first_payer(w, 8, lines=lines)
    first_payer(w, 8, lines=lines, paid_on="2026-04-10", trace=F.check_no(408))
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    rows = ema_claim(8, paid=45, co45=75) + [pay(F.link_no(8), F.check_no(408), 45, posted=D(2026, 4, 13), payer=P["bcbs"], **kk),
                                             adj(F.link_no(8), "CO-45", -45, posted=D(2026, 4, 13), contractual=True, payer=P["bcbs"], **kk)]
    w.load(rows + [late(D(2026, 5, 18))], [ar(8, current=30)])
    w.run("2026-05-20")
    line = w.conn.execute("SELECT balance, ins_paid FROM ema_lines WHERE link = ?", (F.link_no(8),)).fetchone()
    assert tuple(line) == (3000, 9000), tuple(line)
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    assert [(x["work_state"], x["state_rule"]) for x in f] == [("work_now", "open")], f
    assert "archive_rule" not in json.loads(f[0]["evidence"]), "an archive hint on the item"
    got, _ = w.audit("2026-05-20")
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)], got


def test_SB20_a_billed_item_closed_paid_on_the_patients_other_ema_claim_is_a_gap_held_as_done(w):
    """A person billed Cigna (Sent); Cigna's payment came on the patient's other EMA claim for the same date and code (EMA
    keeps it apart). Detection's _snb_billed_answer finds it by person and closes the item as Paid, rightly; the audit
    reads only the item's own EMA line, which still shows the $30, and counts a gap held as done (SB11's overcount)."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna, May 10", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    w.conn.commit()
    # EMA's next Production report (it covers the date of service again, so it carries the claim's rows again)
    w.load(ema_claim(8) + other_claim(18, posted=D(2026, 5, 20)) + [late(D(2026, 5, 23))])
    w.run("2026-05-25")
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    print("SB20c", [(x["status"], x["work_state"], x["state_rule"], x["recovered_cents"], x["state_basis"], x["stale"]) for x in f])
    print("SB20c ema", [tuple(r) for r in w.conn.execute("SELECT link, person, name_key, balance, flags, payer_group, secondary_payer FROM ema_lines")])
    print("SB20c pays", [tuple(r) for r in w.conn.execute("SELECT link, posted, payer, payer_group, ins_paid FROM ema_line_payments")])
    got, summ = w.audit("2026-05-25")
    print("SB20c audit", got)
    assert [(x["work_state"], x["state_rule"]) for x in f] == [("done", f[0]["state_rule"])] and f[0]["work_state"] == "done", f
    assert [x[:4] for x in got["gap"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)], got
    assert got["gap"][0][4][0] == "done"


def test_SB20_an_untouched_listed_item_is_removed_when_the_second_payers_zero_answer_comes(w):
    """The listed item of run 1; the second payer's own $0 answer (status 4) comes; run 2 stops raising the line (SB2). The
    untouched item is not kept stale: it is removed, and the line is a gap with no item (SB2's gap, reached from a listed
    item: the money leaves the list with no state and no decision recorded on the line)."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    assert [x[0] for x in w.snb()] == ["work_now"]
    remit(w.s, trace=F.check_no(208), paid_on="2026-05-12", payer="CIGNA TEST", status="4",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, [("CO", "27", 30)])]}])
    w.load([late(D(2026, 5, 15))])
    det = w.run("2026-05-17")
    assert w.snb() == [] and det.ema_counts["snb_second_answered_835"] == 1, w.snb()
    got, _ = w.audit("2026-05-17")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got


# =========================================================================================== SB21: the step failed
def test_SB21_the_step_fails_every_line_is_a_gap_and_the_audit_does_not_say_it_could_not_see(w, monkeypatch):
    """An invented error in run_secondary_not_billed (not strict, as live): _ema_step records it in meta ema:wiring and
    the run goes on. A first run makes no item: the line is a gap; a failing run after a good one keeps the item (or not,
    as the run shows); the next good run lists it again. The audit's summary names nothing about the failed step."""
    monkeypatch.delenv("REMITWATCH_EMA_STRICT", raising=False)

    def boom(self):
        raise RuntimeError("invented failure")
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    with monkeypatch.context() as m:
        m.setattr(Detector, "run_secondary_not_billed", boom)
        det = Detector(w.s, run_id="rfail", today="2026-05-10")
        det.run()
    assert [e["step"] for e in det.ema_errors] == ["secondary_not_billed"], det.ema_errors
    wire = json.loads(w.conn.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()[0])
    assert [e["step"] for e in wire["errors"]] == ["secondary_not_billed"]
    assert w.snb() == []
    got, summ = w.audit("2026-05-10")
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000, "no_item")], got
    said = json.dumps(summ, default=str)
    print("SB21 blind", json.dumps(summ.get("blind"), default=str)[:600], "| notes", json.dumps(summ.get("notes"), default=str)[:400],
          "| why", json.dumps(summ.get("why"), default=str)[:300])
    assert "secondary_not_billed\"" not in said or "invented failure" not in said
    assert "ema:" not in said and "failed" not in said.lower(), "the summary names the failed step"
    w.run("2026-05-10")                                                  # the next good run lists it
    assert [x[0] for x in w.snb()] == ["work_now"]
    with monkeypatch.context() as m:                                    # a failing run after a good one
        m.setattr(Detector, "run_secondary_not_billed", boom)
        det = Detector(w.s, run_id="rfail2", today="2026-05-11")
        det.run()
    assert [e["step"] for e in det.ema_errors] == ["secondary_not_billed"]
    assert [x[:2] for x in w.snb()] == [("work_now", "open")], w.snb()     # the item of the good run is kept
    got, _ = w.audit("2026-05-11")
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)], got


# =========================================================================================== OB6 / OB8: the crossover's own misses
def test_OB6_a_crossover_naming_no_carrier_whose_ema_line_detection_cannot_find(w):
    """Medicare crossed the claim over (status 19) and its 835 names no carrier (no NM1*TT); EMA's line is on the map only as
    a conflict (forced, as SB9). Detection finds no EMA line and no carrier to name: no item. The audit keys EMA's line
    anyway: an open-balance gap."""
    medicare_crossed(w, 10, carrier=None)
    w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE link = ?", (F.link_no(10),))
    w.conn.execute("UPDATE ema_lines SET bill = NULL WHERE link = ?", (F.link_no(10),))
    w.conn.execute("DELETE FROM meta WHERE key = 'ema:map_dirty'")
    w.conn.commit()
    det = w.run("2026-05-25")
    print("OB6", wiring(w), det.ema_counts.get("snb_from_remittance_only"))
    assert w.snb() == [] and other_items(w, 10) == [], (w.snb(), other_items(w, 10))
    got, _ = w.audit("2026-05-25")
    assert got["gap"] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800, "no_item")], got


def test_OB6_control_with_the_carrier_named_the_remittance_alone_lists_it(wf):
    medicare_crossed(wf, 10)
    wf.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    wf.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE link = ?", (F.link_no(10),))
    wf.conn.execute("UPDATE ema_lines SET bill = NULL WHERE link = ?", (F.link_no(10),))
    wf.conn.execute("DELETE FROM meta WHERE key = 'ema:map_dirty'")
    wf.conn.commit()
    wf.run("2026-05-25")
    print("OB6 control", wf.snb())
    got, _ = wf.audit("2026-05-25")
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800)], got


@pytest.mark.parametrize("case", ["same_company", "self_pay", "patient_paid", "pr187", "medicaid_alias"])
def test_OB8_the_second_payer_mirrors_on_a_crossover(wf, monkeypatch, case):
    """The SB mirrors on a crossover (status 19, the share $18, 45 days passed): the first payer's own company as the
    second payer (SB7), self pay (SB15), the patient paid the share while EMA never posted the write-down (SB6), PR-187
    (SB14), Medicaid by the owner's alias (SB16). Detection: no item; the audit: an open-balance gap."""
    second, payer, extra, co45, adjs = SUP, MED835, [], 60, [("CO", "45", 60), ("PR", "2", 18)]
    primary = P["medicare"]
    if case == "same_company":
        payer, primary, second = "BLUE CROSS TEST", P["bcbs"], "ANTHEM BLUE CROSS TEST"
    elif case == "self_pay":
        second = "SELF PAY"
    elif case == "patient_paid":
        co45, extra = 0, [patient_paid(10, 1800)]
    elif case == "pr187":
        adjs = [("CO", "45", 60), ("PR", "2", 18), ("PR", "187", -18)]
    else:
        monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps({"Invented State Plan": "Medicaid KY"}))
        second = "INVENTED STATE PLAN"
    paid = 72 + (18 if case == "pr187" else 0)
    first_payer(wf, 10, status="19", payer=payer, lines=[(S, "99213", 150, paid, adjs, {"allowed_cents": 9000})])
    rows = ema_claim(10, second=second, paid=72, co45=co45, primary=primary, payer=primary) + extra + [late(D(2026, 5, 23))]
    wf.load(rows, [ar(10, second=second, current=18, primary=primary)])
    det = wf.run("2026-05-25")
    print("OB8", case, wiring(wf))
    assert wf.snb() == [] and other_items(wf, 10) == [], (wf.snb(), other_items(wf, 10))
    got, _ = wf.audit("2026-05-25")
    want = 6000 if False else 1800
    assert [x[:3] + (x[4],) for x in got["gap"]] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", "no_item")], got
    print("OB8 cents", case, got["gap"][0][3])


@pytest.mark.parametrize("status", ["Batched for Printing", "Rejected"])
def test_SB19_fix_sketch_the_second_payers_claim_items_hold_the_lines_they_list(w, monkeypatch, status):
    """The proposed audit fix: NOT_SENT, REJECTED_PRE_PAYER and NO_ANSWER join selfcheck.LISTED_LINES_SIGNALS (today only
    EMA_DENIED, commit 6a84dde0), so a claim item holds every line its evidence lists. The G2211 is then listed with the
    claim; nothing else moves."""
    monkeypatch.setattr(sc, "LISTED_LINES_SIGNALS", sc.LISTED_LINES_SIGNALS + ("NOT_SENT", "REJECTED_PRE_PAYER", "NO_ANSWER"))
    rows = (ema_claim(8, check="PAPER-8") + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15, check="PAPER-8")
            + [late(D(2026, 5, 8))])
    a = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), coverage="Secondary", status=status, current=c, aging=D(2026, 5, 8),
                  patient=2, svc=SVC, cpt=cpt, primary=P["bcbs"], secondary=SEC) for cpt, c in (("99213", 30.0), ("G2211", 3.0))]
    w.load(rows, a)
    w.run("2026-05-10")
    got, _ = w.audit("2026-05-10")
    assert got["gap"] == [], got
    assert [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000),
                                              ("2026-03-02|G2211", "secondary_not_billed", "second_payer", 300)], got


# =========================================================================================== other findings: the audit never sees the line
def test_OTHER_the_audits_own_group_test_by_exact_name_skips_a_crossover_detection_lists(w):
    """Medicare's 835 under a contractor's name (group 'Medicare KY (CGS J15)') while EMA names Medicare plainly (group
    'Medicare (other)'): the audit's own-group test compares the two group names exactly, reads Medicare's own payment as
    another payer's (paid > 0) and skips the line. Detection lists the item. The line is in neither the audit's listed nor
    its gaps, so the 95% recall can never see what happens to it (an audit undercount, the reader's blind spot b)."""
    first_payer(w, 10, status="19", crossover=SUP, payer="MEDICARE OF KENTUCKY TEST",
                lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert sc._group_kind("MEDICARE OF KENTUCKY TEST")[0] == "Medicare KY (CGS J15)"
    assert er.payer_group_of(w.conn, P["medicare"])[0] == "Medicare (other)"
    assert [x[:2] for x in w.snb()] == [("work_now", "open")], w.snb()
    got, _ = w.audit("2026-05-25")
    assert got == {"gap": [], "listed": [], "held": [], "past_window": []}, got


def test_OTHER_passport_is_medicaid_to_the_audit_and_a_billable_second_payer_to_detection(wf):
    """A Medicaid plan named by its brand: the audit's regex skips 'PASSPORT', while payer_group_of reads the name as kind
    'other' and detection lists it as a second payer to bill. Not a gap: work on a plan that pays nothing after a first
    payer and whose member cannot be billed (a precision loss the 95% list figure would count)."""
    second = "PASSPORT HEALTH PLAN TEST"
    first_payer(wf, 8)
    wf.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    wf.run("2026-05-10")
    print("passport", er.payer_group_of(wf.conn, second), sc._group_kind(second), wf.snb())
    got, _ = wf.audit("2026-05-10")
    assert got == {"gap": [], "listed": [], "held": [], "past_window": []}, got
    assert [x[0] for x in wf.snb()] == ["work_now"], wf.snb()


def test_OTHER_ema_wrote_the_share_off_detection_lists_it_the_audit_never_counts_it(w):
    """EMA wrote the $30 share off (a write-off, no 209): balance $0. Detection lists it ('EMA wrote the share off'); the
    audit skips any line at $0 with no 209, so the line is in neither its listed nor its gaps (the reader's blind spot c):
    an item that later closed or vanished would leave no trace in the audit."""
    first_payer(w, 8)
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load(ema_claim(8) + [adj(F.link_no(8), "SMALL BAL WO", 30, posted=D(2026, 4, 3), **kk), late(D(2026, 5, 8))], [ar(8, current=0)])
    w.run("2026-05-10")
    line = w.conn.execute("SELECT balance FROM ema_lines WHERE link = ?", (F.link_no(8),)).fetchone()
    assert line[0] == 0
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    assert [(x["work_state"], x["shortfall_cents"]) for x in f] == [("work_now", 3000)], f
    assert "wrote the share off" in f[0]["title"]
    got, _ = w.audit("2026-05-10")
    assert got == {"gap": [], "listed": [], "held": [], "past_window": []}, got


def test_OTHER_a_first_payer_that_paid_nothing_against_the_deductible_is_counted_by_neither_side(w):
    """Medicare allowed $90, paid $0 and put it all on the Part B deductible (PR-1), crossing the claim to the supplement.
    Detection's candidates need a payment that stands, and the audit needs an insurance payment (EMA's or the 835's, paid
    > 0): neither side sees the $90 a Plan F supplement may owe (the reader's blind spot e). Not a gap: a line no figure
    holds."""
    medicare_crossed(w, 10, lines=[(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})])
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"])
    w.load([charge(F.link_no(10), **kk), adj(F.link_no(10), "CO-45", 60, posted=D(2026, 4, 3), contractual=True, payer=P["medicare"], **kk),
            late(D(2026, 5, 23))], [ar(10, second=SUP, current=90, primary=P["medicare"])])
    w.run("2026-05-25")
    print("deductible items", [(f["signal"], f["work_state"], f["shortfall_cents"]) for f in w.items("COALESCE(stale,0)=0")])
    assert w.snb() == []
    got, _ = w.audit("2026-05-25")
    assert got == {"gap": [], "listed": [], "held": [], "past_window": []}, got
