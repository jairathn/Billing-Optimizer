"""
What each run decided on every claim no payer answered (remitwatch.claim_verdicts): one row a decision, at every way out of
detection's never-answered passes, so that a claim nothing judged can be told from one judged settled (the check that
accounts for every dollar reads it).

Every claim, member number, name, amount and date is invented (the builders of tests/test_837_sends, tests/test_fx_837,
tests/test_workable and tests/ema_fixtures). Each test runs detection on the server's store file and on the compact
in-memory image the serverless cycle builds.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import claim_verdicts as cv
from remitwatch.detect import Detector, bill_of
from tests import ema_fixtures as F
from tests.test_837_sends import HUMANA, KINDS, V, _remits, _store, _visits, answer, clm837, member_of, send
from tests.test_ema_wiring import adj, charge, pay
from tests.test_features import claim, svc
from tests.test_gap_one_claim import BC, TODAY, _world

D = dt.date


def ran(s, run: str = "t1", today: str | None = None) -> dict[str, set]:
    """A run of detection, then {claim: {(verdict, why)}} as it saved them."""
    Detector(s, run_id=run, today=today).run()
    out: dict[str, set] = {}
    for c, v, w in s.conn.execute(f"SELECT claim, verdict, why FROM {cv.TABLE}"):
        out.setdefault(c, set()).add((v, w))
    return out


def row(s, pcn: str, verdict: str) -> dict:
    got = [dict(r) for r in s.query(f"SELECT * FROM {cv.TABLE} WHERE claim = ? AND verdict = ?", (pcn, verdict))]
    assert len(got) == 1, (pcn, verdict, len(got))
    return got[0]


def silent(s) -> list[str]:
    """The claims the 837s show sent that nothing judged: the newest submission of a bill with no remittance on file and no
    row. There must be none, whatever the claim."""
    said = {b for b, in s.conn.execute(f"SELECT DISTINCT bill FROM {cv.TABLE}")}
    remitted = {bill_of(p) for p, in s.conn.execute("SELECT patient_control_number FROM claims")}
    sent = {bill_of(p) for p, in s.conn.execute("SELECT patient_control_number FROM claims_837")}
    return sorted(sent - remitted - said)


@pytest.mark.parametrize("kind", KINDS)
def test_every_claim_the_837s_show_sent_leaves_its_verdict(tmp_path, kind):
    """Anthem's remittances reach November 10. N01 was sent September 15 and answered by nobody: listed. N06's newest send is
    a void. N08, sent November 1, is not due before December 1. N09 went to Humana, which answered it as a later payer. N11
    is a visit billed at $0 and N13 one billed at a cent: nothing is owed. N14 is one N15 bills again ten days later for the
    same member. N16's visit was paid under another bill of the member. Each says so, and no claim is left unsaid."""
    s = _store(tmp_path, kind)
    m, paid = "WDUP000001", "WDUP000002"
    send(s, tmp_path, [clm837("CB0000N06C017", V), clm837("CB0000N14C017", V, member=m)], "20260901")
    send(s, tmp_path, [clm837("CB0000N06C017", V, freq="8"), clm837("CB0000N15C017", V, member=m)], "20260911")
    send(s, tmp_path, [clm837("CB0000N01C017", V), clm837("CB0000N09C017", V, payer=HUMANA), clm837("CB0000N16C017", V, member=paid),
                       clm837("CB0000N11C017", [("99024", "0.00", "20260914")]), clm837("CB0000N13C017", [("99024", "0.01", "20260914")])],
         "20260915")
    send(s, tmp_path, [clm837("CB0000N08C017", V)], "20261101")
    _remits(s, tmp_path, [answer("CB0000N09C017", status="2", paid="23.52")], "20261020", payer="HUMANA", payer_id="HUMNA")
    _remits(s, tmp_path, [answer("CB0000N17C017").replace(member_of("CB0000N17C017"), paid)], "20261020")
    _remits(s, tmp_path, _visits(), "20261110")
    got = ran(s)
    print(got)
    # (and nothing beside it: "nothing is owed", noted until an item is made, would hide the money were the item to go)
    assert got["CB0000N01C017"] == got["CB0000N15C017"] == {("listed", "listed")}
    assert got["CB0000N06C017"] == {("cancelled", "837_void")}
    assert got["CB0000N08C017"] == {("waiting", "not_due")}
    assert got["CB0000N09C017"] == {("answered", "837_answered_by_its_payer")}
    assert got["CB0000N11C017"] == got["CB0000N13C017"] == {("nothing_owed", "837_billed_nothing")}
    assert ("newer_bill", "837_visit_under_newer_bill") in got["CB0000N14C017"] and "listed" not in {v for v, _w in got["CB0000N14C017"]}
    assert ("another_bill", "837_paid_under_another_bill") in got["CB0000N16C017"]
    assert silent(s) == []
    w = row(s, "CB0000N08C017", "waiting")
    assert (w["bill"], w["sent"], w["due"], w["billed_cents"], w["payer_group"]) == (
        "CB0000N08", "2026-11-01", "2026-12-01", 22365, "Anthem / BCBS")
    one = row(s, "CB0000N01C017", "listed")
    assert one["finding_id"] and one["sent"] == "2026-09-15" and json.loads(one["services"]) == [["2026-09-14", "99214"]]
    # (a verdict of a claim whose pass did not say when it went out, or for how much, takes them from its newest claim file)
    v = row(s, "CB0000N09C017", "answered")
    assert (v["sent"], v["billed_cents"], v["payer_group"]) == ("2026-09-15", 22365, "Humana")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_nothing_on_file_can_answer_says_why(tmp_path, kind):
    """Humana's remittances stop on September 25 and the feed goes on to November 10: H01, due after they stop, is counted as
    a claim nothing can show the answer to, with the reason. H03 went out in 2023, before the first remittance on file."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [claim(800 + i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos="20260814"), dos="20260814")
                          for i in range(5)], "20260925", payer="HUMANA", payer_id="HUMNA")
    _remits(s, tmp_path, _visits(), "20261110")
    old = "2023" + "0410"
    send(s, tmp_path, [clm837("CB0000H03C017", [("99214", "223.65", old)], payer=HUMANA)], "2023" + "0412")
    send(s, tmp_path, [clm837("CB0000H01C017", [("99214", "200.00", "20260918")], payer=HUMANA)], "20260920")
    got = ran(s)
    assert got["CB0000H01C017"] == {("unseen", "payer_remittances_stop")} and got["CB0000H03C017"] == {("unseen", "before_remittances")}
    u = row(s, "CB0000H01C017", "unseen")
    assert (u["sent"], u["due"], u["billed_cents"], u["payer_group"]) == ("2026-09-20", "2026-10-20", 20000, "Humana")
    assert silent(s) == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_weekly_exports_claims_leave_theirs(tmp_path, kind):
    """EMA's weekly exports list these claims to Anthem and no remittance answers any: X01 is listed; X02 is one EMA shows
    paid; X03 and X04 EMA calls denied and settled, on its word alone; X05 was voided by its newest claim file; X06 was
    submitted November 1 and is not due; X07 is billed at nothing."""
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    c = s.conn
    for n in (1, 2, 3, 4, 5, 6):
        ema(c, f"CB0000X0{n}C017")
    ema(c, "CB0000X07C017", charges_cents=0)
    ema(c, "CB0000X01C017", family="claim_status", claim_status="Submitted", claim_submission_date="2026-09-01")
    ema(c, "CB0000X02C017", insurance_payments_cents=9000)
    ema(c, "CB0000X03C017", family="claim_status", claim_status="Denied", claim_submission_date="2026-09-01")
    ema(c, "CB0000X04C017", family="claim_status", claim_status="Settled", claim_submission_date="2026-09-01")
    ema(c, "CB0000X06C017", family="claim_status", claim_status="Submitted", claim_submission_date="2026-11-01")
    c.commit()
    send(s, tmp_path, [clm837("CB0000X05C017", V, freq="8")], "20260920")
    got = ran(s)
    print(got)
    assert ("listed", "listed") in got["CB0000X01C017"]
    assert got["CB0000X02C017"] == {("answered_in_ema", "exports_paid")} and row(s, "CB0000X02C017", "answered_in_ema")["paid_cents"] == 9000
    assert got["CB0000X03C017"] == {("status_only", "exports_denied")} and got["CB0000X04C017"] == {("status_only", "exports_closed")}
    assert got["CB0000X05C017"] == {("cancelled", "837_void")}
    assert got["CB0000X06C017"] == {("waiting", "not_due")}
    assert got["CB0000X07C017"] == {("nothing_owed", "export_billed_nothing")}
    assert silent(s) == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_ema_shows_answered_with_no_remittance_says_what_ema_shows(tmp_path, kind, monkeypatch):
    """The 837s show a claim sent March 6 to Blue Cross and EMA's Production shows it paid $80.00 of it on March 25, with no
    remittance on file: answered in EMA, with EMA's claim and what it paid. A second claim nobody answered is listed."""
    v, w = ({"patient": n, "svc": D(2026, 3, 5), "posted": D(2026, 3, 5)} for n in (1, 2))
    rows = [charge(F.link_no(71), cpt="99213", amount=120.00, **v), charge(F.link_no(72), cpt="99213", amount=120.00, **w),
            pay(F.link_no(71), "PAPER-71", 80.00, cpt="99213", **dict(v, posted=D(2026, 3, 25))),
            adj(F.link_no(71), "CO-45", 40.00, cpt="99213", contractual=True, **dict(v, posted=D(2026, 3, 25)))]
    s, _lg = _world(tmp_path, kind, monkeypatch, rows)
    for n in (1, 2):
        send(s, tmp_path, [clm837(F.claim_id(70 + n), [("99213", "120.00", "20260305")], payer=BC, member=f"MEMBER00007{n}",
                                  who=F.x12_name(n))], "20260306")
    got = ran(s, today=TODAY)
    print(got)
    one, two = F.claim_id(71), F.claim_id(72)
    assert ("answered_in_ema", "answered_in_ema") in got[one] and "listed" not in {x for x, _w in got[one]}
    r = row(s, one, "answered_in_ema")
    assert (r["link"], r["paid_cents"], r["services"]) == (F.link_no(71), 8000, None)
    assert ("listed", "listed") in got[two]
    assert silent(s) == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_each_run_writes_the_table_whole(tmp_path, kind):
    """The next run's decisions take the last run's place: a claim answered since has none of the old rows."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000N01C017", V), clm837("CB0000N02C017", V)], "20260915")
    _remits(s, tmp_path, _visits(), "20261110")
    assert set(ran(s)) == {"CB0000N01C017", "CB0000N02C017"}
    _remits(s, tmp_path, [answer("CB0000N01C017")], "20261112")
    assert set(ran(s, "t2")) == {"CB0000N02C017"}
    assert json.loads(s.conn.execute("SELECT value FROM meta WHERE key = ?", (cv.META,)).fetchone()[0]) == {"run": "t2", "n": 1}
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_table_that_cannot_be_written_never_stops_the_analysis(tmp_path, kind, monkeypatch):
    """The step fails: the analysis is saved all the same, the failure is on the run's log, and the rows on file are still
    the last run's, by its name (the reader can say they are old)."""
    from remitwatch import runlog
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000N01C017", V)], "20260915")
    _remits(s, tmp_path, _visits(), "20261110")
    ran(s)
    said = []
    monkeypatch.setattr(runlog, "caught", lambda exc, step, **_kw: said.append(step))
    monkeypatch.setattr(cv, "collect", lambda _det: 1 / 0)
    ran(s, "t2")
    assert "claim_verdicts" in said and cv.Book(s.conn).run == "t1" and cv.Book(s.conn).n == 1
    assert s.conn.execute("SELECT COUNT(*) FROM findings WHERE signal = 'NO_ANSWER' AND run_id = 't2'").fetchone()[0] == 1
    s.close()


def test_the_book_reads_the_first_decision_by_what_it_means(tmp_path):
    """A bill with several decisions: one listed comes before one that waits, that before one answered; a decision about one
    service says nothing of another; and a claim only EMA's number names is found by it."""
    s = _store(tmp_path, "file")
    for sql in cv.DDL:
        s.conn.execute(sql)
    rows = [("CB0000A01C017", "CB0000A01", None, "answered_in_ema", "x", None), ("CB0000A01C024", "CB0000A01", None, "waiting", "y", None),
            ("CB0000A01C024", "CB0000A01", 7, "listed", "z", json.dumps([["2026-01-05", "99213"]])), ("link:9", "link:9", 9, "unseen", "w", None)]
    s.conn.executemany(f"INSERT INTO {cv.TABLE} (claim, bill, link, verdict, why, services) VALUES (?, ?, ?, ?, ?, ?)", rows)
    b = cv.Book(s.conn)
    assert b.on and b.of("CB0000A01", None, ("2026-01-05", "99213")).verdict == "listed"
    assert b.of("CB0000A01", None, ("2026-01-05", "11102")).verdict == "waiting"
    assert b.of("CB0000Z99", 7, ("2026-01-05", "99213")).verdict == "listed" and b.of("CB0000Z99", 7, ("2026-01-05", "11102")) is None
    assert b.of("CB0000Z99", 9, ("2026-01-05", "11102")).why == "w"
    s.close()
    assert not cv.Book(_store(tmp_path / "..", "compact").conn).on


# --------------------------------------------------------------- a claim each pass left to the other, and nobody looked at

VISIT_AND_TWO = [("99214", "223.65", "20260805", "25"), ("17000", "120.00", "20260805"), ("17003", "80.00", "20260805")]


def _humana_pays(s, tmp_path) -> None:
    """Humana answering other claims of the practice, up to November 10."""
    _remits(s, tmp_path, [claim(900 + i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos="20260814"), dos="20260814")
                          for i in range(8)], "20261110", payer="HUMANA", payer_id="HUMNA")


def _unjudged(s, today: str) -> list[tuple]:
    """The services the check that accounts for every dollar finds nothing judged."""
    from remitwatch import every_dollar
    return [(g["bill"], g["code"], g["reason"]) for g in every_dollar.account(s.conn, today)["gap_lines"] if "nothing judged it" in g["reason"]]


@pytest.mark.parametrize("kind", KINDS)
def test_a_sent_claim_the_exports_name_with_no_payer_is_judged_by_its_claim_file(tmp_path, kind):
    """L01, a visit and two procedures, went to Humana on August 7, 95 days before the last remittance, once. No payer
    answered it, EMA's reports do not hold it, and EMA's weekly export lists its charges with no payer named. The exports'
    pass had nobody to ask and said nothing; the 837 pass left it to the exports' because they name it: it was on no list.
    It is chased by its claim file: one item for its three services. L02 is the same with no line of its own dated in the
    export. L03 is known to the export alone, with no payer: nothing on file can show its answer, and it says why. So does
    L06, of which the export gives a status and no service."""
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    _humana_pays(s, tmp_path)
    send(s, tmp_path, [clm837(f"CB0000L0{n}C017", VISIT_AND_TWO, payer=HUMANA) for n in (1, 2)], "20260807")
    c = s.conn
    for code, cents in (("99214", 22365), ("17000", 12000), ("17003", 8000)):
        ema(c, "CB0000L01C017", cpt=code, charges_cents=cents, service_date="2026-08-05", bill_created="2026-08-06", payer=None, payer_id=None)
        ema(c, "CB0000L02C017", cpt=code, charges_cents=cents, service_date=None, bill_created="2026-08-06", payer="Humana", payer_id="61101")
        ema(c, "CB0000L03C017", cpt=code, charges_cents=cents, service_date="2026-08-05", bill_created="2026-08-06", payer=None, payer_id=None)
        ema(c, "CB0000L04C017", cpt=code, charges_cents=cents, service_date=None, bill_created="2026-08-06", payer="Humana", payer_id="61101")
    ema(c, "CB0000L06C017", family="claim_status", claim_status="Submitted", cpt=None, service_date="2026-08-05", claim_submission_date="2026-08-07",
        payer="Humana", payer_id="61101")
    c.commit()
    got = ran(s, today="2026-11-10")
    print(got)
    for n in (1, 2):
        assert got[f"CB0000L0{n}C017"] >= {("listed", "listed")}, n
        one = row(s, f"CB0000L0{n}C017", "listed")
        assert json.loads(one["services"]) == [["2026-08-05", c_] for c_ in ("17000", "17003", "99214")]
        assert (one["sent"], one["due"], one["billed_cents"], one["payer_group"]) == ("2026-08-07", "2026-09-06", 42365, "Humana")
    assert got["CB0000L03C017"] == {("unseen", "exports_no_payer")} and got["CB0000L04C017"] == {("unseen", "no_service_date")}
    assert got["CB0000L06C017"] == {("unseen", "exports_no_line")}      # (a status, and no service of it: never "cancelled")
    assert silent(s) == [] and _unjudged(s, "2026-11-10") == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_item_of_such_a_claim_passes_to_the_exports_once_they_name_its_payer(tmp_path, kind):
    """The week after, EMA's export names the claim's payer: the exports' pass lists it, in one item, with the note a person
    wrote on it, and the 837 pass leaves it."""
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    _humana_pays(s, tmp_path)
    send(s, tmp_path, [clm837("CB0000L01C017", VISIT_AND_TWO, payer=HUMANA)], "20260807")
    ema(s.conn, "CB0000L01C017", service_date="2026-08-05", bill_created="2026-08-06", payer=None, payer_id=None)
    s.conn.commit()
    ran(s, today="2026-11-10")
    first = [dict(r) for r in s.query("SELECT * FROM findings WHERE signal = 'NO_ANSWER' AND COALESCE(stale, 0) = 0")]
    assert len(first) == 1
    s.conn.execute("UPDATE findings SET status = 'in_progress', notes = 'Called, on hold' WHERE finding_id = ?", (first[0]["finding_id"],))
    s.conn.execute("UPDATE ema_rows SET payer = 'Humana', payer_id = '61101'")
    s.conn.commit()
    ran(s, "t2", today="2026-11-11")
    now = [dict(r) for r in s.query("SELECT * FROM findings WHERE signal = 'NO_ANSWER' AND COALESCE(stale, 0) = 0")]
    assert [(r["patient_control_number"], r["status"], r["notes"]) for r in now] == [("CB0000L01C017", "in_progress", "Called, on hold")]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_export_that_names_a_newer_submission_of_nobody_leaves_the_sent_one_to_its_claim_file(tmp_path, kind):
    """L05 went to Humana as C017. EMA's export lists only a C024 of the same bill, with no payer, that no claim file shows
    sent: the submission that went out is chased. M05's C024 the export says is still on hold: EMA's word is said."""
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    _humana_pays(s, tmp_path)
    send(s, tmp_path, [clm837("CB0000L05C017", VISIT_AND_TWO, payer=HUMANA), clm837("CB0000M05C017", VISIT_AND_TWO, payer=HUMANA)], "20260807")
    ema(s.conn, "CB0000L05C024", service_date="2026-08-05", payer=None, payer_id=None)
    ema(s.conn, "CB0000M05C024", service_date="2026-08-05", payer="Humana", payer_id="61101")
    ema(s.conn, "CB0000M05C024", family="claim_status", claim_status="On Hold", service_date="2026-08-05", payer="Humana")
    s.conn.commit()
    got = ran(s, today="2026-11-10")
    assert ("listed", "listed") in got["CB0000L05C017"]
    assert got["CB0000M05C024"] == {("status_only", "exports_not_sent")} and "CB0000M05C017" not in got
    assert silent(s) == [] and _unjudged(s, "2026-11-10") == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_nothing_can_date_or_answer_says_so(tmp_path, kind):
    """No remittance is on file at all: each claim sent says so, and the one its newest file voids is the practice's. With
    remittances, a claim whose file gives no day it was made has no day its answer is due from."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000U01C017", V), clm837("CB0000U02C017", V), clm837("CB0000U03C017", V)], "20260915")
    send(s, tmp_path, [clm837("CB0000U02C017", V, freq="8")], "20260920")
    s.conn.execute("UPDATE claims_837 SET bht_created = NULL WHERE patient_control_number = 'CB0000U03C017'")
    s.conn.commit()
    got = ran(s, today="2026-11-10")
    assert got == {"CB0000U01C017": {("unseen", "no_remittances")}, "CB0000U02C017": {("cancelled", "837_void")},
                   "CB0000U03C017": {("unseen", "no_send_day")}}
    _remits(s, tmp_path, _visits(), "20261110")
    got = ran(s, "t2", today="2026-11-10")
    assert ("listed", "listed") in got["CB0000U01C017"] and got["CB0000U03C017"] == {("unseen", "no_send_day")}
    assert silent(s) == [] and _unjudged(s, "2026-11-10") == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["on_hold", "rejected", "denied"])
def test_a_claim_another_check_took_says_so_under_its_own_id(tmp_path, kind, monkeypatch, case):
    """Claim 74, which only a claim file knows, is found in EMA under EMA's own number, and another check takes it from the
    837 pass: EMA's report calls it on hold after its send (the never-sent check lists it), or Rejected after its send while
    it waited, or denied with no remittance on file (the denial is worked). The item is EMA's claim's; the claim sent says
    what became of it too, or the check that accounts for every dollar finds a claim file nothing answers."""
    from tests.test_gap_one_claim import N, _run, _send
    from tests.test_rv_a_837_claim_and_its_ema_denial import _ar
    status = {"on_hold": "On Hold", "rejected": "Rejected", "denied": "Denied"}[case]
    rows = [charge(F.link_no(N), cpt="11102", amount=86.66, patient=1, svc=D(2026, 3, 5), posted=D(2026, 3, 5), status=status)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar=_ar() if case == "denied" else None)
    _send(s, tmp_path, "20260420" if case == "rejected" else "20260309")
    _run(s, "m1", today=TODAY)
    lg.close()
    got = {(r[0], r[1]) for r in s.conn.execute(f"SELECT verdict, why FROM {cv.TABLE} WHERE claim = ?", (F.claim_id(N),))}
    print(case, got)
    want = {"on_hold": ("listed", "not_sent_listed"), "rejected": ("listed", "rejected_after_send"),
            "denied": ("answered_in_ema", "ema_denial_answers")}[case]
    assert want in got, got
    assert _unjudged(s, TODAY) == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_answered_in_part_that_waits_for_the_rest_says_so(tmp_path, kind, monkeypatch):
    """EMA's claim 326 (no claim file): its visit was paid three weeks ago and its procedure has nothing posted yet. The
    reports' check lists nothing until the answer is old enough: the claim waits, and says until when."""
    from tests.test_detect_unanswered_more import _partial_world, run
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=326, on=D(2026, 5, 20))
    det = run(s, lg)
    lg.close()
    got = s.conn.execute(f"SELECT verdict, why, due FROM {cv.TABLE} WHERE link = ? AND verdict = 'waiting'", (lk,)).fetchall()
    assert [tuple(r)[:2] for r in got] == [("waiting", "answered_in_part")] and got[0][2] > det.today
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_ema_called_on_hold_before_its_file_went_out_is_chased(tmp_path, kind):
    """EMA's export of September 14 calls P01 on hold; its claim file went out the next day, and nobody answered it: the
    export is older than the send, so the claim is out, and it is chased from that day. P02's export is of September 20,
    after its send: EMA took it back, and its word is said."""
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, _visits(), "20261110")
    send(s, tmp_path, [clm837("CB0000P01C017", V), clm837("CB0000P02C017", V)], "20260915")
    for n, seen in ((1, "2026-09-14"), (2, "2026-09-20")):
        ema(s.conn, f"CB0000P0{n}C017", bill_created="2026-09-14", source_sha256=f"charges{n}")
        ema(s.conn, f"CB0000P0{n}C017", family="claim_status", claim_status="On Hold", source_sha256=f"status{n}", posted_date=seen)
    s.conn.commit()
    got = ran(s, today="2026-11-10")
    print(got)
    assert ("listed", "listed") in got["CB0000P01C017"] and row(s, "CB0000P01C017", "listed")["sent"] == "2026-09-15"
    assert got["CB0000P02C017"] == {("status_only", "exports_not_sent")}
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_exports_claim_a_newer_bill_takes_over_says_who_carries_it(tmp_path, kind):
    """EMA's export lists Y01, sent September 1, and only a claim file knows Y02, the same visit of the same member billed
    again on September 11. Nobody answered either: Y02 is chased, and Y01's item goes. Y01 says that the newer bill carries
    its visit, never that nothing is owed on it."""
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    m = "WDUP000009"
    _remits(s, tmp_path, _visits(), "20261110")
    send(s, tmp_path, [clm837("CB0000Y01C017", [("99214", "223.65", "20260831")], member=m)], "20260901")
    send(s, tmp_path, [clm837("CB0000Y02C017", [("99214", "223.65", "20260831")], member=m)], "20260911")
    ema(s.conn, "CB0000Y01C017", service_date="2026-08-31", bill_created="2026-08-31")
    s.conn.commit()
    got = ran(s, today="2026-11-10")
    print(got)
    assert got["CB0000Y02C017"] == {("listed", "listed")}
    assert got["CB0000Y01C017"] == {("newer_bill", "exports_yield_to_newer_bill")}
    assert _unjudged(s, "2026-11-10") == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_the_exports_count_as_not_checkable_is_counted_once(tmp_path, kind):
    """U01 went to Humana on September 1 and EMA's export lists it. Humana's remittances stopped on September 10 while
    Anthem's go on to November 10, so nothing on file says whether Humana answered: the exports' pass counts it among what
    cannot be checked. The 837 pass leaves it there. Counted by both, its dollars would stand twice on the Data tab."""
    from remitwatch.detect import UNSEEN_KEY
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [claim(900 + i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos="20260814"), dos="20260814")
                          for i in range(8)], "20260910", payer="HUMANA", payer_id="HUMNA")
    _remits(s, tmp_path, _visits(), "20261110")
    send(s, tmp_path, [clm837("CB0000U01C017", [("99214", "223.65", "20260831")], payer=HUMANA)], "20260901")
    ema(s.conn, "CB0000U01C017", service_date="2026-08-31", bill_created="2026-08-31", payer="Humana", payer_id="61101")
    s.conn.commit()
    got = ran(s, today="2026-11-10")
    said = json.loads(s.conn.execute("SELECT value FROM meta WHERE key = ?", (UNSEEN_KEY,)).fetchone()[0])
    assert (said["by_reason"]["payer_remittances_stop"]["n"], said["by_reason"]["payer_remittances_stop"]["cents"]) == (1, 22365), said["by_reason"]
    assert got["CB0000U01C017"] == {("unseen", "payer_remittances_stop")}
    assert s.conn.execute("SELECT COUNT(*) FROM claim_verdicts").fetchone()[0] == 1
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_service_charged_again_in_ema_says_which_charge_carries_it(tmp_path, kind, monkeypatch):
    """EMA's claims 331 and 332 (no claim file) charge one patient's visit of February 2 twice, and nobody answered either.
    The newer charge has the item. The older one says that the newer carries it, never that nothing judged it."""
    from tests.test_detect_unanswered_more import TC, _name, activity, run
    from tests.test_ema_wiring import load
    s, lg = _world(tmp_path, kind, monkeypatch)
    old, new = F.link_no(331), F.link_no(332)
    rows = [charge(lk, cpt="99213", amount=150, patient=_name(331), svc=D(2026, 2, 2), posted=day, payer=TC, primary=TC, status="Payment Pending")
            for lk, day in ((old, D(2026, 2, 4)), (new, D(2026, 2, 18)))]
    for i, day in enumerate((D(2026, 1, 15), D(2026, 2, 15), D(2026, 5, 20))):
        rows += activity(day, 381 + i, payer=TC, lag=20)
    load(s, lg, tmp_path, rows + activity(D(2026, 6, 5), 391) + activity(D(2026, 5, 20), 392))
    run(s, lg)
    lg.close()
    got = {(r[0], r[1], r[2]) for r in s.conn.execute(f"SELECT link, verdict, why FROM {cv.TABLE} WHERE link IN (?, ?)", (old, new))}
    print(got)
    assert (old, "newer_bill", "production_one_service") in got and (new, "listed", "listed") in got
    assert not {g for g in got if g[0] == old and g[1] == "listed"}
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_bill_whose_newer_submission_waits_is_not_chased_by_its_older_claim_file(tmp_path, kind):
    """W01 went to Humana on August 7. EMA's export shows it sent again on November 1, as a submission no claim file holds:
    that one is not due an answer yet. The 837 pass leaves the bill to it: nothing is chased, and the claim says it waits."""
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    _humana_pays(s, tmp_path)
    send(s, tmp_path, [clm837("CB0000W01C017", VISIT_AND_TWO, payer=HUMANA)], "20260807")
    ema(s.conn, "CB0000W01C024", service_date="2026-08-05", bill_created="2026-08-06", claim_submission_date="2026-11-01", payer="Humana", payer_id="61101")
    s.conn.commit()
    got = ran(s, today="2026-11-10")
    print(got)
    assert {(c, v) for c, said in got.items() for v, _why in said} == {("CB0000W01C024", "waiting")}
    assert s.conn.execute("SELECT COUNT(*) FROM findings WHERE signal = 'NO_ANSWER'").fetchone()[0] == 0
    assert _unjudged(s, "2026-11-10") == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_sent_claim_worth_under_a_dollar_says_so(tmp_path, kind):
    """The payer pays 60 cents for the drug the claim bills. An item under a dollar is not listed (the owner's floor), and the
    claim nobody answered says why it is on no list."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [claim(900 + i, svc("J3301", "5.00", "0.60", "0.60", "CAS*CO*45*4.40~")) for i in range(25)], "20261110")
    send(s, tmp_path, [clm837("CB0000K01C017", [("J3301", "5.00", "20260914")])], "20260915")
    got = ran(s)
    print(got)
    assert got["CB0000K01C017"] == {("nothing_owed", "under_a_dollar")}
    assert s.conn.execute("SELECT COUNT(*) FROM findings WHERE signal = 'NO_ANSWER'").fetchone()[0] == 0
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_both_passes_know_and_ema_calls_on_hold_is_one_item(tmp_path, kind, monkeypatch):
    """Claim 74 again, on hold in EMA's A/R after its send, and EMA's weekly export names it too: the exports' pass leaves it
    to the check of claims never sent. The 837 pass leaves it there with it: judged once, one item, never a second under the
    837 pass's own id."""
    from tests.test_gap_one_claim import N, _run, _send
    from tests.test_workable import ema
    rows = [charge(F.link_no(N), cpt="11102", amount=86.66, patient=1, svc=D(2026, 3, 5), posted=D(2026, 3, 5), status="On Hold")]
    ar = [F.ar_row(claim=F.claim_id(N), link=F.link_no(N), status="On Hold", current=86.66, cpt="11102", svc=D(2026, 3, 5), aging=D(2026, 5, 1), patient=1)]
    s, lg = _world(tmp_path, kind, monkeypatch, rows, ar=ar)
    _send(s, tmp_path, "20260309")
    ema(s.conn, F.claim_id(N), cpt="11102", charges_cents=8666, service_date="2026-03-05", bill_created="2026-03-06", claim_submission_date="2026-03-09",
        payer="Blue Cross Test", payer_id=None)
    s.conn.commit()
    det = _run(s, "m1", today=TODAY)
    lg.close()
    got = [tuple(r) for r in s.conn.execute("SELECT signal, patient_control_number, ema_link FROM findings WHERE COALESCE(stale, 0) = 0 "
                                            "AND signal IN ('NO_ANSWER', 'NOT_SENT', 'REJECTED_PRE_PAYER')")]
    print(got, dict(det.ema_counts))
    assert [g[0] for g in got] == ["NOT_SENT"], got
    assert (det.ema_counts["export_not_sent"], det.ema_counts["837_ema_not_sent"]) == (1, 0)
    assert _unjudged(s, TODAY) == []
    s.close()


def test_a_bill_any_pass_has_decided_on_is_not_judged_again():
    """Each way a pass keeps what it decided so far counts: a decision noted, a claim that waits, one answered in part that
    waits, one counted as not checkable, one left to the check of claims never sent, and an item."""
    class Run:
        pass
    run = Run()
    run.__dict__.update(_verdicts=[("CB0000A01C001", "answered", "why", None, {})], _waiting={"CB0000A02C001": ()}, _in_part_waits={"CB0000A03C001": "2026-12-01"},
                        _unseen_rows=[{"pcn": "CB0000A04C001"}], _left_to_not_sent=[({"pcn": "CB0000A05C001"}, [], None)], _export_claims={"CB0000A06C001"})
    assert cv.bills_judged(run) == {bill_of(f"CB0000A0{n}C001") for n in range(1, 7)}
    assert cv.bills_judged(Run()) == set()
