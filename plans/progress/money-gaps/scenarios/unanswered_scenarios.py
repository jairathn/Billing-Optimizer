"""
Scratch (never committed): the ways a line of the self-audit's kind unanswered_in_filing_limit lands on no list (NA1 to
NA10 of plans/progress/money-gaps/readers/map_unanswered_in_filing_limit.json), each rebuilt with invented rows at the
branch head, run through the real detection (Detector.run: every item, its work_state and its state_rule come from the
code, never from add_item) and then the weekly self-audit (selfcheck.self_audit, force=True). Each test asserts what the
run showed: the audit's line (list, key, cents, sized, charge, deadline) and how it is held (held_as, read the way the audit
reads it: _held_as over _line_entries), the items detection made, and the cause (the item's own date, the waiting view,
the unseen count, the index the audit does not read). Most run on the server's file store and the serverless compact
store (the `w` fixture); a few variants on the file store only (`wf`).

Invented data only: claim ids ZZ00T....C..., EMA claim numbers 9000xxxx (F.link_no), check numbers 88000xxxx
(F.check_no), the invented payers of tests/ema_fixtures.PAYERS and tests/test_837_sends (ANTHEM, HUMANA), the invented
patients of tests/ema_fixtures.PATIENTS.

Run: env -u ANTHROPIC_BASE_URL python3 -m pytest -q -s -p no:cacheprovider -o tmp_path_retention_policy=failed <this file>
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec  # noqa: E402
from remitwatch import ema_ledger as el  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_ema_wiring import adj, charge, load, pay, remit  # noqa: E402

D = dt.date
P = F.PAYERS
CAT = "unanswered_in_filing_limit"
CLAIM_SIGNALS = ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT")
_N = itertools.count(1)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_STALE_DAYS",
              "REMITWATCH_TODAY", "REMITWATCH_AUDIT_WASTED_ITEMS", "REMITWATCH_STATE_DIR", "DROPBOX_APP_KEY",
              "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL", "TRIZETTO_SFTP_USER",
              "SRFAX_ACCESS_ID", "CRON_SECRET", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    sc._GROUPS.clear()


class W:
    """One invented world: a store of one kind (the server's file store, or the serverless host's compact store), a posting
    ledger and a folder for the report files."""

    def __init__(self, kind: str, tmp_path):
        self.kind, self.d = kind, tmp_path
        self.s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
        er.ensure_schema(self.s.conn)
        self.s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", ("ab" * 32,))
        self.s.conn.commit()
        self.lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))

    def load(self, rows, ar=None):
        load(self.s, self.lg, self.d, rows, ar)

    def run(self, today: str) -> Detector:
        det = Detector(self.s, run_id=f"r{next(_N)}", today=today)
        det.run()
        assert det.ema_errors == [], det.ema_errors
        return det

    def close(self):
        self.lg.close()
        self.s.close()


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    x = W(request.param, tmp_path)
    yield x
    x.close()


@pytest.fixture
def wf(tmp_path):
    x = W("file", tmp_path)
    yield x
    x.close()


# ------------------------------------------------------------------------------------------------- reading the run
LINE_COLS = ("list", "key", "category", "cents", "sized", "charge", "deadline", "finding_id", "signal", "work_state",
             "state_rule", "status")
ITEM_COLS = ("finding_id", "signal", "pcn", "svc", "code", "ema_link", "work_state", "status", "state_rule", "stale",
             "deadline", "shortfall", "basis")


def observe(w: W, today: str, det: Detector | None = None) -> dict:
    """Run the self-audit and read back: its lines of every list (with the item each names), how each gap of this kind is
    held (the audit's own _held_as over _line_entries), the items detection made, the summary's holdings and the meta
    rows the never-answered passes write (the waiting view, the unseen count, the payers behind)."""
    sc.self_audit(w.s.conn, today=today, force=True)
    c = w.s.conn
    c.row_factory = None
    aid = c.execute("SELECT audit_id FROM selfcheck_audits ORDER BY today DESC, at DESC LIMIT 1").fetchone()[0]
    lines = [dict(zip(LINE_COLS, r)) for r in c.execute(
        """SELECT i.list, i.key, i.category, i.cents, i.sized, i.charge_cents, i.deadline, i.finding_id,
                  f.signal, f.work_state, f.state_rule, f.status
           FROM selfcheck_audit_items i LEFT JOIN findings f ON f.finding_id = i.finding_id
           WHERE i.audit_id = ? ORDER BY i.list, i.key""", (aid,))]
    items = [dict(zip(ITEM_COLS, r)) for r in c.execute(
        """SELECT finding_id, signal, patient_control_number, service_date, procedure_code, ema_link, work_state, status,
                  state_rule, COALESCE(stale, 0), appeal_deadline, shortfall_cents, deadline_basis
           FROM findings ORDER BY finding_id""")]
    summ = json.loads(c.execute("SELECT summary FROM selfcheck_audits WHERE audit_id = ?", (aid,)).fetchone()[0])
    meta = {}
    for k in ("feed:waiting_837", "ema:unanswered_unseen", "feed:payers_behind"):
        r = c.execute("SELECT value FROM meta WHERE key = ?", (k,)).fetchone()
        meta[k] = json.loads(r[0]) if r and r[0] else None
    idx = sc._item_index(c)
    for ln in lines:
        if ln["list"] == "gap" and ln["category"] == CAT:
            ln["held_as"] = sc._held_as(sc._line_entries(idx, {"key": ln["key"], "category": CAT}))[0]
    return {"lines": lines, "items": items, "summary": summ, "meta": meta, "idx": idx,
            "by_holding": summ.get("gaps_by_holding"),
            "counts": {k: v for k, v in (dict(getattr(det, "ema_counts", {}) or {}) if det else {}).items() if v}}


def show(name: str, o: dict) -> None:
    print(f"\nOBS {name}")
    for x in o["lines"]:
        print("   LINE", {k: x.get(k) for k in LINE_COLS + ("held_as",) if x.get(k) is not None})
    for it in o["items"]:
        print("   ITEM", {k: it[k] for k in ITEM_COLS if k != "basis" and it[k] is not None})
    print("   HOLDING", o["by_holding"])
    print("   COUNTS", o["counts"])
    for k, v in o["meta"].items():
        if v and (not isinstance(v, dict) or v.get("n") or v.get("claims")):
            print("   META", k, json.dumps(v, default=str)[:500])


def the(o: dict, key: str, category: str = CAT) -> dict | None:
    got = [x for x in o["lines"] if x["key"] == key and x["category"] == category]
    assert len(got) <= 1, got
    return got[0] if got else None


def claim_items(o: dict) -> list[dict]:
    return [it for it in o["items"] if it["signal"] in CLAIM_SIGNALS]


def gap(o: dict, key: str, *, cents: int, sized: int, charge: int | None = None, held_as: str) -> dict:
    """The audit's line for `key`: a gap of this kind, of these dollars, held as `held_as`."""
    ln = the(o, key)
    assert ln is not None, [(x["list"], x["key"], x["category"]) for x in o["lines"]]
    assert (ln["list"], ln["cents"], ln["sized"], ln["held_as"]) == ("gap", cents, sized, held_as), ln
    if charge is not None:
        assert ln["charge"] == charge, ln
    return ln


def listed(o: dict, key: str, signal: str) -> dict:
    ln = the(o, key)
    assert ln is not None and ln["list"] == "listed" and ln["signal"] == signal and ln["work_state"] in ("work_now", "waiting"), \
        (ln, [(x["list"], x["key"], x["category"]) for x in o["lines"]])
    return ln


# ------------------------------------------------------------------------------------------------- invented rows
def other_activity(posted_last, payer=P["bcbs"], base=900, n=4, svc=D(2026, 4, 1), cpt="99213", paid=80, patient=1):
    """Paid lines of other EMA claims of one payer, posted `posted_last`: Production's as_of and the group's newest posting."""
    rows = []
    for k in range(n):
        lk = F.link_no(base + k)
        rows.append(charge(lk, cpt=cpt, amount=150, patient=patient, svc=svc, posted=svc + dt.timedelta(days=2), payer=payer,
                           primary=payer, status="Resolved/Paid"))
        rows.append(pay(lk, F.check_no(base), paid, cpt=cpt, patient=patient, svc=svc, posted=posted_last, payer=payer,
                        primary=payer, allowed=paid, status="Resolved/Paid"))
    return rows


def usual_835(s, code: str, paid: float, charge_: float, *, base: int, n: int = 4, payer: str = "BLUE CROSS TEST",
              svc: str = "2026-01-12", paid_on: str = "2026-02-05") -> None:
    """The payer's usual amount for a code in the audit's eyes (selfcheck._usual_rates: at least 3 paid one-unit lines):
    n paid one-unit 835 lines on bills of their own (EMA never posted them: each is a REMIT_NOT_POSTED item, beside the point)."""
    for i in range(n):
        remit(s, trace=F.check_no(base + i), paid_on=paid_on, payer=payer,
              claims=[{"pcn": F.claim_id(base + i), "lines": [(svc, code, charge_, paid, [("CO", "45", charge_ - paid)])]}])


# ============================================================================================ NA1
def test_NA1_a_g2211_line_of_an_answered_claim_is_on_no_list(w):
    """Blue Cross answered claim ZZ00T0301C001 (CLP02 1) on 99214 only (paid $90, CO-45 $90) and named no G2211; EMA charged
    both and posted the answer on 99214. The A/R lists G2211's $40 open, Payment Pending. No usual G2211 amount: unsized."""
    s = w.s
    svc = D(2026, 3, 2)
    S = svc.isoformat()
    lk = F.link_no(301)
    remit(s, trace=F.check_no(301), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(301), "lines": [(S, "99214", 180, 90, [("CO", "45", 90)])]}])
    rows = [charge(lk, cpt="99214", amount=180, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            charge(lk, cpt="G2211", amount=40, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            pay(lk, F.check_no(301), 90, cpt="99214", svc=svc, posted=D(2026, 3, 31), allowed=180, status="Payment Pending"),
            adj(lk, "CO-45", 90, cpt="99214", svc=svc, posted=D(2026, 3, 31), contractual=True, status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1))
    ar = [F.ar_row(claim=F.claim_id(301), link=lk, status="Payment Pending", current=40, aging=D(2026, 6, 1), svc=svc, cpt="G2211")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA1 " + w.kind, o)
    gap(o, "ZZ00T0301|2026-03-02|G2211", cents=0, sized=0, charge=4000, held_as="no_item")
    assert claim_items(o) == []
    assert not [it for it in o["items"] if (it["pcn"] or "").startswith("ZZ00T0301")]


def test_NA1_b_a_sized_line_the_837_billed_and_the_answer_does_not_name(w):
    """The 837 of Feb 4 billed 99213 and 11102 to Anthem; Anthem's 835 (CLP02 1) answered 99213 only (paid $80) and named no
    11102, whose usual amount at the group is $110 (four paid 11102 lines). EMA posted the answer on 99213; 11102's $200 is
    open on the A/R. Real money (a corrected claim or a call), on no list."""
    from tests.test_837_sends import clm837, send
    s = w.s
    svc = D(2026, 2, 2)
    S = svc.isoformat()
    lk = F.link_no(321)
    usual_835(s, "11102", 110, 200, base=830)
    send(s, w.d, [clm837(F.claim_id(321), [("99213", "150.00", "20260202"), ("11102", "200.00", "20260202")], who=F.x12_name(0))],
         "20260204")
    remit(s, trace=F.check_no(321), paid_on="2026-03-05",
          claims=[{"pcn": F.claim_id(321), "lines": [(S, "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 2, 3), status="Payment Pending"),
            charge(lk, cpt="11102", amount=200, svc=svc, posted=D(2026, 2, 3), status="Payment Pending"),
            pay(lk, F.check_no(321), 80, cpt="99213", svc=svc, posted=D(2026, 3, 9), allowed=80, status="Payment Pending"),
            adj(lk, "CO-45", 70, cpt="99213", svc=svc, posted=D(2026, 3, 9), contractual=True, status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1))
    ar = [F.ar_row(claim=F.claim_id(321), link=lk, status="Payment Pending", current=200, aging=D(2026, 6, 1), svc=svc, cpt="11102")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA1b " + w.kind, o)
    gap(o, "ZZ00T0321|2026-02-02|11102", cents=11000, sized=1, charge=20000, held_as="no_item")
    assert claim_items(o) == []
    # P2 dropped the bill because a payer answered it as primary (no resend after the answer: _837_resends has nothing)
    assert not (o["meta"]["feed:waiting_837"] or {}).get("claims")


def test_NA1_c_a_g2211_beside_a_visit_billed_with_modifier_25_is_counted_though_it_is_never_paid(w):
    """NA1a with the visit billed 99214-25 on the 835, and Blue Cross's usual G2211 amount $16 (four paid G2211 lines). The
    audit's denial kind and detection read a G2211 beside a visit billed with modifier 25 as never paid (MLN Matters MM13473:
    selfcheck._visits_with_25, detect's g2211_visit_25), but the never-answered kind has no such rule: it counts the G2211's
    $16 as recoverable. A guard for NA1's fix too: a line-level never-answered rule must not list this G2211."""
    s = w.s
    svc = D(2026, 3, 2)
    S = svc.isoformat()
    lk = F.link_no(341)
    usual_835(s, "G2211", 16, 40, base=1250)
    remit(s, trace=F.check_no(341), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(341), "lines": [(S, "99214", 180, 90, [("CO", "45", 90)], {"modifiers": json.dumps(["25"])})]}])
    rows = [charge(lk, cpt="99214", amount=180, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            charge(lk, cpt="G2211", amount=40, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            pay(lk, F.check_no(341), 90, cpt="99214", svc=svc, posted=D(2026, 3, 31), allowed=180, status="Payment Pending"),
            adj(lk, "CO-45", 90, cpt="99214", svc=svc, posted=D(2026, 3, 31), contractual=True, status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1260)
    ar = [F.ar_row(claim=F.claim_id(341), link=lk, status="Payment Pending", current=40, aging=D(2026, 6, 1), svc=svc, cpt="G2211")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA1c " + w.kind, o)
    gap(o, "ZZ00T0341|2026-03-02|G2211", cents=1600, sized=1, charge=4000, held_as="no_item")
    assert not [it for it in o["items"] if (it["pcn"] or "").startswith("ZZ00T0341")]


def test_NA1_guard_the_remainder_answered_later_is_no_line(wf):
    """NA1b's claim, and Anthem's second 835 of 2026-04-20 answers 11102 (paid $110): the line is answered, the audit counts
    nothing of this kind on it. A line-level never-answered rule (NA1's fix) must list nothing here either."""
    from tests.test_837_sends import clm837, send
    w = wf
    s = w.s
    svc = D(2026, 2, 2)
    S = svc.isoformat()
    lk = F.link_no(321)
    usual_835(s, "11102", 110, 200, base=830)
    send(s, w.d, [clm837(F.claim_id(321), [("99213", "150.00", "20260202"), ("11102", "200.00", "20260202")], who=F.x12_name(0))],
         "20260204")
    remit(s, trace=F.check_no(321), paid_on="2026-03-05",
          claims=[{"pcn": F.claim_id(321), "lines": [(S, "99213", 150, 80, [("CO", "45", 70)])]}])
    remit(s, trace=F.check_no(322), paid_on="2026-04-20",
          claims=[{"pcn": F.claim_id(321), "lines": [(S, "11102", 200, 110, [("CO", "45", 90)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 2, 3), status="Payment Pending"),
            charge(lk, cpt="11102", amount=200, svc=svc, posted=D(2026, 2, 3), status="Payment Pending"),
            pay(lk, F.check_no(321), 80, cpt="99213", svc=svc, posted=D(2026, 3, 9), allowed=80, status="Payment Pending"),
            adj(lk, "CO-45", 70, cpt="99213", svc=svc, posted=D(2026, 3, 9), contractual=True, status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1))
    ar = [F.ar_row(claim=F.claim_id(321), link=lk, status="Payment Pending", current=200, aging=D(2026, 6, 1), svc=svc, cpt="11102")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA1guard " + w.kind, o)
    assert the(o, "ZZ00T0321|2026-02-02|11102") is None
    assert claim_items(o) == []


# ============================================================================================ NA2
def test_NA2_medicare_claim_past_its_year_expired_by_detection_counted_by_the_audit(w):
    """Medicare EMA claim 302, service 2025-04-01, charged 2025-04-03, Payment Pending; no 835, no EMA answer. Medicare's
    usual 99213 $80 (four paid 835 lines). Today 2026-06-10: 435 days after the service."""
    s = w.s
    svc = D(2025, 4, 1)
    lk = F.link_no(302)
    med = P["medicare"]
    usual_835(s, "99213", 80, 150, base=840, payer="MEDICARE TEST REGION", svc="2025-03-03", paid_on="2025-03-20")
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2025, 4, 3), payer=med, primary=med, status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), payer=med, base=910)
    w.load(rows, None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA2 " + w.kind, o)
    ln = gap(o, "link:90000302|2025-04-01|99213", cents=8000, sized=1, charge=15000, held_as="expired")
    assert ln["deadline"] == "2026-08-04"                       # svc + 365 + 125: the audit adds Medicare's appeal days
    it = [x for x in claim_items(o) if x["ema_link"] == lk]
    assert [(x["signal"], x["work_state"], x["state_rule"], x["deadline"]) for x in it] == [("NO_ANSWER", "expired", "expired", "2026-04-01")]
    assert ln["finding_id"] == it[0]["finding_id"]


def test_NA2_b_commercial_claim_first_charged_after_its_limit(w):
    """Blue Cross (90 days to file, common limit): EMA claim 322, service 2026-01-05, first charged 2026-04-20 (day 105),
    Payment Pending, no answer. Today 2026-06-25."""
    s = w.s
    svc = D(2026, 1, 5)
    lk = F.link_no(322)
    usual_835(s, "99213", 80, 150, base=850)
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 20), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 20), base=920)
    w.load(rows, None)
    det = w.run("2026-06-25")
    o = observe(w, "2026-06-25", det)
    show("NA2b " + w.kind, o)
    ln = gap(o, "link:90000322|2026-01-05|99213", cents=8000, sized=1, held_as="expired")
    assert ln["deadline"] == "2028-04-04"                       # svc + 90 + 730 (Anthem's two-year reconsideration of an EOP)
    it = [x for x in claim_items(o) if x["ema_link"] == lk]
    assert [(x["signal"], x["work_state"], x["deadline"]) for x in it] == [("NO_ANSWER", "expired", "2026-04-05")]


def test_NA2_c_rejected_claim_past_its_limit(w):
    """Blue Cross claim ZZ00T0331C001 (service 2026-01-05, charged 2026-01-07): the A/R of 2026-06-01 calls it Rejected. Past
    its 90-day first-filing limit (2026-04-05). REJECTED_PRE_PAYER is dated by the limit and expires; the audit counts it."""
    s = w.s
    svc = D(2026, 1, 5)
    lk = F.link_no(331)
    usual_835(s, "99213", 80, 150, base=960)
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 1, 7), status="Rejected")]
    rows += other_activity(D(2026, 6, 1), base=1060)
    ar = [F.ar_row(claim=F.claim_id(331), link=lk, status="Rejected", current=150, aging=D(2026, 6, 1), svc=svc)]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA2c " + w.kind, o)
    ln = gap(o, "ZZ00T0331|2026-01-05|99213", cents=8000, sized=1, held_as="expired")
    assert ln["deadline"] == "2028-04-04"
    it = claim_items(o)
    assert [(x["signal"], x["work_state"], x["state_rule"], x["deadline"]) for x in it] == \
        [("REJECTED_PRE_PAYER", "expired", "expired", "2026-04-05")]


def test_NA2_d_other_payer_charged_after_its_earliest_limit(w):
    """Testcare Health (limit not known: 90 days to a year): claim 332, service 2025-06-02, first charged 2025-09-15 (day
    105), never answered; Testcare posts other claims through 2026-06-01. Today 2026-06-10 (day 373). G8 dates it by the
    year (file_by: not charged by the earliest limit, 90 days) and the states expire it; the audit adds 180 days."""
    s = w.s
    svc = D(2025, 6, 2)
    lk = F.link_no(332)
    small = P["commercial"]
    usual_835(s, "99213", 80, 150, base=965, payer="TESTCARE HEALTH", svc="2025-05-05", paid_on="2025-05-20")
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2025, 9, 15), payer=small, primary=small, status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), payer=small, base=1065)
    w.load(rows, None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA2d " + w.kind, o)
    ln = gap(o, "link:90000332|2025-06-02|99213", cents=8000, sized=1, held_as="expired")
    assert ln["deadline"] == "2026-11-29"                       # svc + 365 + 180
    it = [x for x in claim_items(o) if x["ema_link"] == lk]
    assert [(x["signal"], x["work_state"], x["deadline"]) for x in it] == [("NO_ANSWER", "expired", "2026-06-02")]


def test_NA2_guard_a_claim_charged_on_time_past_file_by_is_listed_and_both_sides_agree(wf):
    """Blue Cross claim 335 (service 2026-01-05) charged on time (2026-01-07), never answered; today 2026-06-10 is past its
    first-filing limit (2026-04-05). G8 runs the appeal window past the limit: listed, dated as the audit dates it. NA2's
    audit fix must keep counting this line (timely: dated max(file_by, due) + the appeal window)."""
    w = wf
    s = w.s
    svc = D(2026, 1, 5)
    lk = F.link_no(335)
    usual_835(s, "99213", 80, 150, base=980)
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 1, 7), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1080)
    ar = [F.ar_row(claim=F.claim_id(335), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc)]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA2guard " + w.kind, o)
    ln = listed(o, "ZZ00T0335|2026-01-05|99213", "NO_ANSWER")
    it = [x for x in claim_items(o) if x["finding_id"] == ln["finding_id"]][0]
    assert ln["deadline"] == it["deadline"] == "2028-04-04"


# ============================================================================================ NA3
def test_NA3_a_claim_sent_again_waits_for_the_resends_answer(w):
    """Anthem claim ZZ00T0307C001 (service 2026-01-05) sent 2026-01-08, never answered; a replacement C002 (frequency 7)
    sent 2026-05-28. EMA claim 307 charged 2026-01-06; the A/R lists C002 Payment Pending. Today 2026-06-10."""
    from tests.test_837_sends import clm837, send
    s = w.s
    svc = D(2026, 1, 5)
    lk = F.link_no(307)
    usual_835(s, "99213", 80, 150, base=860)
    send(s, w.d, [clm837(F.claim_id(307), [("99213", "150.00", "20260105")], who=F.x12_name(0))], "20260108")
    send(s, w.d, [clm837(F.claim_id(307, sub=2), [("99213", "150.00", "20260105")], freq="7", who=F.x12_name(0))], "20260528")
    remit(s, trace=F.check_no(960), paid_on="2026-06-01",
          claims=[{"pcn": F.claim_id(960), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                   status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=960)
    ar = [F.ar_row(claim=F.claim_id(307, sub=2), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc,
                   primary="Anthem")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA3 " + w.kind, o)
    gap(o, "ZZ00T0307|2026-01-05|99213", cents=8000, sized=1, held_as="no_item")
    assert claim_items(o) == []
    waiting = {c[0]: c for c in o["meta"]["feed:waiting_837"]["claims"]}
    assert waiting[F.claim_id(307, sub=2)][2:4] == ["2026-05-28", "2026-06-27"]      # sent, due: on the waiting view


def test_NA3_b_a_claim_first_sent_long_after_its_charge(w):
    """Anthem claim ZZ00T0323C001 (service 2026-01-05): EMA charged it 2026-01-06; the 837 shows its first send on 2026-05-20.
    No answer. Today 2026-06-10: P2 waits for the send's answer (due 2026-06-19); the audit's clock started at the charge."""
    from tests.test_837_sends import clm837, send
    s = w.s
    svc = D(2026, 1, 5)
    lk = F.link_no(323)
    usual_835(s, "99213", 80, 150, base=870)
    send(s, w.d, [clm837(F.claim_id(323), [("99213", "150.00", "20260105")], who=F.x12_name(0))], "20260520")
    remit(s, trace=F.check_no(961), paid_on="2026-06-01",
          claims=[{"pcn": F.claim_id(961), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                   status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=965)
    ar = [F.ar_row(claim=F.claim_id(323), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc,
                   primary="Anthem")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA3b " + w.kind, o)
    gap(o, "ZZ00T0323|2026-01-05|99213", cents=8000, sized=1, held_as="no_item")
    assert claim_items(o) == []
    waiting = {c[0]: c for c in o["meta"]["feed:waiting_837"]["claims"]}
    assert waiting[F.claim_id(323)][2:4] == ["2026-05-20", "2026-06-19"]


def test_NA3_c_a_claim_not_due_by_productions_as_of_is_counted_until_production_reaches_it(w):
    """Blue Cross EMA claim 324 (service 2026-04-17) charged 2026-04-20, no answer. Production reaches 2026-06-01; today
    2026-06-10 is 51 days after the charge (the audit waits 45 from the charge, against today), but G8 judges by Production's
    as_of (2026-04-20 + 45 = 2026-06-04 is after it): on no list. Once Production reaches 2026-06-25, G8 lists it."""
    s = w.s
    svc = D(2026, 4, 17)
    lk = F.link_no(324)
    usual_835(s, "99213", 80, 150, base=880)
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 20), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=970)
    ar = [F.ar_row(claim=F.claim_id(324), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc)]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA3c " + w.kind, o)
    gap(o, "ZZ00T0324|2026-04-17|99213", cents=8000, sized=1, held_as="no_item")
    assert claim_items(o) == []
    turn = json.loads(s.conn.execute("SELECT value FROM meta WHERE key='ema:turnaround'").fetchone()[0])
    assert (turn["groups"].get("Anthem / BCBS") or {}).get("charge_p95", 45) == 45      # under 20 claims: the default wait
    w.load(other_activity(D(2026, 6, 25), base=975, svc=D(2026, 5, 11)), None)
    det = w.run("2026-06-30")
    o2 = observe(w, "2026-06-30", det)
    show("NA3c later " + w.kind, o2)
    listed(o2, "ZZ00T0324|2026-04-17|99213", "NO_ANSWER")


def test_NA3_d_the_audit_waits_the_835s_service_to_answer_time_g8_waits_productions_charge_to_answer_time(w):
    """The two sides wait different times. Blue Cross answered 20 bills in the 835s 15 days after their service
    (svc_p95 15, so the audit waits max(30, 15) = 30 days from the first charge); Production holds only 4 Blue Cross claims
    answered after a charge (fewer than 20: charge_p95 is the default 45, so G8 waits 45). Claim ZZ00T0340C001 (service
    2026-05-04, charged 2026-05-05, never answered), Production's as_of 2026-06-10 = today: the audit counts it on day 36,
    G8 lists it on day 45 (2026-06-19). The gap lasts from day 30 to the first run past day 45 with a Production that far."""
    s = w.s
    svc = D(2026, 5, 4)
    lk = F.link_no(340)
    usual_835(s, "99213", 80, 150, base=1200, n=20, svc="2026-04-20", paid_on="2026-05-05")
    base = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 5, 5), status="Payment Pending")]
    ar = [F.ar_row(claim=F.claim_id(340), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 10), svc=svc)]
    w.load(base + other_activity(D(2026, 6, 10), base=1230), ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA3d " + w.kind, o)
    turn = json.loads(w.s.conn.execute("SELECT value FROM meta WHERE key = 'ema:turnaround'").fetchone()[0])
    grp = [g for g, v in turn["groups"].items() if v.get("n") == 20]
    assert len(grp) == 1, turn["groups"]
    assert (turn["groups"][grp[0]]["svc_p95"], turn["groups"][grp[0]]["charge_p95"]) == (15, 45), turn["groups"]
    gap(o, "ZZ00T0340|2026-05-04|99213", cents=8000, sized=1, held_as="no_item")
    assert claim_items(o) == []
    # Production reaches 2026-06-25 (the same A/R): G8's 45 days have passed and the claim is listed
    w.load(base + other_activity(D(2026, 6, 25), base=1230), None)
    det = w.run("2026-06-25")
    o2 = observe(w, "2026-06-25", det)
    show("NA3d later " + w.kind, o2)
    listed(o2, "ZZ00T0340|2026-05-04|99213", "NO_ANSWER")


def test_NA3_guard_a_resend_whose_answer_is_overdue_is_listed(wf):
    """NA3's claim, sent again 2026-04-01 (due 2026-05-01): today 2026-06-10 P2 lists the resend. NA3's audit fix (the clock
    from the newest send) must keep counting such a line."""
    from tests.test_837_sends import clm837, send
    w = wf
    s = w.s
    svc = D(2026, 1, 5)
    lk = F.link_no(307)
    usual_835(s, "99213", 80, 150, base=860)
    send(s, w.d, [clm837(F.claim_id(307), [("99213", "150.00", "20260105")], who=F.x12_name(0))], "20260108")
    send(s, w.d, [clm837(F.claim_id(307, sub=2), [("99213", "150.00", "20260105")], freq="7", who=F.x12_name(0))], "20260401")
    remit(s, trace=F.check_no(960), paid_on="2026-06-01",
          claims=[{"pcn": F.claim_id(960), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 1, 6), payer="Anthem", primary="Anthem",
                   status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=960)
    ar = [F.ar_row(claim=F.claim_id(307, sub=2), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc,
                   primary="Anthem")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA3guard " + w.kind, o)
    ln = listed(o, "ZZ00T0307|2026-01-05|99213", "NO_ANSWER")
    assert [x["pcn"] for x in claim_items(o) if x["finding_id"] == ln["finding_id"]] == [F.claim_id(307, sub=2)]


# ============================================================================================ NA4
def test_NA4_a_quiet_payers_claim_g8_skips_and_counts_nowhere(w):
    """Testcare Health (its own group) paid one other claim, posted 2026-03-15. Its claim 304 (service 2026-02-02, charged
    2026-02-04) is never answered. Blue Cross postings of 2026-06-01 keep Production fresh. Today 2026-06-10: G8 skips the
    group (no posting in the 30 days before Production's as_of) and counts nothing; the audit counts the line."""
    s = w.s
    svc = D(2026, 2, 2)
    lk = F.link_no(304)
    small = P["commercial"]
    usual_835(s, "99213", 80, 150, base=890, payer="TESTCARE HEALTH")
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 2, 4), payer=small, primary=small, status="Payment Pending")]
    rows += other_activity(D(2026, 3, 15), payer=small, base=980, n=1, svc=D(2026, 1, 5))
    rows += other_activity(D(2026, 6, 1), base=985)
    w.load(rows, None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA4 " + w.kind, o)
    gap(o, "link:90000304|2026-02-02|99213", cents=8000, sized=1, held_as="no_item")
    assert claim_items(o) == []
    assert (o["meta"]["ema:unanswered_unseen"] or {}).get("n", 0) == 0                  # G8's skip is silent
    assert not o["meta"]["feed:payers_behind"]


def test_NA4_control_the_same_claim_when_the_payer_posted_within_30_days_is_listed(wf):
    w = wf
    s = w.s
    svc = D(2026, 2, 2)
    lk = F.link_no(304)
    small = P["commercial"]
    usual_835(s, "99213", 80, 150, base=890, payer="TESTCARE HEALTH")
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 2, 4), payer=small, primary=small, status="Payment Pending")]
    rows += other_activity(D(2026, 5, 20), payer=small, base=980, n=1, svc=D(2026, 1, 5))
    rows += other_activity(D(2026, 6, 1), base=985)
    w.load(rows, None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA4ctl " + w.kind, o)
    listed(o, "link:90000304|2026-02-02|99213", "NO_ANSWER")


def test_NA4_b_an_837_claim_to_a_payer_whose_835s_stopped_is_counted_unseen_not_listed(w):
    """Humana (its own group) answered one claim on 2026-01-15 and nothing since; the feed goes on for Blue Cross through
    2026-06-01. Claim ZZ00T0325C001 (service 2026-03-02) sent to Humana 2026-03-04, never answered: P2 counts it unseen
    (payer_remittances_stop: on the Data tab with its dollars), lists nothing; the audit counts a gap (unsized: no usual)."""
    from tests.test_837_sends import HUMANA, clm837, send
    s = w.s
    svc = D(2026, 3, 2)
    lk = F.link_no(325)
    send(s, w.d, [clm837(F.claim_id(325), [("99213", "150.00", "20260302")], payer=HUMANA, who=F.x12_name(0))], "20260304")
    remit(s, trace=F.check_no(325), paid_on="2026-01-15", payer="HUMANA",
          claims=[{"pcn": F.claim_id(326), "lines": [("2025-12-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    remit(s, trace=F.check_no(990), paid_on="2026-06-01",
          claims=[{"pcn": F.claim_id(990), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), payer="Humana", primary="Humana",
                   status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=990)
    w.load(rows, None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA4b " + w.kind, o)
    gap(o, "link:90000325|2026-03-02|99213", cents=0, sized=0, charge=15000, held_as="no_item")
    assert claim_items(o) == []
    unseen = o["meta"]["ema:unanswered_unseen"]
    assert unseen["by_reason"] == {"payer_remittances_stop": {"cents": 15000, "n": 1}}
    assert [x["payer"] for x in o["meta"]["feed:payers_behind"]] == ["Humana"]


def test_NA4_c_production_older_than_14_days_g8_lists_nothing_and_counts_nothing(w):
    """Blue Cross EMA claim 338 (service 2026-03-02, charged 2026-03-04), never answered, no 837 on file. EMA's newest
    Production is of 2026-05-20; today 2026-06-10 (21 days: stale). G8 returns nothing at all and counts nothing; the audit
    counts the line from the same stale EMA rows."""
    s = w.s
    svc = D(2026, 3, 2)
    lk = F.link_no(338)
    usual_835(s, "99213", 80, 150, base=1110)
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Payment Pending")]
    rows += other_activity(D(2026, 5, 20), base=1115)
    w.load(rows, None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA4c " + w.kind, o)
    gap(o, "link:90000338|2026-03-02|99213", cents=8000, sized=1, held_as="no_item")
    assert claim_items(o) == []
    assert (o["meta"]["ema:unanswered_unseen"] or {}).get("n", 0) == 0


# ============================================================================================ NA5
def test_NA5_an_837_item_names_the_ema_claim_the_audit_keys_by_link(w):
    """An 837 sent 2026-02-10 to Anthem: claim ZZ00T0308C001, EMA's patient 0, 99213 $150 on 2026-02-02. No 835 answers it.
    EMA: claim 308, charged 2026-02-04 to Anthem, Payment Pending, with no A/R row (so no bill for it in the claim map)."""
    from tests.test_837_sends import clm837, send
    s = w.s
    svc = D(2026, 2, 2)
    lk = F.link_no(308)
    usual_835(s, "99213", 80, 150, base=900)
    send(s, w.d, [clm837(F.claim_id(308), [("99213", "150.00", "20260202")], who=F.x12_name(0))], "20260210")
    remit(s, trace=F.check_no(970), paid_on="2026-06-01",
          claims=[{"pcn": F.claim_id(971), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 2, 4), payer="Anthem", primary="Anthem",
                   status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=995)
    w.load(rows, None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA5 " + w.kind, o)
    gap(o, "link:90000308|2026-02-02|99213", cents=8000, sized=1, held_as="no_item")
    it = claim_items(o)
    assert [(x["signal"], x["pcn"], x["ema_link"], x["work_state"], x["status"]) for x in it] == \
        [("NO_ANSWER", F.claim_id(308), lk, "work_now", "open")]
    # the index has it under the EMA claim, and under the 837's bill; the audit reads neither for a 'link:' line
    entry = [e for e in o["idx"]["link"][(lk, "2026-02-02", "99213")] if e[0] == it[0]["finding_id"]]
    assert entry and sc._covered(entry) == "listed"
    assert sc._covered(o["idx"]["bill"]["ZZ00T0308"]) == "listed"
    assert "link:90000308" not in o["idx"]["bill"]


def test_NA5_control_the_ar_names_the_claim_and_the_line_is_listed(wf):
    from tests.test_837_sends import clm837, send
    w = wf
    s = w.s
    svc = D(2026, 2, 2)
    lk = F.link_no(308)
    usual_835(s, "99213", 80, 150, base=900)
    send(s, w.d, [clm837(F.claim_id(308), [("99213", "150.00", "20260202")], who=F.x12_name(0))], "20260210")
    remit(s, trace=F.check_no(970), paid_on="2026-06-01",
          claims=[{"pcn": F.claim_id(971), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 2, 4), payer="Anthem", primary="Anthem",
                   status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=995)
    ar = [F.ar_row(claim=F.claim_id(308), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc, primary="Anthem")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA5ctl " + w.kind, o)
    listed(o, "ZZ00T0308|2026-02-02|99213", "NO_ANSWER")


# ============================================================================================ NA6
def _na6(w, charge_309: float):
    s = w.s
    svc = D(2026, 3, 2)
    S = svc.isoformat()
    a, b = F.link_no(309), F.link_no(310)
    usual_835(s, "99213", 80, 150, base=910)
    last, first = F.x12_name(0)
    remit(s, trace=F.check_no(310), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(310), "last": last, "first": first, "lines": [(S, "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(a, cpt="99213", amount=charge_309, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            charge(b, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 5), status="Resolved/Paid"),
            pay(b, F.check_no(310), 80, cpt="99213", svc=svc, posted=D(2026, 3, 31), allowed=80, status="Resolved/Paid"),
            adj(b, "CO-45", 70, cpt="99213", svc=svc, posted=D(2026, 3, 31), contractual=True, status="Resolved/Paid")]
    rows += other_activity(D(2026, 6, 1), base=1000)
    ar = [F.ar_row(claim=F.claim_id(309), link=a, status="Payment Pending", current=charge_309, aging=D(2026, 6, 1), svc=svc)]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    return observe(w, "2026-06-10", det)


def test_NA6_the_visit_answered_on_another_ema_claim(w):
    """One visit on two EMA claims: 309 (A/R claim ZZ00T0309C001) and 310, each 99213 $150 on 2026-03-02 for patient 0. Blue
    Cross's 835 of 2026-03-28 answers ZZ00T0310C001 (paid $80), posted on 310. 309 stays Payment Pending, $150 open."""
    o = _na6(w, 150)
    show("NA6 " + w.kind, o)
    gap(o, "ZZ00T0309|2026-03-02|99213", cents=8000, sized=1, charge=15000, held_as="no_item")
    assert claim_items(o) == []


def test_NA6_guard_a_second_claim_with_another_charge_is_skipped_by_g8_too(wf):
    """NA6 with claim 309 charged $95 (not a copy of 310's $150): G8's test by patient, date and code has no charge test, so
    it skips 309 as well. An audit fix that drops 'answered on another claim' as G8 reads it would hide this line too."""
    o = _na6(wf, 95)
    show("NA6guard " + wf.kind, o)
    gap(o, "ZZ00T0309|2026-03-02|99213", cents=8000, sized=1, charge=9500, held_as="no_item")
    assert claim_items(o) == []


# ============================================================================================ NA7
def test_NA7_an_old_rejected_status_inside_the_limit_falls_between_the_checks(w):
    """EMA claim 312, Blue Cross, 99213 $150 on 2026-04-06 (first-filing limit 2026-07-05), charged 2026-04-08 with status
    Rejected, in a Production file whose as_of is 2026-04-20. June's Production (as_of 2026-06-01) holds only other claims.
    No A/R row, no 835. Today 2026-06-10: the newest status is 51 days old. Recoverable (correct and send by 2026-07-05)."""
    s = w.s
    svc = D(2026, 4, 6)
    lk = F.link_no(312)
    usual_835(s, "99213", 80, 150, base=920)
    first = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 8), status="Rejected")]
    first += other_activity(D(2026, 4, 20), base=1010, n=1, svc=D(2026, 3, 9))
    w.load(first, None)
    w.load(other_activity(D(2026, 6, 1), base=1020, svc=D(2026, 5, 4)), None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA7 " + w.kind, o)
    gap(o, "link:90000312|2026-04-06|99213", cents=8000, sized=1, held_as="no_item")
    assert claim_items(o) == []
    st = ec.claim_statuses(s.conn, links=[lk])[lk]
    assert (st["class"], st["as_of"]) == ("rejected", "2026-04-20")


def test_NA7_control_a_fresh_rejected_status_is_listed(wf):
    w = wf
    s = w.s
    svc = D(2026, 4, 6)
    lk = F.link_no(312)
    usual_835(s, "99213", 80, 150, base=920)
    first = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 8), status="Rejected")]
    first += other_activity(D(2026, 4, 20), base=1010, n=1, svc=D(2026, 3, 9))
    w.load(first, None)
    w.load(other_activity(D(2026, 6, 1), base=1020, svc=D(2026, 5, 4)),
           [F.ar_row(claim=F.claim_id(312), link=lk, status="Rejected", current=150, aging=D(2026, 6, 1), svc=svc)])
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA7ctl " + w.kind, o)
    listed(o, "ZZ00T0312|2026-04-06|99213", "REJECTED_PRE_PAYER")


def test_NA7_b_an_old_rejected_status_past_the_limit(wf):
    """NA7 with service 2026-03-02 (limit 2026-05-31, passed by 2026-06-10): no item; the audit counts it to 2028-05-30 (NA2
    with it: a fresh Rejected status would make an item that expires on 2026-05-31)."""
    w = wf
    s = w.s
    svc = D(2026, 3, 2)
    lk = F.link_no(312)
    usual_835(s, "99213", 80, 150, base=920)
    first = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Rejected")]
    first += other_activity(D(2026, 3, 9), base=1010, n=1, svc=D(2026, 2, 2))
    w.load(first, None)
    w.load(other_activity(D(2026, 6, 1), base=1020), None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA7b " + w.kind, o)
    ln = gap(o, "link:90000312|2026-03-02|99213", cents=8000, sized=1, held_as="no_item")
    assert ln["deadline"] == "2028-05-30"
    assert claim_items(o) == []


# ============================================================================================ NA8
def test_NA8_a_patient_row_on_the_claims_link_hides_the_claim_from_g8(w):
    """Blue Cross EMA claim 305: 99213 $150 on 2026-03-02, charged 2026-03-04, Payment Pending. The patient's $30 copay was
    posted 2026-03-02 on the same claim link with payer 'Patient'. No answer. Today 2026-06-10."""
    s = w.s
    svc = D(2026, 3, 2)
    lk = F.link_no(305)
    usual_835(s, "99213", 80, 150, base=930)
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            F.production_row(link=lk, cpt="99213", payer="Patient", pat_paid=30, svc=svc, posted=D(2026, 3, 2), status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1030)
    w.load(rows, None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA8 " + w.kind, o)
    gap(o, "link:90000305|2026-03-02|99213", cents=8000, sized=1, charge=12000, held_as="no_item")
    assert claim_items(o) == []
    flags = s.conn.execute("SELECT MAX(COALESCE(flags, 0) & 17), SUM(ins_charges), SUM(balance) FROM ema_lines WHERE link = ?",
                           (lk,)).fetchone()
    assert flags[0] == 16 and flags[1] > 0 and flags[2] > 0       # the patient-side row's flag: G8's HAVING drops the claim
    assert (o["meta"]["ema:unanswered_unseen"] or {}).get("n", 0) == 0


# ============================================================================================ NA9
def _na9_g8(w, worked: bool = False):
    s = w.s
    svc = D(2026, 3, 2)
    lk = F.link_no(313)
    usual_835(s, "99213", 80, 150, base=940)
    usual_835(s, "17000", 70, 120, base=945)
    base = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            charge(lk, cpt="17000", amount=120, svc=svc, posted=D(2026, 3, 4), status="Payment Pending")]
    ar = [F.ar_row(claim=F.claim_id(313), link=lk, status="Payment Pending", current=150, aging=D(2026, 5, 1), svc=svc),
          F.ar_row(claim=F.claim_id(313), link=lk, status="Payment Pending", current=120, aging=D(2026, 5, 1), svc=svc, cpt="17000")]
    w.load(base + other_activity(D(2026, 5, 1), base=1040), ar)
    det = w.run("2026-05-10")
    o1 = observe(w, "2026-05-10", det)
    if worked:
        from remitwatch import actions
        fid = s.conn.execute("SELECT finding_id FROM findings WHERE signal='NO_ANSWER'").fetchone()[0]
        assert actions.apply_status(s.conn, fid, "in_progress", notes=F.NOTES[0], actor=F.STAFF[0], at="2026-05-12T15:00:00+00:00")
        s.conn.commit()
    # June's Production holds the same services again with EMA's paper check of 2026-05-20: $280 on 99213, nothing on 17000
    rows2 = base + [pay(lk, "PAPER-313", 280, cpt="99213", svc=svc, posted=D(2026, 5, 20), status="Payment Pending")]
    w.load(rows2 + other_activity(D(2026, 6, 1), base=1040), None)
    det = w.run("2026-06-10")
    return o1, observe(w, "2026-06-10", det), det


def test_NA9_a_paper_check_on_one_line_drops_the_g8_claim_item_and_leaves_the_other_line_on_no_list(w):
    """Blue Cross claim ZZ00T0313C001, 2026-03-02: 99213 $150 and 17000 $120, charged 2026-03-04, never answered: G8 lists
    it on 2026-05-10 (both lines listed). EMA then posts a paper check on 2026-05-20: $280 on 99213 (a $130 credit), nothing
    on 17000. Today 2026-06-10: G8 no longer raises the claim (a line is answered), the item is gone (no state rule closed
    it), and 17000's $120 is a gap with no item. The credit is its own item."""
    o1, o2, _det = _na9_g8(w)
    show("NA9 run1 " + w.kind, o1)
    show("NA9 run2 " + w.kind, o2)
    listed(o1, "ZZ00T0313|2026-03-02|17000", "NO_ANSWER")
    listed(o1, "ZZ00T0313|2026-03-02|99213", "NO_ANSWER")
    gap(o2, "ZZ00T0313|2026-03-02|17000", cents=7000, sized=1, charge=12000, held_as="no_item")
    assert claim_items(o2) == []                                # deleted, not closed: no state rule ran on it
    assert [(x["signal"], x["work_state"]) for x in o2["items"] if (x["pcn"] or "").startswith("ZZ00T0313")] == \
        [("CREDIT_BALANCE", "work_now")]


def test_NA9_b_the_same_with_a_person_working_the_item(wf):
    """NA9 with a person's status (Started, a note) on the NO_ANSWER item before the paper check: the item is kept for the
    person (stale, in_progress, work_now) but leaves Work now (the pages ask live=1) and the audit's index (a stale item
    holds a line only by a decision): 17000 is a gap with no item."""
    o1, o2, _det = _na9_g8(wf, worked=True)
    show("NA9worked " + wf.kind, o2)
    gap(o2, "ZZ00T0313|2026-03-02|17000", cents=7000, sized=1, held_as="no_item")
    it = claim_items(o2)
    assert [(x["signal"], x["status"], x["work_state"], x["state_rule"], x["stale"]) for x in it] == \
        [("NO_ANSWER", "in_progress", "work_now", "person_started", 1)]


def test_NA9_c_the_837_claim_answered_in_ema_on_one_line(w):
    """NA9 through the 837 pass: Anthem claim ZZ00T0336C001 (2026-03-02) sent 2026-03-04 with 99213 $150 and 17000 $120; no
    835 answers it. EMA posts a paper check of $280 on 99213 on 2026-05-20 and nothing on 17000; the A/R lists 17000's $120.
    P2 reads EMA's postings as the claim's answer (837_answered_in_ema): no item; 17000 is a gap."""
    from tests.test_837_sends import clm837, send
    s = w.s
    svc = D(2026, 3, 2)
    lk = F.link_no(336)
    usual_835(s, "99213", 80, 150, base=1090)
    usual_835(s, "17000", 70, 120, base=1095)
    send(s, w.d, [clm837(F.claim_id(336), [("99213", "150.00", "20260302"), ("17000", "120.00", "20260302")],
                         who=F.x12_name(0))], "20260304")
    remit(s, trace=F.check_no(1099), paid_on="2026-06-01",
          claims=[{"pcn": F.claim_id(1099), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), payer="Anthem", primary="Anthem",
                   status="Payment Pending"),
            charge(lk, cpt="17000", amount=120, svc=svc, posted=D(2026, 3, 4), payer="Anthem", primary="Anthem",
                   status="Payment Pending"),
            pay(lk, "PAPER-336", 280, cpt="99213", svc=svc, posted=D(2026, 5, 20), payer="Anthem", primary="Anthem",
                status="Payment Pending")]
    rows += other_activity(D(2026, 6, 1), base=1100)
    ar = [F.ar_row(claim=F.claim_id(336), link=lk, status="Payment Pending", current=120, aging=D(2026, 6, 1), svc=svc,
                   cpt="17000", primary="Anthem")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA9c " + w.kind, o)
    gap(o, "ZZ00T0336|2026-03-02|17000", cents=7000, sized=1, held_as="no_item")
    assert claim_items(o) == []
    assert o["counts"].get("837_answered_in_ema") == 1


def test_NA9_d_one_line_denied_in_ema_the_other_open(w):
    """Claim ZZ00T0333C001 (Blue Cross, 2026-03-02): 99213 $150 and 17000 $120; G8 lists it on 2026-05-10. Then EMA posts
    Blue Cross's paper answer on 99213 only: $0 and CO-197 written off; nothing on 17000. C5 lists 99213's denial (one
    EMA_DENIED item that lists only that line); 17000 is a gap with no item."""
    s = w.s
    svc = D(2026, 3, 2)
    lk = F.link_no(333)
    usual_835(s, "99213", 80, 150, base=970)
    usual_835(s, "17000", 70, 120, base=975)
    base = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Payment Pending"),
            charge(lk, cpt="17000", amount=120, svc=svc, posted=D(2026, 3, 4), status="Payment Pending")]
    ar = [F.ar_row(claim=F.claim_id(333), link=lk, status="Payment Pending", current=150, aging=D(2026, 5, 1), svc=svc),
          F.ar_row(claim=F.claim_id(333), link=lk, status="Payment Pending", current=120, aging=D(2026, 5, 1), svc=svc, cpt="17000")]
    w.load(base + other_activity(D(2026, 5, 1), base=1070), ar)
    det = w.run("2026-05-10")
    o1 = observe(w, "2026-05-10", det)
    listed(o1, "ZZ00T0333|2026-03-02|17000", "NO_ANSWER")
    rows2 = base + [pay(lk, "PAPER-333", 0, cpt="99213", svc=svc, posted=D(2026, 5, 20), status="Payment Pending"),
                    adj(lk, "CO-197", 150, cpt="99213", svc=svc, posted=D(2026, 5, 20), status="Payment Pending")]
    rows2 += other_activity(D(2026, 6, 1), base=1070)
    w.load(rows2, None)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA9d run2 " + w.kind, o)
    gap(o, "ZZ00T0333|2026-03-02|17000", cents=7000, sized=1, held_as="no_item")
    assert claim_items(o) == []
    den = [x for x in o["items"] if x["signal"] == "EMA_DENIED"]
    assert [(x["code"], x["work_state"]) for x in den] == [("99213", "work_now")]
    assert the(o, "ZZ00T0333|2026-03-02|99213", "auto_written_off_appealable")["list"] == "listed"


def _na9e(w, with_ar: bool):
    from tests.test_837_sends import HUMANA, clm837, send
    s = w.s
    svc = D(2026, 3, 2)
    lk = F.link_no(334)
    send(s, w.d, [clm837(F.claim_id(334), [("99213", "150.00", "20260302")], payer=HUMANA, who=F.x12_name(0))], "20260304")
    remit(s, trace=F.check_no(991), paid_on="2026-06-01",
          claims=[{"pcn": F.claim_id(991), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), payer="Humana", primary="Humana",
                   status="Payment Pending")]
    rows += other_activity(D(2026, 4, 30), base=1075, svc=D(2026, 3, 20))
    ar = [F.ar_row(claim=F.claim_id(334), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc,
                   primary="Humana")] if with_ar else None
    w.load(rows, ar)
    det = w.run("2026-06-10")
    return observe(w, "2026-06-10", det)


def test_NA9_e_a_claim_no_source_can_show_is_set_aside_as_cant_check(w):
    """Claim ZZ00T0334C001 sent to Humana 2026-03-04 (no Humana 835 on file at all); Blue Cross's 835s run to 2026-06-01;
    EMA's Production is of 2026-04-30 (stale by 2026-06-10); the A/R of 2026-06-01 lists the claim. P2 lists NO_ANSWER and
    the states set it aside (cant_check_no_source): the line is a gap held as cant_check."""
    o = _na9e(w, True)
    show("NA9e " + w.kind, o)
    ln = gap(o, "ZZ00T0334|2026-03-02|99213", cents=0, sized=0, charge=15000, held_as="cant_check")
    it = claim_items(o)
    assert [(x["signal"], x["work_state"], x["state_rule"]) for x in it] == [("NO_ANSWER", "cant_check", "cant_check_no_source")]
    assert ln["finding_id"] == it[0]["finding_id"]


def test_NA9_e2_the_same_with_no_ar_row_is_held_as_no_item(wf):
    """NA9e with no A/R row: the audit's key is link:<n>, the item's bill is the 837's (NA5): held as no_item."""
    o = _na9e(wf, False)
    show("NA9e2 " + wf.kind, o)
    gap(o, "link:90000334|2026-03-02|99213", cents=0, sized=0, charge=15000, held_as="no_item")
    assert [(x["signal"], x["work_state"]) for x in claim_items(o)] == [("NO_ANSWER", "cant_check")]


def test_NA9_f_the_one_route_to_claim_paid_in_ema_ends_as_a_credit_refund_instead(w):
    """A try at the state rule the map names (claim_paid_in_ema: EMA's payments since the send above $0 and the claim's
    balance $0 or less, so a credit on one line nets out an open line). It needs an item detection still raises after EMA
    posted a payment: G8, P1 and P2 all stop raising the claim once EMA shows a payment, but C3f raises a claim the A/R
    newest calls Rejected without reading EMA's payments. Claim ZZ00T0337C001 (Blue Cross, 2026-04-06): 99213 $150 and 17000
    $120, Rejected on the A/R of 2026-06-01; a paper check of $280 posted on 99213 on 2026-05-20 (a $130 credit). The claim
    nets to -$10. Run: the states give the credit first (credit_refund, Work now), never claim_paid_in_ema, and 17000's $120
    stays listed by the claim item (whose next step is the refund). The state closure is not reproduced."""
    s = w.s
    svc = D(2026, 4, 6)
    lk = F.link_no(337)
    usual_835(s, "99213", 80, 150, base=1120)
    usual_835(s, "17000", 70, 120, base=1125)
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 4, 8), status="Rejected"),
            charge(lk, cpt="17000", amount=120, svc=svc, posted=D(2026, 4, 8), status="Rejected"),
            pay(lk, "PAPER-337", 280, cpt="99213", svc=svc, posted=D(2026, 5, 20), status="Rejected")]
    rows += other_activity(D(2026, 6, 1), base=1130)
    ar = [F.ar_row(claim=F.claim_id(337), link=lk, status="Rejected", current=120, aging=D(2026, 6, 1), svc=svc, cpt="17000")]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    o = observe(w, "2026-06-10", det)
    show("NA9f " + w.kind, o)
    it = claim_items(o)
    assert [(x["signal"], x["work_state"], x["state_rule"], x["status"]) for x in it] == \
        [("REJECTED_PRE_PAYER", "work_now", "credit_refund", "open")]
    ln = listed(o, "ZZ00T0337|2026-04-06|17000", "REJECTED_PRE_PAYER")
    assert ln["finding_id"] == it[0]["finding_id"]
    assert not [x for x in o["items"] if x["state_rule"] == "claim_paid_in_ema"]


# ============================================================================================ NA10
def _na10(w, *, dtm472: bool, early_check: bool):
    s = w.s
    svc = D(2026, 3, 2)
    S = svc.isoformat()
    lk = F.link_no(314)
    usual_835(s, "99213", 80, 150, base=950)
    extra = {} if dtm472 else {"service_date": None, "service_period_start": S, "service_period_end": S}
    remit(s, trace=F.check_no(314), paid_on="2026-03-28",
          claims=[{"pcn": F.claim_id(314), "lines": [(S, "99213", 150, 80, [("CO", "45", 70)], extra)]}])
    rows = [charge(lk, cpt="99213", amount=150, svc=svc, posted=D(2026, 3, 4), status="Payment Pending")]
    if early_check:
        rows += other_activity(D(2026, 3, 10), base=1056, n=1, svc=D(2026, 2, 2))
    rows += other_activity(D(2026, 6, 1), base=1050)
    ar = [F.ar_row(claim=F.claim_id(314), link=lk, status="Payment Pending", current=150, aging=D(2026, 6, 1), svc=svc)]
    w.load(rows, ar)
    det = w.run("2026-06-10")
    return observe(w, "2026-06-10", det)


def s_line(o):
    return [x for x in o["lines"] if x["key"].startswith("ZZ00T0314") and x["category"] != CAT]


def test_NA10_an_835_line_dated_by_its_service_period_only_is_never_answered_in_the_audit(w):
    """Blue Cross's 835 of 2026-03-28 for ZZ00T0314C001: one line, 99213, charge $150, paid $80, CO-45 $70, dated by its
    service period (DTM*150/151 2026-03-02) with no DTM*472. EMA charged it on claim 314 and never posted the payment.
    Detection lists the payment to post (REMIT_NOT_POSTED, work_now); the audit counts the line as never answered, a gap."""
    o = _na10(w, dtm472=False, early_check=False)
    show("NA10 " + w.kind, o)
    gap(o, "ZZ00T0314|2026-03-02|99213", cents=8000, sized=1, held_as="no_item")
    rnp = [x for x in o["items"] if x["signal"] == "REMIT_NOT_POSTED" and x["pcn"] == F.claim_id(314)]
    assert [(x["work_state"], x["svc"]) for x in rnp] == [("work_now", "2026-03-02")]
    got = s_line(o)
    assert got == []                                            # sc_svc has no row for the line: no service date


def test_NA10_control_dated_by_dtm472_the_line_is_answered(wf):
    o = _na10(wf, dtm472=True, early_check=False)
    show("NA10ctl " + wf.kind, o)
    assert the(o, "ZZ00T0314|2026-03-02|99213") is None


def test_NA10_b_with_ema_posting_earlier_checks_the_money_is_counted_under_the_wrong_kind(w):
    """With an EMA check posted 2026-03-10 (so the 835 is inside the span EMA's Production covers): dated by DTM*472 the
    audit lists the line as money to post (REMIT_NOT_POSTED holds it); dated by its period only, the audit counts it as
    never answered instead, a gap."""
    o = _na10(w, dtm472=False, early_check=True)
    show("NA10b " + w.kind, o)
    gap(o, "ZZ00T0314|2026-03-02|99213", cents=8000, sized=1, held_as="no_item")
    assert s_line(o) == []


def test_NA10_b_control_dated_by_dtm472_the_money_to_post_is_listed(wf):
    o = _na10(wf, dtm472=True, early_check=True)
    show("NA10bctl " + wf.kind, o)
    assert the(o, "ZZ00T0314|2026-03-02|99213") is None
    ln = the(o, "ZZ00T0314|2026-03-02|99213", "era_payment_not_posted")
    assert ln["list"] == "listed" and ln["signal"] == "REMIT_NOT_POSTED"
