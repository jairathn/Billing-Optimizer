"""The review of release 3, its first run and its self-checks: the checks that hold a run or raise an alert read the new rules'
items as those rules made them.

- A payer that paid short and then sent part of the rest is listed for what is still missing (question 2 lists 3 percent and
  more). The money it sent is in the item's size already, so the check that looks for items paid since never counts it again:
  with more than five such items it froze the worklist, and the weekly check called each one wasted work (F1).
- A bundled cut that names no service can be missing a modifier, which Medicare corrects for a year: a first run lists it, though
  the 120 days to appeal passed before the rules began to look (F2).
- A denial only EMA shows is sized again every run from EMA's postings: a part the payer has paid since is counted already, so
  that check reads the line as paid only once its whole worth came (F3).
- A payer often reverses its first answer and answers again on one remittance. The first payment is gone then, so the weekly check
  never calls the new answer's item "paid before" because of it (F5).
- A payer that always paid some visits 4 percent short has not started or climbed: the rules began to list such payments. Until a
  whole comparison window was read by them, the payer alerts count the short payments both versions list (F6).
- Closures the new rules open again are no payments taken back, and money the new rules count for the first time was not written
  off this week: the track record leaves the first out, and the alert on money given up says the second (F8).

Invented data only, round amounts (a 99214 billed $240.00 that the plan usually allows $120.00 for), on the server's file store
and the compact in-memory one.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.alerts import AlertEngine  # noqa: E402
from remitwatch.detect import DETECT_VERSION, Detector  # noqa: E402
from tests import ema_fixtures as F, test_ema_wiring as TW  # noqa: E402
from tests.review3.r3helpers import sv  # noqa: E402
from tests.test_audit_more_takebacks import _answer_as  # noqa: E402
from tests.test_features import clean_visits  # noqa: E402
from tests.test_left_on_table import KINDS, _ema_world, _load, ema_env  # noqa: E402,F401
from tests.test_takebacks_and_recoveries import World  # noqa: E402

ANTHEM = dict(payer="ANTHEM", payer_id="ANTHM")
MANY = sc.GUARD_NEW_ITEMS + 2 if hasattr(sc, "GUARD_NEW_ITEMS") else 7      # more than the check lets pass


@pytest.fixture(params=["file", "compact"])
def world(tmp_path, request):
    w = World(tmp_path, request.param)
    w.remit(clean_visits(1, 25, "99214", "240.00", "120.00"), "20260301", **ANTHEM)
    yield w
    w.store.close()


def pcn(n: int) -> str:
    return f"CB{700 + n:07d}C024"


def answer(n: int, charge: str, paid: str, reason: str = "45", ctl: str = "CTLA", carc: str = "CO") -> str:
    """One answer of patient n's 99214: `paid` of `charge`, the rest under `reason`."""
    left = float(charge) - float(paid)
    line = sv("99214", charge, paid, 1, f"CAS*{carc}*{reason}*{left:.2f}~" if left else "", allowed=paid)
    return _answer_as(pcn(n), "1", charge, paid, line, "12", ctl=ctl)


def run(w: World, today: str, run_id: str = "") -> dict:
    """One analysis: {'held': whether the self-checks held it, 'guard': the check for items paid since, 'open': its items}."""
    det = Detector(w.store, run_id=run_id or f"r{today}", today=today)
    det.run()
    checks = {c["id"]: c for c in (det.selfcheck or {}).get("checks") or []}
    rows = [r for r in w.rows("COALESCE(stale, 0) = 0") if str(r["patient_control_number"] or "").startswith("CB00007")]
    return {"held": bool((det.selfcheck or {}).get("held")), "guard": checks["precision_guard"], "det": det,
            "open": {r["patient_control_number"]: r for r in rows if r["work_state"] == "work_now"}}


# --------------------------------------------------------------------------------- F1: money already in the item's size
def topped_up(w: World, n: int, more: str = "15.00") -> None:
    w.remit([answer(i, "240.00", "100.00") for i in range(n)], "20260520", **ANTHEM)
    w.remit([answer(i, more, more, ctl="CTLB") for i in range(n)], "20260605", **ANTHEM)


def units_back(w: World, n: int) -> None:
    """Three units of a $25.00 add-on refused, then the refusal reversed and two of the three paid: one unit is left."""
    unit = lambda i, st, units, charge, paid, rest, ctl="CTLA": _answer_as(pcn(i), st, charge, paid, sv(  # noqa: E731
        "17003", charge, paid, units, rest, allowed=paid if st == "1" else None), "12", ctl=ctl)
    w.remit(clean_visits(200, 25, "17003", "50.00", "25.00"), "20260302", **ANTHEM)
    w.remit([unit(i, "1", 3, "150.00", "0.00", "CAS*CO*151*150.00~") for i in range(n)], "20260520", **ANTHEM)
    w.remit([unit(i, "22", -3, "-150.00", "0.00", "CAS*CO*151*-150.00~") for i in range(n)]
            + [unit(i, "1", 2, "150.00", "50.00", "CAS*CO*45*50.00*1**151*50.00*1~", "CTLB") for i in range(n)], "20260605", **ANTHEM)


@pytest.mark.parametrize("how, left", [(topped_up, 500), (units_back, 2500)], ids=["sent more", "paid two of three units"])
def test_payments_the_item_was_sized_after_never_hold_the_run(world, how, left):
    """Seven visits paid $100.00 where the plan pays $120.00, then $15.00 more each: $5.00 each is still missing and listed. The
    $15.00 is more than the $5.00 asked, and it is no sign that the $5.00 was paid. So too the unit left of three."""
    how(world, MANY)
    for today in ("2026-06-20", "2026-06-21"):
        got = run(world, today)
        assert ({r["shortfall_cents"] for r in got["open"].values()}, len(got["open"])) == ({left}, MANY), got["open"]
        assert not got["held"] and (got["guard"]["status"], got["guard"]["n"]) == ("ok", 0), got["guard"]


def test_a_payment_after_those_is_still_caught(world):
    """The same visits, and the plan then sends the $5.00 too on a remittance the analysis has not read into the items' sizes: the
    items ask for money that came, which is what the check is for."""
    topped_up(world, MANY)
    det = run(world, "2026-06-20")["det"]
    world.remit([answer(i, "5.00", "5.00", ctl="CTLC") for i in range(MANY)], "20260622", **ANTHEM)
    res = sc.check_precision_guard(det.conn, "2026-06-23")
    assert (res["status"], res["n"]) == ("fail", MANY), res


def test_the_weekly_check_calls_no_such_item_settled(world):
    topped_up(world, 2)
    run(world, "2026-06-20")
    assert [x for x in sc._precision(world.store.conn, "2026-06-20") if x["reason"].startswith("paid")] == []


# --------------------------------------------------------------------------------- F5: reversed and answered again in one go
@pytest.mark.parametrize("again", ["short", "denied"])
def test_a_payment_reversed_with_the_new_answer_settles_nothing(world, again):
    """Paid $100.00 on May 20; on Jun 5 one remittance reverses that and answers again: $115.00 where the plan pays $120.00, or $0
    with CO-16 (sized at what the payer had paid for the visit). The item is about the new answer, and the $100.00 is gone."""
    back = sv("99214", "-240.00", "-100.00", -1, "CAS*CO*45*-140.00~")
    world.remit([answer(i, "240.00", "100.00") for i in range(2)], "20260520", **ANTHEM)
    world.remit([_answer_as(pcn(i), "22", "-240.00", "-100.00", back, "12", ctl="CTLA") for i in range(2)]
                + [answer(i, "240.00", "115.00" if again == "short" else "0.00", reason="45" if again == "short" else "16", ctl="CTLB")
                   for i in range(2)], "20260605", **ANTHEM)
    got = run(world, "2026-06-20")
    assert [r["shortfall_cents"] for r in got["open"].values()] == [500 if again == "short" else 10000] * 2, got["open"]
    assert sc._precision(world.store.conn, "2026-06-20") == []


# ---------------------------------------------------------- F2: a bundled cut Medicare still corrects, on the first run
def _bundled(tmp_path, kind, *, answered: str, dos: str, named: bool = False) -> tuple:
    """Medicare took $90.00 off a $240.00 treatment as bundled, on the remittance of `answered`. `named`: the visit it took out of it is
    on file that day, billed with modifier 25 (the pair billed right). The first run of the rules is on 2026-05-20."""
    from tests import test_bundled_in_part as B
    w = B.World(tmp_path, kind)
    w.remit(B.clean(100, 30, "77280", "300.00", "240.00", cfi="MB"), "20250301", **B.KY)
    if named:
        w.remit([B.bill(901, 1, B.full_line("99213", "150.00", "90.00", mods="25", dos=dos), "150.00", "90.00", dos=dos)], answered, **B.KY)
    w.remit([B.bill(902, 1, B.cut_line("77280", "300.00", "150.00", "90.00", dos=dos), "300.00", "150.00", dos=dos)], answered, **B.KY)
    w.run("2026-05-20")
    row = w.store.conn.execute("SELECT value FROM meta WHERE key = 'detect:rate_past_due'").fetchone()
    return w, w.rows(f"signal = '{B.SIG}'"), json.loads(row[0]) if row and row[0] else {}


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("answered, dos, listed", [("20260105", "20251218", True), ("20250522", "20250506", True), ("20250512", "20250428", False)],
                         ids=["four months old", "its last days", "over a year old"])
def test_a_cut_medicare_can_still_correct_is_listed_on_the_first_run(tmp_path, kind, answered, dos, listed):
    """The remittance names no service, so a modifier can be missing, and Medicare reopens a claim for that within a year of the
    remittance. The day to appeal had passed for most of them before the rules began to look: the first run left the cuts out,
    and the weekly check then called each one missed."""
    w, got, late = _bundled(tmp_path, kind, answered=answered, dos=dos)
    end = (dt.datetime.strptime(answered, "%Y%m%d") + dt.timedelta(days=365)).date().isoformat()
    assert [(f["work_state"], f["shortfall_cents"], f["closes_on"]) for f in got] == ([("work_now", 9000, end)] if listed else []), got
    assert (late.get("items") or 0) == (0 if listed else 1), late
    w.store.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_cut_of_a_pair_billed_right_is_past_its_window_on_the_first_run(tmp_path, kind):
    """The visit carried its modifier: nothing is left for Medicare to correct, only an appeal, and its 120 days are over."""
    w, got, late = _bundled(tmp_path, kind, answered="20260105", dos="20251218", named=True)
    assert got == [] and (late["items"], late["cents"]) == (1, 9000), (got, late)
    w.store.close()


# ------------------------------------------------- F3: a denial only EMA shows, part of it paid since
@pytest.mark.parametrize("kind", KINDS)
def test_a_part_paid_since_a_denial_only_ema_shows_is_in_its_size_already(tmp_path, kind, ema_env):
    """EMA alone shows it: $500.00 billed and refused whole (CO-16) on April 1; on April 21 the payer took the refusal back, paid
    $70.00, wrote $390.00 down and still refuses $40.00. The visit is worth $200.00 and the item asks for the $40.00. The check read
    the $70.00 as having paid the $40.00, and more than five such items froze the worklist."""
    first, second = dt.date(2026, 4, 1), dt.date(2026, 4, 21)
    s, lg = _ema_world(tmp_path, kind)
    try:
        TW.remit(s, trace="PLAIN-1", paid_on="2026-02-20", payer="TESTCARE HEALTH", claims=[
            {"pcn": F.claim_id(400 + i), "last": f"OTHERPT{i:02d}", "member": f"MEMBER9{i:05d}",
             "lines": [("2026-02-10", "99214", 500, 200, [("CO", "45", 300)], {"allowed_cents": 20000})]} for i in range(30)])
        rows, ars = [], []
        for i in range(MANY):
            link, who = F.link_no(8 + i), f"Sample{chr(97 + i) * 3}, Delta"
            kw = dict(cpt="99214", patient=who, dob=dt.date(1960, 1, 1 + i), svc=dt.date(2026, 3, 2), primary=F.PAYERS["commercial"],
                      status="Payment Pending", payer=F.PAYERS["commercial"], mrn=f"TST{i:05d}")
            rows += [TW.charge(link, amount=500, **kw), TW.pay(link, f"PAPER-A{i}", 0, posted=first, **kw), TW.adj(link, "CO-16", 500, posted=first, **kw),
                     TW.adj(link, "CO-16", -500, posted=second, **kw), TW.pay(link, f"PAPER-B{i}", 70, posted=second, **kw),
                     TW.adj(link, "CO-45", 390, posted=second, contractual=True, **kw), TW.adj(link, "CO-16", 40, posted=second, **kw)]
            ars.append(F.ar_row(claim=F.claim_id(8 + i), link=link, status="Payment Pending", current=0.01, aging=second, svc=dt.date(2026, 3, 2),
                                patient=who, cpt="99214", primary=F.PAYERS["commercial"], mrn=f"TST{i:05d}"))
        _load(s, lg, tmp_path, dt.date(2026, 3, 2), rows, ars)
        det = Detector(s, run_id="r1", today="2026-05-20")
        det.run()
        guard = {c["id"]: c for c in det.selfcheck["checks"]}["precision_guard"]
        got = TW.items(s, "signal = 'EMA_DENIED' AND work_state = 'work_now'")
        assert [(r["shortfall_cents"], r["expected_cents"]) for r in got] == [(4000, 20000)] * MANY, got
        assert (guard["status"], guard["n"], bool(det.selfcheck.get("held"))) == ("ok", 0, False), guard
        settled = lambda: [x for x in sc._precision(s.conn, "2026-05-20") if x["reason"] in ("paid_after", "paid_other_payer")]     # noqa: E731
        assert not settled(), settled()
        # the whole $200.00 paid since, and the items still open: both checks say so
        s.conn.execute("UPDATE ema_line_payments SET ins_paid = 20000 WHERE ins_paid = 7000")
        assert sc.check_precision_guard(s.conn, "2026-05-20")["n"] == MANY and len(settled()) == MANY
    finally:
        lg.close()
        s.close()


# --------------------------------------------------------------------- F6: a comparison across the change of the rules
def _short_items(conn, day: str, n: int, usual: int, short: int, signal: str = "UNDERPAID_VS_OWN_RATE", payer: str = "Testcare") -> None:
    have = conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0]
    conn.executemany("""INSERT INTO findings (finding_id, signal, category, status, payment_date, month, payer_group, shortfall_cents,
                        expected_cents, line_key) VALUES (?, ?, 'underpayment', 'open', ?, ?, ?, ?, ?, ?)""",
                     [(f"s{have + i}", signal, day, day[:7], payer, short, usual, f"sl{have + i}") for i in range(n)])


def _lines_paid(conn, day: str, n: int, payer: str = "Testcare") -> None:
    conn.execute("INSERT OR REPLACE INTO exposure_daily (day, payer_group, payer_kind, npi, scope, lines) VALUES (?,?,?,?,?,?)",
                 (day, payer, "commercial", "2222222222", "all", n))


def _ran(conn, at: str, version: str) -> None:
    conn.execute("INSERT INTO detection_runs (run_id, started_at, finished_at, version) VALUES (?,?,?,?)", (f"r{at}", at, at, version))


def _alerts(conn, today: str) -> dict:
    """The payer alerts on short payments: {kind: how many it counts in the last weeks}."""
    conn.commit()
    got = AlertEngine(conn, today=today, asof=today).evaluate()
    return {a["kind"]: a["n_recent"] for a in got.values() if a["family"] == "underpayment"}


# the first day of each month, June 2025 to November 2026
MONTHS = [f"2025-{m:02d}-02" for m in range(6, 13)] + [f"2026-{m:02d}-02" for m in range(1, 12)]


@pytest.mark.parametrize("signal, short", [("UNDERPAID_VS_OWN_RATE", 400), ("BUNDLED_IN_PART", 4000), ("UNDERPAID_VS_OWN_RATE", 150)],
                         ids=["4 percent", "a part cut as bundled", "a dollar fifty"])
def test_what_the_new_rules_list_first_is_no_climb_of_the_payer(world, signal, short):
    """A payer has paid 6 of 120 lines a month 4 percent short for a year and a half ($96.00 of $100.00; or a part cut as bundled; or
    $1.50 short of $20.00). The new rules came on Nov 20 and list those still inside its window, the last six months'. The payer
    alerts said it was climbing."""
    c = world.store.conn
    AlertEngine(c, today="2026-11-24", asof="2026-11-24")       # makes the tables
    for day in MONTHS:
        _lines_paid(c, day, 120)
        _short_items(c, day, 2, 10000, 2000)                    # 20 percent short: both versions list it, every month the same
        if day >= "2026-06-01":
            _short_items(c, day, 6, 2000 if short == 150 else 10000, short, signal)
    _ran(c, "2026-11-10T10:00:00+00:00", "2.13-aaaaaaaaaaaa")
    _ran(c, "2026-11-20T10:00:00+00:00", "2.14-bbbbbbbbbbbb")
    _ran(c, "2026-11-24T10:00:00+00:00", "2.14-cccccccccccc")
    assert _alerts(c, "2026-11-24") == {}


@pytest.mark.parametrize("version", ["2.13-aaaaaaaaaaaa", "2.9-aaaaaaaaaaaa"], ids=["the version before", "an older one"])
@pytest.mark.parametrize("since_september, said", [((12, 12, 12), {"RAMP": 12}), ((4, 5, 5), {"RISING": 14})], ids=["fast", "slow"])
def test_a_real_climb_is_still_raised_beside_the_change_of_the_rules(world, since_september, said, version):
    """The same payer now also pays more lines 20 percent short, where it had paid 2 of 120 a month so. Both versions list those, so
    the alert says so, and counts them alone (never the 4 percent ones beside them)."""
    c = world.store.conn
    AlertEngine(c, today="2026-11-24", asof="2026-11-24")
    more = dict(zip(MONTHS[-3:], since_september))
    for day in MONTHS:
        _lines_paid(c, day, 120)
        _short_items(c, day, more.get(day, 2), 10000, 2000)
        if day >= "2026-06-01":
            _short_items(c, day, 6, 10000, 400)
    _ran(c, "2026-11-10T10:00:00+00:00", version)
    _ran(c, "2026-11-20T10:00:00+00:00", "2.14-bbbbbbbbbbbb")
    assert _alerts(c, "2026-11-24") == said


def test_once_the_new_rules_read_the_whole_comparison_every_short_payment_counts(world):
    """The new rules have run since June 2025. The payer paid one line a month 4 percent short, and three a month since September
    2026: a climb, whatever the size."""
    c = world.store.conn
    AlertEngine(c, today="2026-11-24", asof="2026-11-24")
    for day in MONTHS:
        _lines_paid(c, day, 120)
        _short_items(c, day, 3 if day >= "2026-09-01" else 1, 10000, 400)
    _ran(c, "2025-06-01T10:00:00+00:00", "2.14-bbbbbbbbbbbb")
    _ran(c, "2026-11-20T10:00:00+00:00", "2.15-dddddddddddd")
    assert _alerts(c, "2026-11-24") == {"RISING": 9}


# ------------------------------------------------------------- F8: what a release changed is not what the payers or staff did
def _closed_then_opened(conn, n: int, before: str, after: str, *, recorded: bool = True, held: str | None = None) -> dict:
    """n items a rule closed at the run under `before`, open again at the run under `after`. Returns the track record. `recorded`:
    the record holds the closures; `held`: a run under these rules in between, whose results the self-check did not save."""
    sc.ensure_tables(conn)
    AlertEngine(conn, today="2026-11-24", asof="2026-11-24")
    _ran(conn, "2026-11-10T10:00:00+00:00", before)
    if held:
        _ran(conn, "2026-11-19T10:00:00+00:00", held)
        conn.execute("INSERT INTO selfcheck_runs (run_id, held) VALUES (?, 1)", ("r2026-11-19T10:00:00+00:00",))
    _ran(conn, "2026-11-20T10:00:00+00:00", after)
    was = {f"c{i}": {"status": "resolved", "auto_note": "paid later", "work_state": "done", "evidence": "{}"} for i in range(n)}
    now = {f"c{i}": {"status": "open", "auto_note": None, "work_state": "work_now", "payer_group": "Testcare",
                     "shortfall_cents": 400} for i in range(n)}
    if recorded:
        sc._update_track(conn, {}, was, "2026-11-10", "r2026-11-10T10:00:00+00:00")
    sc._update_track(conn, was, now, "2026-11-20", "r2026-11-20T10:00:00+00:00")
    conn.commit()
    return sc.track_record(conn, today="2026-11-24")


@pytest.mark.parametrize("recorded", [True, False], ids=["recorded", "closed before the record"])
@pytest.mark.parametrize("after, held, reopened", [("2.14-bbbbbbbbbbbb", None, 0), ("2.14-bbbbbbbbbbbb", "2.14-bbbbbbbbbbbb", 0), ("2.13-aaaaaaaaaaaa", None, 30)],
                         ids=["new rules", "new rules after a held run", "same rules"])
def test_closures_the_new_rules_open_again_are_not_payments_taken_back(world, after, held, reopened, recorded):
    """Thirty short payments a payer had topped up to 96 percent were closed as paid. The new rules list the last 4 percent, so all
    thirty opened again, and the alert said "the payments it closes on are being taken back". Under the same rules it still does.
    A run the self-check held saved nothing, so the next one is still the first of the new rules."""
    c = world.store.conn
    tr = _closed_then_opened(c, 30, "2.13-aaaaaaaaaaaa", after, recorded=recorded, held=held)
    assert (tr["closures"], tr["reopened"]) == (30, reopened), tr
    said = [a["title"] for a in sc.alert_candidates(c, today="2026-11-24") if a["kind"] == "TRACK_RECORD"]
    assert len(said) == (1 if reopened else 0), said


def test_a_closure_the_new_rules_opened_and_a_later_run_closed_is_a_closure_of_its_own(world):
    """One of them is paid in full later and closes again, then opens under the same rules: that one is a reopening."""
    c = world.store.conn
    _closed_then_opened(c, 1, "2.13-aaaaaaaaaaaa", "2.14-bbbbbbbbbbbb")
    item = {"payer_group": "Testcare", "shortfall_cents": 400}
    is_open, closed = dict(item, status="open", work_state="work_now"), dict(item, status="resolved", auto_note="paid", work_state="done", evidence="{}")
    for day, was, now in (("2026-11-21", is_open, closed), ("2026-11-22", closed, is_open)):
        _ran(c, f"{day}T10:00:00+00:00", "2.14-bbbbbbbbbbbb")
        sc._update_track(c, {"c0": was}, {"c0": now}, day, f"r{day}T10:00:00+00:00")
    c.commit()
    tr = sc.track_record(c, today="2026-11-24")
    assert (tr["closures"], tr["reopened"]) == (2, 1), tr


@pytest.mark.parametrize("week_before, says", [({}, True), ({"rules": "2.13-aaaaaaaaaaaa"}, True), ({"rules": DETECT_VERSION}, False)],
                         ids=["a week kept by the release before", "other rules", "the same rules"])
def test_money_given_up_that_rose_with_new_rules_says_the_rules_changed(world, week_before, says):
    """$100.00 was written off with no decision last week and $180.00 this week. The first week under new rules, the alert says part
    of the rise can be money they count for the first time."""
    c = world.store.conn
    Detector(world.store, run_id="r1", today="2026-11-20").run()
    c.execute("DELETE FROM findings")
    _short_items(c, "2026-10-02", 1, 18000, 18000)
    c.execute("UPDATE findings SET written_off_cents = 18000, written_off_when = 'at_posting', service_date = '2026-09-15'")
    sc.meta_set(c, sc.K_GIVEN_UP, {"weeks": [dict({"week": "2026-W47", "cents": 10000}, **week_before)]})
    c.commit()
    sc.given_up(c, today="2026-11-24")
    said = [a["title"] for a in sc.alert_candidates(c, today="2026-11-24") if a["kind"] == "GIVEN_UP_RISING"]
    assert len(said) == 1 and "$180" in said[0] and "$100" in said[0], said
    assert ("RemitWatch's rules changed" in said[0]) == says, said
