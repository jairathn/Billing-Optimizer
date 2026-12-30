"""
Every dollar, kept and shown (remitwatch/every_dollar_report.py): what a run of the check keeps, week by week, the step of the
server's cycle that can never stop it, the page, Today's line and the alert. Every patient, claim, payer and amount is invented;
each test of the store runs on the server's file store and on the compact in-memory one.
"""
from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess

import pytest

from remitwatch import every_dollar as ed
from remitwatch import every_dollar_report as rep
from remitwatch import selfcheck as sc
from tests import ema_fixtures as F
from tests.test_every_dollar import TODAY, claim, ema, item, ln, remit, send, store  # noqa: F401  (the fixture)

BLUE = "Anthem / BCBS"          # the group the invented payer reads as
NAMES = ("TESTPATIENT", "ALPHA", "BETA")


def refused(store, n, cents=20000, *, code="97", on="2026-05-20", svc="2026-05-04", cpt="99213"):  # noqa: F811
    remit(store, claim(F.claim_id(n), ln(cpt, cents, 0, [("CO", code, cents)], svc=svc), st="4", svc=svc), on=on)


def priced(store, cpt="99213", cents=12000):  # noqa: F811
    """Ten payments of the code, so the payer's usual price of it is known."""
    for n in range(70, 80):
        remit(store, claim(F.claim_id(n), ln(cpt, 20000, cents, [("CO", "45", 20000 - cents)], allowed=cents), svc="2026-02-02"), on="2026-02-20")
        ema(store, n, cpt, svc="2026-02-02", ins_paid=cents, balance=0)


def world(store):  # noqa: F811
    """Two refusals nobody works (one on a code with no usual price), one an item holds, one never answered, and what is paid."""
    priced(store)
    refused(store, 1)
    refused(store, 2, 30000, cpt="17110")
    refused(store, 3)
    item(store, F.claim_id(3), svc="2026-05-04", expected_cents=12000, shortfall_cents=12000)
    send(store, F.claim_id(4), ("99213", 20000), on="2026-01-07")


def run(store, today=TODAY, **kw):  # noqa: F811
    return rep.refresh(store.conn, today=today, **kw)


def rows_of(store):  # noqa: F811
    return store.conn.execute("SELECT COUNT(*), COALESCE(SUM(cents), 0) FROM every_dollar_lines").fetchone()


# ------------------------------------------------------------------------------------------------------------- 1. kept
def test_a_run_keeps_its_figures_its_lines_and_the_week(store):  # noqa: F811
    world(store)
    got = run(store, run_id="run-1")
    a = ed.account(store.conn, TODAY)
    assert rep.saved(store.conn) == json.loads(json.dumps(got)) and got["off"] == {} and got["run_id"] == "run-1"
    gap = [g for g in a["gap"] if g["deadline"] in rep.OPEN_DEADLINES]
    assert got["nobody"] == [sum(g[k] for g in gap) for k in ("n", "cents", "value_cents", "unsized_n", "unsized_cents")] and got["nobody"][0] == 3
    assert got["listed"][:3] == [1, 20000, 12000]
    assert tuple(rows_of(store)) == (len(a["gap_lines"]), sum(g["cents"] for g in a["gap_lines"]))
    [w] = rep.weeks(store.conn)
    assert w["week"] == "2026-W27" and w["nobody"] == got["nobody"] and sum(v[2] for v in w["payers"].values()) == got["nobody"][2]
    # a second run of the week takes the first one's place; the next week is a row of its own, and only so many are kept
    refused(store, 5)
    again = run(store, today="2026-07-02")
    assert again["nobody"][0] == 4 and [x["nobody"][0] for x in rep.weeks(store.conn)] == [4] and rows_of(store)[0] == len(a["gap_lines"]) + 1
    run(store, today="2026-07-07")
    assert [x["week"] for x in rep.weeks(store.conn)] == ["2026-W27", "2026-W28"]
    store.conn.executemany("INSERT INTO every_dollar_weeks (week, today, at, figures) VALUES (?, '2020-01-01', 'x', '{}')",
                           [(f"20{y}-W{w:02d}",) for y in (18, 19, 20) for w in range(1, 53)])
    run(store, today="2026-07-07")
    kept = [r[0] for r in store.conn.execute("SELECT week FROM every_dollar_weeks ORDER BY week")]
    assert len(kept) == rep.WEEKS_KEPT and kept[-2:] == ["2026-W27", "2026-W28"]


@pytest.mark.parametrize("why", ["error", "too long"])
def test_a_run_that_does_not_finish_keeps_the_last_figures_and_the_page_says_so(store, monkeypatch, why):  # noqa: F811
    world(store)
    before = run(store)
    n = tuple(rows_of(store))
    real = ed.account
    if why == "error":
        def broken(conn, today, tick=None):
            raise ValueError("an invented value nobody may read in a log")
        monkeypatch.setattr(ed, "account", broken)
    else:       # the pass asks its budget as it goes (every_dollar.account calls tick every few thousand bills)
        monkeypatch.setattr(ed, "account", lambda conn, today, tick: (tick(), real(conn, today))[1])
    with pytest.raises(ValueError if why == "error" else rep.TimeUp):
        run(store, today="2026-07-01", budget=600 if why == "error" else -1)
    assert rep.saved(store.conn) == json.loads(json.dumps(before)) and tuple(rows_of(store)) == n
    [note] = rep.page(store.conn, "2026-07-01")["notes"]
    assert "Jul 1, 2026" in note and ("too long" in note) == (why != "error") and "the run before it" in note and "invented value" not in note
    monkeypatch.setattr(ed, "account", real)
    run(store, today="2026-07-01")
    assert rep.page(store.conn, "2026-07-01")["notes"] == []


def test_the_pass_asks_its_budget_as_it_goes(store):  # noqa: F811
    for n in range(1, 4):
        refused(store, n)
    asked = []
    ed.account(store.conn, TODAY, tick=lambda: asked.append(1))
    assert asked == []                          # (three bills: far under the first time it asks)
    import inspect
    assert "% 5000 == 0" in inspect.getsource(ed._Pass.stream)


def test_when_the_check_is_due(store):  # noqa: F811
    refused(store, 1)
    assert rep.due(store.conn, TODAY, False)
    run(store)
    assert not rep.due(store.conn, TODAY, False) and rep.due(store.conn, TODAY, True) and rep.due(store.conn, "2026-07-01", False)
    got = rep.saved(store.conn)
    sc.meta_set(store.conn, rep.META, dict(got, version="0"))
    assert rep.due(store.conn, TODAY, False)    # a release that counts otherwise


def test_a_run_that_fails_while_it_saves_leaves_the_last_ones_services_and_week(store, monkeypatch):  # noqa: F811
    refused(store, 1)
    run(store)

    def kept():
        return (store.conn.execute("SELECT bill, cents FROM every_dollar_lines ORDER BY bill").fetchall(), rep.weeks(store.conn), rep.saved(store.conn))
    before = kept()
    refused(store, 2)

    def broken(*a, **k):
        raise ValueError("invented")
    monkeypatch.setattr(rep, "_listed_right", broken)       # (asked for once the services are written)
    with pytest.raises(ValueError):
        rep.refresh(store.conn, today=TODAY)
    assert kept() == before and len(before[0]) == 1


def test_a_check_that_failed_waits_for_the_next_analysis_or_the_next_day(store, monkeypatch):  # noqa: F811
    """A cycle runs many times a day. A check that cannot finish would take its whole time budget in every one of them."""
    refused(store, 1)

    def broken(*a, **k):
        raise ValueError("invented")
    monkeypatch.setattr(ed, "account", broken)
    with pytest.raises(ValueError):
        rep.refresh(store.conn, today=TODAY)
    assert not rep.due(store.conn, TODAY, False)
    assert rep.due(store.conn, TODAY, True) and rep.due(store.conn, "2026-07-01", False)
    monkeypatch.setattr(ed, "VERSION", "9")
    assert rep.due(store.conn, TODAY, False)    # a release that counts otherwise may finish


def test_nothing_that_is_kept_for_the_pages_names_a_claim_or_a_patient(store):  # noqa: F811
    world(store)
    got = run(store)
    kept = json.dumps([got, rep.for_log(got), rep.page(store.conn, TODAY), rep.weeks(store.conn), rep.home_line(store.conn, TODAY),
                       rep.alert_candidates(store.conn)])
    for word in (*NAMES, *(F.bill_id(n) for n in range(1, 6))):
        assert word not in kept, word
    assert store.conn.execute("SELECT COUNT(*) FROM every_dollar_lines WHERE bill = ?", (F.bill_id(1),)).fetchone()[0] == 1


# --------------------------------------------------------------------------------------------------------- 2. the page
def test_the_page_puts_every_part_under_who_has_it(store):  # noqa: F811
    world(store)
    run(store)
    p = rep.page(store.conn, TODAY)
    a = ed.account(store.conn, TODAY)
    assert p["ready"] and p["closes"] and p["lead"][0].startswith("13 services on your remittances, $2,700.00 billed, and 1 service billed that no")
    assert "Every account closes to the cent" in p["lead"][1]
    # each part is whole: what holds it, what explains it and what nobody works add up to all of it
    for part in p["parts"]:
        whole = [sum(part[k][i] for k in ("listed", "decided", "explained", "past", "unchecked", "nobody")) for i in (0, 1)]
        want = [sum(v[i] for src in (a["open"], a["proved"]) for (q, _w), v in src.items() if q == part["part"])
                + sum(g[k] for g in a["gap"] if g["part"] == part["part"]) for i, k in enumerate(("n", "cents"))]
        assert whole == want, part["part"]
    assert not any(x["part"] == "center" for x in p["parts"])
    # and the places of the charges are the charges
    assert sum(x["cents"] for x in p["where"]) == a["charges"]["services"][1]
    assert p["nobody_words"] == "$240.00 on 2 services, and 1 service with no usual price on file ($300.00 charged)"
    [no] = [r for r in p["rows"] if r["reason"] == "CO-97" and r["figure"][2]]
    assert no["payer_group"] == BLUE and no["label"] == "Refused or cut by the payer" and no["reason_words"] and no["deadline_words"] == "Still inside a deadline"
    assert sum(r["figure"][0] for r in p["rows"]) == rows_of(store)[0]
    all_ = p["shares"][-1]
    assert (all_["part"], all_["held_cents"], all_["nobody_cents"], all_["pct"]) == ("all", 12000, 24000, 33)


def test_the_surgery_centers_claims_and_what_only_has_to_be_posted_are_said_apart(store):  # noqa: F811
    """The surgery center's own claims are another business's: their money is a row and a total of their own, never in what
    the practice's people are said not to work. A payment nobody posted is work, and is paid already: the figure says so."""
    priced(store)
    refused(store, 1)
    remit(store, claim(F.claim_id(2, facility=True), ln("17110", 90000, 0, [("CO", "97", 90000)], svc="2026-05-04"), st="4", svc="2026-05-04"), on="2026-05-20")
    got = run(store)
    assert got["nobody"][:3] == [1, 20000, 12000] and got["center"][:2] == [1, 90000] and got["to_post"][0] == 0
    p = rep.page(store.conn, TODAY)
    assert [x["part"] for x in p["parts"]] == ["refused", "center"] and p["parts"][1]["nobody"][1] == 90000 and p["parts"][0]["nobody"][1] == 20000
    assert [r["facility"] for r in p["rows"]] == [False, True] and rep.weeks(store.conn)[-1]["payers"] == {BLUE: [1, 20000, 12000, 0, 0]}
    assert p["shares"][-1]["nobody_cents"] == 12000
    remit(store, claim(F.claim_id(3), ln(paid=8000, adj=[("CO", "45", 12000)], svc="2026-03-02"), svc="2026-03-02"), on="2026-03-20")
    ema(store, 3, svc="2026-03-02", as_of="2026-06-28")
    got = run(store)
    assert got["to_post"][:3] == [1, 8000, 8000] and rep.nobody_words(got) == ("$200.00 on 2 services ($80.00 of it is paid already and has to be posted in "
                                                                              "EMA)")


def test_the_services_behind_a_row_name_the_claim_only_where_the_site_shows_names(store):  # noqa: F811
    world(store)
    run(store)
    [row] = [r for r in rep.page(store.conn, TODAY)["rows"] if r["reason"] == "CO-97" and r["figure"][2]]
    ask = dict(part=row["part"], payer=row["payer_group"], reason=row["reason"], deadline=row["deadline"], facility=row["facility"])
    quiet = rep.lines(store.conn, **ask)
    assert quiet["n"] == row["figure"][0] == 2 and quiet["what_to_do"] and F.bill_id(1) not in json.dumps(quiet) and "2026-05-04" not in json.dumps(quiet)
    named = rep.lines(store.conn, **ask, show_phi=True)
    assert [x["claim_id"] for x in named["items"]] == [None if x is None else x for x in (F.bill_id(1), F.bill_id(2))][:2]
    assert all(x["opens"] and x["service_date"] == "2026-05-04" for x in named["items"])
    one = rep.lines(store.conn, **ask, per=1, page=1, show_phi=True)
    assert one["n"] == 2 and [x["claim_id"] for x in one["items"]] == [F.bill_id(2)]
    # a claim no remittance answers opens only where EMA's exports name it: its page is made from them
    [silent] = [r for r in rep.page(store.conn, TODAY)["rows"] if r["part"] == "no_answer"]
    ask = dict(part="no_answer", payer=silent["payer_group"], reason=silent["reason"], deadline=silent["deadline"], facility=False, show_phi=True)
    assert [x["opens"] for x in rep.lines(store.conn, **ask)["items"]] == [False]
    store.conn.execute("INSERT INTO ema_rows (claim_id, family) VALUES (?, 'claims')", (F.claim_id(4),))
    assert [x["opens"] for x in rep.lines(store.conn, **ask)["items"]] == [True]


def test_every_kind_of_row_says_what_a_person_has_to_do():
    """In words, for each kind of money, and by the reason where the reason names another step. Past every deadline one step is
    left, but for money the payer paid already."""
    for part in ed.OPEN_PARTS:
        said = rep.what_to_do(part, "CO-97", "inside")
        assert said.endswith(".") and len(said) > 30 and "\u2014" not in said, part
        assert (rep.what_to_do(part, "CO-97", "past") == rep.TOO_LATE) == (part != "paid_not_posted"), part
    assert "took its payment back and paid less" in rep.what_to_do("lowered", "CO-59") and "ask for a reopening" in rep.what_to_do("lowered", "CO-59")
    assert "out of a later check" in rep.what_to_do("taken_back", "PLB") and rep.what_to_do("taken_back", "reversal") == rep.WHAT_TO_DO["taken_back"]
    assert "limit" in rep.what_to_do("put_on_patient", "PR-119")
    # a question is a question whatever group the payer filed it under
    for code, words in (("22", "another insurer pays first"), ("227", "Call the patient"), ("19", "work injury"), ("20", "liability"), ("21", "car accident"),
                        ("32", "eligible dependent")):
        assert words in rep.what_to_do("refused", f"CO-{code}", "inside") and rep.what_to_do("refused", f"PR-{code}") == rep.what_to_do("refused", f"CO-{code}")
    assert "paid this before" in rep.what_to_do("refused", "CO-B13", "inside") and "corrected claim" in rep.what_to_do("refused", "CO-181", "inside")
    assert "No claim file" in rep.what_to_do("no_answer", "nothing judged it: billed in EMA, no claim file", "unknown")
    assert rep.what_to_do("no_answer", "nothing judged it: sent, no answer") == rep.WHAT_TO_DO["no_answer"] == rep.what_to_do("no_answer", None)
    assert "second one never answered" in rep.what_to_do("share_unasked", "sent on by the first insurer, no answer")
    # each step named for a reason is for a reason the check gives (one of its own, or a payer's code)
    import inspect
    from remitwatch import codes
    text = inspect.getsource(ed)
    for part, reason in rep.WHAT_TO_DO_FOR:
        assert part in ed.OPEN_PARTS and (reason in codes.CARC or f'"{reason}"' in text or reason in ed.SAID_WORDS.values()), (part, reason)
    for reason in rep.REASON_WORDS:
        assert f'"{reason}"' in text and rep.reason_words(reason) == rep.REASON_WORDS[reason]


def test_a_rows_services_come_as_a_list_a_biller_works_from(store):  # noqa: F811
    world(store)
    run(store)
    [row] = [r for r in rep.page(store.conn, TODAY)["rows"] if r["reason"] == "CO-97" and r["figure"][2]]
    ask = dict(part=row["part"], payer=row["payer_group"], reason=row["reason"], deadline=row["deadline"], facility=row["facility"])
    quiet = list(csv.DictReader(io.StringIO(rep.lines_csv(store.conn, **ask))))
    assert len(quiet) == 2 and "Claim" not in quiet[0] and {r["Service"] for r in quiet} == {"2026-05"}
    named = list(csv.DictReader(io.StringIO(rep.lines_csv(store.conn, **ask, show_phi=True))))
    assert [r["Claim"] for r in named] == [F.bill_id(1), F.bill_id(2)] and {r["Service"] for r in named} == {"2026-05-04"}
    assert [(r["Worth"], r["Billed"]) for r in named] == [("120.00", "200.00"), ("", "300.00")] and all(r["What to do"] == row["what_to_do"] for r in named)
    assert sum(round(float(r["Billed"]) * 100) for r in named) == row["figure"][1] and named[0]["Reason"].startswith("CO-97: ")
    # every service is on it, however many there are, and a name that a spreadsheet would run as a formula is text
    store.conn.executemany("""INSERT INTO every_dollar_lines (line_no, part, payer_group, reason, deadline, facility, bill, svc, code, cents)
                              VALUES (?, 'paid_not_posted', '=PAYER', 'whole', 'none', 0, ?, '2026-05-04', '99213', 101)""",
                           [(1000 + i, F.bill_id(i)) for i in range(501)])
    text = rep.lines_csv(store.conn, part="paid_not_posted", payer="=PAYER", reason="whole", deadline="none", facility=False, show_phi=True)
    many = list(csv.DictReader(io.StringIO(text)))
    assert len({r["Claim"] for r in many}) == len(many) == 501 and many[0]["Payer"] == "'=PAYER" and many[0]["Worth"] == ""
    assert many[0]["Reason"] == "whole: none of the payment is posted"
    # (the list is read away from the page: a service with no last day says so, never an empty cell)
    assert {r["Last day"] for r in many} == {"No deadline: post it"} and {r["Last day"] for r in named} == {"2028-05-20"}
    assert list(csv.DictReader(io.StringIO(rep.lines_csv(store.conn, **dict(ask, reason="CO-1"))))) == []


def test_how_right_the_worklist_is_comes_from_the_newest_audit(store):  # noqa: F811
    world(store)
    fid = item(store, F.claim_id(2), "17110", svc="2026-05-04", expected_cents=9000, shortfall_cents=9000)
    assert run(store)["listed_right"] == {} and rep.page(store.conn, TODAY)["listed_right"] == {"audit": None, "rows": []}
    for aid, at, on in (("old", "2026-06-01T00:00:00+00:00", "2026-06-01"), ("new", "2026-06-28T00:00:00+00:00", "2026-06-28")):
        store.conn.execute("INSERT INTO selfcheck_audits (audit_id, at, today, why, summary) VALUES (?, ?, ?, 'week', '{}')", (aid, at, on))
    [other] = [x for x, in store.conn.execute("SELECT finding_id FROM findings WHERE finding_id != ? AND work_state = 'work_now'", (fid,))]
    # the newest audit doubts one item. It names the other for money no item covers, and only an older audit doubted that one
    store.conn.executemany("INSERT INTO selfcheck_audit_items (audit_id, list, key, finding_id, cents) VALUES (?, ?, ?, ?, 9000)",
                           [("new", "wasted", fid, fid), ("new", "gap", other, other), ("old", "wasted", other, other)])
    run(store)
    [r] = rep.page(store.conn, TODAY)["listed_right"]["rows"]
    assert (r["label"], r["n"], r["cents"], r["doubt_n"], r["doubt_cents"], r["pct"]) == ("Denials", 2, 21000, 1, 9000, 57)


def test_before_a_first_run_and_on_the_other_host_the_page_says_where_the_check_runs(store, monkeypatch):  # noqa: F811
    assert rep.page(store.conn, TODAY) == {"ready": False, "text": "This check has not run yet. It runs by itself after the next analysis."}
    assert rep.home_line(store.conn, TODAY) is None and rep.alert_candidates(store.conn) == [] and rep.weeks(store.conn) == []
    assert rep.lines(store.conn, part="refused", payer=BLUE, reason="CO-97", deadline="inside", facility=False)["n"] == 0
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    assert "runs on the server" in rep.page(store.conn, TODAY)["text"]


# ------------------------------------------------------------------------------------------- 3. Today's line, the alert
def test_todays_line(store):  # noqa: F811
    priced(store)
    run(store)
    assert rep.home_line(store.conn, TODAY)["text"] == "Every dollar checked Jun 30, 2026. Each one has its place, and none is left that nobody is working."
    refused(store, 1)
    run(store)
    assert rep.home_line(store.conn, TODAY)["text"] == "Every dollar checked Jun 30, 2026. Nobody is working $120.00 on 1 service. See it."
    # each figure is a sentence of its own: services at the usual price, those with none, and what only has to be posted
    kept = rep.saved(store.conn)
    says = lambda nobody, post: (sc.meta_set(store.conn, rep.META, dict(kept, nobody=nobody, to_post=post)),       # noqa: E731
                                 rep.home_line(store.conn, TODAY)["text"].replace("Every dollar checked Jun 30, 2026. ", ""))[1]
    assert says([1356, 7483569, 3619608, 250, 2660963], [270, 716243, 716243, 0, 0]) == (
        "Nobody is working $36,196.08 on 1,106 services. 250 more services have no usual price on file ($26,609.63 charged). $7,162.43 of it is paid already "
        "and has to be posted in EMA. See it.")
    assert says([3, 90000, 24000, 1, 30000], [0, 0, 0, 0, 0]) == ("Nobody is working $240.00 on 2 services. 1 more service has no usual price on file ($300.00 "
                                                                  "charged). See it.")
    assert says([2, 60000, 0, 2, 60000], [0, 0, 0, 0, 0]) == "Nobody is working 2 services with no usual price on file ($600.00 charged). See it."
    assert says([1, 9000, 8000, 0, 0], [1, 8000, 8000, 0, 0]) == "Nobody is working $80.00 on 1 service. It is paid already and has to be posted in EMA. See it."
    sc.meta_set(store.conn, rep.META, kept)
    assert rep.home_line(store.conn, "2026-07-04")["text"].endswith("These figures are 4 days old.")
    sc.meta_set(store.conn, rep.META, dict(rep.saved(store.conn), off={"payments": -1500}))
    got = rep.home_line(store.conn, TODAY)
    assert "Not all of it adds up (the payments against their places: -$15.00)" in got["text"] and got["closes"] is False


def alerts(store):  # noqa: F811
    return [dict(zip(("status", "title", "detail", "cents"), r)) for r in store.conn.execute(
        "SELECT status, title, detail, cents_recent FROM alerts WHERE kind = 'EVERY_DOLLAR' ORDER BY title")]


def test_the_alert_rises_when_the_money_nobody_works_grew_and_clears_when_it_is_worked(store):  # noqa: F811
    from remitwatch.alerts import run_alerts
    priced(store)
    refused(store, 1)
    run(store, today="2026-06-23")
    run_alerts(store.conn, today="2026-06-23")
    assert alerts(store) == []                                  # nothing to compare with yet
    for n in range(2, 6):
        refused(store, n)
    run(store)
    run_alerts(store.conn, today=TODAY)
    assert alerts(store) == []                                  # $480 more: under what is said to have grown
    refused(store, 6)
    run(store)
    run_alerts(store.conn, today=TODAY)
    [a] = alerts(store)
    assert a["status"] != "cleared" and a["cents"] == 60000 and "grew by $600.00 since the week before: now $720.00 on 6 services" in a["title"]
    assert f"{BLUE}: $600.00 more, on 5 more services" in a["detail"] and "other rules" not in a["detail"]
    assert not any(w in a["title"] + a["detail"] for w in (*NAMES, F.bill_id(6)))
    for n in range(1, 7):
        item(store, F.claim_id(n), svc="2026-05-04")
    run(store)
    run_alerts(store.conn, today=TODAY)
    assert [x["status"] for x in alerts(store)] == ["cleared"]


def test_a_growth_after_a_release_says_the_rules_changed(store):  # noqa: F811
    priced(store)
    run(store, today="2026-06-23")
    fig = json.loads(store.conn.execute("SELECT figures FROM every_dollar_weeks").fetchone()[0])
    store.conn.execute("UPDATE every_dollar_weeks SET figures = ?", (json.dumps(dict(fig, rules="before")),))
    for n in range(1, 7):
        refused(store, n)
    run(store)
    [a] = rep.alert_candidates(store.conn)
    assert "counts by other rules than the week before" in a["detail"]["note"]
    assert [w["rules_changed"] for w in rep.page(store.conn, TODAY)["weeks"]] == [False, True]


def test_an_account_that_does_not_close_is_an_alert_with_its_amount(store):  # noqa: F811
    from remitwatch.alerts import run_alerts
    refused(store, 1)
    run(store)
    sc.meta_set(store.conn, rep.META, dict(rep.saved(store.conn), off={"charges": 2500, "payments": -1500}))
    run_alerts(store.conn, today=TODAY)
    [a] = alerts(store)
    assert a["cents"] == 4000 and "the charges on file: $25.00; the payments against their places: -$15.00" in a["title"]
    assert "does not add up" in rep.page(store.conn, TODAY)["lead"][1] and not rep.page(store.conn, TODAY)["closes"]
    run(store)
    run_alerts(store.conn, today=TODAY)
    assert [x["status"] for x in alerts(store)] == ["cleared"]


# --------------------------------------------------------------------------------------------- 4. the server's cycle
@pytest.fixture
def cycle(tmp_path, monkeypatch):
    """A server's cycle over an invented store, no feed and no mail."""
    from remitwatch import detect, pipeline, x12_837
    from remitwatch import ema_reports as er
    from remitwatch.store import Store
    db = str(tmp_path / "s.sqlite")
    s = Store(db)
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    x12_837.ensure_schema(s.conn)
    priced(s)
    refused(s, 1)
    s.close()

    def go(**kw):
        return pipeline.run_cycle(db, sync=False, email=False, report=False, log=lambda *a: None, **kw)
    go.db = db
    return go


def read(db, sql):
    import sqlite3
    c = sqlite3.connect(db)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def test_the_cycle_runs_the_check_after_each_analysis_and_once_a_day(cycle, monkeypatch):
    from remitwatch import missing_remits
    ran = []
    real = ed.account
    monkeypatch.setattr(ed, "account", lambda conn, today, tick=None: (ran.append(1), real(conn, today, tick=tick))[1])
    out = cycle()
    assert "detect" in out and out["every_dollar"]["closes"] is True and out["every_dollar"]["services"] == 11 and len(ran) == 1
    assert read(cycle.db, f"SELECT COUNT(*) FROM meta WHERE key IN ('{rep.META}', '{missing_remits.META}')") == [(2,)]
    assert read(cycle.db, "SELECT COUNT(*) FROM every_dollar_weeks") == [(1,)]
    again = cycle()
    assert "detect" not in again and "every_dollar" not in again and len(ran) == 1      # nothing new, the same day
    # the run's manifest holds the totals, and its log no claim
    logs = json.dumps(read(cycle.db, "SELECT * FROM run_log"), default=str)
    assert F.bill_id(1) not in logs and not any(n in logs for n in NAMES)


@pytest.mark.parametrize("alone, counted", [("weekends", {"weekends": 1}), ("claim_files", {"claim_file_days": 1, "claims_in_no_file": 20}),
                                            ("claim_times", {"claims_in_no_file": 300})])
def test_the_cycles_log_counts_what_never_came_also_one_kind_alone(cycle, monkeypatch, alone, counted):
    from remitwatch import missing_remits
    one = {"weekends": {"since": "2025-09-06", "to": None, "had": [], "share": 1.0, "missing": 9}, "claim_files": {"day": "2025-09-05", "claims": 20, "held": 0},
           "claim_times": {"since": "2025-08-04", "to": None, "claims": 300, "share": 0.25}}[alone]
    never = {"payers": [], "empty": [], "weekends": [], "claim_files": [], "claim_times": [], "moved": [], alone: [one]}
    monkeypatch.setattr(missing_remits, "find", lambda *a, **k: {"version": missing_remits.VERSION, "as_of": "2025-10-10", **never})
    assert cycle()["missing_remits"] == {"payers": 0, "claims": 0, "days": 0, "weekends": 0, "claim_file_days": 0, "claims_in_no_file": 0, **counted}


def test_a_check_that_fails_never_stops_the_cycle(cycle, monkeypatch):
    from remitwatch import missing_remits

    def broken(*a, **k):
        raise ValueError(f"cannot read {NAMES[0]} {NAMES[1]}, {F.claim_id(1)}")     # a message that names a patient and a claim
    monkeypatch.setattr(ed, "account", broken)
    monkeypatch.setattr(missing_remits, "find", broken)
    out = cycle()
    assert out["every_dollar"] == {"error": "ValueError"} and out["missing_remits"] == {"error": "ValueError"}
    assert "alerts" in out and "finished" in out and "error" not in out
    assert read(cycle.db, f"SELECT COUNT(*) FROM meta WHERE key = '{rep.META_FAILED}'") == [(1,)]
    logs = json.dumps(read(cycle.db, "SELECT * FROM run_log"), default=str)
    assert "ValueError" in logs and F.bill_id(1) not in logs and NAMES[0] not in logs


def test_a_cycle_under_pressure_puts_the_check_off_with_the_self_audit(cycle, monkeypatch):
    real = sc.plan_next
    monkeypatch.setattr(sc, "plan_next", lambda *a, **k: dict(real(*a, **k), skip=["audit"]))
    out = cycle()
    assert "detect" in out and "every_dollar" not in out


# ------------------------------------------------------------------------------------------------------ 5. the routes
@pytest.fixture
def site(tmp_path, monkeypatch):
    import datetime as dt

    from fastapi.testclient import TestClient

    from remitwatch import actions, api, detect, runtime, x12_837
    from remitwatch import ema_reports as er
    from remitwatch.store import Store
    path = str(tmp_path / "s.sqlite")
    s = Store(path)
    for ensure in (er.ensure_schema, detect.ensure_schema, x12_837.ensure_schema, sc.ensure_tables, actions.ensure_fax_tables):
        ensure(s.conn)
    world(s)
    run(s)
    s.close()
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(TODAY + "T17:00:00+00:00"))
    monkeypatch.setattr(api, "DB_PATH", path)
    monkeypatch.setattr(api, "SHOW_PHI", False)
    return TestClient(api.app)


def test_the_routes_show_the_page_its_rows_and_todays_line(site, monkeypatch):
    from remitwatch import api

    def never(*a, **k):
        raise AssertionError("a page ran the check itself")
    monkeypatch.setattr(ed, "account", never)
    page = site.get("/api/results/every-dollar")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    p = page.json()
    [row] = [r for r in p["rows"] if r["reason"] == "CO-97" and r["figure"][2]]
    ask = dict(part=row["part"], payer=row["payer_group"], reason=row["reason"], deadline=row["deadline"], facility=row["facility"])
    got = site.get("/api/results/every-dollar/lines", params=ask).json()
    assert got["n"] == 2 and F.bill_id(1) not in json.dumps(got)
    monkeypatch.setattr(api, "SHOW_PHI", True)
    assert {x["claim_id"] for x in site.get("/api/results/every-dollar/lines", params=ask).json()["items"]} == {F.bill_id(1), F.bill_id(2)}
    assert site.get("/api/results/every-dollar/lines", params=dict(ask, part="x'; DROP")).status_code == 422
    sheet = site.get("/api/results/every-dollar/lines.csv", params=ask)
    assert sheet.headers["content-type"].startswith("text/csv") and sheet.headers["cache-control"] == "no-store" and F.bill_id(1) in sheet.text
    assert 'filename="nobody-is-working-refused.csv"' in sheet.headers["content-disposition"]
    assert site.get("/api/results/every-dollar/lines.csv", params=dict(ask, part="x'; DROP")).status_code == 422
    monkeypatch.setattr(api, "SHOW_PHI", False)
    assert F.bill_id(1) not in site.get("/api/results/every-dollar/lines.csv", params=ask).text
    assert site.get("/api/brief").json()["every_dollar"]["text"].startswith("Every dollar checked Jun 30, 2026. Nobody is working $240.00 on 2 services. 1 more")


def test_a_line_that_cannot_be_read_is_left_out_of_today(site, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("invented")
    monkeypatch.setattr(rep, "home_line", broken)
    b = site.get("/api/brief")
    assert b.status_code == 200 and b.json()["every_dollar"] is None


# ------------------------------------------------------------------------------------------------------- 6. the pages
PAGE_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2], data = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const read = f => fs.readFileSync(path.join(dir, f), 'utf8');
const html = read('index.html');
const grab = re => { const m = html.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(grab).join('\n');
const ctx = { console, state: {}, $: () => null, document: { querySelector: () => null, getElementById: () => null }, api: async () => ({}) };
vm.createContext(ctx);
for (const src of [helpers, read('today.js'), read('results.js'), read('every.js')]) vm.runInContext(src, ctx);
const out = { loaded: html.includes('/static/every.js') };
out.page = ctx.edHtml(data.page);
out.none = ctx.edHtml(data.none);
out.missing = ctx.edHtml(null);
out.lines = ctx.edLinesHtml(data.lines);
out.quiet = ctx.edLinesHtml(data.quiet);
out.today = ctx.tdEveryHtml({ every_dollar: data.home });
out.today_none = ctx.tdEveryHtml({ every_dollar: null });
vm.runInContext(read('features.js'), ctx);
out.alert = ctx.alertCard(data.alert);
console.log(JSON.stringify(out));
"""


def drawn(tmp_path, data) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    (tmp_path / "check.js").write_text(PAGE_JS)
    (tmp_path / "data.json").write_text(json.dumps(data))
    static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static")
    r = subprocess.run([node, str(tmp_path / "check.js"), static, str(tmp_path / "data.json")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_the_panel_the_rows_and_todays_line_are_drawn(store, tmp_path):  # noqa: F811
    world(store)
    run(store, today="2026-06-23")
    run(store)
    p = rep.page(store.conn, TODAY)
    row = next(r for r in p["rows"] if r["reason"] == "CO-97" and r["figure"][2])
    ask = dict(part=row["part"], payer=row["payer_group"], reason=row["reason"], deadline=row["deadline"], facility=row["facility"])
    p["rows"][0]["payer_group"] = "<img src=x>"
    got = drawn(tmp_path, {"page": p, "none": {"ready": False, "text": "This check has not run yet."}, "home": rep.home_line(store.conn, TODAY),
                           "lines": rep.lines(store.conn, **ask, show_phi=True), "quiet": rep.lines(store.conn, **ask),
                           "alert": dict(kind="EVERY_DOLLAR", family="every_dollar", status="new", severity="medium", alert_id="a1", title="Money grew",
                                         first_seen="2026-06-30", last_seen="2026-06-30", detail={"note": "Where: one payer."})})
    page = got["page"]
    assert got["loaded"] and 'id="rs-every"' in page and "Every dollar on your remittances" in page and "Every account closes to the cent" in page
    assert "$240.00 on 2 services" in page and "Nobody is working it" in page and "On the worklist" in page and "Week of" in page
    assert "<img" not in page and "&lt;img" in page and page.count('class="linkish ed-row"') == len(p["rows"])
    assert page.count("ed-do") == len(p["rows"]) and rep.WHAT_TO_DO["refused"].replace("'", "&#39;") in page
    assert page.count("lines.csv?part=") == len(p["rows"]) and "payer=%3Cimg" in page
    assert "This check has not run yet." in got["none"] and "could not be read" in got["missing"]
    assert got["lines"].count("ed-claim") == 2 and F.bill_id(1) in got["lines"] and "ed-claim" not in got["quiet"] and "May 2026" in got["quiet"]
    assert 'data-every-go="1"' in got["today"] and "Every dollar checked" in got["today"] and got["today_none"] == ""
    assert "Every dollar</span>" in got["alert"] and "Where: one payer." in got["alert"] and "See it in Results" in got["alert"]
    assert "See the lines" not in got["alert"]          # (its services are Results' own, never a pattern of payments)
    for text in (page, got["lines"], got["today"]):
        assert "undefined" not in text and "NaN" not in text and "\u2014" not in text
