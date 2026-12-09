"""SCRATCH (never committed): reproduce, with invented data, each mechanism a reader proposed for the self-audit's
takeback gaps (taken_back_in_window, "a payment taken back, never paid again"), and try to refute it. Every scenario runs
the real detection (Detector.run) and the real weekly self-audit (selfcheck.self_audit, force=True) on a store fed with
real 835 text (the repository's own builders, ingested by Store.ingest_835_paths), then reads detection's items (signal,
work_state, state_rule) and the audit's lines (selfcheck_audit_items: list, key, cents, deadline) with how a gap is held
(selfcheck._held_as over _line_entries, as the summary's gaps_by_holding counts it).

Everything is invented: claim ids (ZZ00T000xC001, TEST1234C1), payer claim numbers (PCX1...), member ids (W555...), check
numbers (660000004...), payer ids (ANTHM is the repository's own test payer; ANTH2, MCRKY, KYMCD, TGAP1 are invented) and
amounts. Each test runs on the server's file store and the serverless compact store."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import REVERSALS_NOT_ON_FILE_META, Detector, ensure_schema  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_features import NPI  # noqa: E402
from tests.test_remitwatch import remit as remit_text  # noqa: E402

TODAY = "2026-11-24"
WHO = "ELM*BO****MI*W55500302"           # an invented patient (name and member id)
CH, PAY = "1800.00", "1200.00"           # a procedure-sized charge and payment (17311)
SALT_HEX = "5e1fc0ffee" * 6 + "0123"
K1 = "ZZ00T0001|2026-06-01|17311"        # the audit's key of the scenario's service (bill, date of service, code)
ANTHEM_END = "2028-09-01"                # Anthem commercial's 730-day window, counted from the takeback of 2026-09-01


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_TODAY", "REMITWATCH_MEMORY_BUDGET_MB", "REMITWATCH_MAX_SECONDS", "REMITWATCH_CYCLE_BUDGET_SECONDS",
              "REMITWATCH_STALE_DAYS", "REMITWATCH_AUDIT_WASTED_ITEMS", "REMITWATCH_AUDIT_GAP_CENTS", "REMITWATCH_STATE_DIR",
              "DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL",
              "TRIZETTO_SFTP_USER", "SRFAX_ACCESS_ID", "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    sc._GROUPS.clear()


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


# ------------------------------------------------------------------------------------------------ 835 text builders
def sv(code, charge, paid, units=1, cas="", dos="20260601", allowed=None, mods="", orig=""):
    """One service line (SVC, DTM 472, its CAS, AMT B6); orig is SVC06 (the code billed, when the payer names another)."""
    out = f"SVC*HC:{code}{':' + mods if mods else ''}*{charge}*{paid}**{units}{'*HC:' + orig if orig else ''}~DTM*472*{dos}~{cas}"
    return out + (f"AMT*B6*{allowed}~" if allowed else "")


def clm(pcn, status, charge, paid, lines="", who=WHO, ctl="PCX1", dos="20260601", claim_cas="", cfi="12", freq="1"):
    """One claim (CLP): status is CLP02, ctl the payer's claim number (CLP07), cfi the filing indicator (CLP06)."""
    return (f"CLP*{pcn}*{status}*{charge}*{paid}*0.00*{cfi}*{ctl}*11*{freq}~NM1*QC*1*{who}~NM1*82*2*TEST PROVIDER*****XX*{NPI}~"
            f"DTM*232*{dos}~{claim_cas}{lines}")


def paid(pcn, paid_=PAY, code="17311", ctl="PCX1", status="1", cfi="12", orig="", charge=CH, dos="20260601", who=WHO):
    co = f"{float(charge) - float(paid_):.2f}"
    return clm(pcn, status, charge, paid_, sv(code, charge, paid_, 1, f"CAS*CO*45*{co}~", dos, allowed=paid_, orig=orig), who=who,
               ctl=ctl, dos=dos, cfi=cfi)


def reversal(pcn, paid_=PAY, code="17311", ctl="PCX1", cfi="12", orig="", charge=CH, dos="20260601", who=WHO):
    co = f"{float(charge) - float(paid_):.2f}"
    return clm(pcn, "22", f"-{charge}", f"-{paid_}", sv(code, f"-{charge}", f"-{paid_}", -1, f"CAS*CO*45*-{co}~", dos, orig=orig),
               who=who, ctl=ctl, dos=dos, cfi=cfi)


def zero(pcn, cas, code="17311", ctl="PCX2", status="1", allowed=None, cfi="12", charge=CH, dos="20260601", who=WHO):
    """The payer's answer paying $0, with these CAS segments on the line."""
    return clm(pcn, status, charge, "0.00", sv(code, charge, "0.00", 1, cas, dos, allowed=allowed), who=who, ctl=ctl, dos=dos, cfi=cfi)


class World:
    """One store of either kind, fed remittance files one at a time, then detection and the weekly self-audit."""

    def __init__(self, tmp_path, kind: str):
        self.tmp, self.n, self.kind = tmp_path, 0, kind
        self.store = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
        ensure_schema(self.store.conn)

    @property
    def conn(self):
        return self.store.conn

    def remit(self, claims: list[str], pay_date: str, payer: str = "ANTHEM", payer_id: str = "ANTHM", plb: str = "",
              trace_of: int | None = None) -> None:
        self.n += 1
        self.last = (claims, pay_date, payer, payer_id, plb, self.n)
        p = self.tmp / f"r{self.n:04d}.RMT"
        data = remit_text("".join(claims), "100.00", payer=payer, payer_id=payer_id, seg_count=99, isa_ctrl=f"{self.n:09d}",
                          pay_date=pay_date, plb=plb)
        if trace_of is not None:        # the trace number (TRN02) of an earlier file: another copy of that payment
            data = data.replace(f"TRN*1*TRACE{self.n:09d}*".encode(), f"TRN*1*TRACE{trace_of:09d}*".encode())
        p.write_bytes(data)
        self.store.ingest_835_paths([str(p)])

    def again(self, pay_date: str | None = None) -> None:
        """The last remittance delivered again as another file (its own ISA control number), with the same payer and trace
        number; on the same payment date unless another is given."""
        claims, day, payer, payer_id, plb, n = self.last
        self.remit(claims, pay_date or day, payer, payer_id, plb, trace_of=n)

    def usual(self, code="17311", charge=CH, allowed=PAY, n=25, payer="ANTHEM", payer_id="ANTHM", cfi="12", start=900):
        """The payer's usual payment for the code: n invented patients' paid one-unit lines (DOS 2026-02-01)."""
        co = f"{float(charge) - float(allowed):.2f}"
        cl = [clm(f"ZZ00T{start + i:04d}C001", "1", charge, allowed, sv(code, charge, allowed, 1, f"CAS*CO*45*{co}~", "20260201",
                                                                         allowed=allowed),
                  who=f"U{i}*X****MI*W5550{start + i:04d}", ctl=f"U{start + i}", dos="20260201", cfi=cfi) for i in range(n)]
        self.remit(cl, "20260215", payer=payer, payer_id=payer_id)

    def run(self, today: str = TODAY, run_id: str = "r1") -> dict:
        self.det = Detector(self.store, run_id=run_id, today=today)
        self.det.run()
        self.summary = sc.self_audit(self.conn, today=today, force=True)
        return self.summary

    # ---------------------------------------------------------------------------------------------- what happened
    def items(self, like: str = "ZZ00T000%") -> list[dict]:
        cur = self.conn.execute("""SELECT finding_id, signal, category, patient_control_number AS pcn, procedure_code AS code,
                                          original_procedure_code AS opc, service_date AS svc, status, work_state, state_rule,
                                          shortfall_cents AS cents, auto_note, appeal_deadline, COALESCE(stale, 0) AS stale
                                   FROM findings WHERE patient_control_number LIKE ? ORDER BY finding_id""", (like,))
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]

    def sigs(self, like: str = "ZZ00T000%") -> list[tuple]:
        """The live items on the scenario's bills: (signal, claim id, code, work_state, state_rule, cents)."""
        return sorted((i["signal"], i["pcn"], i["code"], i["work_state"], i["state_rule"], i["cents"])
                      for i in self.items(like) if not i["stale"])

    def lines(self, category: str = "taken_back_in_window") -> list[dict]:
        """The newest audit's lines of a category, in every list, with how a gap is held (_held_as over _line_entries)."""
        idx = sc._item_index(self.conn)
        out = []
        for lst in sc.AUDIT_LISTS:
            for g in sc.audit_lists(self.conn, lst, limit=10_000):
                if g["category"] != category:
                    continue
                row = {"list": lst, "key": g["key"], "cents": g["cents"], "deadline": g["deadline"], "finding_id": g["finding_id"]}
                if lst == "gap":
                    row["held_as"] = sc._held_as(sc._line_entries(idx, {"key": g["key"], "category": category}))[0]
                out.append(row)
        return out

    def gaps(self) -> list[tuple]:
        """The takeback gaps: (key, cents, deadline, held_as)."""
        return [(x["key"], x["cents"], x["deadline"], x["held_as"]) for x in self.lines() if x["list"] == "gap"]

    def listed(self) -> list[tuple]:
        return [(x["key"], x["cents"]) for x in self.lines() if x["list"] == "listed"]

    def other_lines(self, like: str = "ZZ00T000") -> list[tuple]:
        """Every audit line of the scenario's bills outside the takeback kind: (list, key, category, cents)."""
        return [(lst, g["key"], g["category"], g["cents"]) for lst in sc.AUDIT_LISTS for g in sc.audit_lists(self.conn, lst, limit=10_000)
                if g["category"] != "taken_back_in_window" and str(g["key"]).startswith(like)]

    def holding(self) -> list[dict]:
        """The summary's gaps_by_holding as self_audit stored it."""
        return self.summary.get("gaps_by_holding")

    def not_on_file(self) -> dict:
        r = self.conn.execute("SELECT value FROM meta WHERE key = ?", (REVERSALS_NOT_ON_FILE_META,)).fetchone()
        nof = json.loads(r[0]) if r and r[0] else {}
        return {k: nof.get(k) for k in ("cents", "lines", "older_cents", "older_lines")}

    def report(self) -> str:
        return (f"\n  items: {self.sigs()}\n  takeback lines: {self.lines()}\n  other lines: {self.other_lines()}"
                f"\n  gaps_by_holding: {self.holding()}\n  not on file: {self.not_on_file()}")


# ------------------------------------------------------------------------------------------------ EMA rows (invented)
def ema_world(w: World, *, balance: int, ins_paid: int, status_class: str, pays: list[tuple], pat_paid: int | None = None) -> None:
    """EMA's line of the scenario's service (link 5001, bill ZZ00T0001, 17311 on 2026-06-01) and its insurance postings:
    (check, posted, payer, cents, in_835, role)."""
    c = w.conn
    er.ensure_schema(c)
    c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    c.execute("""INSERT OR REPLACE INTO ema_link_map (link, bill, claim_id, method, votes, total, conflict, facility)
                 VALUES (5001, 'ZZ00T0001', 'ZZ00T0001C001', 'test', 1, 1, 0, 0)""")
    c.execute("INSERT OR REPLACE INTO ema_claim_links (claim_id, link, bill) VALUES ('ZZ00T0001C001', 5001, 'ZZ00T0001')")
    row = dict(link=5001, svc="2026-06-01", cpt="17311", bill="ZZ00T0001", claim_id="ZZ00T0001C001", payer_group="Anthem / BCBS",
               payer_kind="commercial", charges=180000, ins_charges=180000, ins_paid=ins_paid, contractual=0, noncontractual=0,
               nonroutine=0, balance=balance, facility=0, ins_answer_rows=1, status_class=status_class,
               first_charge_posted="2026-06-02", as_of="2026-11-20", last_posted=max(p[1] for p in pays) if pays else None)
    if pat_paid is not None:
        row["pat_paid_joined"] = pat_paid
    c.execute(f"INSERT OR REPLACE INTO ema_lines ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    for check, posted, payer, cents, in835, role in pays:
        c.execute("""INSERT OR REPLACE INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, role, ins_paid, rows, in_835)
                     VALUES (5001, '2026-06-01', '17311', ?, ?, ?, ?, ?, 1, ?)""", (check, posted, payer, role, cents, in835))
    c.commit()


ORIGINAL_POSTED = ("880000001", "2026-06-16", "Anthem", 120000, 1, "primary")       # EMA posted the payment from its 835
TAKEBACK_POSTED = ("880000003", "2026-09-02", "Anthem", -120000, 1, "primary")      # EMA posted the reversal from its 835


def void_837(w: World, pcn: str, day: str) -> None:
    """A claim file the practice sent (837) for this claim id, frequency 8: a void."""
    from remitwatch import x12_837
    x12_837.ensure_schema(w.conn)
    w.conn.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name,
                      service_date, total_charge_cents) VALUES (?,?,?,?,?,?,?)""", (f"K837-{day}", pcn, day, "8", "ANTHEM", "2026-06-01", 180000))
    w.conn.commit()


# ------------------------------------------------------------------------------------------------ scenario parts
def base(w: World) -> None:
    """Anthem's usual for 17311 is $1,200 (25 invented lines); it pays ZZ00T0001C001's 17311 $1,200 on 2026-06-15."""
    w.usual()
    w.remit([paid("ZZ00T0001C001")], "20260615")


def taken(w: World) -> None:
    """base, then Anthem reverses that payment (CLP02 22) on 2026-09-01 and nothing else is on file."""
    base(w)
    w.remit([reversal("ZZ00T0001C001")], "20260901")


def world(tmp_path, kind, build, today: str = TODAY) -> World:
    w = World(tmp_path, kind)
    build(w)
    w.run(today)
    check_holding(w)
    return w


def check_holding(w: World) -> None:
    """The summary's gaps_by_holding (every kind's gaps of money to recover) is this kind's gaps by held_as: in these
    scenarios no other kind has a gap."""
    agg: dict = {}
    for _key, cents, _d, held in w.gaps():
        n, c = agg.get(held, (0, 0))
        agg[held] = (n + 1, c + cents)
    assert {d["held_as"]: (d["n"], d["cents"]) for d in w.holding()} == agg, w.report()


# ================================================================================================ control
def test_control_a_plain_takeback_is_listed(tmp_path, kind):
    w = world(tmp_path, kind, taken)
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 120000)], w.report()
    assert w.listed() == [(K1, 120000)] and w.gaps() == [], w.report()
    # the audit's window is the TAKEBACK's own (Anthem's 730 days from the takeback)
    assert [i["appeal_deadline"] for i in w.items()] == [ANTHEM_END] == [x["deadline"] for x in w.lines()]


# ================================================================================================ TB1
@pytest.mark.parametrize("carc", ["27", "45"])
def test_tb1_a_whole_claim_redenial_after_the_reversal_is_listed_on_the_claim_item_the_takeback_kind_cannot_see(tmp_path, kind, carc):
    """Reversed, then the claim denied as a whole (CLP02 4) with its line ($0, CO-27 or CO-45). Detection: no TAKEBACK (the
    payer's new answer), CLAIM_DENIED_UNPAID in Work now, naming no code. The audit: a takeback gap of $1,200, no_item.
    The audit's own denial rule finds the same line and holds it by the whole-claim item ('whole'); one per kind keeps the
    takeback line (CATEGORY_ORDER), whose held test reads the service only."""
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001"), zero("ZZ00T0001C001", f"CAS*CO*{carc}*{CH}~", status="4")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("CLAIM_DENIED_UNPAID", "ZZ00T0001C001", None, "work_now", "open", 120000)], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()
    assert w.holding() == [{"held_as": "no_item", "n": 1, "cents": 120000}]
    idx = sc._item_index(w.conn)
    assert sc._covered(idx["whole"].get("ZZ00T0001")) == "listed"            # the claim item holds the bill
    raw = sorted((x["category"], x["cents"], x.get("held")) for x in sc._cov_all(w.conn, TODAY, idx)["lines"] if x["key"] == K1)
    if carc == "27":
        # the audit's own denial rule finds the line too, held by the whole-claim item; one per kind keeps the takeback's
        assert raw == [("denial_in_window", 120000, "listed"), ("taken_back_in_window", 120000, None)], raw
    else:
        # CO-45 is routine to the audit's denial rule: only the takeback rule counts the line
        assert raw == [("taken_back_in_window", 120000, None)], raw


def test_tb1_the_proposed_fix_needs_the_rules_own_held_too(tmp_path, kind, monkeypatch):
    """The reader's fix lets _line_entries read idx['whole'] for takebacks. self_audit sorts lines into listed and gap by
    the 'held' each rule set, and _cov_takebacks sets it with _held (the service's items only): _line_entries alone renames
    the gap's holding but leaves the gap; with the rule's own held read through _line_entries too, the line is listed."""
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001"), zero("ZZ00T0001C001", f"CAS*CO*27*{CH}~", status="4")], "20260901")
    w = World(tmp_path, kind)
    build(w)
    w.run()
    monkeypatch.setattr(sc, "DENIAL_CATEGORIES", sc.DENIAL_CATEGORIES + ("taken_back_in_window",))
    w.summary = sc.self_audit(w.conn, today=TODAY, force=True)
    # still a gap, now named as held by a Work now item
    assert [(k, c, h) for k, c, _d, h in w.gaps()] == [(K1, 120000, "work_now")], w.report()
    assert w.holding() == [{"held_as": "work_now", "n": 1, "cents": 120000}]
    real = sc._cov_takebacks
    monkeypatch.setattr(sc, "_cov_takebacks", lambda facts, idx: [sc._line_held(idx, x) for x in real(facts, idx)])
    w.summary = sc.self_audit(w.conn, today=TODAY, force=True)
    assert w.gaps() == [] and w.listed() == [(K1, 120000)], w.report()


def test_tb1_control_a_claim_level_status_4_with_no_line_leaves_the_takeback_listed(tmp_path, kind):
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001"), clm("ZZ00T0001C001", "4", CH, "0.00", "", ctl="PCX2", claim_cas=f"CAS*CO*27*{CH}~")],
                "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("CLAIM_DENIED_UNPAID", "ZZ00T0001C001", None, "work_now", "open", None),
                        ("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 120000)], w.report()
    assert w.listed() == [(K1, 120000)] and w.gaps() == [], w.report()


# ================================================================================================ TB2
def test_tb2b_a_reversal_under_another_payer_id_name_and_claim_number_is_paired_with_nothing(tmp_path, kind):
    """Paid by ANTHEM (ANTHM, PCX1); reversed by ANTHEM BLUE CROSS (ANTH2, PCX7). No item; the Data tab counts the $1,200
    as 'older' (ANTH2's first remittance is the reversal itself); the audit's gap is $1,200, no_item."""
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001", ctl="PCX7")], "20260901", payer="ANTHEM BLUE CROSS", payer_id="ANTH2")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()
    assert w.not_on_file() == {"cents": 0, "lines": 0, "older_cents": 120000, "older_lines": 1}
    lk = w.conn.execute("SELECT line_key FROM lines WHERE patient_control_number = 'ZZ00T0001C001' AND paid_cents > 0").fetchone()[0]
    assert w.det.standing.get(lk) == 120000                 # the payment still stands in the ledger


@pytest.mark.parametrize("payer,ctl", [("ANTHEM", "PCX7"), ("ANTHEM BLUE CROSS", "PCX1")])
def test_tb2b_boundary_the_same_payer_name_or_the_same_payer_claim_number_pairs_it(tmp_path, kind, payer, ctl):
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001", ctl=ctl)], "20260901", payer=payer, payer_id="ANTH2")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 120000)], w.report()
    assert w.listed() == [(K1, 120000)] and w.gaps() == [], w.report()


def test_tb2a_a_reversal_of_another_amount_is_paired_with_nothing(tmp_path, kind):
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001", paid_="1150.00")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 115000, ANTHEM_END, "no_item")], w.report()
    assert w.not_on_file() == {"cents": 115000, "lines": 1, "older_cents": 0, "older_lines": 0}


def test_tb2c_a_reversal_whose_payment_is_not_on_file_with_nothing_paid_since(tmp_path, kind):
    def build(w):
        w.usual()
        w.remit([reversal("ZZ00T0001C001")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()
    assert w.not_on_file() == {"cents": 120000, "lines": 1, "older_cents": 0, "older_lines": 0}


# ================================================================================================ TB3
def test_tb3_original_not_on_file_and_its_same_day_correction(tmp_path, kind):
    """Only the 2026-09-01 remittance is on file: -$1,200 (reversal) and +$1,200 (the correction, PCX2). The service is paid
    by the correction; the audit counts a $1,200 gap (N = 0 < P/2), no item, and the Data tab counts the reversal."""
    def build(w):
        w.usual()
        w.remit([reversal("ZZ00T0001C001"), paid("ZZ00T0001C001", ctl="PCX2")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()
    assert w.not_on_file() == {"cents": 120000, "lines": 1, "older_cents": 0, "older_lines": 0}


def _twice(w: World, *, copy: str | None, repaid: bool) -> None:
    """Paid 2026-06-15; reversed 2026-09-01; the reversal again on 2026-09-02, either on another payment (copy None: its own
    trace number) or as a copy of the 09-01 file (copy 'same_day': same trace and date; 'other_day': same trace, 09-02);
    then (repaid) paid again $1,200 on 2026-09-15."""
    taken(w)
    if copy == "same_day":
        w.again()
    elif copy == "other_day":
        w.again("20260902")
    else:
        w.remit([reversal("ZZ00T0001C001")], "20260902")
    if repaid:
        w.remit([paid("ZZ00T0001C001", ctl="PCX2")], "20260915")


def test_tb3_two_reversals_on_two_payments_then_paid_again_net_to_nothing_and_the_audit_is_right(tmp_path, kind):
    """The second reversal comes on another payment (its own trace number): the payer took $1,200 twice and paid $1,200
    again, so the service nets to $0 on file. Detection pairs the first reversal only (the second is 'not on file'), the
    re-payment covers the service: no item. The audit's $1,200 gap is the money the second take left missing."""
    w = world(tmp_path, kind, lambda w: _twice(w, copy=None, repaid=True))
    tx = w.conn.execute("""SELECT COUNT(DISTINCT trace_number), SUM(superseded) FROM transactions
                           WHERE payment_date BETWEEN '2026-09-01' AND '2026-09-02'""").fetchone()
    assert tuple(tx) == (2, 0)                                # two payments, both standing
    net = w.conn.execute("SELECT SUM(paid_cents) FROM lines WHERE patient_control_number = 'ZZ00T0001C001'").fetchone()[0]
    assert net == 0
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 120000, "2028-09-02", "no_item")], w.report()
    assert w.not_on_file() == {"cents": 120000, "lines": 1, "older_cents": 0, "older_lines": 0}


def test_tb3_a_copy_of_the_reversal_file_with_the_same_trace_and_date_is_dropped_at_ingest(tmp_path, kind):
    """The same remittance delivered again (another file, same payer, trace number, payment date and content) is skipped
    at ingest by its content fingerprint: one reversal on file, the TAKEBACK listed at P."""
    w = world(tmp_path, kind, lambda w: _twice(w, copy="same_day", repaid=False))
    assert w.conn.execute("SELECT COUNT(*) FROM transactions WHERE payment_date = '2026-09-01'").fetchone()[0] == 1
    assert w.conn.execute("SELECT COUNT(*) FROM files WHERE status = 'duplicate'").fetchone()[0] == 1
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 120000)], w.report()
    assert w.listed() == [(K1, 120000)] and w.gaps() == [], w.report()


def test_tb3_a_copy_with_the_same_trace_but_another_payment_date_stands_and_is_counted_twice(tmp_path, kind):
    """The store hides a copy only when payer, trace number and payment date match: a copy dated otherwise stands. Paid
    again after it: the audit counts a $1,200 gap (the copy counted as a second take), no item."""
    w = world(tmp_path, kind, lambda w: _twice(w, copy="other_day", repaid=True))
    assert w.conn.execute("SELECT SUM(superseded) FROM transactions").fetchone()[0] == 0
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 120000, "2028-09-02", "no_item")], w.report()


def test_tb3_two_reversals_not_paid_again_are_listed_at_twice_the_payment(tmp_path, kind):
    w = world(tmp_path, kind, lambda w: _twice(w, copy=None, repaid=False))
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 120000)], w.report()
    assert w.listed() == [(K1, 240000)] and w.gaps() == [], w.report()
    assert w.not_on_file()["cents"] == 120000


# ================================================================================================ TB4
def to_patient(w: World) -> None:
    base(w)
    w.remit([reversal("ZZ00T0001C001"), zero("ZZ00T0001C001", f"CAS*CO*45*600.00~CAS*PR*1*{PAY}~", allowed=PAY)], "20260901")


def test_tb4_reprocessed_to_the_patients_deductible_is_a_takeback_gap(tmp_path, kind):
    w = world(tmp_path, kind, to_patient)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()


def test_tb4_the_same_when_ema_shows_the_patient_paid_it(tmp_path, kind):
    def build(w):
        to_patient(w)
        ema_world(w, balance=0, ins_paid=0, status_class="paid", pat_paid=120000, pays=[ORIGINAL_POSTED, TAKEBACK_POSTED])
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()


# ================================================================================================ TB5
def cob(w: World, medicare_paid: str = "450.00") -> None:
    taken(w)
    w.remit([paid("ZZ00T0001C001", paid_=medicare_paid, ctl="MC1", cfi="MB")], "20260920", payer="KY MEDICARE", payer_id="MCRKY")


def test_tb5_paid_since_by_another_payer_as_primary_under_half(tmp_path, kind):
    w = world(tmp_path, kind, cob)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 75000, ANTHEM_END, "no_item")], w.report()


@pytest.mark.parametrize("medicare_paid,gap_cents", [("450.00", 75000), ("5.00", 119500)])
def test_tb5_a_takeback_listed_before_is_closed_by_the_other_payers_payment(tmp_path, kind, medicare_paid, gap_cents):
    """Listed on 2026-09-10; Medicare's primary payment arrives on 09-20 and closes it as the takeback's recovery, a token
    $5 as well as $450 (no Medicare usual for the code on file)."""
    w = World(tmp_path, kind)
    taken(w)
    w.run("2026-09-10", run_id="r1")
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 120000)], w.report()
    w.remit([paid("ZZ00T0001C001", paid_=medicare_paid, ctl="MC1", cfi="MB")], "20260920", payer="KY MEDICARE", payer_id="MCRKY")
    w.run(TODAY, run_id="r2")
    check_holding(w)
    it = [i for i in w.items() if i["signal"] == "TAKEBACK"]
    assert [(i["status"], i["work_state"], i["state_rule"]) for i in it] == [("resolved", "done", "auto_closed")], w.report()
    assert f"${medicare_paid}" in it[0]["auto_note"]
    assert w.gaps() == [(K1, gap_cents, ANTHEM_END, "closed_by_remitwatch")], w.report()


def test_tb5_a_token_primary_payment_covers_the_takeback_when_no_usual_sizes_it(tmp_path, kind):
    """Medicare pays $5 as primary: detection reads any standing primary payment as covering the takeback (no item); the
    audit counts $1,195."""
    w = world(tmp_path, kind, lambda w: cob(w, "5.00"))
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 119500, ANTHEM_END, "no_item")], w.report()


def test_tb5_a_token_primary_payment_is_listed_as_an_underpayment_when_its_payers_usual_is_on_file(tmp_path, kind):
    def build(w):
        w.usual(allowed="450.00", payer="KY MEDICARE", payer_id="MCRKY", cfi="MB", start=950)
        cob(w, "5.00")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("UNDERPAID_VS_OWN_RATE", "ZZ00T0001C001", "17311", "work_now", "open", 44500)], w.report()
    assert w.listed() == [(K1, 119500)] and w.gaps() == [], w.report()


# ================================================================================================ TB6
def overpaid(w: World) -> None:
    w.usual(allowed="480.00")
    w.remit([paid("ZZ00T0001C001")], "20260615")
    w.remit([reversal("ZZ00T0001C001"), paid("ZZ00T0001C001", paid_="480.00", ctl="PCX2")], "20260901")


def test_tb6_an_overpayment_taken_back_and_paid_again_at_the_usual_rate(tmp_path, kind):
    w = world(tmp_path, kind, overpaid)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 72000, ANTHEM_END, "no_item")], w.report()


def test_tb6_a_takeback_listed_before_is_closed_by_the_lower_repayment(tmp_path, kind):
    w = World(tmp_path, kind)
    w.usual(allowed="480.00")
    w.remit([paid("ZZ00T0001C001")], "20260615")
    w.remit([reversal("ZZ00T0001C001")], "20260901")
    w.run("2026-10-01", run_id="r1")
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 120000)], w.report()
    w.remit([paid("ZZ00T0001C001", paid_="480.00", ctl="PCX2")], "20261015")
    w.run(TODAY, run_id="r2")
    check_holding(w)
    it = [i for i in w.items() if i["signal"] == "TAKEBACK"]
    assert [(i["status"], i["work_state"], i["state_rule"]) for i in it] == [("resolved", "done", "auto_closed")], w.report()
    assert w.gaps() == [(K1, 72000, ANTHEM_END, "closed_by_remitwatch")], w.report()


def test_tb6_control_a_repayment_below_the_usual_rate_is_listed_as_an_underpayment(tmp_path, kind):
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001"), paid("ZZ00T0001C001", paid_="480.00", ctl="PCX2")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("UNDERPAID_VS_OWN_RATE", "ZZ00T0001C001", "17311", "work_now", "open", 72000)], w.report()
    assert w.listed() == [(K1, 72000)] and w.gaps() == [], w.report()


# ================================================================================================ TB7
@pytest.mark.parametrize("cas", ["CO*45", "OA*23"])
def test_tb7_reprocessed_to_nothing_with_a_reason_no_rule_lists(tmp_path, kind, cas):
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001"), zero("ZZ00T0001C001", f"CAS*{cas}*{CH}~")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()
    if cas == "CO*45":
        # the whole-charge CO-45 candidate was counted out as answered elsewhere: by the payment the reversal took back
        assert w.det.ema_counts.get("co45_answered_elsewhere") == 1


def test_tb7_control_the_same_whole_charge_co45_with_no_payment_before_it_is_listed(tmp_path, kind):
    def build(w):
        w.usual()
        w.remit([zero("ZZ00T0001C001", f"CAS*CO*45*{CH}~")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("DENIED_OTHER", "ZZ00T0001C001", "17311", "work_now", "open", 120000)], w.report()
    assert not w.det.ema_counts.get("co45_answered_elsewhere")


# ================================================================================================ TB8
def test_tb8_paid_again_outside_the_835s_is_done_with_its_proof_and_a_gap_to_the_audit(tmp_path, kind):
    def build(w):
        taken(w)
        ema_world(w, balance=0, ins_paid=120000, status_class="paid",
                  pays=[ORIGINAL_POSTED, TAKEBACK_POSTED, ("660000004", "2026-10-05", "Anthem", 120000, 0, "primary")])
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "done", "repaid_after_takeback", 120000)], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "done")], w.report()


# ================================================================================================ TB9
def test_tb9a_paid_again_under_another_code_on_the_same_claim(tmp_path, kind):
    def build(w):
        w.usual(code="14301")
        w.usual(code="14021", start=950)
        w.remit([paid("ZZ00T0001C001", code="14301")], "20260615")
        w.remit([reversal("ZZ00T0001C001", code="14301"), paid("ZZ00T0001C001", code="14021", ctl="PCX2")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "14301", "done", "takeback_netted", 120000)], w.report()
    assert w.gaps() == [("ZZ00T0001|2026-06-01|14301", 120000, ANTHEM_END, "done")], w.report()


def test_tb9b_billed_again_on_another_bill_of_the_same_patient_and_paid_there(tmp_path, kind):
    def build(w):
        taken(w)
        w.remit([paid("ZZ00T0002C001", ctl="PCX9")], "20260920")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()


@pytest.mark.parametrize("carc,signal", [("18", "DENIED_DUPLICATE_UNPAID"), ("29", "DENIED_TIMELY_FILING")])
def test_tb9c_billed_again_and_denied_there_is_listed_under_the_new_bill_only(tmp_path, kind, carc, signal):
    def build(w):
        taken(w)
        w.remit([zero("ZZ00T0002C001", f"CAS*CO*{carc}*{CH}~", ctl="PCX9")], "20260920")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [(signal, "ZZ00T0002C001", "17311", "work_now", "open", 60000)], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()


# ================================================================================================ TB10
def pr204(w: World) -> None:
    base(w)
    w.remit([reversal("ZZ00T0001C001"), zero("ZZ00T0001C001", f"CAS*PR*204*{CH}~")], "20260901")


def test_tb10_redenied_pr204_with_no_ema_line_is_cant_check(tmp_path, kind):
    w = world(tmp_path, kind, pr204)
    assert w.sigs() == [("DENIED_PLAN_EXCLUSION", "ZZ00T0001C001", "17311", "cant_check", "cant_check_patient", 180000)], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "cant_check")], w.report()


def test_tb10_redenied_pr204_the_patient_paid_in_ema_is_done(tmp_path, kind):
    def build(w):
        pr204(w)
        ema_world(w, balance=0, ins_paid=0, status_class="paid", pat_paid=180000, pays=[ORIGINAL_POSTED, TAKEBACK_POSTED])
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("DENIED_PLAN_EXCLUSION", "ZZ00T0001C001", "17311", "done", "moved_to_patient", 180000)], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "done")], w.report()


def test_tb10_redenied_pr204_the_patients_balance_open_in_ema_is_listed_to_bill_the_patient(tmp_path, kind):
    def build(w):
        pr204(w)
        ema_world(w, balance=180000, ins_paid=0, status_class="pending", pays=[ORIGINAL_POSTED, TAKEBACK_POSTED])
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("DENIED_PLAN_EXCLUSION", "ZZ00T0001C001", "17311", "work_now", "bill_patient_denial", 180000)], w.report()
    assert w.listed() == [(K1, 120000)] and w.gaps() == [], w.report()


# ================================================================================================ TB11
def test_tb11_kentucky_medicaid_takeback_expired_by_detection_open_to_the_audit(tmp_path, kind):
    def build(w):
        w.usual(payer="KENTUCKY MEDICAID", payer_id="KYMCD", cfi="MC")
        w.remit([paid("ZZ00T0001C001", ctl="KY1", cfi="MC")], "20260615", payer="KENTUCKY MEDICAID", payer_id="KYMCD")
        w.remit([reversal("ZZ00T0001C001", ctl="KY1", cfi="MC")], "20260901", payer="KENTUCKY MEDICAID", payer_id="KYMCD")
    w = world(tmp_path, kind, build)
    it = [i for i in w.items() if not i["stale"]]
    assert [(i["signal"], i["work_state"], i["state_rule"], i["appeal_deadline"]) for i in it] == [
        ("TAKEBACK", "expired", "expired", "2026-10-01")], w.report()
    assert w.gaps() == [(K1, 120000, "2027-06-01", "expired")], w.report()       # 12 months from the date of service


# ================================================================================================ TB12
def test_tb12_the_practice_voided_the_claim_before_the_payer_took_the_payment_back(tmp_path, kind):
    def build(w):
        base(w)
        void_837(w, "ZZ00T0001C001", "2026-08-20")
        w.remit([reversal("ZZ00T0001C001")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()                     # without the void: the TAKEBACK of the control test
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "no_item")], w.report()


# ================================================================================================ TB13
def test_tb13_a_small_later_posting_closes_a_takeback_ema_never_posted(tmp_path, kind):
    """EMA posted the $1,200 payment (from its 835), never the takeback, and $50 from a second payer on 2026-10-01 (no 835).
    states.py sums every EMA posting of the line ($1,250) against 95% of what was taken: done repaid_after_takeback, though
    only $50 came after the takeback."""
    def build(w):
        taken(w)
        ema_world(w, balance=55000, ins_paid=125000, status_class="pending",
                  pays=[ORIGINAL_POSTED, ("770000002", "2026-10-01", "Testgap", 5000, 0, "secondary")])
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "done", "repaid_after_takeback", 120000)], w.report()
    assert w.gaps() == [(K1, 120000, ANTHEM_END, "done")], w.report()
    after = w.conn.execute("""SELECT SUM(ins_paid) FROM ema_line_payments WHERE link = 5001 AND posted > '2026-09-01'
                              AND in_835 = 0 AND ins_paid > 0""").fetchone()[0]
    assert after == 5000 < 0.95 * 120000


def test_tb13_control_with_the_takeback_posted_in_ema_the_takeback_stays_listed(tmp_path, kind):
    def build(w):
        taken(w)
        ema_world(w, balance=175000, ins_paid=5000, status_class="pending",
                  pays=[ORIGINAL_POSTED, TAKEBACK_POSTED, ("770000002", "2026-10-01", "Testgap", 5000, 0, "secondary")])
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 120000)], w.report()
    assert w.listed() == [(K1, 120000)] and w.gaps() == [], w.report()


# ================================================================================================ TB14
def test_tb14_svc06_on_the_reversal_and_the_repayment_only(tmp_path, kind):
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001", orig="17312"), paid("ZZ00T0001C001", ctl="PCX2", orig="17312")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [("ZZ00T0001|2026-06-01|17312", 120000, ANTHEM_END, "no_item")], w.report()


def test_tb14_svc06_on_the_reversal_only_the_takeback_is_listed_under_the_other_code(tmp_path, kind):
    def build(w):
        base(w)
        w.remit([reversal("ZZ00T0001C001", orig="17312")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 120000)], w.report()
    assert w.gaps() == [("ZZ00T0001|2026-06-01|17312", 120000, ANTHEM_END, "no_item")], w.report()
    assert w.listed() == []


# ================================================================================================ TB15
def second_share(w: World, payer: str, payer_id: str) -> None:
    """Medicare denied 17311 CO-50 on 2026-06-10 (nothing on the patient); the second payer paid $240 (CLP02 2) on 06-20
    and took it back on 09-01."""
    w.usual()
    w.remit([zero("ZZ00T0001C001", f"CAS*CO*50*{CH}~", ctl="MC1", cfi="MB")], "20260610", payer="KY MEDICARE", payer_id="MCRKY")
    co = f"{float(CH) - 240:.2f}"
    w.remit([clm("ZZ00T0001C001", "2", CH, "240.00", sv("17311", CH, "240.00", 1, f"CAS*CO*45*{co}~", allowed="240.00"), ctl="SUP1")],
            "20260620", payer=payer, payer_id=payer_id)
    w.remit([clm("ZZ00T0001C001", "22", f"-{CH}", "-240.00", sv("17311", f"-{CH}", "-240.00", -1, f"CAS*CO*45*-{co}~"), ctl="SUP1")],
            "20260901", payer=payer, payer_id=payer_id)


@pytest.mark.parametrize("today", ["2026-11-24", "2027-02-20"])
def test_tb15_a_180_day_second_payer_the_first_payers_denial_stays_listed_through_the_takeback_window(tmp_path, kind, today):
    w = world(tmp_path, kind, lambda w: second_share(w, "TESTGAP SUPPLEMENT", "TGAP1"), today)
    assert w.sigs() == [("DENIED_MEDICAL_NECESSITY", "ZZ00T0001C001", "17311", "work_now", "open_late", None),
                        ("TAKEBACK", "ZZ00T0001C001", "17311", "done", "second_share_taken_back_correctly", 24000)], w.report()
    assert w.listed() == [(K1, 24000)] and w.gaps() == [], w.report()
    assert [x["deadline"] for x in w.lines()] == ["2027-02-28"]


@pytest.mark.parametrize("today", ["2027-06-09", "2027-06-12", "2027-08-01"])
def test_tb15_a_730_day_second_payer_outlasts_the_first_payers_denial(tmp_path, kind, today):
    """Medicare's CO-50 denial stays listed ('open_late': a Medicare reopening, one year from its remittance, to
    2027-06-10); from 2027-06-11 it is expired, and the second payer's takeback, inside Anthem's 730 days, is a gap."""
    w = world(tmp_path, kind, lambda w: second_share(w, "ANTHEM", "ANTHM"), today)
    if today < "2027-06-11":
        assert w.sigs()[0][3:5] == ("work_now", "open_late") and w.listed() == [(K1, 24000)] and w.gaps() == [], w.report()
        return
    assert w.sigs() == [("DENIED_MEDICAL_NECESSITY", "ZZ00T0001C001", "17311", "expired", "expired", None),
                        ("TAKEBACK", "ZZ00T0001C001", "17311", "done", "second_share_taken_back_correctly", 24000)], w.report()
    assert w.gaps() == [(K1, 24000, ANTHEM_END, "expired")], w.report()


# ================================================================================================ TB16
def test_tb16_g2211_taken_back_detection_lists_none_by_policy(tmp_path, kind):
    def build(w):
        w.usual(code="G2211", charge="30.00", allowed="16.00")
        w.remit([paid("ZZ00T0001C001", code="G2211", paid_="16.00", charge="30.00")], "20260615")
        w.remit([reversal("ZZ00T0001C001", code="G2211", paid_="16.00", charge="30.00")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [], w.report()
    assert w.gaps() == [("ZZ00T0001|2026-06-01|G2211", 1600, ANTHEM_END, "no_item")], w.report()


# ================================================================================================ TB17
def test_tb17_a_claim_id_outside_emas_shape_is_two_bills_to_the_audit(tmp_path, kind):
    def build(w):
        w.usual(charge="300.00", allowed="200.00")
        w.remit([paid("TEST1234C1", paid_="200.00", charge="300.00")], "20260615")
        w.remit([reversal("TEST1234C1", paid_="200.00", charge="300.00")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs("TEST%") == [("TAKEBACK", "TEST1234C1", "17311", "work_now", "fees", 20000)], w.report()
    assert sc.bill_of("TEST1234C1") == "TEST1234C1"
    assert w.gaps() == [("TEST1234|2026-06-01|17311", 20000, ANTHEM_END, "no_item")], w.report()


# ================================================================================================ seen on the way
def test_other_an_underpayment_measured_on_a_payment_taken_back_in_full_stays_listed_beside_the_takeback(tmp_path, kind):
    """Paid $480 (usual $1,200), then the $480 taken back in full, nothing else: UNDERPAID_VS_OWN_RATE ($1,200 short, the
    payment no longer standing) and TAKEBACK ($480) both in Work now, $1,680 on one $1,200 service. Not a gap: a second
    listing of the same money (the fold into one item happens only beside a listed denial)."""
    def build(w):
        w.usual()
        w.remit([paid("ZZ00T0001C001", paid_="480.00")], "20260615")
        w.remit([reversal("ZZ00T0001C001", paid_="480.00")], "20260901")
    w = world(tmp_path, kind, build)
    assert w.sigs() == [("TAKEBACK", "ZZ00T0001C001", "17311", "work_now", "fees", 48000),
                        ("UNDERPAID_VS_OWN_RATE", "ZZ00T0001C001", "17311", "work_now", "follow_up_due", 120000)], w.report()
    assert w.listed() == [(K1, 48000)] and w.gaps() == [], w.report()
