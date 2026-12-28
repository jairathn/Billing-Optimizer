"""
Remittances that never came (remitwatch/missing_remits.py): the days of the week a payer stopped paying on, and the weeks of
claims whose answers never arrived, each with its claims and dollars. Every payer, claim and amount is invented; the main
tests run on the server's file store and on the compact in-memory one.
"""
from __future__ import annotations

import datetime as dt
import itertools
import random
from collections import Counter

import pytest

from remitwatch import missing_remits as mr
from remitwatch.store import Store
from tests import ema_fixtures as F

MA, OTHER = "TESTGAP MEDICARE ADVANTAGE", "TESTGAP HEALTH PLAN"
START = dt.date(2025, 1, 6)                 # a Monday
TODAY = (START + dt.timedelta(weeks=29)).isoformat()
_N = iter(range(1, 10 ** 6))


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    return opened(request.param, tmp_path)


def opened(kind, tmp_path):
    from remitwatch import detect
    from remitwatch import ema_reports as er
    from remitwatch import x12_837
    from remitwatch import selfcheck as sc
    s = Store(str(tmp_path / "store.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    x12_837.ensure_schema(s.conn)
    sc.ensure_tables(s.conn)
    return s


def week(store, w: int, *, payer=MA, cfi="MB", sent=0, unanswered=0, paid: dict | None = None, charge=10000, freq="1") -> list[str]:
    """Week `w` (0 is the week of START) of a payer: `paid` {weekday: claims answered that day}, on claims of their own, and
    `sent` claims sent that Tuesday, the last `unanswered` of them never answered (the others answered 14 days later, on the
    same payer's remittance of that day). Returns the claim ids sent."""
    c = store.conn
    monday = START + dt.timedelta(weeks=w)
    for wd, n in (paid or {}).items():
        remit(store, payer, cfi, monday + dt.timedelta(days=wd), [F.claim_id(next(_N)) for _ in range(n)])
    ids = [F.claim_id(next(_N)) for _ in range(sent)]
    on = (monday + dt.timedelta(days=1)).isoformat()
    c.executemany("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, payer_name, payer_id, filing_indicator,
                     total_charge_cents, frequency_code, payer_resp) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'P')""",
                  [(f"S{i}-{freq}", i, on, payer, payer[:5], cfi, charge, freq) for i in ids])
    if sent > unanswered:
        remit(store, payer, cfi, monday + dt.timedelta(days=15), ids[:sent - unanswered])
    c.commit()
    return ids


def remit(store, payer, cfi, on, ids) -> None:
    n = next(_N)
    store.conn.execute("INSERT INTO transactions (transaction_key, payer_name, payment_date, superseded) VALUES (?, ?, ?, 0)",
                       (f"MR{n}", payer, on.isoformat()))
    store.conn.executemany("INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, payer_name, "
                           "claim_filing_indicator, payment_date) VALUES (?, ?, ?, '1', ?, ?, ?)",
                           [(f"MR{n}-{i}", f"MR{n}", i, payer, cfi, on.isoformat()) for i in ids])


def ema(store, claim_id, paid=0, answers=0):
    from remitwatch.selfcheck import bill_of
    store.conn.execute("INSERT INTO ema_lines (link, svc, cpt, bill, ins_paid, ins_answer_rows) VALUES (?, '2025-08-01', '99213', ?, ?, ?)",
                       (next(_N), bill_of(claim_id), paid, answers))
    store.conn.commit()


ALL_WEEK = {0: 10, 1: 10, 2: 10, 3: 10, 4: 10, 5: 10, 6: 10}
NO_WEEKEND = {k: v for k, v in ALL_WEEK.items() if k < 5}


def a_hole(store, *, stopped=9, before=20) -> list[str]:
    """A Medicare Advantage plan pays every day of the week for `before` weeks, then on no Saturday or Sunday for `stopped`;
    of the 40 claims sent to it each week none, then 12, stay unanswered. Returns those."""
    gone = []
    for w in range(before + stopped):
        last = w >= before - 2                  # (sent two weeks before the first remittance that never came)
        ids = week(store, w, paid=ALL_WEEK if w < before else NO_WEEKEND, sent=40, unanswered=12 if last else 0)
        gone += ids[28:] if last else []
    return gone


def test_the_days_a_payer_stopped_paying_on_are_named_with_their_claims(store):
    a_hole(store)
    today = (START + dt.timedelta(weeks=29)).isoformat()
    got = mr.find(store.conn, today)
    [p] = got["payers"]
    assert p["days"] == ["Saturday", "Sunday"] and p["to"] is None and p["since"] == (START + dt.timedelta(weeks=20, days=5)).isoformat()
    assert 0.18 <= p["day_share"] <= 0.2 and p["usual_share"] == 0
    # judged up to the claims whose answer is due: the ones sent in the last weeks are not
    n = len(p["weeks"])
    assert n >= 5 and p["claims"] == 12 * n and p["sent"] == 40 * n and p["charge_cents"] == 12 * n * 10000
    assert p["unseen_claims"] == p["claims"] and p["ema_paid_claims"] == 0
    says = mr.words(p)
    assert "no remittance dated on a Saturday or Sunday has come since" in says and "30%" in says and "would not be seen" in says
    assert got["moved"] == []


def test_a_remittance_delivered_twice_counts_once(store):
    a_hole(store)
    today = (START + dt.timedelta(weeks=29)).isoformat()
    once = mr.find(store.conn, today)
    c = store.conn                              # every weekend remittance on file came a second time
    c.execute("""INSERT INTO transactions (transaction_key, payer_name, payment_date, superseded)
                 SELECT 'COPY' || transaction_key, payer_name, payment_date, 1 FROM transactions WHERE strftime('%w', payment_date) IN ('0', '6')""")
    c.execute("""INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, payer_name, claim_filing_indicator, payment_date)
                 SELECT 'COPY' || claim_key, 'COPY' || transaction_key, patient_control_number, claim_status_code, payer_name, claim_filing_indicator,
                        payment_date FROM claims WHERE strftime('%w', payment_date) IN ('0', '6')""")
    c.commit()
    assert mr.find(c, today) == once


def test_what_ema_posted_without_a_remittance_is_told_from_what_nobody_can_see(store):
    gone = a_hole(store)
    for i in gone[:20]:
        ema(store, i, paid=6000, answers=1)
    for i in gone[20:23]:
        ema(store, i, answers=1)
    for i in gone[23:30]:
        ema(store, i)
    [p] = mr.find(store.conn, (START + dt.timedelta(weeks=29)).isoformat())["payers"]
    assert (p["ema_paid_claims"], p["ema_paid_cents"], p["ema_unpaid_claims"]) == (20, 120000, 3)
    assert p["unseen_claims"] == p["claims"] - 23 and p["unseen_cents"] == p["unseen_claims"] * 10000
    says = mr.words(p)
    assert "EMA shows a payment on 20 of them ($1,200.00)." in says and "an answer that paid nothing on 3 claims" in says


def judged(store, claim_id, verdict, why="as_tested", paid=None, charge=10000):
    """What the analysis decided on a claim no remittance answers (table claim_verdicts)."""
    from remitwatch import claim_verdicts as cv
    from remitwatch.selfcheck import bill_of
    for q in cv.DDL:
        store.conn.execute(q)
    store.conn.execute("INSERT INTO claim_verdicts (claim, bill, verdict, why, billed_cents, paid_cents) VALUES (?, ?, ?, ?, ?, ?)",
                       (claim_id, bill_of(claim_id), verdict, why, charge, paid))
    store.conn.commit()


def test_an_answer_the_analysis_found_in_ema_is_no_claim_nobody_can_see(store):
    """EMA's line of a claim whose remittance never came often names no bill (the bill comes from a remittance), so looking the claim
    up by its bill found nothing: every page said $1,061,825 was billed with no answer, and EMA held the answers to nearly all
    of it. The analysis pairs those claims by the visit; what it decided on each is read."""
    gone = a_hole(store)
    before = mr.find(store.conn, TODAY)["payers"][0]
    due = gone[:before["claims"]]                           # (the claims of the first weeks: the last ones' answers are not due yet)
    for i in due[:10]:
        judged(store, i, "answered_in_ema", paid=6000)
    for i in due[10:14]:
        judged(store, i, "answered_in_ema", paid=0 if i == due[10] else None)
    for i in due[14:17]:
        judged(store, i, "listed")
    for i, v in zip(due[17:22], ("nothing_owed", "cancelled", "newer_bill", "another_bill", "answered")):
        judged(store, i, v)
    for i, v in zip(due[22:25], ("waiting", "unseen", "status_only")):
        judged(store, i, v)
    [p] = mr.find(store.conn, TODAY)["payers"]
    assert (p["ema_paid_claims"], p["ema_paid_cents"], p["ema_unpaid_claims"]) == (10, 60000, 4)
    assert (p["listed_claims"], p["listed_cents"]) == (3, 30000)
    assert p["claims"] == before["claims"] - 5 and p["charge_cents"] == p["claims"] * 10000       # nothing is owed on those five
    assert p["unseen_claims"] == p["claims"] - 17 and p["unseen_cents"] == p["unseen_claims"] * 10000
    says = mr.words(p)
    assert "EMA shows a payment on 10 of them ($600.00)." in says and "an answer that paid nothing on 4 claims" in says
    assert "3 claims are on the worklist." in says and f"Nothing shows an answer to the other {p['unseen_claims']} claims" in says


def test_a_listed_claim_is_counted_once_and_a_bill_with_two_decisions_by_the_one_that_asks_the_most(store):
    """EMA shows $60.00 paid on a service of a claim that is on the worklist: the worklist holds it, and the $60.00 is no answer that
    settles it. A claim sent twice is one bill with two decisions: the one that asks the most is read, whichever was written
    first (a claim nothing shows an answer to is never hidden by a copy of it nothing is owed on)."""
    gone = a_hole(store)
    due = gone[:mr.find(store.conn, TODAY)["payers"][0]["claims"]]
    judged(store, due[0], "listed")
    ema(store, due[0], paid=6000, answers=1)
    judged(store, due[1], "answered_in_ema", paid=7000)
    for i, one, two in ((due[2], "listed", "answered_in_ema"), (due[3], "answered_in_ema", "listed"), (due[4], "unseen", "nothing_owed"),
                        (due[5], "nothing_owed", "unseen")):
        judged(store, i, one)
        judged(store, i, two)
    [p] = mr.find(store.conn, TODAY)["payers"]
    assert (p["listed_claims"], p["listed_cents"]) == (3, 30000) and (p["ema_paid_claims"], p["ema_paid_cents"]) == (1, 7000), p
    assert p["claims"] == len(due) and p["unseen_claims"] == len(due) - 4, p


def test_the_pages_say_in_dollars_only_what_nothing_shows(store):
    """The line at the top of every page and the alert count the money nobody can check, not what EMA answers or the worklist holds."""
    gone = a_hole(store)
    n = mr.find(store.conn, TODAY)["payers"][0]["claims"]
    for i in gone[:n - 2]:
        judged(store, i, "answered_in_ema", paid=6000)
    mr.refresh(store.conn, TODAY)
    [h] = mr.data_health(store.conn)
    assert h["claims"] == n and h["cents"] == 20000 and h["billed_cents"] == n * 10000
    who = mr.saved(store.conn)["payers"][0]["payer_group"]
    assert h["title"] == f"Remittances from {who} never came, for {n} claims. EMA shows the answer to {n - 2}; nothing shows one for 2 ($200.00 billed)"
    [a] = mr.alert_candidates(store.conn)
    assert a["n"] == 2 and a["cents"] == 20000 and "would not be seen" in a["detail"]["note"]
    for i in gone[n - 2:n]:
        judged(store, i, "answered_in_ema", paid=6000)
    mr.refresh(store.conn, TODAY)
    [h] = mr.data_health(store.conn)
    assert h["cents"] == 0 and h["title"].endswith(f"for {n} claims. EMA shows the answer to all of them")
    [a] = mr.alert_candidates(store.conn)                   # the days are still empty: the hole goes on, so it is still told
    assert a["cents"] == 0 and "would not be seen" not in a["detail"]["note"]


def test_a_hole_that_ended_with_every_answer_in_ema_raises_no_alert(store):
    for w in range(34):
        gone = week(store, w, paid=NO_WEEKEND if 15 <= w < 20 else ALL_WEEK, sent=40, unanswered=12 if 13 <= w < 18 else 0)
        for i in gone[28:] if 13 <= w < 18 else ():
            judged(store, i, "answered_in_ema", paid=6000)
    mr.refresh(store.conn, (START + dt.timedelta(weeks=34)).isoformat())
    assert mr.saved(store.conn)["payers"][0]["to"] and mr.alert_candidates(store.conn) == []
    assert mr.data_health(store.conn)[0]["ok"] is False                 # the Data tab still names the files to ask for


def test_a_payer_that_only_moved_its_paying_day_is_not_missing_anything(store):
    """Mondays stop, and the same claims come on Tuesdays: as many answered a week, and every claim sent is answered."""
    for w in range(30):
        week(store, w, paid={0: 20, 3: 20} if w < 20 else {1: 20, 3: 20}, sent=30)
    got = mr.find(store.conn, (START + dt.timedelta(weeks=30)).isoformat())
    assert got["payers"] == [] and len(got["moved"]) == 1


def test_a_day_that_stopped_is_told_before_any_claim_is_due(store):
    """Three weeks into the hole no claim sent since is due yet, but the payer answers fewer claims a week than it did (the
    newest week's Saturday has not come: its last remittance is a Tuesday's)."""
    for w in range(24):
        week(store, w, paid={1: 30, 5: 20} if w < 20 else {1: 30})
    [p] = mr.find(store.conn, (START + dt.timedelta(weeks=24)).isoformat())["payers"]
    assert p["days"] == ["Saturday"] and p["claims"] == 0 and p["missed_claims"] == 60
    assert mr.words(p).endswith("About 60 claims would have been on them.")


def test_weeks_whose_answers_never_came_stand_out_from_the_payers_own(store):
    """Three send weeks at 62, 14 and 83 percent unanswered among weeks with none; another payer that never sends a remittance
    for one claim in five is as it always was."""
    bad = {12: 25, 17: 6, 22: 33}
    for w in range(30):
        week(store, w, payer=OTHER, cfi="12", sent=40, unanswered=bad.get(w, 0))
        week(store, w, payer="TESTGAP PAPER PLAN", cfi="12", sent=40, unanswered=8)
    [p] = mr.find(store.conn, (START + dt.timedelta(weeks=31)).isoformat())["payers"]
    assert [(w["week"], w["unanswered"]) for w in p["weeks"]] == [((START + dt.timedelta(weeks=w)).isoformat(), n) for w, n in bad.items()]
    assert p["days"] == [] and p["claims"] == 64 and p["to"] and p["since"] == (START + dt.timedelta(weeks=12)).isoformat()
    assert "remittances are missing for claims sent from Mar 31 to Apr 6, 2025; May 5 to May 11, 2025 and Jun 9 to Jun 15, 2025." in mr.words(p)


def test_a_hole_that_ended_keeps_its_dates(store):
    for w in range(34):
        hole = 15 <= w < 20
        week(store, w, paid=NO_WEEKEND if hole else ALL_WEEK, sent=40, unanswered=12 if 13 <= w < 18 else 0)
    [p] = mr.find(store.conn, (START + dt.timedelta(weeks=34)).isoformat())["payers"]
    assert p["days"] == ["Saturday", "Sunday"] and p["since"] == (START + dt.timedelta(weeks=15, days=5)).isoformat()
    assert p["to"] == (START + dt.timedelta(weeks=19, days=6)).isoformat() and p["claims"] == 60


def said(day: dt.date) -> str:
    return f"{day:%b} {day.day}, {day.year}"


def day_of(w: int, wd: int) -> dt.date:
    return START + dt.timedelta(weeks=w, days=wd)


NO_THURSDAY = {k: v for k, v in ALL_WEEK.items() if k != 3}


def test_a_day_that_came_back_is_not_said_to_be_missing_until_the_last_silent_week(store):
    """Thursdays bring nothing for eight weeks, every claim is answered all the same, and they come back. Months later two weeks of
    claims are never answered. The page joined the two: "no remittance dated on a Thursday has come" from the first of those
    Thursdays to the end of the last of those weeks, although one came every week in between."""
    for w in range(40):
        week(store, w, paid=NO_THURSDAY if 10 <= w < 18 else ALL_WEEK, sent=40, unanswered=25 if w in (30, 35) else 0)
    [p] = mr.find(store.conn, day_of(41, 0).isoformat())["payers"]
    assert p["days"] == [] and p["gaps"] == [] and p["since"] == day_of(30, 0).isoformat() and p["to"] == day_of(35, 6).isoformat()
    says = mr.words(p)
    assert "Thursday" not in says and "dated on" not in says
    a, b = (f"{day_of(w, 0):%b} {day_of(w, 0).day} to {said(day_of(w, 6))}" for w in (30, 35))
    assert f"remittances are missing for claims sent from {a} and {b}." in says, says
    assert "Of 80 claims sent to it in those weeks, 50 have no remittance on file (62%, $5,000.00 billed)" in says, says


def test_a_gap_that_ended_is_said_with_its_own_days_and_the_later_weeks_apart(store):
    for w in range(40):
        week(store, w, paid=NO_THURSDAY if 15 <= w < 20 else ALL_WEEK, sent=40, unanswered=12 if 13 <= w < 18 or w == 30 else 0)
    [p] = mr.find(store.conn, day_of(41, 0).isoformat())["payers"]
    assert p["gaps"] == [{"day": "Thursday", "since": day_of(15, 3).isoformat(), "to": day_of(19, 3).isoformat()}]
    says = mr.words(p)
    assert f"no remittance dated on a Thursday came from {said(day_of(15, 3))} to {said(day_of(19, 3))}." in says, says
    assert f"{day_of(13, 0):%b} {day_of(13, 0).day} to {said(day_of(17, 6))}" in says and said(day_of(30, 6)) in says, says
    assert "that day carried" in says


def test_two_days_that_stopped_in_different_weeks_each_have_their_own_day(store):
    """Saturdays stop, Sundays three weeks later: a Sunday came in between, so the two are not said together."""
    for w in range(32):
        paid = {k: v for k, v in ALL_WEEK.items() if not (k == 5 and w >= 20) and not (k == 6 and w >= 23)}
        week(store, w, paid=paid, sent=40, unanswered=12 if w >= 18 else 0)
    mr.refresh(store.conn, day_of(32, 0).isoformat())
    [p] = mr.saved(store.conn)["payers"]
    sat, sun = said(day_of(20, 5)), said(day_of(23, 6))
    assert p["days"] == ["Saturday", "Sunday"] and p["to"] is None
    says = mr.words(p)
    assert f"no remittance dated on a Saturday has come since {sat}, and none dated on a Sunday since {sun}." in says, says
    [a] = mr.alert_candidates(store.conn)
    assert a["title"].endswith(f"no remittance dated on a Saturday since {sat}, and none dated on a Sunday since {sun}")


def test_every_silent_week_is_named_and_weeks_in_a_row_are_one_stretch(store):
    """Whoever asks for the files needs every week: "and 6 more" named none of them."""
    bad = (12, 13, 14, 17, 20, 23, 26, 29, 32, 35)
    for w in range(40):
        week(store, w, payer=OTHER, cfi="12", sent=40, unanswered=30 if w in bad else 0)
    [p] = mr.find(store.conn, day_of(41, 0).isoformat())["payers"]
    says = mr.words(p)
    assert " more" not in says and f"{day_of(12, 0):%b} {day_of(12, 0).day} to {said(day_of(14, 6))}; " in says, says
    assert all(said(day_of(w, 6)) in says for w in bad[2:]) and said(day_of(12, 6)) not in says


@pytest.mark.parametrize("seed", range(6))
def test_no_day_named_as_empty_ever_brought_a_remittance(tmp_path, seed):
    """Whatever the gaps, the sentence is true: on none of the days it names did a remittance come between its two dates."""
    r = random.Random(seed)
    s = opened("compact", tmp_path)
    for i in range(8):
        name = f"TESTGAP PLAN {chr(65 + i)}"
        gaps = [(r.randint(0, 6), a, a + r.randint(3, 12)) for a in (r.randint(9, 20), r.randint(21, 44))]
        silent = {r.randint(9, 48) for _ in range(r.randint(0, 5))}
        for w in range(50):
            week(s, w, payer=name, cfi="12", sent=30, unanswered=20 if w in silent else 0,
                 paid={d: r.randint(5, 15) for d in range(7) if not any(d == g and a <= w < b for g, a, b in gaps)})
    today = day_of(51, 0).isoformat()
    paid = mr._paid_days(s.conn, today)
    named = 0
    for p in mr.find(s.conn, today)["payers"]:
        for g in p["gaps"]:
            named += 1
            came = [d for d in paid[(p["payer_group"], p["payer_kind"])] if g["since"] <= d <= (g["to"] or today)]
            assert not [d for d in came if not g["day"] or mr.DAYS[dt.date.fromisoformat(d).weekday()] == g["day"]], (p["payer_group"], g)
    assert named or seed not in (0, 1, 2), "a seed that names no day tests nothing"
    s.close()


def test_a_payer_that_sent_nothing_at_all_for_weeks_is_said_with_those_dates(store):
    """Paid every business day, then nothing for 18 of them, then as before: the claims sent into that stretch were never answered.
    No day of the week stopped (every one did, in weeks the payer paid nothing in)."""
    a, b = day_of(20, 2), day_of(24, 0)
    for w in range(34):
        paid = {wd: 10 for wd in range(5) if not a <= day_of(w, wd) <= b}
        week(store, w, paid=paid, sent=40, unanswered=30 if 18 <= w < 23 else 0)
    c = store.conn                                          # (the answers due in the stretch never came: nor did any other)
    c.execute("DELETE FROM claims WHERE payment_date BETWEEN ? AND ?", (a.isoformat(), b.isoformat()))
    c.execute("DELETE FROM transactions WHERE payment_date BETWEEN ? AND ?", (a.isoformat(), b.isoformat()))
    c.commit()
    [p] = mr.find(c, day_of(36, 0).isoformat())["payers"]
    assert p["days"] == [] and p["gaps"] == [{"day": None, "since": a.isoformat(), "to": b.isoformat()}]
    says = mr.words(p)
    assert says.startswith(f"{p['payer_group']}: no remittance at all came from {said(a)} to {said(b)}. Of ") and "carried" not in says, says


def test_a_payer_that_paused_and_then_answered_every_claim_is_not_missing_anything(store):
    a, b = day_of(20, 2), day_of(24, 0)
    for w in range(34):
        week(store, w, paid={wd: 10 for wd in range(5) if not a <= day_of(w, wd) <= b}, sent=0)
        ids = [F.claim_id(next(_N)) for _ in range(40)]
        on = day_of(w, 1)
        store.conn.executemany("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, payer_name, payer_id, filing_indicator,
                                  total_charge_cents, frequency_code, payer_resp) VALUES (?, ?, ?, ?, ?, 'MB', 10000, '1', 'P')""",
                               [(f"S{i}-1", i, on.isoformat(), MA, MA[:5]) for i in ids])
        due = on + dt.timedelta(days=14)
        remit(store, MA, "MB", due if not a <= due <= b else b + dt.timedelta(days=1), ids)
    store.conn.commit()
    assert mr.find(store.conn, day_of(36, 0).isoformat())["payers"] == []


def record(weeks: int, gone=(), on=range(5)) -> Counter:
    """A payer's own record: claims paid on each of the weekdays `on` for `weeks` weeks, none on a bank holiday or on the days in `gone`."""
    from remitwatch.codes import federal_holidays
    shut = federal_holidays(2025) | federal_holidays(2026)
    return Counter({day_of(w, wd).isoformat(): 3 for w in range(weeks) for wd in on
                    if day_of(w, wd) not in shut and day_of(w, wd).isoformat() not in gone})


@pytest.mark.parametrize("weeks,start,n,on,named", [
    (30, (20, 2), 5, range(5), True),           # a week without any, from a payer that has one every business day
    (30, (20, 2), 4, range(5), False),          # four business days are too few to say
    (30, (7, 0), 5, range(5), False),           # seven weeks are too little to know what is usual
    (30, (20, 0), 5, (0, 3), False),            # Mondays and Thursdays only: one week without either is chance
    (40, (20, 0), 40, (0, 3), True),            # ... and eight weeks are not
], ids=["five days", "four days", "a young payer", "two days a week, one week", "two days a week, eight weeks"])
def test_a_stretch_with_nothing_at_all_is_said_where_it_is_no_chance(weeks, start, n, on, named):
    gone = [d.isoformat() for d in mr._business_days(day_of(*start).isoformat(), "2026-12-31")[:n]]
    days = record(weeks, gone, on)
    a, b = max(d for d in days if d < gone[0]), min(d for d in days if d > gone[-1])
    empty = [d.isoformat() for d in mr._business_days(a, b) if a < d.isoformat() < b]
    assert set(gone) <= set(empty)
    assert mr.stretches(days) == ([{"day": None, "since": empty[0], "to": empty[-1]}] if named else [])


def test_a_stretch_is_over_once_anything_came_and_not_before():
    days = Counter({d: n for d, n in record(30).items() if d < day_of(25, 0).isoformat()})
    assert mr.stretches(days) == [] and mr.stretches(Counter()) == []
    days[day_of(26, 4).isoformat()] = 2
    assert mr.stretches(days) == [{"day": None, "since": day_of(25, 0).isoformat(), "to": day_of(26, 3).isoformat()}]


def test_a_weekends_or_a_holidays_remittance_is_no_nothing_at_all():
    """Two weeks without a remittance on any business day, and one dated on the Saturday between them: "nothing at all came" is true of the
    days after it. The same with one dated on a bank holiday (Memorial Day, the Monday of week 20)."""
    gone = [d.isoformat() for d in mr._business_days(day_of(21, 0).isoformat(), day_of(22, 4).isoformat())]
    days = record(34, gone)
    assert mr.stretches(days) == [{"day": None, "since": day_of(21, 0).isoformat(), "to": day_of(22, 4).isoformat()}]
    days[day_of(21, 5).isoformat()] = 4
    assert mr.stretches(days) == [{"day": None, "since": day_of(22, 0).isoformat(), "to": day_of(22, 4).isoformat()}]
    assert day_of(20, 0) == dt.date(2025, 5, 26)
    days = record(34, [d.isoformat() for d in mr._business_days(day_of(19, 0).isoformat(), day_of(20, 4).isoformat())])
    assert mr.stretches(days) == [{"day": None, "since": day_of(19, 0).isoformat(), "to": day_of(20, 4).isoformat()}]
    days[day_of(20, 0).isoformat()] = 4
    assert mr.stretches(days) == []                         # (Monday to Thursday before it, Tuesday to Friday after it: four days each)


def test_no_stretch_ever_holds_a_remittance_and_none_is_left_out():
    """Records at random, with weekends, holidays and pauses: nothing came between the two dates of any stretch, and a pause of three weeks
    from a payer of every business day is always one."""
    r = random.Random(7)
    named = 0
    for _ in range(300):
        share, start = r.choice((0.3, 0.6, 0.9, 1.0)), r.randint(9, 40)
        pause = range(start * 7, start * 7 + 7 * r.choice((0, 1, 2, 3)))
        days = Counter({(START + dt.timedelta(days=i)).isoformat(): 1 for i in range(50 * 7)
                        if i not in pause and r.random() < (share if i % 7 < 5 else 0.1)})
        got = mr.stretches(days)
        named += len(got)
        for g in got:
            assert not [d for d in days if g["since"] <= d <= g["to"]] and g["since"] < g["to"], g
        if len(pause) == 21 and share == 1.0:
            a, b = (START + dt.timedelta(days=x) for x in (pause[0], pause[-1]))
            assert any(g["since"] <= (a + dt.timedelta(days=4)).isoformat() and g["to"] >= (b - dt.timedelta(days=6)).isoformat() for g in got), (a, b, got)
    assert named > 60


@pytest.mark.parametrize("pause,silent", [(12, 28), (24, 10)], ids=["long before them", "long after them"])
def test_a_pause_whose_claims_were_all_answered_is_not_joined_to_other_silent_weeks(store, pause, silent):
    """Nothing came for four weeks and every claim was answered after them. The two weeks of claims nobody answered lie months away:
    their files are missing, not those of the pause."""
    a, b = day_of(pause, 2), day_of(pause + 4, 0)
    for w in range(36):
        week(store, w, paid={wd: 10 for wd in range(5) if not a <= day_of(w, wd) <= b}, sent=30 if w in (silent, silent + 1) else 0, unanswered=30)
        ids = [F.claim_id(next(_N)) for _ in range(40)]
        on = day_of(w, 1)
        store.conn.executemany("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, payer_name, payer_id, filing_indicator,
                                  total_charge_cents, frequency_code, payer_resp) VALUES (?, ?, ?, ?, ?, 'MB', 10000, '1', 'P')""",
                               [(f"S{i}-1", i, on.isoformat(), MA, MA[:5]) for i in ids])
        due = on + dt.timedelta(days=14)
        remit(store, MA, "MB", due if not a <= due <= b else b + dt.timedelta(days=1), ids)
    store.conn.commit()
    days = mr._paid_days(store.conn, day_of(38, 0).isoformat())
    assert [g["since"] for v in days.values() for g in mr.stretches(v)] == [a.isoformat()]      # (the pause itself is seen)
    [p] = mr.find(store.conn, day_of(38, 0).isoformat())["payers"]
    assert p["gaps"] == [] and (p["since"], p["to"]) == (day_of(silent, 0).isoformat(), day_of(silent + 1, 6).isoformat())
    assert f"remittances are missing for claims sent from {day_of(silent, 0):%b} {day_of(silent, 0).day} to {said(day_of(silent + 1, 6))}. Of " in mr.words(p)


@pytest.mark.parametrize("silent,joined", [((18, 19), True), ((9, 10), False)], ids=["sent in the month before", "sent months before"])
def test_a_day_that_stopped_is_named_with_the_claims_sent_in_the_month_before_it(store, silent, joined):
    """Thursdays bring nothing for three weeks. A payer answers a claim two to four weeks after it was sent, so the claims that wait are the
    ones sent before the first of those Thursdays; those sent months before it wait for something else."""
    for w in range(40):
        week(store, w, paid=NO_THURSDAY if 20 <= w < 24 else ALL_WEEK, sent=40, unanswered=20 if w in silent else 0)
    [p] = mr.find(store.conn, day_of(41, 0).isoformat())["payers"]
    assert p["gaps"] == ([{"day": "Thursday", "since": day_of(20, 3).isoformat(), "to": day_of(23, 3).isoformat()}] if joined else [])


def test_days_that_stopped_in_one_week_and_came_back_in_two_are_said_apart():
    a = {"day": "Thursday", "since": "2025-03-06", "to": "2025-03-20"}
    b = {"day": "Friday", "since": "2025-03-07", "to": "2025-04-04"}
    assert mr._gaps_said({"gaps": [a, b]}) == ("no remittance dated on a Thursday came from Mar 6, 2025 to Mar 20, 2025, and none dated on a Friday "
                                               "from Mar 7, 2025 to Apr 4, 2025")
    assert mr._gaps_said({"gaps": [a, dict(b, to="2025-03-21")]}) == "no remittance dated on a Thursday or Friday came from Mar 6, 2025 to Mar 21, 2025"


def feed_of(weeks: int, payers=16, without=None) -> dict:
    """{payer: record}: each has a remittance on every business day, but the first `without[day]` payers have none on that day."""
    return {(FEED[k], "commercial"): record(weeks, [d.isoformat() for d, n in (without or {}).items() if k < n]) for k in range(payers)}


def test_a_day_counts_as_missing_once_most_payers_that_nearly_always_have_one_have_none():
    """Eight of sixteen regular payers with nothing on one day is no chance either, and still not a day most have none on."""
    wed, thu = day_of(20, 2), day_of(22, 3)
    got = mr.empty_days(feed_of(30, without={wed: 8, thu: 9}), day_of(29, 4).isoformat())
    assert got == [{"day": thu.isoformat(), "payers": 7, "missing": 9, "usual": 16}]
    assert mr.empty_days({}, "2025-06-01") == [] and mr.empty_days(feed_of(30, without={thu: 16}), None) == []


def test_the_newest_day_is_not_missing_from_a_payer_whose_newest_file_nobody_fetched_yet():
    """The files were put in on a Wednesday. Five payers' remittances of Thursday were ready by then, eleven payers' newest are of that Wednesday."""
    wed, thu, fri = (day_of(29, wd).isoformat() for wd in (2, 3, 4))
    paid = {who: Counter({d: n for d, n in days.items() if d <= (thu if i < 5 else wed)}) for i, (who, days) in enumerate(feed_of(30).items())}
    assert mr.empty_days(paid, thu) == []
    for i, days in enumerate(paid.values()):                # the rest is put in: nine of the eleven have a Friday's, and none of that Thursday
        days.update({fri: 3} if 5 <= i < 14 else {})
    # (the five have none after it: that one counts)
    assert mr.empty_days(paid, fri) == [{"day": thu, "payers": 5, "missing": 9, "usual": 14}]


def test_a_payer_that_pays_no_more_is_not_missed_on_a_later_day():
    thu = day_of(26, 3)
    paid = feed_of(30, without={thu: 9})
    who = (FEED[0], "commercial")
    paid[who] = Counter({d: n for d, n in paid[who].items() if d < day_of(26, 0).isoformat()})
    assert mr.empty_days(paid, day_of(29, 4).isoformat()) == [{"day": thu.isoformat(), "payers": 7, "missing": 8, "usual": 15}]


def test_a_day_tells_more_the_more_regular_the_payers_without_one_are():
    """Eight of fifteen have nothing on a Thursday: the eight that never miss one, or seven that miss every fourth and one that does not."""
    thu = day_of(27, 3)
    for eight, named in ((range(8), True), (range(7, 15), False)):
        paid = {(FEED[k], "commercial"): record(30, [day_of(w, 3).isoformat() for w in range(27) if k >= 8 and (w + k) % 4 == 0]
                                                + ([thu.isoformat()] if k in eight else [])) for k in range(15)}
        assert [e["day"] for e in mr.empty_days(paid, day_of(29, 4).isoformat())] == ([thu.isoformat()] if named else []), named


def test_the_chance_of_a_day_as_telling():
    """By hand over every way the payers can have none. Where all are alike it is the chance that at least so many have none."""
    from math import log
    chances = [0.3, 0.04, 0.04, 0.15]
    odds = [round(20 * log((1 - p) / p)) for p in chances]
    ways = list(itertools.product((False, True), repeat=4))
    for gone in ways:
        seen = sum(w for w, g in zip(odds, gone) if g)
        by_hand = sum(_product(p if g else 1 - p for p, g in zip(chances, way)) for way in ways if sum(w for w, g in zip(odds, way) if g) >= seen)
        assert mr._as_telling(chances, list(gone)) == pytest.approx(by_hand)
        assert mr._as_telling([0.1] * 4, list(gone)) == pytest.approx(mr._at_least([0.1] * 4, sum(gone)))


def test_banks_pay_on_the_friday_before_a_holiday_that_falls_on_a_saturday():
    """July 4, 2026 is a Saturday: offices close on Friday, July 3, and payers pay on it. July 4, 2025 was a Friday itself."""
    days = lambda a, b: [d.isoformat() for d in mr._business_days(a, b)]     # noqa: E731
    assert days("2026-07-01", "2026-07-07") == ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-06", "2026-07-07"]
    assert days("2027-12-30", "2028-01-04") == ["2027-12-30", "2027-12-31", "2028-01-03", "2028-01-04"]
    assert days("2025-07-03", "2025-07-07") == ["2025-07-03", "2025-07-07"]                       # (a holiday on a Friday)
    assert days("2027-07-02", "2027-07-06") == ["2027-07-02", "2027-07-06"]                       # (one on a Sunday: the Monday after it)
    assert days("2025-07-05", "2025-07-06") == []


def test_a_day_is_judged_only_after_eight_of_its_kind():
    early, late = day_of(5, 3), day_of(9, 3)
    got = mr.empty_days(feed_of(30, without={early: 16, late: 16}), day_of(29, 4).isoformat())
    assert [e["day"] for e in got] == [late.isoformat()]


def test_days_that_never_came_leave_the_payers_as_regular_as_they_were():
    """Six Thursdays in a row without a file, right after the first nine: were they counted, the payers would soon look irregular and the
    last ones would not be named."""
    gone = [day_of(w, 3) for w in range(9, 15)]
    got = mr.empty_days(feed_of(30, without={d: 16 for d in gone}), day_of(29, 4).isoformat())
    assert [e["day"] for e in got] == [d.isoformat() for d in gone] and {e["usual"] for e in got} == {16}


def test_days_in_a_row_are_one_stretch_and_a_friday_and_a_monday_are_two():
    day = {"payers": 0, "missing": 9, "usual": 9}
    said_ = mr._empty_said([dict(day, day=d) for d in ("2025-06-05", "2025-06-06", "2025-06-09", "2025-07-01")])
    assert said_ == "No payer's remittance with claims on it is dated Jun 5 to Jun 6, 2025; Jun 9, 2025 or Jul 1, 2025."


def test_the_chance_that_at_least_so_many_happen():
    chances = [0.5, 0.2, 0.1, 0.05]
    for k in range(6):
        by_hand = sum(_product(p if hit else 1 - p for p, hit in zip(chances, way)) for way in itertools.product((0, 1), repeat=4) if sum(way) >= k)
        assert mr._at_least(chances, k) == pytest.approx(by_hand)


def _product(xs) -> float:
    out = 1.0
    for x in xs:
        out *= x
    return out


def test_claims_of_a_payer_that_sends_no_remittance_are_not_another_payers(store):
    """A program that never answers by remittance: two of its 600 claims were its patients' plan's after all and the plan answered them.
    Every claim sent to the program was then counted as one the plan had left unanswered."""
    program = "TESTGAP VETERANS PROGRAM"
    ids = []
    for w in range(30):
        week(store, w, paid=ALL_WEEK, sent=40)
        ids += week(store, w, payer=program, cfi="VA", sent=10 if w % 5 else 60, unanswered=10 if w % 5 else 60)
    remit(store, MA, "MB", day_of(12, 1), ids[100:102])
    store.conn.commit()
    got = mr.find(store.conn, day_of(32, 0).isoformat())
    assert got["payers"] == [], [(p["payer_group"], p["claims"], len(p["weeks"])) for p in got["payers"]]


def test_a_payer_the_claims_name_otherwise_is_the_one_that_answers_them(store):
    """The claim files name a plan by a network's name, and the plan's own remittances answer them: its silent weeks are found, also where
    they are many (half of the claims were answered)."""
    network = "TESTGAP RENTED NETWORK"
    for w in range(34):
        week(store, w, payer=OTHER, cfi="12", paid=ALL_WEEK, sent=0)
        ids = week(store, w, payer=network, cfi="12", sent=30, unanswered=30)
        if w < 18:
            remit(store, OTHER, "12", day_of(w, 1) + dt.timedelta(days=14), ids)
    store.conn.commit()
    [p] = mr.find(store.conn, day_of(41, 0).isoformat())["payers"]
    [(plan, _)] = mr._paid_days(store.conn, "2026-12-31")
    assert p["payer_group"] == plan and p["claims"] > 100


FEED = [f"TESTGAP PAYER {chr(65 + i)}" for i in range(16)]


def a_feed(store, weeks: int, gone=(), few=None, payers=16, skips=0) -> None:
    """`payers` payers of their own pay on every business day for `weeks` weeks (2 of them on a bank holiday), each leaving out
    one week in `skips`. On the days in `gone` no remittance came at all, on those in `few` {day: n} only the first n payers' did."""
    from remitwatch.codes import federal_holidays
    for i in range(weeks * 7):
        on = START + dt.timedelta(days=i)
        if on.weekday() > 4 or on in gone:
            continue
        n = 2 if on in federal_holidays(on.year) else (few or {}).get(on, payers)
        for k, name in enumerate(FEED[:n]):
            if not (skips and (i // 7 + k) % skips == 0):
                remit(store, name, "12", on, [F.claim_id(next(_N)) for _ in range(3)])
    store.conn.commit()


def test_a_business_day_without_any_payers_remittance_is_named(store):
    """The files of a Thursday and the Friday after it never came, whoever paid, nor those of 10 of 16 payers on a Wednesday. No
    payer looks quiet, and one week in each payer's own record is too little for a day of the week that stopped. On another
    day 5 of them had nothing, which happens."""
    thu, fri, wed, tue = day_of(20, 3), day_of(20, 4), day_of(24, 2), day_of(26, 1)
    a_feed(store, 30, gone=(thu, fri), few={wed: 6, tue: 11})
    got = mr.refresh(store.conn, day_of(30, 0).isoformat())
    assert got["payers"] == []
    assert got["empty"] == [{"day": thu.isoformat(), "payers": 0, "missing": 16, "usual": 16}, {"day": fri.isoformat(), "payers": 0, "missing": 16, "usual": 16},
                            {"day": wed.isoformat(), "payers": 6, "missing": 10, "usual": 16}]
    [h] = mr.data_health(store.conn)
    assert h["key"] == "missing_remits" and h["ok"] is False and h["title"] == "The remittances of 3 days never came, from most payers that usually have one"
    assert h["shown"] == [f"No payer's remittance with claims on it is dated {thu:%b} {thu.day} to {said(fri)}. Of the payers that nearly always have one on that day of the "
                          f"week, most have none dated {said(wed)} (10 of 16)."]
    assert h["asks"] == [{"who": "Every payer", "what": f"every remittance dated {thu:%b} {thu.day} to {said(fri)} and {said(wed)}"}] and h["cents"] == 0
    assert h["detail"] == f"To ask for: Every payer: {h['asks'][0]['what']}."


def test_a_bank_holiday_a_weekend_and_the_newest_days_are_not_missing(store):
    """On a holiday no bank pays. The days after the one the feed reaches are only not in yet."""
    from remitwatch.codes import federal_holidays
    a_feed(store, 30)
    c = store.conn
    last = day_of(29, 4)
    for name in FEED[:2]:                                   # two payers' files of the Tuesday after came first
        remit(store, name, "12", last + dt.timedelta(days=4), [F.claim_id(next(_N))])
    c.execute("INSERT INTO lines (line_key, claim_key, transaction_key) SELECT claim_key || '-1', claim_key, transaction_key FROM claims")
    c.commit()                                              # (the day the feed reaches goes by the payers' lines)
    held = [d for d in federal_holidays(2025) if START < d < last and d.weekday() < 5]
    assert len(held) >= 5
    got = mr.refresh(c, day_of(31, 0).isoformat())
    assert got["as_of"] == last.isoformat() and got["empty"] == [] and mr.data_health(c) == [] and mr.alert_candidates(c) == []


@pytest.mark.parametrize("payers,skips,named", [(16, 0, True), (16, 3, False), (2, 0, False)])
def test_a_quiet_day_where_payers_skip_weeks_or_are_few_is_chance(tmp_path, payers, skips, named):
    """Payers that leave out one week in three are not looked for on a day; two regular ones can both have nothing by chance."""
    s = opened("compact", tmp_path)
    thu = day_of(20, 3)
    a_feed(s, 30, gone=(thu,), payers=payers, skips=skips)
    assert bool(mr.find(s.conn, day_of(30, 0).isoformat())["empty"]) is named
    s.close()


def test_days_that_never_came_do_not_become_the_usual(store):
    """Four Thursdays in a row without a file, and the fifth: each is measured against the Thursdays that came."""
    gone = [day_of(w, 3) for w in range(15, 20)]
    a_feed(store, 30, gone=gone)
    assert [e["day"] for e in mr.find(store.conn, day_of(30, 0).isoformat())["empty"]] == [d.isoformat() for d in gone]


# (three companies, one of them with two plans: payer_company goes by a name's first word)
ON_WEEKENDS = {("Riverbend Health", "12"): (5, 6), ("Testcare Life", "12"): (5,), ("Holloway Mutual", "12"): (6,), ("Riverbend Health Medicare", "medicare"): (6,)}


def weekend_paid(weeks: int, gone=(), only=None, every=1) -> dict:
    """What `_paid_days` says of `weeks` weeks of four plans: each has a remittance on every weekday and, every `every` weeks, on its
    weekend days (ON_WEEKENDS); in the weeks of `gone` nobody has one on a weekend, but on the days `only`."""
    out = {}
    for who, wds in ON_WEEKENDS.items():
        out[who] = Counter({day_of(w, wd).isoformat(): 3 for w in range(weeks) for wd in range(5)})
        out[who].update({day_of(w, wd).isoformat(): 2 for w in range(weeks) for wd in wds if w not in gone and w % every == 0})
    for day in only or []:
        out[("Riverbend Health", "12")][day.isoformat()] = 2
    return out


def weekend_gap(first: dt.date, to: dt.date | None, missing: int, had=(), share=1.0, went_on=True) -> dict:
    return {"since": first.isoformat(), "to": to and to.isoformat(), "missing": missing, "had": [d.isoformat() for d in had], "share": share, "went_on": went_on}


def test_the_weekends_of_every_payer_that_stopped_are_found():
    """The files are fetched for Monday to Friday from week 28 on, but for one Sunday."""
    end = day_of(39, 4).isoformat()
    [w] = mr.weekends(weekend_paid(40, gone=range(28, 40), only=[day_of(30, 6)]), end)
    assert w == weekend_gap(day_of(28, 5), None, 21, [day_of(30, 6)])
    # (a day the remittances have not reached yet is not missing)
    assert mr.weekends(weekend_paid(40, gone=range(28, 40)), day_of(37, 2).isoformat()) == [weekend_gap(day_of(28, 5), None, 18)]
    # it ended: the stretch has its last day; and two of them are two, each judged by the weekends that came
    assert mr.weekends(weekend_paid(40, gone=range(28, 36)), end) == [weekend_gap(day_of(28, 5), day_of(35, 6), 16)]
    assert mr.weekends(weekend_paid(60, gone=[*range(20, 30), *range(45, 60)]), day_of(59, 4).isoformat()) == [
        weekend_gap(day_of(20, 5), day_of(29, 6), 20), weekend_gap(day_of(45, 5), None, 28)]
    assert mr.weekends(weekend_paid(60, gone=[*range(20, 35), *range(50, 55)]), day_of(59, 4).isoformat()) == [
        weekend_gap(day_of(20, 5), day_of(34, 6), 30), weekend_gap(day_of(50, 5), day_of(54, 6), 10)]


@pytest.mark.parametrize("why, paid", [
    ("one weekend without any", dict(weeks=40, gone=[30])),
    ("two of them", dict(weeks=40, gone=[30, 31])),
    ("every other weekend had one", dict(weeks=40, gone=range(32, 40), every=2)),
    ("too few weekends before it", dict(weeks=40, gone=range(7, 40))),
    ("none ever came", dict(weeks=40, gone=range(40))),
    ("none stopped", dict(weeks=40)),
])
def test_weekends_that_say_nothing(why, paid):
    assert mr.weekends(weekend_paid(**paid), day_of(39, 4).isoformat()) == [], why


def test_one_company_that_pays_on_no_weekend_any_more_did_it_alone():
    """Only one company, by two of its plans, ever paid on weekends: that it stopped says nothing about the files (stopped_days asks
    whether its claims are answered). The others' rare weekend payments are too few to say they stopped."""
    paid = weekend_paid(40, gone=range(28, 40))
    for who in (("Testcare Life", "12"), ("Holloway Mutual", "12")):
        paid[who] = Counter({d: n for d, n in paid[who].items() if dt.date.fromisoformat(d).weekday() < 5})
    assert mr.weekends(paid, day_of(39, 4).isoformat()) == []
    paid[("Testcare Life", "12")].update({day_of(w, 5).isoformat(): 1 for w in (3, 14, 25)})
    assert mr.weekends(paid, day_of(39, 4).isoformat()) == []
    assert mr.weekends({}, "2025-06-01") == [] == mr.weekends(paid, None)


def test_weekends_nobody_fetched_are_one_request_for_every_payer(store):
    """Three companies pay on weekends. From week 24 on none of their weekends' files is here: one line of the request, one alert that says
    what it most often is, and no weekend asked for a second time from the plan whose claims show it. Fetched, all of it is gone."""
    from remitwatch.alerts import run_alerts
    names = {"RIVERBEND HEALTH NETWORK": ("12", (5, 6)), "TESTCARE LIFE": ("12", (5,)), "HOLLOWAY MUTUAL": ("12", (6,))}
    late = []
    for w in range(34):
        for name, (cfi, wds) in names.items():
            week(store, w, payer=name, cfi=cfi, paid={**{d: 2 for d in range(5)}, **({d: 2 for d in wds} if w < 24 else {})})
        ids = week(store, w, paid=ALL_WEEK if w < 24 else NO_WEEKEND, sent=40 if w < 31 else 0, unanswered=12 if 22 <= w < 31 else 0)
        late += ids[28:] if w >= 22 else []
    today = day_of(36, 0).isoformat()
    got = mr.refresh(store.conn, today)
    first = day_of(24, 5)
    assert [(w["since"], w["to"], w["had"], w["share"]) for w in got["weekends"]] == [(first.isoformat(), None, [], 1.0)]
    [h] = mr.data_health(store.conn)
    assert h["asks"] == [{"who": "Every payer", "what": f"every remittance dated on a Saturday or Sunday since {said(first)}"}]
    # (each of the four is a payer whose days stopped: named with its claims, not asked for again)
    assert h["title"].endswith(f". Also missing: those of every weekend since {said(first)} from all") and h["n"] == 4
    assert h["who"].startswith("Billing lead: from now on, download the files of Saturdays and Sundays too, not only Monday to Friday. Get the missing remittances")
    assert h["shown"][0].startswith(f"No payer's remittance dated on a Saturday or Sunday has come since {said(first)}. Before, 100% of those days had one")
    assert "Monday to Friday only" in h["shown"][0] and "Saturday or Sunday" in h["shown"][1] and len(h["shown"]) == 5
    run_alerts(store.conn, today=today)
    [note] = [a["detail"]["note"] for a in mr.alert_candidates(store.conn) if not a["payer_group"]]
    assert "from now on, download the files of Saturdays and Sundays too" in note
    q = "SELECT title, status, severity FROM alerts WHERE kind = 'REMITS_NEVER_CAME' AND payer_group IS NULL"
    assert [tuple(x) for x in store.conn.execute(q)] == [(f"Remittances missing from every payer: those of every weekend since {said(first)}", "new", "high")]
    # a payer that hardly pays on weekends is still asked for the weeks of claims they cannot explain
    for w in range(34):
        week(store, w, payer=OTHER, cfi="12", paid={d: 5 for d in range(5)}, sent=40 if w < 31 else 0, unanswered=20 if w == 28 else 0)
    remit(store, OTHER, "12", day_of(10, 5), ["TESTGAPONEWEEKEND"])
    store.conn.commit()
    a, b = day_of(28, 0), day_of(28, 6)
    assert [x["what"] for x in mr.asks(mr.find(store.conn, today))][1:] == [f"the remittances for claims sent from {a:%b} {a.day} to {said(b)}"]
    # ... and one that paid on some of them, too few to say they stopped, is not: the weekends' files can hold those answers
    for w in range(2, 24, 4):
        remit(store, OTHER, "12", day_of(w, 5), [f"TESTGAPSAT{w}X{i}" for i in range(20)])
    store.conn.commit()
    got = mr.find(store.conn, today)
    [p] = [p for p in got["payers"] if p["weeks"] and not p["gaps"]]
    assert len(p["weeks"]) == 1 and p["ask_weeks"] == [] and len(mr.asks(got)) == 1
    # the weekends are fetched
    for w in range(24, 34):
        for name, (cfi, wds) in names.items():
            week(store, w, payer=name, cfi=cfi, paid={d: 2 for d in wds})
        week(store, w, paid={5: 10, 6: 10})
    remit(store, MA, "MB", day_of(33, 4), late)
    store.conn.commit()
    assert mr.refresh(store.conn, today)["weekends"] == []
    run_alerts(store.conn, today=today)
    assert [x[1] for x in store.conn.execute(q)] == ["cleared"]


def test_weeks_nobody_fetched_anything_in_are_not_said_to_be_weekends_only():
    """Not one file of three weeks is here, business days' neither: the dates to ask for are right, the cause is another."""
    paid = {who: Counter({d: n for d, n in days.items() if not day_of(24, 5).isoformat() <= d <= day_of(28, 6).isoformat()}) for who, days in weekend_paid(40).items()}
    [w] = mr.weekends(paid, day_of(39, 4).isoformat())
    assert w == weekend_gap(day_of(24, 5), day_of(28, 6), 10, went_on=False)
    said_ = mr._weekends_said(w)
    assert said_.endswith("Before, 100% of those days had one. Most business days of that time have none either: no files may have been downloaded then at all.")
    [item] = mr._remits_item({"weekends": [dict(w, to=None)]})
    assert item["who"].startswith("Billing lead: get the missing remittances") and "Monday to Friday" not in " ".join(item["shown"])


@pytest.mark.parametrize("had, missing, words", [
    ([], 20, "every weekend"), (["2025-09-14"], 23, "nearly every weekend"), (["2025-09-14", "2025-09-20"], 18, "nearly every weekend"),
    (["2025-09-14", "2025-09-20"], 17, "most weekends"), (["2025-09-13", "2025-09-14", "2025-09-20", "2025-09-21"], 16, "most weekends")])
def test_a_title_says_every_weekend_only_where_none_came(had, missing, words):
    w = {"since": "2025-09-06", "to": None, "had": had, "share": 1.0, "missing": missing, "went_on": True}
    [item] = mr._remits_item({"weekends": [w]})
    assert item["title"] == f"The remittances of {words} since Sep 6, 2025 never came"


@pytest.mark.parametrize("w, words", [
    (dict(since="2025-09-06", to="2025-10-26", had=["2025-09-14", "2025-10-04"], share=0.94, missing=14),
     "No payer's remittance dated on a Saturday or Sunday came from Sep 6, 2025 to Oct 26, 2025, but for Sep 14, 2025 and Oct 4, 2025. Before, 94% of those days had "
     "one, and business days went on: the files may be downloaded for Monday to Friday only. A download has to cover the whole week."),
    (dict(since="2025-09-06", to=None, had=["2025-09-14", "2025-10-04", "2025-10-05", "2025-10-11"], share=0.8, missing=30),
     "No payer's remittance dated on a Saturday or Sunday has come since Sep 6, 2025, but for 4 of those days. Before, 80% of those days had one, and business days "
     "go on: the files may be downloaded for Monday to Friday only. A download has to cover the whole week."),
])
def test_the_weekends_in_words(w, words):
    assert mr._weekends_said(w) == words


def test_weekends_with_missing_days_and_without_any_payer(store):
    """The title of the check with each part alone and together, and an alert for the weekends of the last year only."""
    from remitwatch.selfcheck import meta_set
    w = {"since": "2025-09-06", "to": None, "had": [], "share": 1.0, "missing": 9}
    day = {"day": "2025-08-05", "payers": 0, "missing": 9, "usual": 9}
    base = {"version": mr.VERSION, "as_of": "2025-10-10", "payers": [], "empty": [], "weekends": [], "moved": []}

    def told(**kw):
        meta_set(store.conn, mr.META, dict(base, **kw))
        [h] = mr.data_health(store.conn)
        return h["title"], [a["what"] for a in h["asks"]]
    assert told(weekends=[w]) == ("The remittances of every weekend since Sep 6, 2025 never came", ["every remittance dated on a Saturday or Sunday since Sep 6, 2025"])
    assert told(weekends=[w], empty=[day]) == (
        "The remittances of 1 day never came, from most payers that usually have one. Also missing: those of every weekend since Sep 6, 2025 from all",
        ["every remittance dated Aug 5, 2025; every remittance dated on a Saturday or Sunday since Sep 6, 2025"])
    p = {"payer_group": "Plan A", "payer_kind": "12", "since": "2025-08-02", "to": None, "days": ["Saturday"], "day_share": 0.2, "missed_claims": 4, "weeks": [], "ask_weeks": [],
         "gaps": [{"day": "Saturday", "since": "2025-08-02", "to": None}]}
    title, asked = told(weekends=[w], empty=[day], payers=[p])
    assert title == "Remittances from Plan A never came. Those of 1 day are missing from most payers that usually have one, and those of every weekend since Sep 6, 2025 from all"
    assert asked[1:] == ["every remittance dated on a Saturday since Aug 2, 2025"]          # (its own began before everyone's)
    for gap, own in ((("Saturday", "2025-09-06", None), 0), (("Sunday", "2025-09-14", None), 0), (("Friday", "2025-09-12", None), 1), ((None, "2025-09-08", "2025-09-19"), 1)):
        _, asked = told(weekends=[w], payers=[dict(p, gaps=[dict(zip(("day", "since", "to"), gap))])])
        assert len(asked) == 1 + own, gap
    assert mr.data_health(store.conn)[0]["who"].startswith("Billing lead: from now on, download the files of Saturdays")
    ended = dict(w, to="2025-09-28")
    _, asked = told(weekends=[ended], payers=[dict(p, gaps=[{"day": "Saturday", "since": "2025-09-06", "to": None}])])
    assert len(asked) == 2                                                                  # (its own goes on)
    _, asked = told(weekends=[ended], payers=[dict(p, gaps=[{"day": "Saturday", "since": "2025-09-06", "to": "2025-09-27"}])])
    assert len(asked) == 1
    titles = lambda: [a["title"] for a in mr.alert_candidates(store.conn)]     # noqa: E731
    told(weekends=[ended])
    assert mr.data_health(store.conn)[0]["who"].startswith("Billing lead: get the missing remittances")
    assert titles() == ["Remittances missing from every payer: those of every weekend from Sep 6, 2025 to Sep 28, 2025"]
    meta_set(store.conn, mr.META, dict(base, as_of="2026-10-10", weekends=[ended]))
    assert titles() == []
    meta_set(store.conn, mr.META, dict(base, as_of="2026-10-10", weekends=[dict(w, had=["2025-09-14"])]))
    assert titles() == ["Remittances missing from every payer: those of nearly every weekend since Sep 6, 2025"]


def test_what_to_ask_for_is_a_line_a_payer_and_leaves_out_what_the_files_can_hold(store):
    """The feed's sixteen payers have nothing on one Thursday. One plan, which pays on Thursdays too, has no answer to the claims of the
    week before it (they can be in those files), nor to those it was sent four months earlier (they cannot). Another plan's Saturdays stopped."""
    thu = day_of(24, 3)
    a_feed(store, 36, gone=(thu,))
    for w in range(32):
        week(store, w, payer=OTHER, cfi="12", sent=40, unanswered=30 if w in (8, 22) else 0, paid={3: 5} if w != 24 else None)
        week(store, w, paid={k: v for k, v in ALL_WEEK.items() if k != 5 or w < 20}, sent=40, unanswered=20 if w in (19, 20, 21) else 0)
    mr.refresh(store.conn, day_of(36, 0).isoformat())
    [h] = mr.data_health(store.conn)
    from remitwatch.selfcheck import _group_kind
    a, b = day_of(8, 0), day_of(8, 6)
    asked = {x["who"]: x["what"] for x in h["asks"]}
    assert list(asked)[0] == "Every payer" and asked["Every payer"] == f"every remittance dated {said(thu)}"
    assert asked[_group_kind(OTHER, "12")[0]] == f"the remittances for claims sent from {a:%b} {a.day} to {said(b)}", asked
    assert asked[_group_kind(MA, "MB")[0]] == f"every remittance dated on a Saturday since {said(day_of(20, 5))}", asked
    assert len(h["shown"]) == 3 and f"{day_of(22, 0):%b} {day_of(22, 0).day} to {said(day_of(22, 6))}" in " ".join(h["shown"])   # (what shows it names both weeks)


@pytest.mark.parametrize("thursdays, that_day, asked", [(0, 0, True), (40, 40, True), (40, 0, False)])
def test_a_day_without_files_explains_a_silent_week_only_of_a_payer_that_pays_on_it_and_has_none(store, thursdays, that_day, asked):
    """All sixteen have nothing on a Thursday. The plan pays on Tuesdays only, or on Thursdays too and that one is here, or it is not:
    only then can that day's files hold the answers of its unanswered week, and the week is not asked for as well."""
    thu = day_of(24, 3)
    a_feed(store, 36, gone=(thu,))
    for w in range(36):
        week(store, w, payer=OTHER, cfi="12", sent=40 if w < 32 else 0, unanswered=30 if w == 22 else 0, paid={3: that_day if w == 24 else thursdays})
    a, b = day_of(22, 0), day_of(22, 6)
    assert [x["what"] for x in mr.asks(mr.find(store.conn, day_of(36, 0).isoformat()))] == [f"every remittance dated {said(thu)}"] + (
        [f"the remittances for claims sent from {a:%b} {a.day} to {said(b)}"] if asked else [])


@pytest.mark.parametrize("verdict, missing", [("another_bill", False), ("newer_bill", False), ("cancelled", False), ("unseen", True)])
def test_a_week_whose_claims_were_billed_again_misses_no_remittance(store, verdict, missing):
    """Twelve of forty claims have no remittance of their own: a batch that was rejected and sent again, answered under the new bills."""
    late = []
    for w in range(24):
        late += week(store, w, paid={0: 5}, sent=40, unanswered=12 if w == 15 else 0)[28:] if w == 15 else week(store, w, paid={0: 5}, sent=40)[:0]
    for c in late:
        judged(store, c, verdict)
    got = mr.refresh(store.conn, day_of(26, 0).isoformat())["payers"]
    assert len(late) == 12 and [(p["claims"], [x["unanswered"] for x in p["weeks"]]) for p in got] == ([(12, [12])] if missing else [])
    assert bool(mr.data_health(store.conn)) is missing and bool(mr.alert_candidates(store.conn)) is missing


def test_files_with_a_date_that_is_none_or_a_payer_without_a_name_stop_nothing(store):
    a_hole(store)
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, payer_name, payer_id, filing_indicator, total_charge_cents, "
                       "frequency_code, payer_resp) VALUES ('BADDAY', 'TESTGAPBADDAY', '2025-02-30', ?, 'TESTG', 'MB', 100, '1', 'P')", (MA,))
    remit(store, "   ", "MB", day_of(3, 1), ["TESTGAPNONAME"])
    store.conn.commit()
    got = mr.find(store.conn, day_of(31, 0).isoformat())
    assert len(got["payers"]) == 1
    assert {g for g, _ in mr._paid_days(store.conn, TODAY)} == {got["payers"][0]["payer_group"], "Unknown"}


def test_a_payer_whose_remittance_of_that_day_came_is_asked_for_its_silent_week(store):
    """Fifteen of the feed's sixteen payers have nothing on a Thursday. The plan's file of that day is here, so its unanswered week is not in it."""
    thu = day_of(24, 3)
    a_feed(store, 36, gone=(thu,))
    for w in range(32):
        week(store, w, payer=OTHER, cfi="12", sent=40, unanswered=30 if w == 22 else 0)
    remit(store, OTHER, "12", thu, ["TESTGAPSAMEDAY"])
    store.conn.commit()
    got = mr.find(store.conn, day_of(36, 0).isoformat())
    a, b = day_of(22, 0), day_of(22, 6)
    assert [x["day"] for x in got["empty"]] == [thu.isoformat()]
    assert [x["what"] for x in mr.asks(got)] == [f"every remittance dated {said(thu)}", f"the remittances for claims sent from {a:%b} {a.day} to {said(b)}"]


def test_a_payers_gaps_and_a_stretch_are_asked_for_with_their_dates():
    p = {"payer_group": "Plan A", "weeks": [{"week": "2025-03-03"}, {"week": "2025-06-02"}], "ask_weeks": ["2025-06-02"], "gaps": [
        {"day": "Saturday", "since": "2025-03-08", "to": None}, {"day": "Sunday", "since": "2025-03-23", "to": None}, {"day": None, "since": "2025-01-13", "to": "2025-01-24"}]}
    assert mr.asks({"payers": [p]}) == [{"who": "Plan A", "what": "every remittance dated on a Saturday since Mar 8, 2025; every remittance dated on a Sunday since "
                                         "Mar 23, 2025; every remittance dated from Jan 13, 2025 to Jan 24, 2025; the remittances for claims sent from Jun 2 to Jun 8, 2025"}]
    assert mr.asks({"payers": [dict(p, ask_weeks=[], gaps=[])]}) == [] == mr.asks({})
    # (saved by the release before: every week it found is asked for)
    assert mr.asks({"payers": [{"payer_group": "Plan A", "weeks": [{"week": "2025-06-02"}], "days": [], "since": "2025-06-02", "to": "2025-06-08"}]}) == [
        {"who": "Plan A", "what": "the remittances for claims sent from Jun 2 to Jun 8, 2025"}]


def test_ask_gets_what_to_ask_for_with_its_dates(monkeypatch):
    """"Which remittances do we have to ask for?": the days are of files, not of a claim, and a list cut at 600 letters would lose payers."""
    from remitwatch import ask_status
    monkeypatch.setattr(ask_status, "_say", lambda v, n=600: v)         # (its mask reads the store's names: tests/test_ask_status.py)
    item = {"key": "missing_remits", "ok": False, "title": "Remittances from 9 payers never came", "detail": "To ask for: ...", "who": "Billing lead",
            "asks": [{"who": f"Plan {i}", "what": f"every remittance dated Mar {i}, 2025"} for i in range(1, 10)], "shown": ["Plan 1: 12 claims have none."]}
    assert ask_status._health_item(item)["to_ask_for"] == [f"Plan {i}: every remittance dated Mar {i}, 2025" for i in range(1, 10)]
    assert "to_ask_for" not in ask_status._health_item({"key": "feed", "ok": True, "title": "Remittances are current"})


# ------------------------------------------------------------------------------------------------- claim files that never came
def received(store, day: dt.date, held: int = 0, gone: int = 0, *, made: dt.date | None = None, superseded: int = 0, twice: bool = False) -> None:
    """Claims a payer says it received on `day`, answered three weeks later: `held` of them in a claim file made on `made` (that day),
    `gone` in none on file. `twice`: they were sent and received again a week later."""
    ids = [F.claim_id(next(_N)) for _ in range(held + gone)]
    store.conn.executemany("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, payer_name, payer_id, filing_indicator, "
                           "total_charge_cents, frequency_code, payer_resp) VALUES (?, ?, ?, ?, 'TESTG', 'MB', 10000, '1', 'P')",
                           [(f"CF{i}", i, (made or day).isoformat(), MA) for i in ids[:held]])
    for again in range(1 + twice):
        n = next(_N)
        store.conn.execute("INSERT INTO transactions (transaction_key, payer_name, payment_date, superseded) VALUES (?, ?, ?, ?)",
                           (f"CF{n}", MA, (day + dt.timedelta(days=21 + 7 * again)).isoformat(), superseded))
        store.conn.executemany("INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, payer_name, "
                               "claim_filing_indicator, payment_date, received_date) VALUES (?, ?, ?, '1', ?, 'MB', ?, ?)",
                               [(f"CF{n}-{i}", f"CF{n}", i, MA, (day + dt.timedelta(days=21)).isoformat(),
                                 (day + dt.timedelta(days=7 * again)).isoformat()) for i in ids])
    store.conn.commit()


def business_days(weeks: int, first: int = 0) -> list[dt.date]:
    return [day_of(w, wd) for w in range(first, first + weeks) for wd in range(5)]


def files_missing(store) -> list[dict]:
    """The days named one by one, where no time of weeks is (`_times`)."""
    days, times = mr.claim_files(store.conn)
    assert times == []
    return days


def test_the_days_whose_claim_files_never_came_are_named(store):
    """A whole day's files, whose claims insurers received that day and the day after, and one file of a day that has others."""
    none, some, after = day_of(9, 1), day_of(10, 4), day_of(9, 2)
    for d in business_days(12):
        received(store, d, *{none: (0, 20), after: (18, 6), some: (12, 9)}.get(d, (20, 0)))
    assert files_missing(store) == [{"day": none.isoformat(), "claims": 26, "held": 0}, {"day": some.isoformat(), "claims": 9, "held": 12}]
    assert mr.find(store.conn, TODAY)["claim_files"] == files_missing(store)


def test_a_day_the_claims_can_have_been_sent_on_is_asked_for_too(store):
    """Received on a Monday and in no file, with a Friday before it that has no file and no claim of its own: either's can be missing.
    Received on a Saturday: sent on the Friday, most likely."""
    friday, monday, later = day_of(9, 4), day_of(10, 0), day_of(11, 4)
    for d in business_days(12):
        if d != friday:
            received(store, d, 15, 12 if d == monday else 0)
    received(store, later + dt.timedelta(days=1), 0, 14)
    received(store, day_of(12, 0), 15)
    got = files_missing(store)
    assert got == [{"day": friday.isoformat(), "claims": 0, "held": 0}, {"day": monday.isoformat(), "claims": 12, "held": 15},
                   {"day": later.isoformat(), "claims": 0, "held": 15}, {"day": (later + dt.timedelta(days=1)).isoformat(), "claims": 14, "held": 0}]
    item = mr._claim_files_item(got)
    assert (item["n"], item["claims"]) == (2, 26) and item["title"].startswith("Claim files are missing for 2 days: insurers answered 26 claims")
    assert item["shown"][0] == f"{said(friday)}: asked for as well: the claims received next can have been sent then."
    assert item["asks"][0]["what"] == f"all of those made on {said(friday)}; {said(monday)} and {said(later).rsplit(',', 1)[0]} to {said(later + dt.timedelta(days=1))}"


def test_a_day_without_a_file_is_its_own_though_the_day_before_has_none_either(store):
    days = [day_of(9, 1), day_of(9, 2)]
    for d in business_days(12):
        received(store, d, *((0, 20) if d in days else (20, 0)))
    assert files_missing(store) == [{"day": d.isoformat(), "claims": 20, "held": 0} for d in days]


def test_two_days_that_each_miss_a_file_are_each_named_and_a_claim_counts_on_the_first_day_it_came(store):
    """The second day's claims are its own where the day before has files. A claim sent again was received twice: the first time counts."""
    first, second, again = day_of(9, 1), day_of(9, 2), day_of(10, 1)
    for d in business_days(12):
        received(store, d, *((12, 9) if d in (first, second) else (0, 20) if d == again else (20, 0)), twice=d == again)
    assert files_missing(store) == [{"day": first.isoformat(), "claims": 9, "held": 12}, {"day": second.isoformat(), "claims": 9, "held": 12},
                                          {"day": again.isoformat(), "claims": 20, "held": 0}]


def made(store, day: dt.date, n: int, missing=False, late_on: dt.date | None = None) -> None:
    """`n` claims made on `day`, one in ten of them received the day after (`late_on`); `missing`: their file is not on file."""
    k = n // 10
    for on, some in ((day, n - k), (late_on or day + dt.timedelta(days=1), k)):
        received(store, on, *((0, some) if missing else (some, 0)), made=day)


def weekdays(a: dt.date, b: dt.date, but=()) -> list[dt.date]:
    return [d for d in (a + dt.timedelta(days=i) for i in range((b - a).days + 1)) if d.weekday() < 5 and d not in but]


def test_late_claims_received_on_a_day_the_practice_was_closed_are_of_the_day_that_is_missing(store):
    """Only the Wednesday before Thanksgiving is missing. The practice was closed until Monday, and insurers received the last claims on Friday."""
    wed, thu, fri = dt.date(2025, 11, 26), dt.date(2025, 11, 27), dt.date(2025, 11, 28)
    for d in weekdays(dt.date(2025, 9, 15), dt.date(2025, 12, 12), but=(thu, fri)):
        made(store, d, 100, missing=d == wed, late_on=fri if d == wed else None)
    assert files_missing(store) == [{"day": "2025-11-26", "claims": 100, "held": 0}]


def test_a_bank_holiday_the_practice_worked_on_is_named_with_its_own_claims(store):
    """The files of a whole week are missing, and the practice was open on Veterans Day in it."""
    for d in weekdays(dt.date(2025, 9, 15), dt.date(2025, 12, 12)):
        made(store, d, 100, missing=dt.date(2025, 11, 10) <= d <= dt.date(2025, 11, 14))
    got = files_missing(store)
    assert [x["day"] for x in got] == [f"2025-11-{d}" for d in range(10, 15)] and {x["held"] for x in got} == {0}
    assert [x["claims"] for x in got] == [90, 100, 100, 100, 110]         # (the last late ones came on the Monday after)


def test_a_day_after_a_missing_one_is_named_too_where_more_than_the_late_claims_are_in_no_file(store):
    """Thursday's files are all missing and one of Friday's two."""
    thu, fri = day_of(9, 3), day_of(9, 4)
    for d in business_days(12):
        received(store, d, *{thu: (0, 20), fri: (8, 12)}.get(d, (20, 0)))
    assert files_missing(store) == [{"day": thu.isoformat(), "claims": 20, "held": 0}, {"day": fri.isoformat(), "claims": 12, "held": 8}]


def test_late_claims_do_not_make_the_next_days_files_missing_where_the_day_before_has_some(store):
    """One of Thursday's files is missing (60 of 80 claims). Friday is a small day whose files are all here."""
    thu, fri = day_of(9, 3), day_of(9, 4)
    for d in business_days(12):
        if d == thu:
            received(store, thu, 18, 54)
            received(store, fri, 2, 6, made=thu)
        else:
            received(store, d, 12 if d.weekday() == 4 else 80)
    assert files_missing(store) == [{"day": thu.isoformat(), "claims": 60, "held": 20}]


def test_weeks_in_which_each_days_claims_are_partly_in_no_file_are_said_once(store):
    """From week 12 on one claim in four is in no claim file, though each day's files are here: one of them is not fetched any more, or those
    claims are sent another way. One line, not a day after the other for good. A day without any file in that time is still its own."""
    first, none = day_of(12, 0), day_of(15, 2)
    for d in business_days(20):
        received(store, d, *((0, 40) if d == none else (30, 10) if d >= first else (40, 0)))
    days, [part] = mr.claim_files(store.conn)
    assert days == [{"day": none.isoformat(), "claims": 40, "held": 0}]
    assert part == {"since": first.isoformat(), "to": None, "claims": 390, "share": 0.25}
    got = mr.refresh(store.conn, TODAY)
    assert (got["claim_files"], got["claim_times"]) == (days, [part])
    [item] = [h for h in mr.data_health(store.conn) if h["key"] == "missing_claim_files"]
    assert item["title"] == ("Claim files are missing for 1 day: insurers answered 40 claims that are in no claim file here. "
                             f"Also in none: 390 claims they answered since {said(first)}")
    assert item["asks"] == [{"who": "Claim files", "what": f"all of those made on {said(none)}; all of those made since {said(first)}"}]
    assert item["shown"][1] == (f"Files of each day are here since {said(first)}, and 25% of the claims insurers answered in that time (390) are in none of them. One of each "
                                "day's files may not be downloaded, or those claims are sent another way, such as on an insurer's own site.")
    assert "of those days from TriZetto" in item["who"] and item["who"].endswith(f"Where TriZetto has no other files of the days since {said(first)}, those claims are sent another way and nothing is missing.")
    assert (item["n"], item["claims"]) == (2, 430)
    alone = mr._claim_files_item([], [dict(part, to="2025-05-02")])
    assert alone["title"] == f"Insurers answered 390 claims from {said(first)} to May 2, 2025 that are in no claim file here, though files of each day are"
    assert alone["n"] == 1 and alone["asks"][0]["what"] == f"all of those made from {said(first)} to May 2, 2025" and "of those days from TriZetto" in alone["who"]
    two = mr._claim_files_item([], [dict(part, to="2025-05-02"), dict(part, since="2025-08-01", claims=1000)])
    assert two["title"].startswith(f"Insurers answered 1,390 claims from {said(first)} to May 2, 2025 and since Aug 1, 2025 that are") and len(two["shown"]) == 3


@pytest.mark.parametrize("weeks, part", [(2, None), (3, 3), (5, 5)])
def test_a_time_of_claims_in_no_file_is_most_of_twenty_days_at_least_and_has_an_end(store, weeks, part):
    """Two weeks of such days are each asked for by its date."""
    first, last = day_of(10, 0), day_of(9 + weeks, 4)
    for d in business_days(20):
        received(store, d, *((30, 10) if first <= d <= last else (40, 0)))
    days, got = mr.claim_files(store.conn)
    if part is None:
        assert got == [] and len(days) == 10
    else:
        assert days == [] and got == [{"since": first.isoformat(), "to": last.isoformat(), "claims": 50 * part, "share": 0.25}]


def test_a_time_goes_on_over_a_day_without_such_claims_and_two_of_them_are_two(store):
    """Weeks 9 to 12 and from week 20 on; the two newest days have none by chance, and one day in the middle."""
    a, b, c, chance = day_of(9, 0), day_of(12, 4), day_of(20, 0), (day_of(10, 2), day_of(24, 3), day_of(24, 4))
    for d in business_days(25):
        received(store, d, *((30, 10) if (a <= d <= b or d >= c) and d not in chance else (40, 0)))
    days, got = mr.claim_files(store.conn)
    assert days == [] and [(t["since"], t["to"], t["claims"]) for t in got] == [(a.isoformat(), b.isoformat(), 190), (c.isoformat(), None, 230)]
    assert got[0]["share"] == round(190 / 800, 3)
    mr.refresh(store.conn, TODAY)
    [item] = [h for h in mr.data_health(store.conn) if h["key"] == "missing_claim_files"]
    assert item["title"].startswith(f"Insurers answered 420 claims from {said(a)} to {said(b)} and since {said(c)} that are in no claim file here")


def test_a_day_that_misses_a_file_long_after_a_time_that_ended_is_named(store):
    a, b, later = day_of(9, 0), day_of(12, 4), day_of(18, 1)
    for d in business_days(24):
        received(store, d, *((30, 10) if a <= d <= b or d == later else (40, 0)))
    days, [time] = mr.claim_files(store.conn)
    assert (time["since"], time["to"]) == (a.isoformat(), b.isoformat()) and days == [{"day": later.isoformat(), "claims": 10, "held": 30}]


def test_a_time_that_ended_more_than_a_year_ago_is_not_asked_for(store):
    for w in range(90):
        received(store, day_of(w, 1), *((30, 10) if 10 <= w < 32 else (40, 0)))
    assert mr.claim_files(store.conn) == ([], [])


def test_the_late_claims_of_a_missing_day_can_come_for_two_days(store):
    """Thursday's files are missing; the last of its claims were received on Friday, and few on Monday: one day to ask for."""
    thu, fri, mon = day_of(9, 3), day_of(9, 4), day_of(10, 0)
    for d in business_days(12):
        received(store, d, *{thu: (0, 80), fri: (60, 24), mon: (60, 12)}.get(d, (80, 0)))
    assert files_missing(store) == [{"day": thu.isoformat(), "claims": 116, "held": 0}]


def test_a_day_the_practice_was_closed_before_a_missing_one_is_not_asked_for(store):
    """No file and no claim of a Friday, and all of Monday's claims in no file: Monday's own file is missing."""
    fri, mon = day_of(9, 4), day_of(10, 0)
    for d in business_days(12):
        if d != fri:
            received(store, d, *((0, 20) if d == mon else (20, 0)))
    assert files_missing(store) == [{"day": mon.isoformat(), "claims": 20, "held": 0}]


@pytest.mark.parametrize("why", ["some are always on paper", "a quiet day without files", "before the first files", "after the newest file",
                                 "a remittance replaced by a newer copy", "a claim sent again", "a handful"])
def test_claims_in_no_claim_file_that_say_nothing(store, why):
    hole = {"before the first files": day_of(0, 3), "after the newest file": day_of(12, 1)}.get(why, day_of(9, 1))
    for d in business_days(12):
        if d != hole:
            received(store, d, 20, 3 if why == "some are always on paper" else 0)
    if why == "some are always on paper":
        received(store, hole, 20, 4)
    elif why == "a claim sent again":
        received(store, hole, 20, twice=True)
    elif why == "a handful":
        received(store, hole, 20, 2)
    elif why != "a quiet day without files":
        received(store, hole, 0, 20, superseded=int(why.startswith("a remittance")))
    assert files_missing(store) == []


def test_a_practice_without_claim_files_is_not_told_that_they_are_missing(store):
    for d in business_days(12):
        received(store, d, 0, 20)
    assert files_missing(store) == []


def test_claim_files_of_more_than_a_year_ago_are_not_asked_for(store):
    """Every claim in them is past its insurer's limit. The newest claim file says how long ago it is."""
    old, new = day_of(12, 1), day_of(14, 1)
    for w in range(67):
        d = day_of(w, 1)
        received(store, d, *((0, 20) if d in (old, new) else (12, 0)))
    assert (day_of(66, 1) - new).days == 364
    assert [x["day"] for x in files_missing(store)] == [new.isoformat()]


def test_the_data_tab_asks_for_the_claim_files(store, monkeypatch):
    from remitwatch import ask_status
    from remitwatch.insights import data_health
    from remitwatch.selfcheck import meta_set
    got = {"version": mr.VERSION, "as_of": "2025-06-20", "payers": [], "empty": [], "weekends": [], "moved": [],
           "claim_files": [{"day": "2025-05-01", "claims": 61, "held": 1161}, {"day": "2025-05-02", "claims": 170, "held": 0}, {"day": "2025-06-09", "claims": 1200, "held": 0}]}
    meta_set(store.conn, mr.META, got)
    [item] = [x for x in data_health(store.conn, None, "2025-06-21") if x["key"].startswith("missing_")]
    assert item["key"] == "missing_claim_files" and item["ok"] is False and (item["n"], item["claims"]) == (3, 1431)
    assert item["title"] == "Claim files are missing for 3 days: insurers answered 1,431 claims that are in no claim file here"
    assert item["asks"] == [{"who": "Claim files", "what": "all of those made on May 1 to May 2, 2025 and Jun 9, 2025"}]
    assert item["asks_for"] == "claim files (837 files)" and item["detail"] == "To ask for: Claim files: all of those made on May 1 to May 2, 2025 and Jun 9, 2025."
    assert item["shown"] == ["May 1, 2025: the claim files here for that day hold 1,161 claims. Insurers answered 61 more that are in no file.",
                             "May 2, 2025: no claim file is here for that day. Insurers answered 170 claims that are in no file.",
                             "Jun 9, 2025: no claim file is here for that day. Insurers answered 1,200 claims that are in no file.",
                             "A claim in a missing file that no insurer ever answers can only be noticed in EMA's reports."]
    assert "get the claim files (837s) of those days from TriZetto" in item["who"] and "ask it in writing" in item["who"] and "again" not in item["who"]
    monkeypatch.setattr(ask_status, "_say", lambda v, n=600: v)
    assert ask_status._health_item(item)["to_ask_for"] == ["Claim files: all of those made on May 1 to May 2, 2025 and Jun 9, 2025"]
    meta_set(store.conn, mr.META, dict(got, claim_files=got["claim_files"][1:2]))
    [one] = mr.data_health(store.conn)
    assert one["title"].startswith("Claim files are missing for 1 day: insurers answered 170 claims") and "(837s) of that day from TriZetto" in one["who"]


def test_the_data_tab_lists_what_to_ask_for_and_copies_it():
    """tests/missing_asks_check.js: a line a payer, one button that copies the request, what shows it folded."""
    import os
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([node, os.path.join(here, "missing_asks_check.js"), os.path.join(os.path.dirname(here), "remitwatch", "static")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def test_days_without_files_raise_one_alert_until_they_are_in(store):
    thu, old = day_of(27, 3), day_of(12, 1)
    a_feed(store, 30, gone=(thu, old))
    today = day_of(30, 0).isoformat()

    def files_of(day):
        for name in FEED:
            remit(store, name, "12", day, [F.claim_id(next(_N))])
        store.conn.commit()
        mr.refresh(store.conn, today)
        return mr.alert_candidates(store.conn)
    mr.refresh(store.conn, today)
    [a] = mr.alert_candidates(store.conn)
    assert a["title"] == f"Remittances missing from most payers that usually have one: the files of {said(old)} and {said(thu)}" and a["payer_group"] is None
    assert a["severity"] == "high" and "get the missing remittances from TriZetto" in a["detail"]["note"] and said(old) in a["detail"]["note"]
    [b] = files_of(thu)
    assert b["title"].endswith(f"the files of {said(old)}") and b["key"] != a["key"]
    assert files_of(old) == [] and mr.saved(store.conn)["empty"] == [] and mr.data_health(store.conn) == []


def test_a_day_of_more_than_a_year_ago_is_on_the_data_tab_and_no_alert(store):
    from remitwatch.selfcheck import meta_set
    day = {"payers": 0, "missing": 9, "usual": 9}
    meta_set(store.conn, mr.META, {"version": mr.VERSION, "as_of": "2026-03-02", "payers": [], "moved": [], "empty": [dict(day, day="2025-02-27")]})
    assert mr.alert_candidates(store.conn) == [] and "Feb 27, 2025" in mr.data_health(store.conn)[0]["detail"]
    meta_set(store.conn, mr.META, {"version": mr.VERSION, "as_of": "2026-03-02", "payers": [], "moved": [], "empty": [dict(day, day="2025-03-04")]})
    assert len(mr.alert_candidates(store.conn)) == 1


def test_what_the_release_before_saved_is_read_until_the_next_cycle(store):
    from remitwatch.selfcheck import meta_set
    meta_set(store.conn, mr.META, {"version": "2", "as_of": "2026-03-02", "payers": [], "moved": []})
    assert mr.data_health(store.conn) == [] and mr.alert_candidates(store.conn) == []
    meta_set(store.conn, mr.META, None)
    assert mr.data_health(store.conn) == [] and mr.alert_candidates(store.conn) == []


def test_an_entry_saved_by_the_release_before_names_no_stretch_it_cannot_prove(store):
    """The saved figures stay until the next cycle. The older ones hold one stretch for the days and the weeks together."""
    old = {"payer_group": MA, "payer_kind": "medicare_advantage", "days": ["Thursday"], "day_share": 0.2, "since": "2025-02-27", "to": "2026-09-06",
           "missed_claims": 14, "usual_share": 0.08, "weeks": [{"week": "2026-08-31", "sent": 35, "unanswered": 15}], "sent": 35, "claims": 15,
           "charge_cents": 150000, "unseen_claims": 15, "unseen_cents": 150000}
    says = mr.words(old)
    assert "Thursday" not in says and "Aug 31 to Sep 6, 2026" in says, says
    assert "no remittance dated on a Thursday has come since Feb 27, 2025" in mr.words(dict(old, to=None, weeks=[], claims=0, sent=0))


def test_what_says_nothing_is_not_called_missing(store):
    """A payer with too few weeks on file, claims the practice cancelled, claims not due yet, and a day of the week that never
    came regularly."""
    for w in range(6):
        week(store, w, payer=OTHER, cfi="12", sent=40, unanswered=0 if w < 3 else 30)
    for w in range(30):
        gone = week(store, w, sent=20, unanswered=6 if w == 15 else 0, paid={2: 20, 4: 10 if w % 4 == 0 and w < 20 else 0})
        if w == 15:                             # cancelled after they were sent
            store.conn.executemany("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, payer_name, payer_id, "
                                   "frequency_code, payer_resp) VALUES (?, ?, '2025-06-01', ?, ?, '8', 'P')",
                                   [(f"V{i}", i, MA, MA[:5]) for i in gone[14:]])
    week(store, 31, sent=40, unanswered=40)
    store.conn.commit()
    got = mr.find(store.conn, (START + dt.timedelta(weeks=32)).isoformat())
    assert got["payers"] == [] and got["moved"] == []


def test_a_remittance_delivered_again_counts_once(store):
    a_hole(store)
    store.conn.execute("UPDATE transactions SET superseded = 1 WHERE payment_date >= '2025-05-24'")
    assert mr.find(store.conn, "2025-07-28")["as_of"] < "2025-05-24"


def test_an_ordinary_payer_is_never_flagged(tmp_path):
    """Forty invented payers over forty weeks, each with paying days of its own that skip one week in eight, and one claim in
    twelve never answered: nothing is missing from any."""
    s = opened("compact", tmp_path)
    r = random.Random(7)
    for i in range(40):
        name = f"TESTGAP PLAN {chr(65 + i % 26)}{chr(65 + i // 26)}"
        days = r.sample(range(7), r.randint(1, 4))
        n = r.randint(3, 25)
        for w in range(40):
            sent = r.randint(max(0, n - 5), n + 5)
            week(s, w, payer=name, cfi="12", sent=sent, unanswered=sum(r.random() < 1 / 12 for _ in range(sent)),
                 paid={d: r.randint(1, n) for d in days if r.random() > 1 / 8})
    got = mr.find(s.conn, (START + dt.timedelta(weeks=41)).isoformat())
    assert [(p["payer_group"], p["days"], p["weeks"]) for p in got["payers"]] == []
    s.close()


def test_the_data_checks_and_the_alert_name_it_and_the_alert_clears(store):
    from remitwatch.alerts import run_alerts
    from remitwatch.insights import data_health
    gone = a_hole(store)
    today = (START + dt.timedelta(weeks=29)).isoformat()
    mr.refresh(store.conn, today)
    [item] = [x for x in data_health(store.conn, None, today) if x["key"] == "missing_remits"]
    assert not item["ok"] and item["n"] == 1 and item["claims"] > 0 and "Saturday or Sunday" in item["detail"] and "TriZetto" in item["who"]
    assert [a["who"] for a in item["asks"]] == [mr.saved(store.conn)["payers"][0]["payer_group"]] and len(item["shown"]) == 1
    assert item["asks_for"] == "remittances (835 files)"            # what the copied request starts with (today.js)
    run_alerts(store.conn, today=today)
    q = "SELECT status, title, detail FROM alerts WHERE kind = 'REMITS_NEVER_CAME'"
    [(status, title, detail)] = [tuple(x) for x in store.conn.execute(q)]
    assert status != "cleared" and "no remittance dated on a Saturday or Sunday since" in title and "TriZetto" in detail
    assert not any(i in item["detail"] + title + detail for i in gone)
    # the missing files arrive: nothing is missing any more
    for w in range(20, 29):
        week(store, w, paid={5: 10, 6: 10})
    remit(store, MA, "MB", START + dt.timedelta(weeks=28), gone)
    store.conn.commit()
    mr.refresh(store.conn, today)
    assert [x for x in data_health(store.conn, None, today) if x["key"] == "missing_remits"] == []
    run_alerts(store.conn, today=today)
    assert [x[0] for x in store.conn.execute(q)] == ["cleared"]


def test_an_empty_store_has_nothing_missing(store):
    assert mr.find(store.conn, "2025-07-28")["payers"] == [] and mr.saved(store.conn) == {} and mr.alert_candidates(store.conn) == []


OLD_FILE = "archived or already downloaded"


def test_an_old_file_is_asked_for_and_never_downloaded_again():
    """Downloading an archived 835 in TriZetto's portal again can send it to ModMed again, and its payments could be posted
    twice (docs/TRIZETTO_REQUEST.md). The Data tab's checks, their alerts, the copied request, the Upload page and the
    documents all say the same: a new file is downloaded the usual way; for one shown as archived or already downloaded,
    TriZetto is asked in writing for a copy that does not go to ModMed. (The checks said "download ... again", and the
    Upload page said never to download any.)"""
    import os
    import re
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    flat = lambda *p: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", open(os.path.join(root, *p), encoding="utf-8").read()))     # noqa: E731
    for weekends_on in (False, True):
        who = mr._who(weekends_on)
        assert "Files that are new in TriZetto are downloaded the usual way." in who, who
        assert f"Where it shows one as {OLD_FILE}, do not download it again: that can send it to ModMed a second time." in who, who
        assert "Ask TriZetto in writing (the portal's Contact Us) for a copy that does not go to ModMed." in who, who
    said_in = {"the Upload page": flat("remitwatch", "static", "upload.html"), "OPERATIONS": flat("docs", "OPERATIONS.md"),
               "TRIZETTO_REQUEST": flat("docs", "TRIZETTO_REQUEST.md")}
    for where, text in said_in.items():
        assert OLD_FILE in text, where
        assert not re.search(r"from TriZetto again|not even archived ones", text), where
    code = open(os.path.join(root, "remitwatch", "missing_remits.py"), encoding="utf-8").read()
    assert "from TriZetto again" not in code


def _sentences_a_person_reads():
    """(where, sentence) of the pages, and of the texts in the code: no docstring and no comment."""
    import ast
    import pathlib
    import re
    here = pathlib.Path(__file__).resolve().parent.parent / "remitwatch"
    for p in sorted([*here.glob("*.py"), *here.glob("static/*.js"), *here.glob("static/*.html")]):
        src = p.read_text(encoding="utf-8")
        if p.suffix == ".py":
            tree = ast.parse(src)
            notes = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                     and n.body and isinstance(n.body[0], ast.Expr)}
            said = [(n.lineno, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in notes]
        else:
            said = [(i, x) for i, x in enumerate(src.splitlines(), 1) if not x.strip().startswith("//")]
        for no, text in said:
            for one in re.split(r"(?<=[.!?:;])\s+", re.sub(r"<[^>]+>", " ", text)):
                yield f"{p.name}:{no}", one


def test_nobody_is_told_to_have_a_remittance_sent_a_second_time():
    """The review of 25 Dec 2026: with the checks corrected, the panel of payments with no remittance still copied "Please send
    again the 835 remittances", and eight more sentences asked TriZetto for files again. EMA posted those payments from the
    first copy, so a second one that reaches ModMed can be posted twice."""
    import re
    asks = re.compile(r"\b(?:send|sends|sent|get|ask|download)\b.*\bagain\b|\bre-?sen[dt]\b|\bre-?download", re.I)
    about = re.compile(r"\b(?:TriZetto|835s?|ERAs?|the files|(?:these|this|the|whole|missing) remittances?)\b")
    fine = re.compile(r"\b(?:not|never|nobody|nothing)\b|\bclaims? again\b|\bpassword\b|remittances? the payer sent again", re.I)
    found = [(where, one.strip()[:200]) for where, one in _sentences_a_person_reads() if asks.search(one) and about.search(one) and not fine.search(one)]
    assert not found, found


def test_a_payer_is_asked_for_a_copy_of_its_remittance_never_to_send_it_again():
    """An item whose first payer's remittance is not on file, and the note of a denial a second payer settled, told a person to ask the
    payer to send it again: the same second file. The sentence is written over several lines of the code, so the pieces are joined."""
    import pathlib
    import re
    import remitwatch
    told = []
    for path in sorted(pathlib.Path(remitwatch.__file__).parent.glob("*.py")):
        whole = re.sub(r'"\s*\+?\s*\(?f?"', "", path.read_text(encoding="utf-8"))
        told += [(path.name, m.group(0)[:160]) for m in re.finditer(r"\bask (?:the payer|the insurer|it) to (?:re-?)?send\b[^\n]{0,60}", whole)]
    assert not told, told


def test_every_place_that_asks_for_a_missing_remittance_says_how(store):
    """The checks of the Data tab, its panel's advice, the alert, an item's request and the repair step name a copy that does
    not go to ModMed, in the one saying's words where the files can be old ones."""
    import json
    from remitwatch import api_ema, repair
    from remitwatch.detect import REVERSALS_NOT_ON_FILE_META
    from remitwatch.insights import data_health
    c = store.conn
    assert "copies that do not go to ModMed" in api_ema.CHECK_CAUSES["feed_gap"][1]
    assert "a copy that does not go to ModMed" in repair.REMEDIES["unreadable_file"].next_step
    for key, value in ((REVERSALS_NOT_ON_FILE_META, {"claims": 2, "cents": 12300, "lines": 2, "entries": 2}),
                       ("activity:info", {"gaps": [{"payer_id": "90210", "payer": "TESTCARE LIFE", "weeks": 2, "missing": 30}]})):
        c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value)))
    c.commit()
    health = {x["key"]: x for x in data_health(c, None, "2026-06-12")}
    for key in ("reversal_not_on_file", "missing_weeks"):
        assert mr.OLD_FILES in health[key]["who"], (key, health[key]["who"])


def test_no_page_calls_the_claim_files_unneeded_while_the_checks_ask_for_them():
    """The Data tab said "Not needed: 837 claim files" under a check that asks for the claim files of the days that never
    came: a claim no insurer answers is noticed through them alone."""
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for p in (("remitwatch", "static", "data.js"), ("remitwatch", "static", "index.html"), ("docs", "MISSING_DATA.md")):
        text = open(os.path.join(root, *p), encoding="utf-8").read()
        assert "Not needed: 837" not in text and "- **837 claim files.** A remittance has to" not in text, p
        assert "claim files (837)" in text.lower(), p
