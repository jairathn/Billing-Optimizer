"""
Remittances that never came (remitwatch/missing_remits.py): the days of the week a payer stopped paying on, and the weeks of
claims whose answers never arrived, each with its claims and dollars. Every payer, claim and amount is invented; the main
tests run on the server's file store and on the compact in-memory one.
"""
from __future__ import annotations

import datetime as dt
import random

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
    assert "the weeks of" in mr.words(p) and "never came" in mr.words(p)


def test_a_hole_that_ended_keeps_its_dates(store):
    for w in range(34):
        hole = 15 <= w < 20
        week(store, w, paid=NO_WEEKEND if hole else ALL_WEEK, sent=40, unanswered=12 if 13 <= w < 18 else 0)
    [p] = mr.find(store.conn, (START + dt.timedelta(weeks=34)).isoformat())["payers"]
    assert p["days"] == ["Saturday", "Sunday"] and p["since"] == (START + dt.timedelta(weeks=15, days=5)).isoformat()
    assert p["to"] == (START + dt.timedelta(weeks=19, days=6)).isoformat() and p["claims"] == 60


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
