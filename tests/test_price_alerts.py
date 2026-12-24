"""The alerts of a price (remitwatch/alerts.py): RATE_CUT and RATE_RISE, one rule both ways, and NEW_PLAN. What each says, which plans it names
where the insurer map is on file, and that no change is ever told twice: not on the next run, not after the alert ended and came back.

Everything is invented. What runs on a store runs on both kinds: the server's file and the image held in memory."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, alerts, insurer_names, report, runlog, runtime  # noqa: E402
from remitwatch.detect import ensure_schema  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402

ANTHEM, NEWEST = "Anthem / BCBS", "2026-10-09"
KINDS = ("RATE_CUT", "RATE_RISE", "NEW_PLAN")
CUT = ("Anthem / BCBS cut its usual allowed amount on 1 code by 10% from about Aug 17, 2026 (99213 $72.00 to $65.00), roughly $617 a year at current "
       "volume")


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path, monkeypatch):
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    st = Store(str(tmp_path / "a.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    ensure_schema(st.conn)
    reaches(st.conn, NEWEST)
    yield st
    st.close()


@pytest.fixture
def conn(store):
    return store.conn


def reaches(conn, day: str) -> None:
    """The day of the newest remittance on file."""
    conn.execute("INSERT OR REPLACE INTO transactions (transaction_key, payment_date, superseded) VALUES ('t1', ?, 0)", (day,))
    conn.execute("INSERT OR REPLACE INTO files (sha256, kind, ingested_at) VALUES ('f1', '835', ?)", (day + "T00:00:00+00:00",))
    conn.commit()


def paid(conn, first: str, n: int, cents: int, code: str = "99213", payer: str = ANTHEM, every: int = 3, kind: str = "commercial", tier: str = "physician") -> None:
    """`n` clean payments at one allowed amount, one each `every` days from a day on."""
    for k in range(n):
        day = (date.fromisoformat(first) + timedelta(days=every * k)).isoformat()
        conn.execute("INSERT INTO rate_points VALUES (?,?,?,?,?,'office',?,1) ON CONFLICT DO UPDATE SET n = n + 1", (day, payer, kind, code, tier, cents))
    conn.commit()


def run(conn, today: str = "2026-10-10") -> dict:
    return alerts.run_alerts(conn, today=today)


def rows(conn, kind: str | None = None) -> list[dict]:
    """The alerts of a price on file, whatever became of them."""
    conn.row_factory = None
    cur = conn.execute(f"SELECT * FROM alerts WHERE kind IN ({','.join('?' * len(KINDS))}) ORDER BY kind, payer_group", KINDS)
    names = [d[0] for d in cur.description]
    return [r | {"detail": json.loads(r["detail"])} for r in (dict(zip(names, x)) for x in cur.fetchall()) if kind in (None, r["kind"])]


def one(conn, kind: str = "RATE_CUT") -> dict:
    (row,) = rows(conn, kind)
    return row


def cut_in_august(conn) -> None:
    """40 payments at $72.00, one each three days until August 14, then 18 at $65.00 from August 17: 7 dollars less on 58 payments of 240 days."""
    paid(conn, "2026-04-19", 40, 7200)
    paid(conn, "2026-08-17", 18, 6500)


# ------------------------------------------------------------------------------------------------------------------- one rule, both ways
def test_a_cut_says_what_it_did_and_since_when(conn):
    """The last 60 days begin on August 11, so two of the 20 payments in them are at the old amount. 58 payments in 240 days, $7.00 less each."""
    cut_in_august(conn)
    run(conn)
    a = one(conn)
    assert (a["title"], a["severity"], a["status"], a["payer_group"], a["family"]) == (CUT, "medium", "new", ANTHEM, "rate")
    assert (a["n_recent"], a["cents_recent"], a["detail"]["since"]) == (20, 700 * 58 * 365 // 240, "2026-08-17")
    assert a["detail"]["note"] == "No contract change explains this unless the payer sent notice; ask for the fee schedule in effect."
    assert [x["kind"] for x in alerts.pending_notifications(conn) if x["kind"] in KINDS] == ["RATE_CUT"]


def test_a_rise_is_for_information_and_asks_for_a_look_at_the_charge(store, conn):
    paid(conn, "2026-04-19", 40, 7200)
    paid(conn, "2026-08-17", 18, 8000)
    run(conn)
    a = one(conn, "RATE_RISE")
    assert (a["title"], a["severity"]) == ("Anthem / BCBS raised its usual allowed amount on 1 code by 11% from about Aug 17, 2026 (99213 $72.00 to $80.00), "
                                           "roughly $706 a year more at current volume", "info")
    assert a["detail"]["note"] == alerts.CHECK_CHARGE and "your own charge" in alerts.CHECK_CHARGE and rows(conn, "RATE_CUT") == []
    # nobody is mailed for it at once; it is in the weekly mail with the others
    assert [x for x in alerts.pending_notifications(conn) if x["kind"] in KINDS] == []
    assert f"- [info] {a['title']}" in report.build_report(store)


@pytest.mark.parametrize("now", [5000, 9400])
@pytest.mark.parametrize("before, after, more_before, more, told", [
    (40, 18, 0, 0, True), (30, 18, 0, 0, True), (29, 18, 0, 0, False),               # 30 payments before...
    (40, 12, 0, 0, True), (40, 11, 0, 0, False),                                      # ...and 12 since
    (40, 12, 0, 12, True), (40, 12, 0, 13, False),                                    # half of each at one amount
    (30, 18, 30, 0, True), (30, 18, 31, 0, False)])
def test_what_a_change_rests_on_is_the_same_both_ways(conn, now, before, after, more_before, more, told):
    paid(conn, "2026-03-01", before, 7200)
    paid(conn, "2026-08-20", after, now)
    for first, n in (("2026-05-01", more_before), ("2026-09-01", more)):
        for k in range(n):
            paid(conn, first, 1, 6000 + 7 * k)
    run(conn)
    assert [r["kind"] for r in rows(conn)] == ([] if not told else ["RATE_CUT" if now < 7200 else "RATE_RISE"])


@pytest.mark.parametrize("first, second, kind", [(7200, 6500, "RATE_CUT"), (6500, 7200, "RATE_RISE")])
@pytest.mark.parametrize("before, since, told", [
    ((22, 18), (8, 10), False),             # 18 of 40 before and 10 of 18 since: two prices side by side, and the other one is ahead now
    ((40, 14), (9, 10), True),              # 14 of 54 before (26 percent), 10 of 19 since (53): about twice as many of the lines, and more
    ((40, 15), (9, 10), False),             # 15 of 55 (27 percent)
    ((40, 30), (0, 18), True)])             # a price that moved four months ago: 30 of the 70 lines before, and all of them since
def test_two_prices_side_by_side_change_places_and_nobody_is_told(conn, first, second, kind, before, since, told):
    """The amount told as new was paid at most half as often before, as a share of the lines."""
    for (n, m), start in ((before, "2026-03-01"), (since, "2026-08-20")):
        paid(conn, start, n, first)
        paid(conn, start, m, second)
    run(conn)
    assert [r["kind"] for r in rows(conn)] == [kind] * told


@pytest.mark.parametrize("code, was, now, told", [
    ("17110", 10000, 5000, []), ("17110", 5000, 10000, []),                         # (warts: a second procedure of the day is paid at half)
    ("17110", 10000, 6000, []), ("17110", 10000, 4000, []), ("17110", 6000, 10000, []),         # (40 to 60 percent: about half)
    ("17110", 10000, 6010, ["RATE_CUT"]), ("17110", 10000, 3990, ["RATE_CUT"]), ("17110", 6010, 10000, ["RATE_RISE"]),
    ("99213", 10000, 5000, ["RATE_CUT"]), ("99213", 5000, 10000, ["RATE_RISE"])])    # (no visit is cut for another service of the day)
def test_second_procedures_of_the_day_are_no_change_of_a_price(conn, code, was, now, told):
    """Most payments before were at one price and most since are at about half of it, or the other way round: for a procedure that is what second
    procedures of the day do, and an alert sees no more than the amounts. It was told as a cut by 50 percent, or a rise by 100."""
    paid(conn, "2026-03-01", 40, was, code)
    paid(conn, "2026-05-01", 10, now, code)
    paid(conn, "2026-08-20", 18, now, code)
    paid(conn, "2026-08-21", 6, was, code)
    run(conn)
    assert [r["kind"] for r in rows(conn)] == told


@pytest.mark.parametrize("was, now, told", [(10000, 9800, False), (10000, 9799, True), (10000, 10200, False), (10000, 10201, True)])
def test_more_than_two_percent_both_ways(conn, was, now, told):
    paid(conn, "2026-03-01", 150, was, every=1)
    paid(conn, "2026-08-11", 60, now, every=1)
    run(conn)
    assert len(rows(conn)) == told


@pytest.mark.parametrize("now, told", [(1900, True), (1910, False), (2100, True), (2090, False)])
def test_two_hundred_and_fifty_dollars_a_year_both_ways(conn, now, told):
    """164 payments in 240 days: a dollar each is $249.42 a year... with one payment more, $250.94."""
    paid(conn, "2026-03-01", 110, 2000, every=1)
    paid(conn, "2026-08-11", 55, now, every=1)
    run(conn)
    assert 100 * 165 * 365 // 240 == 25093 and len(rows(conn)) == told


def test_one_alert_a_payer_and_way(conn):
    """Two codes down and one up at one payer, one up at another: three alerts, and the codes that moved most in dollars first."""
    cut_in_august(conn)
    for code, was, now in (("99214", 11000, 9900), ("11102", 9000, 10800)):
        paid(conn, "2026-04-19", 40, was, code)
        paid(conn, "2026-08-17", 18, now, code)
    paid(conn, "2026-04-19", 40, 7000, payer="Cigna")
    paid(conn, "2026-08-17", 18, 7700, payer="Cigna")
    run(conn)
    assert [(r["kind"], r["payer_group"], [c["code"] for c in r["detail"]["codes"]]) for r in rows(conn)] == [
        ("RATE_CUT", ANTHEM, ["99214", "99213"]), ("RATE_RISE", ANTHEM, ["11102"]), ("RATE_RISE", "Cigna", ["99213"])]
    assert "on 2 codes by 10% from about Aug 17, 2026 (99214 $110.00 to $99.00; 99213 $72.00 to $65.00)" in one(conn)["title"]


@pytest.mark.parametrize("now, kind", [(6500, "RATE_CUT"), (8000, "RATE_RISE")])
def test_january_at_a_payer_that_goes_by_medicares_fees(conn, now, kind):
    reaches(conn, "2027-03-05")
    paid(conn, "2026-08-01", 50, 7200, payer="UHC Medicare Advantage", kind="medicare_advantage")
    paid(conn, "2027-01-08", 18, now, payer="UHC Medicare Advantage", kind="medicare_advantage")
    run(conn, "2027-03-06")
    a = one(conn, kind)
    assert a["severity"] == "info" and a["detail"]["note"].startswith("January changes at Medicare-based payers usually follow the fee schedule update.")
    assert (alerts.CHECK_CHARGE in a["detail"]["note"]) == (kind == "RATE_RISE")


# ------------------------------------------------------------------------------------------------------------------- never the same change twice
def test_the_day_it_began_stays_while_the_windows_move_on(conn):
    """Six weeks later the last 60 days begin on September 21. The change is still of August 17."""
    cut_in_august(conn)
    run(conn)
    paid(conn, "2026-10-10", 14, 6500)
    reaches(conn, "2026-11-20")
    run(conn, "2026-11-21")
    a = one(conn)
    assert a["detail"]["since"] == "2026-08-17" and "from about Aug 17, 2026" in a["title"] and a["window_end"] == "2026-11-20"


def test_the_first_day_of_a_change_that_is_not_clean(conn):
    """One payment in five of those since is still at the old amount, more than a price that moved leaves behind: the first one of the last 60 days."""
    paid(conn, "2026-04-19", 38, 7200)
    paid(conn, "2026-08-12", 18, 6500)
    paid(conn, "2026-08-13", 5, 7200, every=9)
    run(conn)
    assert one(conn)["detail"]["since"] == "2026-08-12"


def test_the_first_day_of_the_amount_most_of_the_last_weeks_have(conn):
    """$65.00 since August 8, three days before the last 60 begin, and five payments at $60.00 at the end. What the alert tells is the $65.00."""
    paid(conn, "2026-04-10", 40, 7200)
    paid(conn, "2026-08-08", 17, 6500)
    paid(conn, "2026-09-28", 5, 6000, every=2)
    run(conn)
    (code,) = one(conn)["detail"]["codes"]
    assert (code["new_cents"], code["since"]) == (6500, "2026-08-08")


def test_the_same_run_twice_makes_no_second_alert(conn):
    cut_in_august(conn)
    assert run(conn)["new"] == 1
    alerts_before = one(conn)
    assert run(conn)["new"] == 0 and one(conn) | {"last_seen": 0} == alerts_before | {"last_seen": 0}
    actions.apply_alert_ack(conn, alerts_before["alert_id"])
    run(conn)
    assert one(conn)["status"] == "acknowledged"


def told_and_ended(conn) -> dict:
    """The August cut, mailed; then a day on which the payments of spring cannot be read, and the alert ends."""
    cut_in_august(conn)
    run(conn)
    conn.execute("UPDATE alerts SET notified_at = '2026-10-10T12:00:00+00:00'")
    was = one(conn)
    conn.execute("CREATE TEMP TABLE aside AS SELECT * FROM rate_points WHERE day < '2026-07-01'")
    conn.execute("DELETE FROM rate_points WHERE day < '2026-07-01'")
    conn.commit()
    assert run(conn)["cleared"] == 1 and one(conn)["status"] == "cleared"
    conn.execute("INSERT INTO rate_points SELECT * FROM aside")
    conn.commit()
    return was


@pytest.mark.parametrize("acknowledged", [False, True])
def test_an_alert_that_ends_and_comes_back_is_no_news(conn, acknowledged):
    was = told_and_ended(conn)
    if acknowledged:
        conn.execute("UPDATE alerts SET acknowledged_at = '2026-10-10T13:00:00+00:00'")
    got = run(conn)
    a = one(conn)
    assert a["status"] == ("acknowledged" if acknowledged else "new") and (a["first_seen"], a["notified_at"]) == (was["first_seen"], was["notified_at"])
    assert got["new"] == 1 and [x for x in alerts.pending_notifications(conn) if x["kind"] in KINDS] == []       # (on the list again, and nobody is mailed)


def test_an_alert_that_comes_back_with_another_change_is_news(conn):
    told_and_ended(conn)
    conn.execute("UPDATE alerts SET acknowledged_at = '2026-10-10T13:00:00+00:00'")
    paid(conn, "2026-04-19", 40, 11000, "99214")
    paid(conn, "2026-08-17", 18, 9900, "99214")
    run(conn)
    a = one(conn)
    assert (a["status"], a["acknowledged_at"], a["notified_at"]) == ("new", None, None) and "on 2 codes" in a["title"]


def test_a_second_change_under_a_standing_alert_is_news_once(conn):
    """The payer cuts another code while the first alert still stands, acknowledged: it is new again, once. A code that drops out is no news."""
    cut_in_august(conn)
    paid(conn, "2026-04-19", 40, 11000, "99214")
    run(conn)
    actions.apply_alert_ack(conn, one(conn)["alert_id"])
    conn.execute("UPDATE alerts SET notified_at = '2026-10-10T12:00:00+00:00'")
    paid(conn, "2026-08-17", 18, 9900, "99214")
    run(conn)
    assert (one(conn)["status"], one(conn)["notified_at"]) == ("new", None) and "on 2 codes" in one(conn)["title"]
    actions.apply_alert_ack(conn, one(conn)["alert_id"])
    conn.execute("DELETE FROM rate_points WHERE code = '99214'")
    run(conn)
    assert one(conn)["status"] == "acknowledged" and "on 1 code" in one(conn)["title"]


def test_a_code_cut_once_more_under_a_standing_alert_is_news(conn):
    """The alert told $72.00 to $65.00. Three payments at $60.00 had come by then, too few to say anything. Six weeks later that is the usual amount, since
    before the alert last looked: another change all the same."""
    cut_in_august(conn)
    paid(conn, "2026-10-01", 3, 6000)
    run(conn)
    assert one(conn)["detail"]["codes"][0]["new_cents"] == 6500
    actions.apply_alert_ack(conn, one(conn)["alert_id"])
    paid(conn, "2026-10-10", 20, 6000, every=2)
    reaches(conn, "2026-11-20")
    run(conn, "2026-11-21")
    a = one(conn)
    assert (a["status"], a["detail"]["codes"][0]["new_cents"], a["detail"]["since"]) == ("new", 6000, "2026-10-01")


def test_the_same_cut_a_second_time_is_news(conn):
    """$65.00 from August, $72.00 again from October 20, and $65.00 once more from January: two cuts to one amount."""
    was = told_and_ended(conn)
    paid(conn, "2026-10-20", 25, 7200)
    reaches(conn, "2027-01-04")
    run(conn, "2027-01-05")
    assert one(conn)["status"] == "cleared"
    paid(conn, "2027-01-05", 20, 6500)
    reaches(conn, "2027-03-05")
    run(conn, "2027-03-06")
    a = one(conn)
    assert a["status"] == "new" and a["notified_at"] is None and a["first_seen"] >= was["first_seen"] and a["detail"]["since"] == "2027-01-05"
    assert [t["since"] for t in a["detail"]["told"]] == ["2026-08-17", "2027-01-05"]


def test_an_alert_of_an_older_build_stands_as_it_was(conn):
    """Its detail does not say what it told: no reason to mail it again when the rules change."""
    cut_in_august(conn)
    run(conn)
    old = one(conn)["detail"]
    del old["mail"], old["told"]
    conn.execute("UPDATE alerts SET detail = ?, status = 'acknowledged', notified_at = '2026-10-10T12:00:00+00:00'", (json.dumps(old),))
    run(conn)
    assert (one(conn)["status"], one(conn)["notified_at"] is None) == ("acknowledged", False) and one(conn)["detail"]["mail"]


# ------------------------------------------------------------------------------------------------------- with the insurer map on file
@pytest.fixture
def practice(conn, monkeypatch):
    """The invented practice's map (tests/imap_world.py) beside payments of its payers: Humana's 11102 at $80.00 and now $72.00, which the map saw at one
    plan; Aetna's 99214 at $95.00 and now $100.00, seen at two of its three; Aetna's 99213 at $90.00 and now $76.00, seen at none. (The world has
    Aetna's change in January. Here its first visits are of July 1, the first payment of August 17.)"""
    world.write_rows(conn)
    world.at_two_plans(conn)
    conn.execute("UPDATE imap_moves SET month = '2026-07', day = '2026-07-01' WHERE inside = 0")
    for payer, code, was, now in (("Humana", "11102", 8000, 7200), ("Aetna", "99214", 9500, 10000), ("Aetna", "99213", 9000, 7600)):
        paid(conn, "2026-04-19", 40, was, code, payer)
        paid(conn, "2026-08-17", 18, now, code, payer)
    return conn


MAPLE, BIRCH, CEDAR = (f"Aetna commercial PPO ({name} PPO)" for name in ("MAPLE", "BIRCH", "CEDAR"))


def said(conn) -> dict:
    """{(kind, payer): what an alert's title says after the dollars}."""
    alerts.AlertEngine(conn, today="2026-10-10", asof=NEWEST).run()
    return {(r["kind"], r["payer_group"]): r["title"].partition("current volume")[2] for r in rows(conn)}


def test_the_plans_a_change_was_seen_at_are_named(practice):
    assert said(practice) == {("RATE_CUT", "Humana"): ". Seen at the plan Humana commercial PPO",
                              ("RATE_RISE", "Aetna"): f". Seen at the plans {MAPLE} and {BIRCH}",
                              ("RATE_CUT", "Aetna"): f". Plans of this payer: {MAPLE}, {CEDAR} and {BIRCH}"}


def test_three_plans_at_most_and_how_many_more(practice):
    for k in range(2):
        practice.execute("INSERT INTO imap_plans (plan_id, name, short_name, list_id, fold) SELECT ?, ?, short_name, list_id, '' FROM imap_plans WHERE name = ?",
                         (f"{k:012d}", f"Aetna commercial PPO (#{k})", MAPLE))
    insurer_names.ensure_schema(practice)
    practice.execute("INSERT INTO plan_names SELECT plan_key, 'Our own word', 'x', 'x' FROM imap_plans WHERE name = ?", (MAPLE,))
    assert said(practice)["RATE_CUT", "Aetna"] == f". Plans of this payer: {MAPLE}, {CEDAR}, {BIRCH} and 2 more"
    assert not any("Our own word" in r["title"] + json.dumps(r["detail"]) for r in rows(practice))         # (an alert is mailed)


def test_small_plans_together_are_no_plan_to_name(practice):
    """Cigna's small plans have a row of the map together, on its price list. They are not a plan."""
    paid(practice, "2026-04-19", 40, 7000, payer="Cigna")
    paid(practice, "2026-08-17", 18, 6300, payer="Cigna")
    assert practice.execute("SELECT COUNT(*) FROM imap_plans p JOIN imap_lists l USING (list_id) WHERE l.base = 'Cigna' AND p.fold <> ''").fetchone()[0] == 1
    assert said(practice)["RATE_CUT", "Cigna"] == ". Plans of this payer: Cigna commercial PPO and Cigna commercial EPO"


def test_a_change_of_another_amount_or_way_is_not_the_plans(practice):
    """The map saw Humana's 11102 at $72.00. Where the payments of the last weeks say another amount, that is not what was seen at the plan."""
    practice.execute("UPDATE imap_moves SET now_cents = 7300 WHERE inside = 1")
    practice.execute("UPDATE imap_moves SET before_cents = 10500 WHERE inside = 0")         # (a fall to $100.00, and the payments say a rise)
    got = said(practice)
    assert got["RATE_CUT", "Humana"] == ". Plan of this payer: Humana commercial PPO" and got["RATE_RISE", "Aetna"].startswith(". Plans of this payer: ")


@pytest.mark.parametrize("day, seen", [("2026-04-19", True), ("2026-04-18", False)])
def test_a_plan_paid_that_amount_long_before_is_not_where_it_was_seen(practice, day, seen):
    """BIRCH has been paid $100.00 since visits of 120 days before the first payment of the change, or of longer ago: then it is no part of it."""
    practice.execute("""UPDATE imap_moves SET day = ? WHERE cell_id = (SELECT c.cell_id FROM imap_cells c JOIN imap_plans p ON p.plan_id = c.plan_id
                        WHERE p.name = ? AND c.code = '99214')""", (day, BIRCH))
    assert said(practice)["RATE_RISE", "Aetna"] == (f". Seen at the plans {MAPLE} and {BIRCH}" if seen else f". Seen at the plan {MAPLE}")


def test_a_label_is_no_name(practice):
    """Two of Aetna's plans have a '#' label for a name: one name stands for both, and it is the words without the label."""
    practice.execute("UPDATE imap_plans SET name = 'Aetna commercial PPO (#7)' WHERE name = ?", (CEDAR,))
    practice.execute("UPDATE imap_plans SET name = 'Aetna commercial PPO (#8)' WHERE name = ?", (BIRCH,))
    got = said(practice)
    assert got["RATE_CUT", "Aetna"] == f". Plans of this payer: {MAPLE} and Aetna commercial PPO"
    assert got["RATE_RISE", "Aetna"] == f". Seen at the plans {MAPLE} and Aetna commercial PPO"


def test_a_change_of_before_the_maps_months_is_not_the_one_seen(practice):
    """The map keeps changes of the year before as well. That Humana's plan went to $72.00 in November 2025 is not what an alert of August tells."""
    assert said(practice)["RATE_CUT", "Humana"] == ". Seen at the plan Humana commercial PPO"
    practice.execute("UPDATE imap_moves SET month = '2025-11', day = '2025-11-30' WHERE inside = 1")
    assert said(practice)["RATE_CUT", "Humana"] == ". Plan of this payer: Humana commercial PPO"


def test_the_serverless_site_names_no_plan(practice, monkeypatch):
    monkeypatch.setattr(runtime, "serverless", lambda: True)
    new_plan(practice)
    assert set(said(practice).values()) == {""} and rows(practice, "NEW_PLAN") == []


def test_a_map_that_cannot_be_read_costs_an_alert_its_names_alone(practice, monkeypatch):
    seen = []
    monkeypatch.setattr(runlog, "caught", lambda exc, step, **kw: seen.append((type(exc).__name__, step)))
    practice.execute("ALTER TABLE imap_lists RENAME COLUMN base TO something")
    assert set(said(practice).values()) == {""} and set(seen) == {("OperationalError", "alerts:plans")}


# -------------------------------------------------------------------------------------------------------------------------- plans that are new
def new_plan(conn, name: str = CEDAR, was: str | None = BIRCH, insurer_new: int = 0) -> None:
    ids = {r[1]: r[0] for r in conn.execute("SELECT plan_id, name FROM imap_plans").fetchall()}
    conn.execute("INSERT INTO imap_new_plans VALUES (?, '2026-10', ?, ?, ?)", (ids[name], ids.get(was), 12 if was else None, insurer_new))
    conn.commit()


def test_a_new_plan_is_told_once(practice):
    new_plan(practice)
    said(practice)
    a = one(practice, "NEW_PLAN")
    assert (a["title"], a["severity"], a["payer_group"], a["n_recent"]) == (
        f"New plan: {CEDAR}. Its first payment came in Oct 2026, and 20 patients were on it by the end of Nov 2026. 12 of them were on {BIRCH} before, so it "
        "may be that plan under a new name", "info", "Aetna", 20)
    assert [x for x in alerts.pending_notifications(practice) if x["kind"] == "NEW_PLAN"] == []
    actions.apply_alert_ack(practice, a["alert_id"])
    said(practice)
    assert one(practice, "NEW_PLAN")["status"] == "acknowledged"
    # its card says another plan name one day: it is the plan it was
    practice.execute("UPDATE imap_plans SET name = 'Aetna commercial PPO (ROWAN PPO)' WHERE name = ?", (CEDAR,))
    said(practice)
    assert one(practice, "NEW_PLAN")["status"] == "acknowledged" and "ROWAN" in one(practice, "NEW_PLAN")["title"]
    practice.execute("UPDATE imap_plans SET name = ? WHERE name = 'Aetna commercial PPO (ROWAN PPO)'", (CEDAR,))
    # one build that could not make the table, and the next that could
    practice.execute("DELETE FROM imap_new_plans")
    said(practice)
    assert one(practice, "NEW_PLAN")["status"] == "cleared"
    new_plan(practice)
    said(practice)
    assert one(practice, "NEW_PLAN")["status"] == "acknowledged"


def test_a_new_plan_whose_payments_all_came_after_the_maps_months(practice):
    """In a plan's first month they were "on it by the end of" the month before."""
    new_plan(practice)
    practice.execute("UPDATE imap_new_plans SET first_month = '2026-12'")
    said(practice)
    assert one(practice, "NEW_PLAN")["title"].startswith(f"New plan: {CEDAR}. Its first payment came in Dec 2026, and 20 patients are on it so far. 12 of them")


@pytest.mark.parametrize("insurer_new, words", [(0, "It may be a plan you know under a new name"), (1, "Nothing from Humana is on file before that month")])
def test_what_is_known_of_a_new_plan(practice, insurer_new, words):
    new_plan(practice, "Humana commercial PPO", None, insurer_new)
    said(practice)
    assert one(practice, "NEW_PLAN")["title"].endswith("22 patients were on it by the end of Nov 2026. " + words)


# ---------------------------------------------------------------------------------------------------------------------------- on the pages
def test_the_pages_have_words_for_each_and_a_rise_is_no_work(practice):
    """The Alerts page's card, and the "Payer change" line above the worklist of underpayments: a cut stands there, a rise and a new plan never do."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    new_plan(practice)
    said(practice)
    shown = {r["kind"]: r | {"cents_recent": r["cents_recent"] and 100000} for r in rows(practice)}
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([node, os.path.join(here, "price_alert_page_check.js"), os.path.join(os.path.dirname(here), "remitwatch", "static")],
                       input=json.dumps(list(shown.values())), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    page = json.loads(r.stdout)
    for kind, chip in (("RATE_CUT", "medium | Rate cut |"), ("RATE_RISE", "info | Rate rise |"), ("NEW_PLAN", "info | New plan |")):
        card = page["cards"][kind]
        assert card["words"].startswith(chip) and shown[kind]["title"] in card["words"] and shown[kind]["detail"]["note"] in card["words"]
        assert card["buttons"] == ["Acknowledge"]
    assert page["line"]["RATE_CUT"].startswith("Payer change | Humana cut its usual") and (page["line"]["RATE_RISE"], page["line"]["NEW_PLAN"]) == ("", "")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
