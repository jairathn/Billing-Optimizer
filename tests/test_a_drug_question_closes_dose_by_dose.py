"""The question on a drug billed at a token charge stands for many claims, each with its own last day (28 Dec 2026: one dose had three days
left, and the question was dated by its last claim, ten months on, so no list of what closes this week named it). Every view of what closes soon
counts it claim by claim, as it counts a payer's routine lower rate: in the list of the week a dose closes, with that dose's money alone, on the
owner's own line and never among the billers' work. A dose whose day passes was never said to be money owed, so nothing counts it as lost.

Invented data only."""
from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess

import pytest

from remitwatch import api_chat, ask_items, detect, states, story, token_drug
from tests.test_837_sends import _remits
from tests.test_a_dose_sent_again_at_its_price import again
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    CLAIMS, KINDS, KYM, PRICE, SIGNAL, TODAY, TOKEN, _no_step_fails_quietly, _read, answer, bought, clock, clp, ev, line, of, patient, pcn, run, world)
from tests.test_owner_work import hosts

HERE = os.path.dirname(os.path.abspath(__file__))
DOSE = 1_199_920                             # what one dose at its price brings, less the 80 cents its claim was paid
FIRST, LAST = "2027-03-20", "2027-09-28"     # the last days of the two doses that can still be corrected
LIST = {"category": CLAIMS + ",owner", "live": 1, "state": "todo", "status": "all", "owner_last": 1, "limit": 500}


def _pages(tmp_path, monkeypatch, day: str):
    """The site on both hosts, on `day`, from an analysis of TODAY: (host, client, the question's id)."""
    s = world(tmp_path)
    _read(s)
    fid = of(run(s, today=TODAY))["finding_id"]
    s.close()
    clock(monkeypatch, day)
    for host, c in hosts(monkeypatch, str(tmp_path / "s.sqlite"), tmp_path):
        yield host, c, fid


def _listed(c, fid: str, **more) -> tuple[list, dict]:
    got = c.get("/api/findings", params=dict(LIST, **more)).json()
    return [r for r in got["items"] if r["finding_id"] == fid], got


@pytest.mark.parametrize("kind", KINDS)
def test_the_item_holds_each_doses_day_and_money(tmp_path, kind):
    s = world(tmp_path, kind)
    f = of(run(s, today=TODAY))
    assert ev(f)["deadlines"] == [[FIRST, 1, DOSE], [LAST, 1, DOSE]]
    assert [(d, n, c) for fid, _g, _c, d, n, c in detect.pattern_windows(s.conn, today=TODAY) if fid == f["finding_id"]] == [(FIRST, 1, DOSE), (LAST, 1, DOSE)]
    # the row keeps the last of them: the question stays open until then
    assert f["appeal_deadline"] == LAST


def test_the_week_a_dose_closes_the_question_is_in_the_weeks_list_with_that_doses_money(tmp_path, monkeypatch):
    for host, c, fid in _pages(tmp_path, monkeypatch, "2027-03-16"):
        for span in ("week", "month"):
            mine, got = _listed(c, fid, deadline=span)
            assert len(mine) == 1, (host, span)
            assert (mine[0]["window_cents"], mine[0]["next_deadline"], mine[0]["window_lines"]) == (DOSE, FIRST, 1), (host, span, mine[0])
            assert got["owner_work"] == {"n": 1, "cents": DOSE}, (host, span, got["owner_work"])
            # never among the billers' work
            assert got["work"]["n"] == got["total"] - 1 and got["work"]["cents"] == got["shortfall_cents"] - DOSE, (host, span, got["work"])
        mine, got = _listed(c, fid)
        assert mine[0]["shortfall_cents"] == 2 * DOSE and got["owner_work"]["cents"] == 2 * DOSE, host
        mine, _got = _listed(c, fid, deadline="valid")
        assert mine[0]["window_cents"] == 2 * DOSE and mine[0]["window_lines"] == 2, (host, mine[0])


@pytest.mark.parametrize("day, spans", [("2027-02-10", {"valid"}), ("2027-03-01", {"month", "valid"}), ("2027-03-20", {"week", "month", "valid"}),
                                        ("2027-03-21", {"valid"}), ("2027-09-23", {"week", "month", "valid"})])
def test_it_is_in_a_span_only_while_one_of_its_doses_is(tmp_path, monkeypatch, day, spans):
    """From an analysis of December: no newer one is needed for a dose's day to come, or to pass."""
    for host, c, fid in _pages(tmp_path, monkeypatch, day):
        got = {span for span in ("week", "month", "valid") if _listed(c, fid, deadline=span)[0]}
        assert got == spans, (host, day, got)


@pytest.mark.parametrize("day", ["2027-03-25", "2027-10-01"])
def test_a_dose_whose_day_passed_is_nowhere_among_the_closed_windows(tmp_path, monkeypatch, day):
    """Nobody said that the practice bought the drug, so no money was lost when its last day passed."""
    for host, c, fid in _pages(tmp_path, monkeypatch, day):
        got = c.get("/api/findings", params=dict(LIST, deadline="missed", state="", status="all")).json()
        assert not [r for r in got["items"] if r["finding_id"] == fid], (host, day)


def test_the_weeks_figures_say_it_on_the_owners_own_list_only(tmp_path, monkeypatch):
    for host, c, fid in _pages(tmp_path, monkeypatch, "2027-03-16"):
        tiles = c.get("/api/desk", params=dict(LIST, tiles=1, tileset="all")).json()["tiles"]
        assert {k: tiles[k]["n"] for k in ("week", "month", "todo_week")} == {"week": 0, "month": 0, "todo_week": 0}, (host, "the billers' own")
        for span in ("week", "month"):
            own = c.get("/api/desk", params=dict(LIST, owner="only", deadline=span)).json()["scope"]
            assert (own["n"], own["cents"]) == (1, DOSE) and sum(k["cents"] for k in own["kinds"]) == DOSE, (host, span, own)
            kinds = c.get("/api/worklist/counts", params=dict(LIST, owner="only", deadline=span)).json()
            assert (kinds["n"], kinds["cents"]) == (1, DOSE) and [(x["signal"], x["cents"]) for x in kinds["signals"]] == [(SIGNAL, DOSE)], (host, span, kinds)


def test_the_alert_names_the_doses_that_close_within_the_month(tmp_path, monkeypatch):
    from remitwatch.alerts import run_alerts
    s = world(tmp_path)
    _read(s)
    run(s, today=TODAY)
    run_alerts(s.conn, today="2027-03-01")
    got = [(t, json.loads(d)) for t, d in s.conn.execute("SELECT title, detail FROM alerts WHERE kind='DEADLINE'")]
    assert len(got) == 1 and got[0][1]["owner_work"] == {"n": 1, "cents": DOSE} and got[0][1]["count"] == 0, got
    assert "Contract questions for the owner: 1 with $11,999 of claims reach their filing windows by" in got[0][0], got[0][0]


def test_a_question_an_earlier_release_saved_is_dated_by_its_own_day(tmp_path, monkeypatch):
    """Its evidence has no days of its doses yet: until the next analysis it is dated by its last claim, as it was, and nothing breaks."""
    s = world(tmp_path)
    _read(s)
    f = of(run(s, today=TODAY))
    old = {k: v for k, v in ev(f).items() if k != "deadlines"}
    s.conn.execute("UPDATE findings SET evidence=? WHERE finding_id=?", (json.dumps(old), f["finding_id"]))
    s.conn.commit()
    s.close()
    for day, spans in (("2027-03-16", {"valid"}), ("2027-09-23", {"week", "month", "valid"})):
        clock(monkeypatch, day)
        for host, c in hosts(monkeypatch, str(tmp_path / "s.sqlite"), tmp_path):
            got = {span for span in ("week", "month", "valid") if _listed(c, f["finding_id"], deadline=span)[0]}
            assert got == spans, (host, day, got)


# ------------------------------------------------------------------------------------------- the row, the panel, the export and Ask
@pytest.mark.parametrize("day, by, left", [("2027-03-16", FIRST, 4), ("2027-03-20", FIRST, 0), ("2027-03-21", LAST, 191)])
def test_the_row_the_panel_the_export_and_ask_name_the_next_doses_day(tmp_path, monkeypatch, day, by, left):
    """Each of them named the last dose's day: "By Sep 28, 2027" over a dose with four days left."""
    for host, c, fid in _pages(tmp_path, monkeypatch, day):
        mine, got = _listed(c, fid)
        assert mine[0]["next_deadline"] == by and "window_cents" not in mine[0] and got["owner_work"]["cents"] == 2 * DOSE, (host, mine[0])
        panel = c.get(f"/api/findings/{fid}", params={"story": 1}).json()
        nx = panel["explain"]["next_step"]
        assert (panel["finding"]["next_deadline"], nx["deadline"]) == (by, by), (host, nx["deadline"])
        assert f"By {states.day(by)} (" in nx["instructions"], (host, nx["instructions"][-300:])
        table = csv.DictReader(io.StringIO(c.get("/api/findings.csv", params=dict(LIST, view="worklist")).text))
        assert [r["File by"] for r in table if r["Kind of work"] == "For the owner"] == [by], host
        asked = ask_items.item_answer(fid)
        assert asked["days_left"] == left and asked["due"].startswith("Act by"), (host, asked["days_left"], asked["due"])


def test_the_panel_says_which_claim_closes_and_by_which_rule(tmp_path):
    """Medicare reopens a claim it answered for a year from that answer. One it only sent back goes as a new claim, within a year of the service: the
    panel says the rule of the claim that is next, not of the last one."""
    s = world(tmp_path)
    answer(s, tmp_path, 7, TOKEN, 0, "2026-03-25", dos="2026-03-06", remark="MA130", member=patient(4))
    f = of(run(s, today=TODAY))
    assert ev(f)["deadlines"] == [["2027-03-06", 1, DOSE + 80], [FIRST, 1, DOSE], [LAST, 1, DOSE]], ev(f)["deadlines"]
    rules = {}
    for day, by in (("2027-03-01", "2027-03-06"), ("2027-03-10", FIRST), ("2027-04-01", LAST)):
        got = story.explain(s.conn, f["finding_id"], today=day)
        nx = (got.get("explain") or got)["next_step"]
        assert nx["deadline"] == by, (day, nx["deadline"])
        rules[by] = nx["basis"]
    s.close()
    for by in ("2027-03-06", FIRST):
        assert rules[by].startswith("the next of its claims to close; the last closes on Sep 28, 2027. "), rules[by]
    assert "reopening" in rules[FIRST] and "reopening" not in rules["2027-03-06"] and "date of service" in rules["2027-03-06"], rules


def test_a_claim_whose_last_day_is_in_a_contract_hides_no_day_of_another(tmp_path, monkeypatch):
    """The item has no day of its own then, so that it never expires before that claim does. The dose that has one is still counted by it."""
    s = world(tmp_path)
    _read(s)
    real = token_drug._last_day
    with monkeypatch.context() as mp:
        mp.setattr(token_drug, "_last_day", lambda det, first, newest: dict(
            real(det, first, newest), **({"due": None, "later": None, "label": None} if newest["patient_control_number"] == pcn(5) else {})))
        f = of(run(s, today=TODAY))
    s.close()
    assert f["appeal_deadline"] is None and ev(f)["deadlines"] == [[FIRST, 1, DOSE], [None, 1, DOSE]]
    assert token_drug.next_basis(f, None, TODAY).startswith("the next of its claims to close; the last day of another is in the practice's contract. ")
    clock(monkeypatch, "2027-03-16")
    for host, c in hosts(monkeypatch, str(tmp_path / "s.sqlite"), tmp_path):
        mine, got = _listed(c, f["finding_id"], deadline="week")
        assert len(mine) == 1 and mine[0]["window_cents"] == DOSE and got["owner_work"] == {"n": 1, "cents": DOSE}, (host, got["owner_work"])
        assert _listed(c, f["finding_id"])[0][0]["next_deadline"] == FIRST, host


@pytest.mark.parametrize("day, by, week", [("2027-03-16", FIRST, True), ("2027-03-25", "2027-04-19", False), ("2027-04-14", "2027-04-19", True),
                                           ("2027-04-20", LAST, False)])
def test_a_payers_own_later_limit_counts_for_its_own_dose_alone(tmp_path, monkeypatch, day, by, week):
    """The day of a dose is our safe one until it passes, then the payer's own last day for that dose. The limit of the last dose is never printed
    beside the day of the next one ("By Mar 20 · Payer's limit: Dec 1" reads as time that the dose does not have)."""
    s = world(tmp_path)
    _read(s)
    real = token_drug._last_day
    later = {pcn(4): "2027-04-19", pcn(5): "2027-12-01"}
    with monkeypatch.context() as mp:
        mp.setattr(token_drug, "_last_day", lambda det, first, newest: dict(
            real(det, first, newest), **({"later": later[newest["patient_control_number"]], "end": later[newest["patient_control_number"]]}
                                         if newest["patient_control_number"] in later else {})))
        f = of(run(s, today=TODAY))
    s.close()
    assert ev(f)["deadlines"] == [[FIRST, 1, DOSE, "2027-04-19"], [LAST, 1, DOSE, "2027-12-01"]] and f["legal_deadline"] == "2027-12-01", ev(f)["deadlines"]
    clock(monkeypatch, day)
    for host, c in hosts(monkeypatch, str(tmp_path / "s.sqlite"), tmp_path):
        row = _listed(c, f["finding_id"])[0][0]
        x = c.get(f"/api/findings/{f['finding_id']}", params={"story": 1}).json()
        assert (row["next_deadline"], x["finding"]["next_deadline"], x["explain"]["next_step"]["deadline"]) == (by, by, by), (host, row["next_deadline"])
        assert not (row["legal_deadline"] or x["finding"]["legal_deadline"] or x["explain"]["state"].get("legal_deadline")), host
        assert bool(_listed(c, f["finding_id"], deadline="week")[0]) is week, host


# ------------------------------------------------------------------------------------------------- a dose that went out again
def test_a_dose_that_went_out_again_does_not_close_while_its_answer_is_awaited(tmp_path, monkeypatch):
    """The practice sent the claim at the price in time: nothing is left to do by its last day, until the payer refuses it."""
    s = world(tmp_path)
    _read(s)
    again(s, tmp_path, 4, "2026-03-02", on="20270301")
    f = of(run(s, today="2027-03-10"))
    assert ev(f)["deadlines"] == [[LAST, 1, DOSE], [None, 1, DOSE]] and f["shortfall_cents"] == 2 * DOSE, ev(f)["deadlines"]
    clock(monkeypatch, "2027-03-16")
    for host, c in hosts(monkeypatch, str(tmp_path / "s.sqlite"), tmp_path):
        assert not _listed(c, f["finding_id"], deadline="week")[0] and _listed(c, f["finding_id"])[0][0]["next_deadline"] == LAST, host
    # Medicare calls it a duplicate: the first claim must be reopened after all, by its own last day
    _remits(s, tmp_path, [clp(pcn(4, "C024"), "W0000400", line(PRICE, 0, dos="2026-03-02").replace("CAS*CO*45*", "CAS*CO*18*"), status="1", cfi="MB",
                              dos="20260302", charge="15000.00", paid="0.00")], "20270312", **KYM)
    f = of(run(s, "r2", today="2027-03-14"))
    s.close()
    assert len(ev(f)["refused"]) == 1 and ev(f)["deadlines"] == [[FIRST, 1, DOSE], [LAST, 1, DOSE]], ev(f)["deadlines"]
    assert "send no second one, ask Medicare to reopen the first claim by Mar 20, 2027." in " ".join(token_drug.step(f, "2027-03-16")["steps"])
    for host, c in hosts(monkeypatch, str(tmp_path / "s.sqlite"), tmp_path):
        assert _listed(c, f["finding_id"], deadline="week")[0], host


def test_an_answer_that_never_came_is_asked_about_before_the_doses_last_day(tmp_path):
    """The claim at the price went out in December and no answer came. What can still be done for that dose ends on its own last day."""
    s = world(tmp_path)
    bought(s, tmp_path, 20, 960_000, 240_000, "2027-02-10", "2027-03-05")               # (Medicare's remittances on file reach the day it was due)
    for n, dos in ((4, "2026-03-02"), (5, "2026-09-10")):
        again(s, tmp_path, n, dos, on="20261202")
        f = of(run(s, f"r{n}", today="2027-03-10"))
        words = token_drug.step(f, "2027-03-10")
        whole = " ".join([words["do"], *words["steps"]])
        assert ev(f)["deadlines"] == [[FIRST, 1, DOSE], [LAST, 1, DOSE]], ev(f)["deadlines"]            # (late: it counts again by its day)
        assert ("ask Medicare KY (CGS J15) where it is by Mar 20, 2027." if n == 4 else
                "ask Medicare KY (CGS J15) where they are, the first by Mar 20, 2027.") in whole, whole
    s.close()


def test_a_refused_doses_last_day_is_its_own(tmp_path):
    """The claim refused as a duplicate is the one that closes in September. The other one, nothing done about it yet, closes in March."""
    s = world(tmp_path)
    again(s, tmp_path, 5, "2026-09-10", on="20261010")
    _remits(s, tmp_path, [clp(pcn(5, "C024"), "W0000500", line(PRICE, 0, dos="2026-09-10").replace("CAS*CO*45*", "CAS*CO*18*"), status="1", cfi="MB",
                              dos="20260910", charge="15000.00", paid="0.00")], "20261110", **KYM)
    f = of(run(s, today=TODAY))
    s.close()
    words = token_drug.step(f, TODAY)
    assert "send no second one, ask Medicare to reopen the first claim by Sep 28, 2027." in " ".join(words["steps"]), words["steps"]
    assert "correct the charge on 1 claim, by Mar 20, 2027" in words["line"], words["line"]


@pytest.mark.parametrize("day, soon", [("2027-03-16", DOSE), ("2027-02-10", 0)])
def test_ask_and_every_split_count_the_doses_that_close(tmp_path, monkeypatch, day, soon):
    """Asked what closes this week on the owner's line, Ask says that dose alone, whole and by payer, and so does the split of a figure by service."""
    n, whole = int(bool(soon)), soon / 100
    for host, c, fid in _pages(tmp_path, monkeypatch, day):
        args = {"list": "owner_line", "deadline": "week"}
        got = api_chat.tool_count(args, {})
        assert (got["items"], got["dollars"], sum(p["dollars"] for p in got["by_service"])) == (n, whole, whole), (host, got)
        by = api_chat.tool_group(dict(args, by="payer"), {})
        assert by["dollars"] == whole and by["groups"] == [{"payer": "Medicare KY (CGS J15)", "items": 1, "dollars": whole}] * n, (host, by)
        rows = api_chat.tool_list(dict(args), {})["items"]
        assert [(r["id"], r["dollars"], r["days_left"]) for r in rows] == [(fid, whole, 4)] * n, (host, rows)
        all_ = api_chat.tool_list({"list": "owner_line"}, {})["items"]
        assert [r["days_left"] for r in all_] == [4 if soon else 38], (host, all_)


# -------------------------------------------------------------------------------------------------------------------------- Today
def _today_page(c, tmp_path) -> dict:
    answers = {u: c.get(u).json() for u in ("/api/brief", "/api/payers", "/api/meta", "/api/ema/today", "/api/ema/blind", "/api/results/scoreboard", "/api/results")}
    answers["/api/desk"] = c.get("/api/desk", params=dict(LIST, tileset="state")).json()
    answers["/api/findings"] = c.get("/api/findings", params=LIST).json()
    answers["/api/hide"] = {"rules": []}
    src = tmp_path / "answers.json"
    src.write_text(json.dumps(answers), encoding="utf-8")
    res = subprocess.run(["node", os.path.join(HERE, "owner_work_page.js"), os.path.join(HERE, "..", "remitwatch", "static"), str(src)],
                         capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout)


@pytest.mark.parametrize("day, says", [("2027-03-16", "1 with $11,999 closes within 7 days"), ("2027-03-01", None), ("2027-02-10", None)])
def test_today_says_on_the_owners_line_what_closes_this_week(tmp_path, monkeypatch, day, says):
    for host, c, fid in _pages(tmp_path, monkeypatch, day):
        own = c.get("/api/brief").json()["owner_work"]
        assert (own["n"], own["cents"]) == (1, 2 * DOSE) and (own["week"]["n"], own["week"]["cents"]) == ((1, DOSE) if says else (0, 0)), (host, own)
        there = c.get("/api/findings", params=dict(own["week"]["go"], category=LIST["category"], live=1, owner_last=1)).json()
        assert there["owner_work"] == {"n": own["week"]["n"], "cents": own["week"]["cents"]}, (host, "the list its link opens")
        if shutil.which("node"):
            out = _today_page(c, tmp_path)
            assert out["today_week"] == says and out["today_owner"][0].startswith("Contract questions for the owner: 1, $23,998." + (f" {says}." if says else " Not in")), \
                (host, out["today_owner"])
            assert not says or (out["today_week_goes"]["deadline"], out["today_week_goes"]["owner"]) == ("week", "only"), (host, out["today_week_goes"])
