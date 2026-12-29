"""
A claim is listed because nothing came back only where EMA's reports run to the day its answer was due (29 Dec 2026).

On 28 Dec 2026, 535 of the 2,471 rows a biller would have worked rested on an answer due after EMA's last report: a second payer's share, a
claim sent again, a claim never answered. EMA had already posted a payment for more than a third of such claims where a report reached that
day. "Nothing came" is a fact only once a report that would show it runs past the day it was due (remitwatch/silence.py). Until then the
item cannot be checked: off Work now, its dollars kept and shown, back by itself with a newer report or two weeks before its last day.
A refusal, a payment or a person's own mark is an answer, never silence.

Every row is invented (tests/ema_fixtures.py and the builders of the files named below). EMA's reports go through the real readers and the
posting ledger, the Detector runs as the cycle runs it, on the server's file store and on the compact in-memory store.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import actions, detect, insights, once, selfcheck, silence, states, story, unanswered, x12_837
from tests import ema_fixtures as F, test_states as TS
from tests.test_detect_second_payer_more import (_env, MED835, S, SEC, SUP, W, ema_claim, ema_medicare,  # noqa: F401
                                                 first_payer, late, medicare_crossed)
from tests.test_ema_wiring import charge, load, pay
from tests.test_every_dollar_report import cycle  # noqa: F401  (a server's cycle, no feed and no mail)
from tests.test_guard_ci import decided, row
from tests.test_never_answered_says_where_it_is import BCP, _item, _name, _paid_codes, _who, _world, activity, drawer, run
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_second_payer_read_by_hand import fits, item, said, state
from tests.test_states import ledger  # noqa: F401
from tests.test_sweep_fix3 import kind, world  # noqa: F401  (a store and its ledger, on both kinds)

D = dt.date
P = F.PAYERS
KINDS = ["file", "compact"]


@pytest.fixture(params=KINDS)
def w(request, tmp_path, monkeypatch):
    got = W(request.param, tmp_path, monkeypatch)
    yield got
    got.close()


def list_step(f, today):
    """What the Worklist, its export and Ask say to do (insights.due_now, else the step of the row)."""
    from remitwatch import appeals
    ev = json.loads(f["evidence"] or "{}")
    return insights.due_now(f["signal"], f["actionable"], f["carc"], f["state_rule"], f["state_basis"], f["work_state"], dict(f, evidence=ev), today) \
        or appeals.next_step(dict(f, evidence=ev))


# ============================================================ a second payer's share
def test_a_forwarded_share_is_no_work_until_emas_report_reaches_the_day_its_answer_was_due(w):
    """Medicare sent the claim on to the supplement on Apr 1: its answer is due by May 16 (45 days). EMA's report ends on Apr 15."""
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-20")
    assert state(w) == ("cant_check", silence.RULE, 1800), w.snb()
    f = item(w)
    assert f["status"] == "open" and f["appeal_block"] == "waiting"
    assert f["follow_up_on"] == states._add(states.last_day(f["appeal_deadline"], states.row_legal(f), "2026-05-20", f["closes_on"]), -14)
    verdict, action, steps, _title, why = said(w, "2026-05-20")
    assert why.startswith("A newer EMA report is needed: ") and "on Apr 1, 2026" in why and "due by May 16, 2026" in why, why
    assert "EMA's reports on file end on Apr 15, 2026" in why and fits(why), why
    assert verdict.startswith("Can't be checked yet. A newer EMA report is needed"), verdict
    assert action == silence.STEP == list_step(f, "2026-05-20"), action
    assert f"back on the list on {states.day(f['follow_up_on'])}" in steps, steps
    # the same report a month later says no more: still not work, the same dollars
    w.run("2026-06-20")
    assert state(w) == ("cant_check", silence.RULE, 1800), w.snb()
    # a newer report that runs past the day and shows nothing: work, by itself
    w.load([late(D(2026, 6, 5))])
    w.run("2026-06-21")
    assert state(w) == ("work_now", "open", 1800), w.snb()
    assert "newer EMA report" not in (item(w)["state_basis"] or "")


def test_the_newer_report_that_shows_the_payment_settles_it(w):
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-20")
    assert state(w) == ("cant_check", silence.RULE, 1800), w.snb()
    w.load([pay(F.link_no(8), "PAPER-8", 18, posted=D(2026, 4, 28), payer=SUP, patient=2, secondary=SUP, primary=P["medicare"]), late(D(2026, 6, 5))])
    w.run("2026-06-21")
    f = item(w)
    assert f is None or f["work_state"] == "done", w.snb()


def test_the_day_the_report_must_reach_is_the_day_the_answer_was_due(w):
    """A report that ends one day short proves nothing; one that ends on the day does."""
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [late(D(2026, 5, 15))])
    w.run("2026-05-20")
    assert state(w)[:2] == ("cant_check", silence.RULE), w.snb()
    w.load([late(D(2026, 5, 16))])
    w.run("2026-05-20")
    assert state(w)[:2] == ("work_now", "open"), w.snb()


def test_a_share_the_first_payer_did_not_send_on_is_billed_once_a_report_shows_nobody_did(w):
    """The practice usually bills the second payer itself, and the claim files show only some of those bills: 30 days after the first
    payer's answer (May 1) a report has to show that no payment came."""
    first_payer(w, 8, payer=MED835, lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    w.load(ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-20")
    assert state(w) == ("cant_check", silence.RULE, 1800), w.snb()
    assert "left this share to TEST MEDIGAP LIFE on Apr 1, 2026" in item(w)["state_basis"], item(w)["state_basis"]
    w.load([late(D(2026, 5, 10))])
    w.run("2026-05-20")
    assert state(w) == ("work_now", "open", 1800), w.snb()


def _line(w, f, today):
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    out = story.list_line(f, story.next_step(w.conn, f["finding_id"], today=today), today)
    w.conn.row_factory = was
    return out


def test_two_weeks_before_its_last_day_it_is_listed_with_a_look_in_ema_first(w):
    """This second payer must have the claim by May 31. From May 17 on nobody may wait for a report any more."""
    first_payer(w, 8, status="19", crossover=SEC)
    w.load(ema_claim(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-18")
    f = item(w)
    assert f["appeal_deadline"] == "2026-05-31" and state(w)[:2] == ("work_now", "open"), (f["appeal_deadline"], w.snb())
    _verdict, action, steps, _title, why = said(w, "2026-05-18")
    assert "Look in EMA first" in why and fits(why), why
    assert steps.startswith("Look at the claim in EMA first: the newest report here is of Apr 15, 2026"), steps
    line = _line(w, f, "2026-05-18")             # (what the lists, the export and Ask say: a biller who works from them has no steps to read)
    assert line.startswith("Look at the claim in EMA first: the newest report here is of Apr 15, 2026") and line.endswith(action), line
    # with a report that ran past the day, the same item says nothing of the kind
    w.load([late(D(2026, 5, 17))])
    w.run("2026-05-18")
    _verdict, action, steps, _title, why = said(w, "2026-05-18")
    assert "Look in EMA first" not in why and "Look at the claim in EMA first" not in steps, (why, steps)
    assert _line(w, item(w), "2026-05-18") == action


def test_a_persons_own_mark_is_never_moved(w):
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-20")
    fid = item(w)["finding_id"]
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    actions.apply_status(w.conn, fid, "in_progress", "Calling the plan", actor="Biller One", at="2026-05-20T15:00:00+00:00")
    w.conn.commit()
    w.conn.row_factory = was
    w.run("2026-05-21")
    f = item(w)
    assert (f["status"], f["work_state"]) == ("in_progress", "work_now") and f["state_rule"] != silence.RULE, w.snb()


def test_with_no_ema_report_on_file_nothing_changes(w):
    """A practice that loads no EMA report has only its remittances: the share is asked about as before."""
    medicare_crossed(w, 8)
    w.run("2026-05-20")
    f = item(w)
    assert f is None or f["state_rule"] != silence.RULE, w.snb()


def test_the_lists_hold_it_under_cant_be_checked_with_its_dollars_on_both_hosts(tmp_path, monkeypatch):
    """Never on Work now or its export, on the list of its own with its dollars, the same step everywhere, and the banner says the
    dollars while the reports are old."""
    from tests.test_owner_work import hosts
    w = W("file", tmp_path, monkeypatch)
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run("2026-05-20")
    from remitwatch import selfcheck as sc
    fid, bl = item(w)["finding_id"], sc.blindness(w.conn, today="2026-05-20")
    held = next(x for x in bl["sources"] if x["source"] == "held")
    assert (held["items"], held["cents"]) == (1, 1800) and "1 more item ($18) is under Can't be checked" in bl["banner"], bl
    assert bl["cents"] == sum(x["cents"] for x in bl["sources"] if x["source"] == "835") + 1800, bl
    w.close()
    monkeypatch.setenv("REMITWATCH_TODAY", "2026-05-20")
    for host, c in hosts(monkeypatch, str(tmp_path / "store.sqlite"), tmp_path):
        page = lambda **kw: c.get("/api/findings", params=dict(  # noqa: E731
            {"category": "denial,bundling,downcoding,underpayment,owner", "live": 1, "status": "all", "limit": 200}, **kw)).json()["items"]
        assert fid not in {r["finding_id"] for r in page(state="todo")}, host
        row = next(r for r in page(state="cant_check") if r["finding_id"] == fid)
        assert row["shortfall_cents"] == 1800 and row["state_basis"].startswith("A newer EMA report is needed"), (host, row["state_basis"])
        one = c.get(f"/api/findings/{fid}?story=1").json()
        assert one["finding"]["next_step"] == one["explain"]["next_step"]["action"] == silence.STEP, (host, one["finding"]["next_step"])
        sheet = c.get("/api/findings.csv", params={"view": "worklist", "state": "cant_check", "status": "all"}).text
        assert silence.STEP in sheet and silence.STEP not in c.get("/api/findings.csv?view=worklist&state=todo&status=all").text, host
        assert "under Can't be checked" in json.dumps(c.get("/api/ema/blind").json(), ensure_ascii=False), host


# ============================================================ a claim no payer answered
TODAY = "2026-06-10"


def _ema(s, lg, tmp_path, *more: list, n: int = 573) -> None:
    """A Production report that holds EMA claim n (a 99214 of Mar 2 at $223.65, charged Mar 4, nothing posted) and `more`."""
    load(s, lg, tmp_path, [charge(F.link_no(n), cpt="99214", amount=223.65, patient=_name(n), svc=D(2026, 3, 2), posted=D(2026, 3, 4),
                                  status="Payment Pending", payer=BCP, primary=BCP)] + [r for rows in more for r in rows])


def _sent(s, lg, tmp_path, end: dt.date, n: int = 573) -> None:
    """EMA claim n sent to Blue Cross on Mar 5, nothing back. EMA's Production ends on `end`; Blue Cross's remittances run to Jun 4."""
    from tests.test_837_sends import clm837, send
    _ema(s, lg, tmp_path, activity(end, 631, lag=10), n=n)
    _paid_codes(s, tmp_path, [("99214", "223.65", "90.00")], pay_date="20260227", start=500)
    _paid_codes(s, tmp_path, [("99214", "223.65", "90.00")], pay_date="20260604")
    send(s, tmp_path, [clm837(F.claim_id(n), [("99214", "223.65", "20260302")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(n))], "20260305")


@pytest.mark.parametrize("kind", KINDS)
def test_a_first_claim_with_no_answer_is_work_only_once_emas_report_passes_the_day_it_was_due(tmp_path, kind, monkeypatch):
    """The payer's remittances reach June and hold no answer. EMA had posted one for 10 in 100 of such claims all the same, so EMA's own
    report has to pass the day too."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _sent(s, lg, tmp_path, D(2026, 3, 25))
    run(s, lg)
    f = _item(s, 573)
    due = json.loads(f["evidence"])["answer_due"]
    assert (f["signal"], f["work_state"], f["state_rule"]) == ("NO_ANSWER", "cant_check", silence.RULE), (f["work_state"], f["state_basis"])
    assert f["shortfall_cents"] == 9000 and due > "2026-03-25", (f["shortfall_cents"], due)
    assert f"the claim went to Anthem / BCBS on Mar 5, 2026; its answer was due by {states.day(due)}, and EMA's reports on file end on Mar 25, 2026" \
        in f["state_basis"], f["state_basis"]
    assert drawer(s, f)["action"] == silence.STEP == list_step(f, TODAY)
    # a newer report of later visits only says nothing of this one
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 632, lag=20))
    run(s, lg)
    assert _item(s, 573)["state_rule"] == silence.RULE, _item(s, 573)["state_basis"]
    _ema(s, lg, tmp_path, activity(D(2026, 3, 25), 631, lag=10), activity(D(2026, 6, 5), 632, lag=20))
    run(s, lg)
    f = _item(s, 573)
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "open", 9000), (f["work_state"], f["state_basis"])
    lg.close()
    s.close()


def _batch_history(end: dt.date, weeks_in: int = 4, payer: str = BCP) -> list[dict]:
    """20 visits in each of five 14-day bands of age on `end`, 3 of each of the first `weeks_in` bands still in EMA's print batch."""
    out = []
    for band in range(5):
        for k in range(20):
            on, n = end - dt.timedelta(days=band * 14 + 3), 700 + band * 20 + k
            out.append(charge(F.link_no(n), cpt="99212", amount=80, patient=_name(n), svc=on, posted=on, payer=payer, primary=payer,
                              status="Batched for Printing" if band < weeks_in and k < 3 else "Resolved/Paid"))
    return out


def _in_batch(s, lg, tmp_path, *, history: bool = True, end: dt.date = D(2026, 6, 5), more=()) -> None:
    """EMA claim 512: a 99213 of May 6 at $150, charged May 8, in EMA's print batch on `end`."""
    rows = [charge(F.link_no(512), cpt="99213", amount=150, patient=_name(512), svc=D(2026, 5, 6), posted=D(2026, 5, 8), payer=BCP, primary=BCP,
                   status="Batched for Printing")] + activity(end, 631, lag=10) + (_batch_history(end) if history else [])
    load(s, lg, tmp_path, rows + list(more))


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_in_the_print_batch_is_late_by_its_payers_own_usual_time(tmp_path, kind, monkeypatch):
    """This payer's claims leave EMA's print batch within 56 days (measured from EMA's own report). One of 28 days is not late; at 63 days
    nobody knows while EMA's last word is of day 28; with a report that still shows it there on day 61 it is stuck: work."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _in_batch(s, lg, tmp_path)
    run(s, lg)
    assert json.loads(s.conn.execute("SELECT value FROM meta WHERE key=?", (silence.BATCH_KEY,)).fetchone()[0]) == {"Anthem / BCBS": 56}
    f = _item(s, 512)
    assert unanswered.batch_of(f) == "print", f["evidence"]
    assert (f["work_state"], f["state_rule"], f["follow_up_on"]) == ("waiting", silence.BATCH_WAIT, "2026-07-03"), (f["state_rule"], f["state_basis"])
    assert f["state_basis"] == ("Not late yet: Anthem / BCBS's claims usually leave EMA's print batch within 56 days, and this one's charges were "
                                "posted on May 8, 2026. Check on Jul 3, 2026"), f["state_basis"]
    run(s, lg, "2026-07-10")
    f = _item(s, 512)
    assert (f["work_state"], f["state_rule"]) == ("cant_check", silence.RULE), (f["state_rule"], f["state_basis"])
    assert "EMA last showed it there on Jun 5, 2026, so it may have gone out since" in f["state_basis"], f["state_basis"]
    _in_batch(s, lg, tmp_path, end=D(2026, 7, 8))
    run(s, lg, "2026-07-10")
    f = _item(s, 512)
    assert f["work_state"] == "work_now" and "Look in EMA first" not in f["state_basis"], (f["state_rule"], f["state_basis"])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_print_batch_nobody_usually_leaves_claims_in_is_work_as_before(tmp_path, kind, monkeypatch):
    s, lg = _world(tmp_path, kind, monkeypatch)
    _in_batch(s, lg, tmp_path, history=False)
    run(s, lg)
    assert json.loads(s.conn.execute("SELECT value FROM meta WHERE key=?", (silence.BATCH_KEY,)).fetchone()[0]) == {}
    f = _item(s, 512)
    assert (f["signal"], f["work_state"]) == ("NOT_SENT", "work_now"), (f["state_rule"], f["state_basis"])
    lg.close()
    s.close()


def test_the_usual_time_in_the_batch_needs_twenty_visits_a_band_and_no_gap():
    """One full band is no habit (every claim starts in a batch), and a band with 1 in 20 left is the end of it; never more than 70 days."""
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE ema_lines (payer_group TEXT, link TEXT, svc TEXT, as_of TEXT, status TEXT, first_charge_posted TEXT)")

    def visits(grp, band, n, held):
        on = (D(2026, 6, 5) - dt.timedelta(days=band * 14 + 3)).isoformat()
        c.executemany("INSERT INTO ema_lines VALUES (?,?,?,'2026-06-05',?,?)",
                      [(grp, f"{grp}{band}-{k}", on, "Batched for Printing" if k < held else "Resolved/Paid", on) for k in range(n)])
    for band, held in ((0, 5), (1, 5), (2, 1), (3, 5)):
        visits("TWO", band, 20, held)
    visits("ONE", 0, 20, 5)
    visits("ONE", 1, 20, 1)
    for band in range(2):
        visits("FEW", band, 19, 19)
    for band in range(12):
        visits("LONG", band, 20, 20)
    assert silence.measure(c) == {"TWO": 28, "LONG": 70}
    c.execute("DROP TABLE ema_lines")
    assert silence.measure(c) == {} and silence.usual(c) == {}, "a store without EMA's report has no habit to read"


# ============================================================ work done, with no word back
def _denied_item(s, **kw) -> None:
    tk = TS.denied(s, reason=("CO", "16"))
    TS.item(s, **dict(dict(signal="DENIED_MISSING_INFO", carc="16", actionable="correct_and_resubmit", line_key=TS.line_key(s, tk),
                           claim_key=f"{tk}-0", transaction_key=tk), **kw))


def _send(s, day: str, freq: str = "7") -> None:
    x12_837.ensure_schema(s.conn)
    key = f"K-{day}-{freq}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id, read_version) "
                   "VALUES (?,?,?,?,?,?,?)", (key, F.claim_id(1), day, freq, "BLUE CROSS TEST", "BCT01", x12_837.READ_VERSION))
    s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, service_date, units) "
                   "VALUES (?,?,?,?,?,?,?)", (f"{key}-1", key, F.claim_id(1), 1, "99213", TS.S, 1))
    s.conn.commit()


EMA_ROWS = [TS.charge(F.link_no(1)), TS.pay(F.link_no(1), F.check_no(1), 0), TS.later()]       # EMA's report reaches May 1


@pytest.mark.parametrize("ar,sent,due,words", [
    (None, "2026-04-10", "2026-06-01", "Sent again electronically to Anthem / BCBS on Apr 10, 2026 (837 claim file, a replacement claim); its answer "
                                       "was due by Jun 1, 2026, and EMA's reports on file end on May 1, 2026, so it may have come since"),
    (dict(note="04/15/2026 called payer, claim in process"), None, "2026-05-30", "dated Apr 15, 2026 in the note; its next check was due by May 30, 2026, "
     "and EMA's reports on file end on May 1, 2026, so it may have been worked since"),
    (dict(follow=D(2026, 5, 20)), None, "2026-05-20", "EMA has a follow-up date of May 20, 2026 on it; EMA's reports on file end on May 1, 2026, before "
     "that day, so it may have been worked since")])
def test_a_follow_up_is_due_only_once_a_report_passes_its_day(store, ledger, tmp_path, ar, sent, due, words):        # noqa: F811
    """A claim sent again, a call the A/R's note tells of, a follow-up date a biller set in EMA: each waits for its day, and after it the
    item is work only where a report past that day still shows nothing."""
    _denied_item(store)
    if sent:
        _send(store, sent)
    TS.load(store, ledger, tmp_path, EMA_ROWS,
            [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=TS.SVC, aging=D(2026, 4, 20), current=150, status="Denied", **ar)] if ar else None)
    st = TS.state(store, today="2026-05-03")
    assert (st["work_state"], st["follow_up_on"]) == ("waiting", due), (st["rule"], st["state_basis"])
    st = TS.state(store, today="2026-06-15")
    assert (st["work_state"], st["rule"], st["appeal_block"]) == ("cant_check", silence.RULE, "waiting"), st["state_basis"]
    assert words in st["state_basis"] and st["state_basis"].startswith(silence.LEAD), st["state_basis"]
    assert st["evidence"][0]["kind"] == "feed_gap" and st["evidence"][0]["date"] == "2026-05-01", st["evidence"][0]
    TS.load(store, ledger, tmp_path, EMA_ROWS + [TS.later(98, D(2026, 6, 14))])
    st = TS.state(store, today="2026-06-15")
    assert (st["work_state"], st["rule"]) == ("work_now", "follow_up_due"), st["state_basis"]


def test_a_payment_taken_back_waits_for_its_new_answer_the_same_way(store, ledger, tmp_path):        # noqa: F811
    """Blue Cross reversed its answer on Apr 10 and owes a new one within 45 days, by May 25. EMA's reports end on May 1."""
    tk = TS.denied(store)
    rev = {"rule": "same_day_answers", "reclass": "reversed_no_answer", "label": "Reversed by the payer, no new answer yet",
           "hint": "Blue Cross reversed this payment on 2026-04-10 and no new answer is on file.", "state_hint": "waiting", "strength": "proven",
           "proof": [{"date": "2026-04-10", "source": "835", "kind": "reversal", "text": "reversal", "decisive": True}]}
    TS.item(store, line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, evidence={"archive_rule": rev})
    TS.load(store, ledger, tmp_path, EMA_ROWS)
    st = TS.state(store, today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("cant_check", silence.RULE) and "due by May 25, 2026" in st["state_basis"], (st["rule"], st["state_basis"])
    TS.load(store, ledger, tmp_path, EMA_ROWS + [TS.later(98, D(2026, 5, 26))])
    st = TS.state(store, today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("work_now", "follow_up_due"), st["state_basis"]


def test_a_claim_sent_again_unchanged_may_have_been_paid_all_the_same(store, ledger, tmp_path):        # noqa: F811
    """The referral denial went back unchanged on day 28. Whether the plan paid it that time shows only on a report past the day its answer
    was due; until then nobody chases the referral. With such a report the denial is the work, as before."""
    from tests import test_resend_unchanged as RU
    RU._world(store, ledger, tmp_path, ends=RU.VISIT + dt.timedelta(days=40))
    st = RU._state(store)
    assert (st["work_state"], st["rule"]) == ("cant_check", silence.RULE), (st["rule"], st["state_basis"])


def test_a_deductible_sent_to_the_plan_names_one_day_from_the_wait_to_the_hold(w):
    """The supplement got the claim on Jun 10. The day it is waited for is the day the held item names: never a second count of its own."""
    from tests.test_words_second_payers import DED, LEFT, deductible_bill, to_second
    medicare_crossed(w, 8, lines=DED)
    to_second(w, "2026-06-10", payer=SUP, paid=0, left=9000)
    w.load(deductible_bill(w, answer=LEFT) + ema_claim(8, second=SUP, primary=P["medicare"], payer=P["medicare"], paid=0, co45=60) + [late(D(2026, 6, 15))])
    w.run("2026-06-20")
    f = item(w)
    assert f["work_state"] == "waiting", w.snb()
    due = f["follow_up_on"]
    w.run("2026-09-01")
    f = item(w)
    assert (f["work_state"], f["state_rule"]) == ("cant_check", silence.RULE), w.snb()
    assert f"due by {states.day(due)}" in f["state_basis"], (due, f["state_basis"])


def test_a_remittance_ready_for_posting_may_be_posted_by_now(store, ledger, tmp_path):     # noqa: F811
    TS.item(store, signal="NO_ANSWER", category="denial", actionable="review", carc=None, line_key=None, claim_key=None, transaction_key=None,
            source="ema", ema_link=F.link_no(1), payment_date=None, evidence={"sent": "2026-03-05"})
    rows = [TS.charge(F.link_no(1), status="Ready for Posting", posted=D(2026, 3, 30))]
    TS.load(store, ledger, tmp_path, rows + [TS.later()])
    st = TS.state(store, today="2026-05-02")
    assert (st["work_state"], st["rule"]) == ("waiting", "ready_for_posting"), st["state_basis"]
    due = st["follow_up_on"]
    st = TS.state(store, today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("cant_check", silence.RULE), st["state_basis"]
    assert f"its posting was due by {states.day(due)}, and EMA's reports on file end on May 1, 2026, so it may be posted by now" in st["state_basis"], \
        st["state_basis"]


def test_an_answer_is_never_silence(store, ledger, tmp_path):     # noqa: F811
    """The same denial with nothing sent since: the refusal itself is the work, however old EMA's report is."""
    _denied_item(store)
    TS.load(store, ledger, tmp_path, EMA_ROWS)
    st = TS.state(store, today="2026-09-01")
    assert (st["work_state"], st["rule"]) == ("work_now", "open") and "silence" not in st, st["state_basis"]


# ============================================================ how far EMA's reports run
@pytest.mark.parametrize("why,fx,day", [
    ("no report at all", dict(boxes=[]), None),
    ("the report that covers the visit", dict(boxes=[("service", "2026-01-01", "2026-04-30", "2026-05-01")]), "2026-05-01"),
    ("only a report of another year", dict(boxes=[("service", "2024-01-01", "2024-12-31", "2026-05-01")]), "2026-05-01"),
    ("an older visit no report covers", dict(boxes=[("service", "2026-04-01", "2026-04-30", "2026-05-01")]), None),
    ("a posting-date report without a gap", dict(boxes=[("service", "2026-01-01", "2026-04-30", "2026-05-01"), ("posted", "2026-05-01", "2026-05-20",
                                                                                                          "2026-05-20")]), "2026-05-20"),
    ("two of them in a row, in any order", dict(boxes=[("posted", "2026-05-21", "2026-06-05", "2026-06-05"), ("posted", "2026-05-02", "2026-05-20", "2026-05-20"),
                                                       ("service", "2026-01-01", "2026-04-30", "2026-05-01")]), "2026-06-05"),
    ("a posting-date report after a gap", dict(boxes=[("service", "2026-01-01", "2026-04-30", "2026-05-01"), ("posted", "2026-05-10", "2026-05-20",
                                                                                                        "2026-05-20")]), "2026-05-01"),
    ("a posting-date report that starts before the visit", dict(boxes=[("posted", "2026-02-01", "2026-05-20", "2026-05-20")]), "2026-05-20"),
    ("the item's own line in EMA", dict(lines=["2026-04-20"], boxes=[]), "2026-04-20"),
    ("an open line on the A/R", dict(ar=[(100, "2026-05-08")], boxes=[]), "2026-05-08"),
    ("a line the A/R shows at zero", dict(ar=[(0, "2026-05-08")], boxes=[]), None)])
def test_how_far_emas_reports_run_for_one_visit(why, fx, day):
    """The visit is of Mar 2, 2026. (A report of another year ended before... the visit itself: nothing newer is on file, so its end is where
    EMA's word ends.)"""
    boxes = [dict(scope=s, **({"svc_lo": lo, "svc_hi": hi} if s == "service" else {"posted_lo": lo, "posted_hi": hi}), as_of=a) for s, lo, hi, a in fx["boxes"]]
    if why == "only a report of another year":
        boxes = [dict(b, as_of="2025-01-05") for b in boxes]
        day = "2025-01-05"
    got = silence.reaches({"item": {"service_date": "2026-03-02"}, "ctx": {"boxes": boxes},
                           "ema": {"lines": [{"as_of": x} for x in fx.get("lines", [])]},
                           "ar": [{"balance": b, "as_of": a} for b, a in fx.get("ar", [])]})
    assert got == day, (why, got)


# ============================================================ the rule by itself
HELD, STAYS = ("cant_check", silence.RULE), ("work_now", "follow_up_due")


def _hold(today: str, *, due: str = "2026-05-16", item: dict | None = None, rule: str = "follow_up_due", in_batch: dict | None = None, **res) -> dict:
    """An item listed because nothing came by `due`, on `today`. EMA's reports end on Apr 15, 2026; the item's last day is Aug 31, 2026."""
    f = {"finding_id": "F1", "signal": "DENIED_MISSING_INFO", "status": "open", "service_date": "2026-03-02", "payer_group": "Cigna",
         "appeal_deadline": "2026-08-31", "evidence": "{}", **(item or {})}
    fx = {"item": f, "ar": [], "ema": {}, "r835": {"rows": []}, "ctx": {"in_batch": in_batch or {}, "boxes": [
        {"scope": "service", "svc_lo": "2026-01-01", "svc_hi": "2026-04-15", "as_of": "2026-04-15"}]}}
    got = {"work_state": "work_now", "rule": rule, "state_basis": "Sent again on Apr 1, 2026; no answer by May 16, 2026: follow up", "evidence": []}
    silence.mark(got, "follow_up_due", due, "the claim was sent again on Apr 1, 2026")
    got.update(res)
    silence.hold(fx, got, today)
    return got


def _is(got: dict) -> tuple:
    return got["work_state"], got["rule"]


def test_the_rule_moves_only_what_waits_for_an_answer_that_was_due():
    assert _is(_hold("2026-06-10")) == HELD
    assert _is(_hold("2026-06-10", due="2026-06-10")) == HELD, "an answer due today is not on a report that ended in April"
    assert _is(_hold("2026-06-10", due="2026-06-11")) == STAYS, "nothing is late yet: something else lists it"
    assert _is(_hold("2026-06-10", due="2026-04-15")) == STAYS, "the report ran to that very day"
    assert _is(_hold("2026-06-10", work_state="waiting")) == ("waiting", "follow_up_due")


def test_a_persons_mark_decides_and_a_start_the_run_made_does_not():
    """A biller's Started or Sent stays where they put it, its follow-up day their reminder. Where the run itself started an item (the
    payer's answer to a claim someone was chasing), nobody has decided anything on it."""
    assert _is(_hold("2026-06-10", item={"status": "in_progress"}, person=True)) == STAYS
    assert _is(_hold("2026-06-10", item={"status": "appealed"}, person=True)) == STAYS
    assert _is(_hold("2026-06-10", item={"status": "in_progress"}, person=False)) == HELD


def test_a_mark_counts_only_while_its_own_rule_decides_the_item():
    """What the payer was asked was marked, and a later step decided the item on an answer: that answer is the work."""
    got = _hold("2026-06-10", rule="work_answered")
    assert _is(got) == ("work_now", "work_answered") and "silence" not in got


@pytest.mark.parametrize("rule,skips,held", [
    ("open", None, True), ("open_late", None, True), ("note_unread", None, True), ("second_claim_not_seen", None, True),
    ("second_needs_new_answer", None, True), ("second_skips_deductible", "bill", True), ("second_skips_deductible", "claim", False),
    ("second_answered_zero", None, False), ("second_left_this_line", None, False), ("follow_up_nothing_sent", None, False)])
def test_a_second_payers_own_answer_is_never_read_as_silence(rule, skips, held):
    """A share the second payer has said nothing of waits for a report. Its $0 answer, a payment of the claim's other lines, or what its
    plan did with this patient's deductible on this very claim is its answer: the work is there now, however old the report is."""
    share = {"signal": "SECONDARY_NOT_BILLED", "payer_group": "Medicare", "payment_date": "2026-04-01",
             "evidence": json.dumps({"second_payer": SUP, "first_payer": "Medicare", "crossover": SUP, "share": "deductible"})}
    got = _hold("2026-06-10", rule=rule, item=share, **({"skips": {"by": skips}} if skips else {}))
    assert _is(got) == (HELD if held else ("work_now", rule)), got


@pytest.mark.parametrize("rule,more,held", [
    ("open", {}, True), ("open_late", {}, True), ("note_unread", {}, True),
    ("work_answered", {}, False), ("person_started", {}, False),
    ("open", {"ema_bare_zero": {"on": "2026-04-02", "check_tail": "0456"}}, False),
    ("open", {"ema_says": {"class": "denied", "status": "Denied", "as_of": "2026-04-15"}}, False),
    ("open", {"ema_status": "Rejected", "never_reached": True}, False)])
def test_a_first_claim_ema_says_was_answered_is_never_read_as_silence(rule, more, held):
    """EMA shows $0 on a check, calls the claim Denied or says the clearinghouse refused it: something came back, and that is the work."""
    claim = {"signal": "NO_ANSWER", "evidence": json.dumps({"sent": "2026-03-10", "answer_due": "2026-05-16", **more})}
    got = _hold("2026-06-10", rule=rule, item=claim)
    assert _is(got) == (HELD if held else ("work_now", rule)), got


def test_every_page_gives_a_held_item_the_same_step():
    """The list, its export and Ask read insights.due_now first; a page that asks only for the item's own short step reads story.short_step."""
    from remitwatch import story
    f = {"signal": "SECONDARY_NOT_BILLED", "actionable": "bill", "carc": None, "work_state": "cant_check", "state_rule": silence.RULE,
         "state_basis": "A newer EMA report is needed: its answer was due by May 16, 2026", "evidence": "{}"}
    assert insights.due_now(f["signal"], f["actionable"], None, silence.RULE, f["state_basis"], "cant_check", f, "2026-06-10") == silence.STEP
    assert story.short_step(f, "2026-06-10") == silence.STEP
    listed = dict(f, work_state="work_now", state_rule="open")
    assert insights.due_now(f["signal"], f["actionable"], None, "open", "", "work_now", listed, "2026-06-10") != silence.STEP
    assert story.short_step(listed, "2026-06-10") != silence.STEP


def test_it_comes_back_two_weeks_before_its_last_day_to_the_day():
    got = _hold("2026-08-16")
    assert _is(got) == HELD and got["follow_up_on"] == "2026-08-17", got
    got = _hold("2026-08-17")
    assert _is(got) == STAYS and got["silence"]["why"] == "near" and "Look in EMA first" in got["state_basis"], got


def test_held_it_bills_no_patient_and_joins_no_bulk_appeal():
    """The list's "Bill the patient" flag and a bulk appeal's door both read the state's own marks."""
    got = _hold("2026-06-10", bills_patient=True)
    assert _is(got) == HELD and "bills_patient" not in got and got["appeal_block"] == "waiting", got
    got = _hold("2026-08-20", bills_patient=True)
    assert _is(got) == STAYS and got["bills_patient"] is True and got.get("appeal_block") is None, got


def test_a_claim_in_the_batch_whose_first_payer_answered_is_not_read_by_the_first_payers_time():
    """How long a payer's claims sit in the print batch was measured on first claims. A second claim there is work as before."""
    ev = {"ema_status": "Batched for Printing", "not_sent": True, "status_as_of": "2026-04-15", "entered_on": "2026-03-20"}
    batch = {"signal": "NOT_SENT", "payer_group": "Cigna"}
    got = _hold("2026-06-10", rule="open", in_batch={"Cigna": 56}, item=dict(batch, evidence=json.dumps(ev)))
    assert _is(got) == HELD, got
    got = _hold("2026-06-10", rule="open", in_batch={"Cigna": 56}, item=dict(batch, evidence=json.dumps(dict(ev, first_answered="2026-03-15"))))
    assert _is(got) == ("work_now", "open"), got


@pytest.mark.parametrize("ev,words", [
    ({"entered_on": "2026-03-20"}, "this one's charges were posted on Mar 20, 2026"), ({"charged": "2026-03-20"}, "this one's charges were posted on Mar 20, 2026"),
    ({"sent": "2026-03-20", "sent_basis": "the date EMA created the bill"}, "this one's bill was made on Mar 20, 2026"),
    ({"sent": "2026-03-20", "sent_basis": "the date of service"}, "this one's visit was on Mar 20, 2026"), ({}, "this one's visit was on Mar 2, 2026")])
def test_a_claim_in_the_batch_names_the_day_it_is_counted_from_for_what_it_is(ev, words):
    item = {"signal": "REJECTED_PRE_PAYER", "payer_group": "Cigna",
            "evidence": json.dumps({"ema_status": "Batched for Printing", "not_sent": True, "export_as_of": "2026-04-15", **ev})}
    got = _hold("2026-06-10", rule="open", in_batch={"Cigna": 56}, item=item)
    assert _is(got) == HELD and words in got["state_basis"], got["state_basis"]


def test_a_persons_own_follow_up_day_stays_on_the_list(store, ledger, tmp_path):      # noqa: F811
    """A biller marked the denial Sent. The day its answer was due passes, and the list reminds them, though EMA's reports end before it."""
    _denied_item(store, status="appealed", appealed_at="2026-04-10T15:00:00+00:00", status_changed_at="2026-04-10T15:00:00+00:00")
    TS.event(store, "F1", "manual", at="2026-04-10T15:00:00+00:00", frm="open", to="appealed")
    TS.load(store, ledger, tmp_path, EMA_ROWS)
    st = TS.state(store, today="2026-05-02")
    assert (st["work_state"], st["rule"]) == ("waiting", "work_waiting"), (st["rule"], st["state_basis"])
    st = TS.state(store, today="2026-08-01")
    assert (st["work_state"], st["rule"], st["person"]) == ("work_now", "follow_up_due", True), (st["rule"], st["state_basis"])


# ============================================================ held is still that money's item
def _held(w) -> dict:
    """The world of the first test: a share forwarded on Apr 1, its answer due by May 16, EMA's reports to Apr 15, read on Jun 10."""
    medicare_crossed(w, 8)
    w.load(ema_medicare(8) + [late(D(2026, 4, 15))])
    w.run(TODAY)
    f = item(w)
    assert (f["work_state"], f["state_rule"]) == ("cant_check", silence.RULE), f["state_basis"]
    return f


@pytest.mark.parametrize("when", ["before the item's first run", "after it"])
def test_what_the_owner_never_pursues_stays_let_go(w, when):
    """The hiding rules act after the states are decided: a new item of a hidden code was left under Can't be checked (the first private
    run of this rule, a share of a code the owner does not chase)."""
    rule = {"kind": "hide_rule", "op": "add", "payer_group": "*", "signal": "*", "code": "99213", "modifier": "*", "reason": "*", "note": "Not pursued",
            "actor": "Owner Test (owner's password)", "at": "2026-06-01T15:00:00+00:00"}
    if when == "after it":
        _held(w)
    else:
        medicare_crossed(w, 8)
        w.load(ema_medicare(8) + [late(D(2026, 4, 15))])
    actions.apply(w.conn, rule)
    w.conn.commit()
    w.run(TODAY)
    f = item(w)
    assert (f["status"], f["work_state"], f["state_rule"]) == ("dismissed", "accepted", "hidden_rule"), f["state_basis"]
    assert silence.held(w.conn) == {"items": 0, "cents": 0}


@pytest.mark.parametrize("status,want", [("dismissed", ("accepted", "person_let_go")), ("lost", ("accepted", "person_lost"))])
def test_what_a_person_decides_on_a_held_item_stands_at_once_and_in_the_next_run(w, status, want):
    f = _held(w)
    actions.apply_status(w.conn, f["finding_id"], status, "not worth it", actor="Biller One", at="2026-06-10T15:00:00+00:00")
    w.conn.commit()
    w.run("2026-06-11")
    assert state(w)[:2] == want, item(w)["state_basis"]


def test_the_self_audit_counts_a_held_share_as_money_an_item_has(w):
    f = _held(w)
    got = w.audit(TODAY)
    assert got["gap"] == [] and got["held"] == [] and [x[2:] for x in got["listed"]] == [(f["shortfall_cents"], ("cant_check", "SECONDARY_NOT_BILLED"))], got


def test_a_held_share_no_rule_raises_any_more_is_put_back_held(w, monkeypatch):
    """A rule's slip drops the item and nothing says why: the self-check puts it back as it does for a listed one, and it stays held."""
    fid = _held(w)["finding_id"]
    real = detect.Detector.save
    monkeypatch.setattr(detect.Detector, "save", lambda self, *a, **k: (self.findings.pop(fid, None), real(self, *a, **k))[1])
    for day in ("2026-06-11", "2026-06-12"):
        w.run(day)
        f = item(w)
        assert (f["finding_id"], f["work_state"], f["state_rule"], f["shortfall_cents"]) == (fid, "cant_check", silence.RULE, 1800), w.snb()
        assert f["hint"] == selfcheck.KEPT_HINT, f["hint"]
        van = next(c for c in selfcheck.meta_get(w.conn, selfcheck.K_LAST)["checks"] if c["id"] == "vanished")
        assert (van["status"], van["examples"]) == ("fail", [fid]), van


def test_a_held_share_keeps_the_size_its_state_gives_it(w):
    """The patient paid $30 of the $50 deductible on the line Medicare first put it on, so $20 is open here, whether listed or held."""
    from tests.test_second_payer_read_by_hand import moved
    w.load(moved(w, 3000, ends=D(2026, 5, 10)))
    w.run(TODAY)
    assert state(w, "99213") == ("cant_check", silence.RULE, 2000), (w.snb(), w.wiring())


def test_a_held_denial_of_the_second_payer_stays_worth_the_share_the_first_one_left(world, tmp_path):      # noqa: F811
    """Blue Cross owes at most the $48.05 Cigna left, never its own rates. The corrected claim went out, and the day its answer was due
    passed with no newer report: held, the item is worth that share as it was while it waited."""
    from tests import test_sweep_fix3 as B
    store, lg = world
    cid = B.b_world(store, lg, tmp_path, n=96, action="Corrected Claim Sent")
    B.run(store, B.TODAY_B)
    r = next(r for r in B.b_items(store, cid) if r["work_state"] == "waiting")
    day = (dt.date.fromisoformat(r["follow_up_on"]) + dt.timedelta(days=1)).isoformat()
    B.run(store, day)
    got = [(x["work_state"], x["state_rule"], x["shortfall_cents"]) for x in B.b_items(store, cid) if x["finding_id"] == r["finding_id"]]
    assert got == [("cant_check", silence.RULE, 4805)], B.brief(B.b_items(store, cid))


@pytest.mark.parametrize("kind", KINDS)
def test_a_held_corrected_claim_is_worth_what_its_payer_pays(tmp_path, kind):
    """Anthem put a visit on the patient (PR-204, $223.65), and a corrected claim went back to it. What comes back is Anthem's own rate for
    the visit, never the patient's share: while the item waits for the answer, and while no report on file can show that answer."""
    from remitwatch import ema_reports as er
    from tests.test_837_sends import clm837, send
    from tests.test_decisions_review import _production_covers
    from tests.test_settled_elsewhere import ANTHEM, _add, _clp, _line, _store, _usual
    s = _store(tmp_path, kind)
    er.ensure_schema(s.conn)
    _production_covers(s, "2026-01-01", "2026-10-15")
    pcn = "CB0000P01C017"
    _add(s, tmp_path, _usual("12", "117.60") + [_clp(pcn, "1", _line("0.00", "CAS*PR*204*223.65~"))], "20261001", **ANTHEM)
    send(s, tmp_path, [clm837(pcn, [("99214", "223.65", "20260914")], payer=("ANTHEM", "ANTHM"), freq="7")], "20261010")
    seen = {}
    for day in ("2026-10-20", "2027-01-05"):
        det = detect.Detector(s, run_id=f"r{day}", today=day)
        det.run()
        assert det.ema_errors == [], det.ema_errors
        f = dict(s.query("SELECT * FROM findings WHERE signal='DENIED_PLAN_EXCLUSION' AND COALESCE(stale,0)=0")[0])
        rate = json.loads(f["evidence"])["payer_rate_cents"]
        assert 0 < rate < 22365 and f["shortfall_cents"] == rate, (day, f["shortfall_cents"], rate)
        seen[day] = (f["work_state"], f["state_rule"])
    assert seen == {"2026-10-20": ("waiting", "work_waiting"), "2027-01-05": ("cant_check", silence.RULE)}, seen
    s.close()


def test_only_an_open_held_item_is_watched_for_leaving_without_a_reason():
    f = {"status": "open", "work_state": "cant_check", "state_rule": silence.RULE, "stale": 0}
    assert selfcheck._is_held(f) and selfcheck._is_held(dict(f, status="in_progress"))
    for k, v in (("stale", 1), ("status", "resolved"), ("status", "dismissed"), ("state_rule", "cant_check_no_source"), ("work_state", "done")):
        assert not selfcheck._is_held(dict(f, **{k: v})), (k, v)


def test_what_the_self_check_puts_back_keeps_the_state_it_had(store):     # noqa: F811
    """A run drops a held item and a listed one for no reason: each is put back as it was. A held item put back as work would send a biller
    after a claim nobody can check yet."""
    from tests.test_selfcheck import add_item, run as check
    c = store.conn
    detect.ensure_schema(c)
    add_item(c, "a" * 24, signal="SECONDARY_NOT_BILLED", work_state="cant_check", state_rule=silence.RULE, state_basis="A newer EMA report is needed: x",
             follow_up_on="2026-08-17")
    add_item(c, "b" * 24, signal="DENIED_AUTH", work_state="work_now", state_rule="open")
    check(c, lambda conn: conn.execute("DELETE FROM findings"), "r1", today=TODAY)
    got = {r[0]: tuple(r)[1:] for r in c.execute("SELECT finding_id, work_state, state_rule, follow_up_on FROM findings")}
    assert got == {"a" * 24: ("cant_check", silence.RULE, "2026-08-17"), "b" * 24: ("work_now", "open", None)}, got


def test_no_second_item_of_the_same_money_comes_up_while_one_is_held():
    """A payer refused the claim and its one visit on one day: two items, one piece of money. The claim's waits under the visit's, also
    while the visit's follow-up day is past the end of EMA's reports. Control: once the visit's item is closed the claim's is listed."""
    visit = row("a" * 24, "DENIED_AUTH", code="99214", cents=9000, payer="Aetna")
    whole = row("b" * 24, "CLAIM_DENIED_UNPAID", code="99214", cents=9000, payer="Aetna", line=False, ev={"unpaid": [["99214", "2026-03-02"]], "codes": ["99214"]})
    for st, waits in ((decided(), True), (decided("cant_check", silence.RULE), True), (decided("cant_check", "cant_check_no_source"), False),
                      (decided("done", "paid_later"), False)):
        got = {"a" * 24: dict(st), "b" * 24: decided()}
        once.listed_once([visit, whole], got, today=TODAY)
        assert (got["b" * 24]["work_state"] == "waiting", got["b" * 24].get("listed_under")) == (waits, "a" * 24 if waits else None), (st, got["b" * 24])
        assert got["a" * 24]["work_state"] == st["work_state"], got["a" * 24]


def test_the_results_tab_groups_them_under_one_plain_reason(w):
    import re
    assert re.split(r"[:.(]", _held(w)["state_basis"], maxsplit=1)[0].strip() == silence.LEAD


# ============================================================ the day comes with no new file
def _plant(db: str, at: str, *rows) -> None:
    """The newest analysis as of `at` (UTC), and items of invented claims: (work state, follow-up day)."""
    c = sqlite3.connect(db)
    c.execute("UPDATE detection_runs SET started_at = ?, finished_at = ?", (at, at))
    for k, (ws, on, *status) in enumerate(rows):
        c.execute("INSERT OR REPLACE INTO findings (finding_id, signal, category, status, work_state, follow_up_on, stale, patient_control_number) "
                  "VALUES (?, 'DENIED_AUTH', 'denial', ?, ?, ?, 0, ?)", (f"{k:024x}", status[0] if status else "open", ws, on, F.claim_id(300 + k)))
    c.commit()
    c.close()


def test_the_day_a_wait_ends_the_server_analyses_with_no_new_file(cycle, monkeypatch):      # noqa: F811
    """Between two analyses the page lists an ended wait as work. The server's next cycle decides it again: is its answer late, or do
    EMA's reports end before it was due?"""
    monkeypatch.setenv("REMITWATCH_TODAY", "2026-06-10")
    assert "detect" in cycle()
    _plant(cycle.db, "2026-06-10T15:00:00+00:00", ("waiting", "2026-06-12"), ("work_now", "2026-06-11"), ("waiting", "2026-06-11", "resolved"),
           ("waiting", "2026-06-09"), ("waiting", None))
    monkeypatch.setenv("REMITWATCH_TODAY", "2026-06-11")
    out = cycle()
    assert "detect" not in out and "days_came" not in out, "no open item's day came, and the one of Jun 9 was due before the last analysis"
    monkeypatch.setenv("REMITWATCH_TODAY", "2026-06-12")
    out = cycle()
    assert "detect" in out and out["days_came"] == 1, out
    _plant(cycle.db, "2026-06-12T15:00:00+00:00")
    assert "detect" not in cycle(), "once a day"


def test_a_held_item_two_weeks_before_its_last_day_starts_an_analysis_too():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE detection_runs (started_at TEXT, finished_at TEXT)")
    c.execute("CREATE TABLE findings (work_state TEXT, stale INTEGER, status TEXT, follow_up_on TEXT)")
    c.execute("INSERT INTO findings VALUES ('cant_check', 0, 'open', '2026-06-20')")
    assert silence.came_due(c, "2026-06-20") == 0, "no analysis yet: the first one is due for another reason"
    c.execute("INSERT INTO detection_runs VALUES ('2026-06-20T03:30:00+00:00', '2026-06-20T03:40:00+00:00')")     # Jun 19, 11:30 PM where the practice is
    assert [silence.came_due(c, d) for d in ("2026-06-19", "2026-06-20", "2026-06-25")] == [0, 1, 1]
    c.execute("INSERT INTO detection_runs VALUES ('2026-06-20T15:00:00+00:00', '2026-06-20T15:10:00+00:00')")
    assert silence.came_due(c, "2026-06-25") == 0
    c.execute("UPDATE findings SET stale = 1")
    c.execute("DELETE FROM detection_runs WHERE started_at LIKE '%T15%'")
    assert silence.came_due(c, "2026-06-20") == 0


def test_a_change_to_the_rule_reads_the_archive_again():
    """The server's analysis runs again where a rule's file changed: this rule is one of them, and the versions say so."""
    from remitwatch import detect, selfcheck
    assert "silence.py" in detect.RULE_FILES
    assert float(detect.DETECT_RULES) >= 2.23 and int(selfcheck.AUDIT_VERSION) >= 11
