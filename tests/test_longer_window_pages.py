"""An expired item a longer window of its payer's may still cover, on the pages, in the export, in its letter and in Ask.

The mark is one reading (states.longer_mark): the item's row, its drawer, the list's filter "Expired, a longer window may be open", the
count beside the Expired one, the export and Ask all show it for the same items, with the same words and the same last day. A
person who checks the plan can work the item: Started, the letter and the fax go under the longer window, and never before they said
they checked. Everything runs on both hosts: the server's store and the dashboard's copy of the serverless one.

Everything here is invented: names, claim ids, member numbers, traces, amounts and fax numbers."""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, codes, fax, states  # noqa: E402
from tests.fake_fax import FakeLine, pdf_text  # noqa: E402
from tests.test_longer_window import old_denials  # noqa: E402
from tests.test_sizes_and_rates import World, clean  # noqa: E402

XHR = {"X-Requested-With": "remitwatch"}
TODAY, CLOSED, UNTIL = "2026-11-24", "2026-09-06", "2028-03-10"
AETNA_WORDS = ("Past the 180 days Aetna gives most plans. If this plan is fully insured, Aetna gives 2 years: until Mar 10, 2028. "
               "Check the plan first.")
PAYER_FAX = "(800) 555-0142"
ONE_WINDOW = "Anthem Medicare Advantage"
MONEY_CATS = "denial,bundling,downcoding,underpayment"
NOTE = "Two chronic problems, not at goal; dose changed."


def build(d) -> str:
    """Old denials of four payers and one denial still inside its window, on one server store: Aetna's six are marked (one was started
    before its window closed, one after it, by a person); Anthem's Medicare Advantage plans have one window only, a confirmed one (past a
    limit nobody confirmed an item stays open: remitwatch.usual_limit); WellCare of Kentucky's reason is not known."""
    w = World(d, "file")
    old_denials(w, "50", "16", "50", "50")
    old_denials(w, "A1", payer="WELLCARE OF KENTUCKY", payer_id="14163", cfi="MC", first=150)
    old_denials(w, "50", payer="ANTHEM BLUE CROSS MEDICARE ADVANTAGE", payer_id="00630", cfi="16", first=250)
    old_denials(w, "50", on="20261110", first=350)
    w.remit(clean(700, 8, "11102", "300.00", "120.00"), "20261120")
    w.run("2026-08-01")
    conn = w.store.conn
    ids = [r[0] for r in conn.execute("SELECT finding_id FROM findings WHERE signal LIKE 'DENIED%' AND payer_group='Aetna' AND carc='50' "
                                      "AND payment_date='2026-03-10' ORDER BY patient_control_number")]
    assert len(ids) == 3
    for fid, at in ((ids[1], "2026-08-05T15:00:00+00:00"), (ids[2], "2026-10-05T15:00:00+00:00")):
        # (an analysis between the two: the second was Started on a page that carried the mark, so its plan was checked)
        assert actions.apply(conn, {"kind": "status", "finding_id": fid, "status": "in_progress", "actor": "Biller Test", "at": at}) is True
        conn.commit()
        w.run("2026-10-01" if at < "2026-10" else TODAY)
    # as long ago as the analysis the page reads: a person's change on the page is newer than it
    ago = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).isoformat(timespec="seconds")
    conn.execute("UPDATE detection_runs SET started_at=?", (ago,))
    conn.commit()
    w.store.close()
    from remitwatch import ema_ledger as el
    el.Ledger.open(os.path.join(str(d), "ema_ledger.sqlite")).close()
    return str(d / "s.sqlite")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    old = os.environ.get("REMITWATCH_MODE")
    os.environ["REMITWATCH_MODE"] = "server"
    try:
        yield build(tmp_path_factory.mktemp("longer"))
    finally:
        if old is None:
            os.environ.pop("REMITWATCH_MODE", None)
        else:
            os.environ["REMITWATCH_MODE"] = old


@pytest.fixture(params=["server", "serverless"])
def site(request, world, tmp_path, monkeypatch):
    return opened(world, tmp_path, monkeypatch, request.param)


def opened(world, tmp_path, monkeypatch, mode):
    from remitwatch import appeals, insights
    from tests.test_ema_pages import _site
    s = _site(world, tmp_path, monkeypatch, mode)
    monkeypatch.setattr(s.api, "_day", lambda off=0: (dt.date.fromisoformat(TODAY) + dt.timedelta(days=off)).isoformat())
    monkeypatch.setattr(insights, "utc_today", lambda *a, **k: TODAY)
    for k, v in {"name": "Test Dermatology", "address": "1 Main St", "tin": "61-0000000", "npi": "1999999999", "phone": "(270) 555-0100",
                 "fax": "(270) 555-0101", "email": "billing@example.org"}.items():
        monkeypatch.setitem(appeals.PRACTICE, k, v)
    s.line = FakeLine()
    monkeypatch.setattr(fax, "provider", lambda env=None: s.line)
    monkeypatch.setattr(fax, "configured", lambda env=None: True)
    s.monkeypatch = monkeypatch
    return s


def items(site, **params) -> list[dict]:
    r = site.c.get("/api/findings", params=dict({"status": "all", "limit": 500}, **params))
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["total"] == len(got["items"])
    return got["items"]


def aetna(site) -> dict[str, dict]:
    """The three old denials with a visit note to argue from: nobody's, started before the window closed, and started after it."""
    got = {}
    for r in items(site, payer="Aetna"):
        if r["carc"] == "50" and r["payment_date"] == "2026-03-10":
            got["open" if r["status"] == "open" else "after" if r["late_until"] else "before"] = r
    assert set(got) == {"open", "before", "after"}, {k: v["state_rule"] for k, v in got.items()}
    return got


# ------------------------------------------------------------------------------------------- the row, the filter, the count, the export
def test_the_filter_shows_just_the_marked_items_and_the_counts_are_its_rows(site):
    rows = items(site, deadline="longer")
    assert sorted((r["payer_group"], r["carc"]) for r in rows) == [("Aetna", "16"), ("Aetna", "50"), ("WellCare / Ambetter (Centene) Medicaid", "A1")]
    # every row it shows carries the words and the day, and no other row of any list does
    assert all(r["work_state"] == "expired" and r["status"] == "open" for r in rows)
    everything = items(site)
    assert {r["finding_id"] for r in everything if r["longer"]} == {r["finding_id"] for r in rows}
    one = next(r for r in rows if r["carc"] == "50")
    assert one["longer"] == {"until": UNTIL, "kind": "aetna_insured", "process": "appeal", "words": AETNA_WORDS,
                             **{k: codes.LONGER_WINDOWS["aetna_insured"][k] for k in ("name", "how")}}
    # with the state chosen or not, the same rows; and the count beside the Expired one is theirs, with their dollars
    assert {r["finding_id"] for r in items(site, deadline="longer", state="expired")} == {r["finding_id"] for r in rows}
    tiles = site.c.get("/api/desk", params={"tileset": "state", "category": MONEY_CATS}).json()["tiles"]
    cents = sum(r["shortfall_cents"] for r in rows)
    assert (tiles["longer"]["n"], tiles["longer"]["cents"]) == (len(rows), cents) and cents > 0
    expired = items(site, state="expired")
    assert tiles["st_expired"]["n"] == len(expired) > len(rows)
    assert {r["finding_id"] for r in rows} < {r["finding_id"] for r in expired}
    # the day itself ends it: the page of the day after the last day shows none of Aetna's, with no analysis between
    site.monkeypatch.setattr(site.api, "_day", lambda off=0: (dt.date(2028, 3, 11) + dt.timedelta(days=off)).isoformat())
    assert [r["payer_group"] for r in items(site, deadline="longer") if r["payer_group"] == "Aetna"] == []


def test_the_export_carries_the_same_words(site):
    want = {r["patient_control_number"]: r["longer"]["words"] for r in items(site, deadline="longer")}
    assert len(want) == 3
    for view in ("worklist", ""):
        params = {"status": "all", "state": "expired"}
        if view:
            params["view"] = view
        text = site.c.get("/api/findings.csv", params=params).text.lstrip("\ufeff")
        rows = list(csv.DictReader(io.StringIO(text)))
        claim = "Claim ID" if view else "patient_control_number"
        assert {r[claim]: r["Longer window"] for r in rows if r["Longer window"]} == want, view
        assert len(rows) > len(want) and "longer_until" not in rows[0] and "longer_kind" not in rows[0]
        if view:            # the list a biller prints says what to do with each: check first, never "appeal it" straight away
            does = {r[claim]: r["What to do"] for r in rows}
            assert all((does[c].startswith(("Check the plan first.", "Check the reason first."))) is (c in want) for c in does), does
        # and the filter's own export is those items alone
        text = site.c.get("/api/findings.csv", params=dict(params, deadline="longer")).text.lstrip("\ufeff")
        assert {r[claim] for r in csv.DictReader(io.StringIO(text))} == set(want), view


def test_a_store_analysed_before_the_mark_answers_with_none(site):
    if site.mode != "server":
        pytest.skip("the dashboard's copy is made again by every build (cloud.SERVING_BUILD)")
    import sqlite3
    # a window the table does not name (a store another version analysed) is counted no more than it is shown
    for change in (["UPDATE findings SET longer_kind='not in the table' WHERE longer_kind IS NOT NULL"],
                   [f"ALTER TABLE findings DROP COLUMN {c}" for c in ("longer_until", "longer_kind")]):
        conn = sqlite3.connect(site.db)
        for sql in change:
            conn.execute(sql)
        conn.commit()
        conn.close()
        assert items(site, deadline="longer") == [] and all(r["longer"] is None for r in items(site)), change
        assert site.c.get("/api/desk", params={"tileset": "state", "category": MONEY_CATS}).json()["tiles"]["longer"] == {"n": 0, "cents": 0}, change


# --------------------------------------------------------------------------------------------------------- the letter and the fax
def number(site, payer="Aetna"):
    assert site.c.post("/api/faxes/payer", json={"payer_group": payer, "number": PAYER_FAX}, headers=XHR).status_code == 200


def packet(site, fid) -> dict:
    r = site.c.post("/api/appeals/build", data={"finding_id": fid, "text": NOTE}, headers=XHR)
    assert r.status_code == 200, r.text
    return r.json()


def send(site, fid, **kw) -> dict:
    r = site.c.post("/api/appeals/send", json=dict(finding_id=fid, **kw), headers=XHR)
    assert r.status_code == 200, r.text
    return r.json()


def filled(site):
    """A review stands in for Claude's, so the letter has no blanks and can go."""
    from remitwatch import notes
    from tests.test_fax import GOOD_REVIEW
    site.monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    review = dict(GOOD_REVIEW, clinical_paragraphs=["The note addresses two chronic problems not at goal and adjusts a prescription."])
    site.monkeypatch.setattr(notes, "review_note", lambda context, text, pdf_bytes=None, client=None: dict(review, model="test-model"))


INSURED = "The member's plan is fully insured, and Aetna takes a dispute under such a plan within 2 years in Kentucky"


def test_the_letter_of_a_marked_item_names_the_longer_window(site):
    r = aetna(site)
    for which in ("open", "before", "after"):
        letter = site.c.get(f"/api/appeal/{r[which]['finding_id']}").json()
        assert INSURED in " ".join(letter["letter"].split()), which
        assert letter["deadline"] == UNTIL and letter["deadline_basis"] == codes.LONGER_WINDOWS["aetna_insured"]["name"], which
        # and it asks nothing as for a self-funded plan, which would take the payer's reader back to the shorter window
        assert "self-funded" not in letter["letter"] and "KRS 304.17A-702" in letter["letter"], which
    # an item with one window, and one still inside its own, say nothing of it
    for other in items(site):
        if other["signal"].startswith("DENIED") and (other["payer_group"] == ONE_WINDOW or other["payment_date"] == "2026-11-10"):
            letter = site.c.get(f"/api/appeal/{other['finding_id']}").json()
            assert "fully insured" not in letter["letter"] and letter["deadline"] == other["appeal_deadline"]
            # (a Medicare plan is never an employer's own)
            assert ("If this plan is an employer self-funded plan" in letter["letter"]) is (other["payer_group"] == "Aetna")


def test_a_marked_item_is_faxed_once_a_person_says_they_checked_the_plan(site):
    filled(site)
    number(site)
    fid = aetna(site)["open"]["finding_id"]
    built = packet(site, fid)
    yes = {"note_checked": True, "packet_id": built["packet_id"]}
    got = send(site, fid, **yes)
    assert (got["status"], got["code"]) == ("held", "check_plan") and site.line.sent == {}
    assert AETNA_WORDS in got["reason"] and "administered by Aetna" in got["reason"] and got["until"] == UNTIL
    # only a yes is a yes, and never for a whole batch at once
    for no in ("true", 1, "yes", None, False):
        assert send(site, fid, plan_checked=no, **yes)["code"] == "check_plan", no
    assert send(site, fid, bulk=True, plan_checked=True, **yes)["status"] == "held" and site.line.sent == {}
    got = send(site, fid, plan_checked=True, **yes)
    assert got["status"] == "sent", got
    assert INSURED in " ".join(pdf_text(site.line.to(PAYER_FAX)[0]["pdf"]).split())
    # it is Sent, and marked no more
    d = site.c.get(f"/api/findings/{fid}").json()["finding"]
    assert (d["status"], d["longer"]) == ("appealed", None)
    assert fid not in {r["finding_id"] for r in items(site, deadline="longer")}


def test_a_started_from_after_the_window_closed_is_that_answer(site):
    filled(site)
    number(site)
    r = aetna(site)
    # started once the shorter window had closed: that person checked the plan, and is not asked again
    built = packet(site, r["after"]["finding_id"])
    got = send(site, r["after"]["finding_id"], note_checked=True, packet_id=built["packet_id"])
    assert got["status"] == "sent", got
    # started while it was open says nothing about the plan
    built = packet(site, r["before"]["finding_id"])
    got = send(site, r["before"]["finding_id"], note_checked=True, packet_id=built["packet_id"])
    assert (got["status"], got["code"]) == ("held", "check_plan"), got
    assert send(site, r["before"]["finding_id"], note_checked=True, packet_id=built["packet_id"], plan_checked=True)["status"] == "sent"
    # and Started on the page counts from the press, before any analysis read it
    fid = r["open"]["finding_id"]
    assert site.c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "seen_status": "open"}, headers=XHR).status_code == 200
    # its row and its panel are dated by the longer window at once, and carry the mark no more
    for f in (site.c.get(f"/api/findings/{fid}").json()["finding"], next(x for x in items(site) if x["finding_id"] == fid)):
        assert (f["work_state"], f["late_until"], f["late_kind"], f["closes_on"], f["longer"]) == ("work_now", UNTIL, "appeal", UNTIL, None)
    built = packet(site, fid)
    got = send(site, fid, note_checked=True, packet_id=built["packet_id"])
    assert got["status"] == "sent", got


@pytest.mark.parametrize("row", [
    # Started by the run itself, on the payer's answer to a claim somebody was chasing: nobody took the item up
    {"status": "in_progress", "status_changed_at": "2026-04-01T15:00:00+00:00"},
    # Started by a person after its window closed, on a page that said nothing of the longer one (took_longer keeps it apart)
    {"status": "in_progress", "status_changed_at": "2026-10-05T15:00:00+00:00", "work_state": "work_now", "state_rule": "person_started"}])
def test_a_started_that_answers_nothing_about_the_plan_is_asked_at_the_send(site, row):
    """The letter says that the plan is fully insured, and the fax went out with it although nobody had been asked to check."""
    filled(site)
    number(site)
    fid = aetna(site)["open"]["finding_id"]
    dated(site, fid, **row)
    built = packet(site, fid)
    yes = {"note_checked": True, "packet_id": built["packet_id"]}
    got = send(site, fid, **yes)
    assert (got["status"], got["code"]) == ("held", "check_plan") and site.line.sent == {}, got
    assert send(site, fid, plan_checked=True, **yes)["status"] == "sent"


def test_a_marked_item_the_run_started_keeps_its_mark_and_its_own_day(site):
    """Its row said Work it by Mar 10, 2028 beside the mark that says to check the plan first."""
    if site.mode != "server":
        pytest.skip("the row is written on the store; the copy reads the same columns the same way")
    import sqlite3
    fid = aetna(site)["open"]["finding_id"]
    conn = sqlite3.connect(site.db)
    conn.execute("UPDATE findings SET status='in_progress', status_changed_at='2026-04-01T15:00:00+00:00' WHERE finding_id=?", (fid,))
    conn.commit()
    conn.close()
    for f in (site.c.get(f"/api/findings/{fid}").json()["finding"], next(x for x in items(site) if x["finding_id"] == fid)):
        assert (f["work_state"], f["late_until"], f["closes_on"], (f["longer"] or {}).get("until")) == ("expired", None, CLOSED, UNTIL)
    assert fid in {r["finding_id"] for r in items(site, deadline="longer")}


@pytest.mark.parametrize("which,then", [
    ("open", {}), ("before", {}),
    # and once the next analysis has read the Sent (as it stores one whose longer window a person took up)
    ("open", {"work_state": "waiting", "state_rule": "work_waiting", "late_until": UNTIL, "late_kind": "appeal", "closes_on": UNTIL})])
def test_an_appeal_whose_fax_never_got_through_goes_again_under_the_longer_window(site, which, then):
    filled(site)
    number(site)
    site.line.busy = {"8005550142"}
    fid = aetna(site)[which]["finding_id"]
    built = packet(site, fid)
    yes = {"note_checked": True, "packet_id": built["packet_id"]}
    assert send(site, fid, plan_checked=True, **yes)["status"] == "sent"
    for _ in range(4):          # every try finds the line busy
        site.c.post("/api/faxes/refresh", headers=XHR)
    d = site.c.get(f"/api/findings/{fid}").json()
    assert d["finding"]["status"] == "appealed" and {x["status"] for x in d["faxes"]} == {"failed"}, d["faxes"]
    site.line.busy = set()
    # the person checked the plan before the first send: it is not asked again
    if then:
        dated(site, fid, **then)
    got = send(site, fid, **yes)
    assert got["status"] == "sent", got


def test_a_packet_from_before_the_window_closed_is_built_again(site):
    """Its letter does not name the longer window, and the payer's clerk would file it as late."""
    filled(site)
    number(site)
    fid = aetna(site)["open"]["finding_id"]
    day = site.api._day
    site.monkeypatch.setattr(site.api, "_day", lambda off=0: (dt.date(2026, 9, 1) + dt.timedelta(days=off)).isoformat())
    old = packet(site, fid)
    assert "fully insured" not in old["letter"]
    site.monkeypatch.setattr(site.api, "_day", day)
    got = send(site, fid, note_checked=True, packet_id=old["packet_id"], plan_checked=True)
    assert (got["status"], got["code"]) == ("held", "packet_changed") and site.line.sent == {}, got
    new = packet(site, fid)
    assert "fully insured" in new["letter"]
    assert send(site, fid, note_checked=True, packet_id=new["packet_id"], plan_checked=True)["status"] == "sent"


def dated(site, fid, **over) -> None:
    """The item as its panel's own reading gives it, with these fields instead (a store this file does not build)."""
    real = site.api.finding_detail

    def detail(x, *a, **k):
        out = real(x, *a, **k)
        if x == fid:
            out["finding"].update(over)
        return out
    site.monkeypatch.setattr(site.api, "finding_detail", detail)


def test_an_item_open_only_under_a_later_answers_window_can_be_sent(site):
    """The claim went again and the payer denied it again: the item is open by that answer's window (its row says so) and its fax was
    refused as closed, by the first answer's day. A day past that window it is closed, and a batch never takes it."""
    filled(site)
    number(site, ONE_WINDOW)
    fid = next(r["finding_id"] for r in items(site, payer=ONE_WINDOW) if r["carc"] == "50")
    built = packet(site, fid)
    yes = {"note_checked": True, "packet_id": built["packet_id"]}
    later = {"work_state": "work_now", "state_rule": "open_late", "late_kind": "appeal"}
    dated(site, fid, **later, late_until="2026-11-23", closes_on="2026-11-23")
    assert send(site, fid, **yes)["code"] == "expired"
    dated(site, fid, **later, late_until=TODAY, closes_on=TODAY)
    site.monkeypatch.setenv("REMITWATCH_BULK_APPEAL", "1")
    assert send(site, fid, bulk=True, **yes)["status"] == "held" and site.line.sent == {}
    # a later window that takes another request is no window for this letter: a clerical error reopened, a corrected claim
    # (each is the item's kind of work then, in every list: rules 2.32, 2 Jan 2027)
    dated(site, fid, late_kind="reopening")
    got = send(site, fid, **yes)
    assert got["code"] == "not_appealable" and "Medicare can still be asked to reopen the claim" in got["reason"] and "corrected" not in got["reason"], got
    dated(site, fid, late_kind="corrected")
    got = send(site, fid, **yes)
    assert got["code"] == "not_appealable" and "corrected in EMA and sent again as a claim" in got["reason"] and site.line.sent == {}, got
    dated(site, fid, late_kind="appeal")
    got = send(site, fid, **yes)
    assert got["status"] == "sent" and len(site.line.to(PAYER_FAX)) == 1, (got.get("code"), got.get("reason"))


def test_a_payer_that_takes_no_fax_is_told_so_while_any_day_of_the_appeal_is_left(site):
    """Past our own target and inside the payer's own limit, the words on where the appeal goes were left out and it was faxed to a
    payer that files no fax."""
    filled(site)
    number(site)
    fid = next(r["finding_id"] for r in items(site, payer=ONE_WINDOW) if r["carc"] == "50")
    built = packet(site, fid)
    yes = {"note_checked": True, "packet_id": built["packet_id"]}
    cgs = {"payer_group": "Medicare KY (CGS J15)", "work_state": "work_now", "state_rule": "untouched"}
    for limit, code in ((TODAY, "no_fax_route"), ("2026-11-23", "expired")):
        dated(site, fid, **cgs, legal_deadline=limit)
        got = send(site, fid, **yes)
        assert (got["status"], got["code"]) == ("held", code) and site.line.sent == {}, got


# ------------------------------------------------------------------------------------------------------------------ the drawer
def panel(site, fid) -> dict:
    r = site.c.get(f"/api/findings/{fid}", params={"story": 1})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_the_drawer_offers_a_letter_only_where_the_send_takes_it(tmp_path, monkeypatch, mode):
    """Refused for a reason only a person can settle (another payer's claim, filed late, a duplicate, no authorization), its step said to
    build the letter and fax it, and the fax was refused whatever the biller had checked."""
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    (tmp_path / "store").mkdir()
    w = World(tmp_path / "store", "file")
    old_denials(w, "50", "16", "97", "197", "109", "29", "18")
    w.run(TODAY)
    w.store.conn.execute("UPDATE detection_runs SET started_at=?", ((dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)).isoformat(timespec="seconds"),))
    w.store.conn.commit()
    w.store.close()
    from remitwatch import ema_ledger as el
    el.Ledger.open(str(tmp_path / "store" / "ema_ledger.sqlite")).close()
    site = opened(str(tmp_path / "store" / "s.sqlite"), tmp_path, monkeypatch, mode)
    filled(site)
    number(site)
    got = {}
    for f in items(site, deadline="longer"):
        step = panel(site, f["finding_id"])["explain"]["next_step"]
        assert ("build_packet" in step["buttons"]) == ("fax_payer" in step["buttons"]) == ("build the letter" in " ".join(step["steps"])), f["carc"]
        got[f["carc"]] = ("fax_payer" in step["buttons"], send(site, f["finding_id"])["code"])
    letter, person = (True, "check_plan"), (False, "not_appealable")
    assert got == {"50": letter, "16": letter, "97": letter, "197": person, "109": person, "29": person, "18": person}


def test_the_drawer_says_what_to_check_and_how_to_work_it(site):
    fid = aetna(site)["open"]["finding_id"]
    got = panel(site, fid)
    assert got["finding"]["longer"]["words"] == AETNA_WORDS and got["finding"]["work_state"] == "expired"
    said = got["explain"]["verdict"]["sentence"]
    assert said.startswith("Expired: the last window closed on Sep 6, 2026") and said.endswith(AETNA_WORDS), said
    step = got["explain"]["next_step"]
    assert step["headline"] == "Check the plan first." and "Nothing can be recovered" not in step["action"]
    assert "If this plan is fully insured, Aetna gives 2 years: until Mar 10, 2028." in step["action"]
    assert step["steps"][0] == codes.LONGER_WINDOWS["aetna_insured"]["how"]
    assert "press Started" in step["steps"][1] and "mark it Sent" in step["steps"][1] and "lost to the deadline" in step["steps"][-1]
    assert (step["deadline"], step["basis"], step["expected_cents"]) == (UNTIL, codes.LONGER_WINDOWS["aetna_insured"]["name"], 12000)
    assert step["buttons"] == ["build_packet", "fax_payer", "copy_instructions", "mark_sent", "log_outcome"] and step["appeal_ok"] is False
    # the What to do line of the export and of Ask is this step
    assert got["finding"]["next_step"] == step["action"]
    # the other expired items read as they did
    for other in items(site, state="expired"):
        if not other["longer"]:
            step = panel(site, other["finding_id"])["explain"]["next_step"]
            assert step["action"].startswith("Nothing can be recovered: the last window closed on") and step["buttons"] == ["log_outcome"]
            assert step["deadline"] is None and step["expected_cents"] == 0


def test_the_drawer_after_started_gives_the_appeal_under_the_longer_window_at_once(site):
    """Until the next analysis the panel said to work it as its reason says, and nothing of the window it is worked under."""
    three = aetna(site)
    fid = three["open"]["finding_id"]
    assert site.c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "seen_status": "open"}, headers=XHR).status_code == 200
    ex = panel(site, fid)["explain"]
    assert (ex["verdict"]["state"], ex["verdict"]["rule"], ex["state"]["by_person"]) == ("work_now", "person_started", True)
    step = ex["next_step"]
    assert step["route"] == "appeal" and "build_packet" in step["buttons"] and step["deadline"] == UNTIL and step["appeal_ok"] is True
    assert "the payer's longer window is open until Mar 10, 2028 (Aetna's 2 years for a fully insured plan)" in step["action"]
    # what the next analysis stores for an item started the same way says the same
    later = panel(site, three["after"]["finding_id"])["explain"]["next_step"]
    assert (later["action"], later["deadline"], later["buttons"]) == (step["action"], step["deadline"], step["buttons"])
    # any other expired item a person starts keeps the state the analysis stored until the next one
    other = next(r for r in items(site, state="expired") if not r["longer"] and r["payer_group"] == ONE_WINDOW)
    assert site.c.post(f"/api/findings/{other['finding_id']}/status", json={"status": "in_progress", "seen_status": "open"},
                       headers=XHR).status_code == 200
    ex = panel(site, other["finding_id"])["explain"]
    assert ex["verdict"]["state"] == "expired" and not ex["state"].get("by_person")


# ------------------------------------------------------------------------------------------------------------------- the pages
HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture
def drawn(site):
    """The pages themselves (tests/longer_window_page.js), asking this site on a port of this machine."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    import uvicorn
    filled(site)
    number(site)
    fid = aetna(site)["open"]["finding_id"]
    packet(site, fid)
    # the port is held from here on, so no other run on this machine takes it, and a page that asks before the site is up waits
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(64)
    srv = uvicorn.Server(uvicorn.Config(site.api.app, log_level="warning", lifespan="off"))
    th = threading.Thread(target=srv.run, kwargs={"sockets": [sock]}, daemon=True)
    th.start()
    try:
        res = subprocess.run(["node", os.path.join(HERE, "longer_window_page.js"), os.path.join(os.path.dirname(HERE), "remitwatch", "static"),
                              str(sock.getsockname()[1]), fid], capture_output=True, text=True, timeout=300)
    finally:
        srv.should_exit = True
        th.join(timeout=20)
        sock.close()
    assert res.returncode == 0, res.stderr[-3000:]
    return fid, json.loads(res.stdout.strip().splitlines()[-1])


def test_a_person_finds_checks_and_works_a_marked_item_from_the_pages(site, drawn):
    fid, out = drawn
    # the fax asks for the check first, and goes on that answer alone (and on the note's own, as every appeal does)
    asked, posts = out["fax"]["asked"], out["fax"]["posts"]
    assert AETNA_WORDS in asked[0][0] and [a[1] for a in asked] == ["The longer window covers it: fax it", "the note"], out["fax"]
    assert out["fax"]["sent"] == [fid] and len(site.line.to(PAYER_FAX)) == 1 and "plan_checked" not in posts[0], out["fax"]
    assert [p.get("plan_checked") for p in posts[1:]] == [True, True] and posts[-1]["note_checked"] is True, out["fax"]
    marked = {r["finding_id"]: r for r in items(site) if r["longer"]}
    assert fid not in marked and len(marked) == 2            # its fax went out at the end of the walk: it is Sent now
    ids = set(marked) | {fid}
    # Work now shows none of them; beside Expired, their count with its dollars, and one click opens just them
    assert not out["work"]["notes"] and not ids & {r["id"] for r in out["work"]["rows"]}
    assert out["work"]["link"]["text"].startswith("3 of them, $") and out["work"]["link"]["text"].endswith("may still be inside a longer window")
    assert "Expired" in out["work"]["quiet"] and out["work"]["link"]["text"] in out["work"]["quiet"]
    assert {k: out["goes"][k] for k in ("state", "deadline", "status")} == {"state": "expired", "deadline": "longer", "status": "all"}
    got = out["longer"]
    assert {r["id"] for r in got["rows"]} == ids == {n["id"] for n in got["notes"]}
    row, note = next(r for r in got["rows"] if r["id"] == fid), next(n for n in got["notes"] if n["id"] == fid)
    assert (row["l1"], row["l2"]) == ("Window closed Sep 6", "maybe until Mar 10, 2028") and row["title"] == AETNA_WORDS
    assert note["text"] == AETNA_WORDS and "administered by Aetna" in note["how"]
    assert got["chips"] == ["Expired, a longer window may be open \u2715"] and got["on"] == [got["link"]["text"]]
    assert ["longer", "Expired, a longer window may be open", True] in out["options"]
    # its rows are work: Start, and Started or Sent for the ticked ones, never a fax for all of them at once
    assert got["start"] == "Start" and got["bulk"] == ["in_progress", "appealed", "dismissed", "open"]
    assert out["work"]["bulk_fax"] and out["work"]["everything"] and not got["bulk_fax"] and not got["everything"]
    assert out["batch"] == {"work": True, "longer": False}              # nor all their visit notes at once
    assert got["kinds"] and all(k.startswith("Check first whether the longer window covers it") for k in got["kinds"])
    assert out["kind_line"] and out["kind_line"][0].startswith("What to do: Check first whether the longer window covers it")
    assert out["start_longer"] == {"asked": [], "ids": sorted(ids)}
    # among every item, the ones whose windows closed for good are left out of the press and the marked ones are not
    shut = {r["id"] for r in out["every"]["rows"] if r["closed"] and not r["longer"]}
    assert shut and ids == {r["id"] for r in out["every"]["rows"] if r["longer"]}
    assert len(out["start_every"]["asked"]) == 1 and out["start_every"]["asked"][0].startswith(f"{len(shut)} items have a closed filing window")
    assert ids <= set(out["start_every"]["ids"]) and not shut & set(out["start_every"]["ids"])
    # the whole Expired list is still past working, with the words under the marked ones
    assert out["expired"]["start"] is None and out["expired"]["bulk"] == ["dismissed", "open"] and out["expired"]["on"] == ["Expired " + str(len(out["expired"]["rows"]))]
    assert {n["id"] for n in out["expired"]["notes"]} == ids and len(out["expired"]["rows"]) > len(ids)
    # a payer with none of them: its Expired list says nothing of a longer window, and the filter's own list says none
    assert out["none"]["expired"]["rows"] and out["none"]["expired"]["link"] is None, out["none"]
    assert not out["none"]["longer"]["rows"] and out["none"]["longer"]["link"]["text"] == "0 of them may still be inside a longer window", out["none"]
    # the choice carries its state with it, and leaving either leaves both
    assert out["to"] == {"week": {"state": "todo", "status": "all", "deadline": "week"}, "any": {"state": "expired", "status": "all", "deadline": ""},
                         "closed": {"state": "expired", "status": "all", "deadline": "expired"},
                         "waiting": {"state": "waiting", "status": "all", "deadline": ""}, "expired": {"state": "expired", "status": "all", "deadline": "longer"},
                         "longer": {"state": "expired", "status": "all", "deadline": "longer"}}
    # the panel: closed on the day the row says, a longer one maybe open; the step is the check, its buttons do the work
    assert out["due"] == {"label": "Window closed", "day": CLOSED, "words": "a longer one may be open until Mar 10, 2028", "now": False}
    assert "Check the plan first." in out["box"]["text"] and "Nothing can be recovered" not in out["box"]["text"]
    assert {"build_packet", "copy_instructions", "mark_sent"} <= set(out["box"]["buttons"])
    assert "expected back" not in out["box"]["text"] and "At stake $120.00" in out["box"]["text"]
    own = out["plain_box"]["text"]
    assert own.count(AETNA_WORDS) == 1 and out["plain_box"]["letter"] and "Nothing to send" not in own
    assert "What to do if it covers this item: Appeal with the visit note" in own and "Window closed Sep 6, 2026" in own and "File by" not in own, own


# ----------------------------------------------------------------------------------------------------------------------- Ask
AETNA_DAYS = ("Past the 180 days Aetna gives most plans. If this plan is fully insured, Aetna gives 2 years: until [in 472 days]. "
              "Check the plan first.")


def asked(site, tool, **args):
    """What Ask's tool answers on the day the pages are read."""
    from remitwatch import api_chat, runtime
    site.monkeypatch.setattr(runtime, "practice_today", lambda *a, **k: TODAY)
    got, err = api_chat.run_tool(tool, args, {"files": []})
    return got["error"] if err else got


def test_ask_counts_and_lists_the_marked_items_as_the_page_does(site):
    from remitwatch import api_chat
    rows = items(site, deadline="longer")
    n, dollars = len(rows), sum(r["shortfall_cents"] for r in rows) / 100
    part = {"items": n, "dollars": dollars, "words": api_chat.LONGER_WORDS}
    # the filter by its own name, with the list Expired named or not: the page's list
    for args in ({"list": "expired", "deadline": "longer"}, {"deadline": "longer"}):
        got = asked(site, "count", **args)
        assert (got["items"], got["dollars"], got["list"]) == (n, dollars, api_chat.LIST_WORDS["expired"]), args
        listed = asked(site, "list_items", **args)
        assert {r["id"] for r in listed["items"]} == {r["finding_id"] for r in rows} and listed["in_list"]["items"] == n, args
        assert sum(g["items"] for g in asked(site, "group", by="payer", **args)["groups"]) == n, args
    # with another list it would answer 0, and that would be said as "none"
    for other in ("work_now", "waiting", "all_listed"):
        assert "with the list expired" in asked(site, "count", list=other, deadline="longer"), other
    # beside what expired, and beside what is left to work: how much of it a longer window may still cover
    assert asked(site, "count", list="expired")["longer_window"] == part == asked(site, "group", by="payer", list="expired")["longer_window"]
    left = asked(site, "count")
    assert left["expired"]["longer_window"] == part and left["expired"]["items"] == len(items(site, state="expired")) > n
    assert asked(site, "group", by="service", list="all_listed")["expired"]["longer_window"] == part
    # and nothing of it where there is none
    assert "longer_window" not in asked(site, "count", list="expired", payer=ONE_WINDOW) | asked(site, "count", payer=ONE_WINDOW)["expired"]


def test_ask_says_of_a_marked_item_what_its_row_and_panel_say(site):
    marked = {r["finding_id"]: r for r in items(site, deadline="longer")}
    fid = aetna(site)["open"]["finding_id"]
    rows = {r["id"]: r for r in asked(site, "list_items", list="expired", limit=50)["items"]}
    assert set(marked) < set(rows) and {k for k, r in rows.items() if "longer_window" in r} == set(marked)
    window = {"words": AETNA_DAYS, "how_to_tell": codes.LONGER_WINDOWS["aetna_insured"]["how"], "days_left": 472}
    one = asked(site, "item", id=fid)
    for got in (rows[fid], one):
        assert got["longer_window"] == window and got["due"] == "Window closed 79 days ago; a longer one may be open, 472 days left"
    assert one["what_to_do"] == "Check the plan first. " + AETNA_DAYS.removesuffix(" Check the plan first.")
    assert one["verdict"]["headline"].startswith("Expired") and AETNA_DAYS in " ".join(str(v) for v in one["verdict"].values())
    assert one["next_step"]["headline"] == "Check the plan first." and one["next_step"]["days_left"] == 472
    # a date of one claim never reaches the model, only the days to it
    assert not any(d in json.dumps([rows, one]) for d in ("2028", "Mar 10", "Sep 6"))
    # once a person takes it up, it carries the mark no more, and is dated by the longer window
    assert site.c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "seen_status": "open"}, headers=XHR).status_code == 200
    one = asked(site, "item", id=fid)
    assert "longer_window" not in one and one["due"] == "Dispute by: late, in 472 days" and one["state"] == "work_now"


def test_a_file_ask_writes_names_the_longer_window_of_each_item(site):
    from remitwatch import api_chat, runtime
    site.monkeypatch.setattr(runtime, "practice_today", lambda *a, **k: TODAY)
    marked = {r["patient_control_number"]: r["longer"]["words"] for r in items(site, deadline="longer")}
    got = api_chat._full_list({"deadline": "longer", "payer": "Aetna"})
    assert got["title"] == "Expired, a longer window may be open: Aetna"
    at = got["columns"].index("Longer window")
    assert {r[got["columns"].index("Claim ID")]: r[at] for r in got["rows"]} == {k: v for k, v in marked.items() if "Aetna" in v}
    assert got["columns"][:at] == api_chat.LIST_COLUMNS
    every = api_chat._full_list({"list": "expired"})
    assert sorted(r[at] for r in every["rows"] if r[at]) == sorted(marked.values()) and len(every["rows"]) > len(marked)
    # a list with none of them keeps its columns
    assert api_chat._full_list({"list": "expired", "payer": ONE_WINDOW})["columns"] == api_chat.LIST_COLUMNS == api_chat._full_list({})["columns"]


def test_ask_is_told_to_read_the_longer_window_and_not_the_label(site):
    """The label of a rule can name a longer window that ended, or one that never covers the item: only the item's own mark counts."""
    from remitwatch import api_chat, ask_query, ask_rates
    said = api_chat.system_prompt()
    assert "nothing can be recovered, unless it carries longer_window" in said and "deadline_basis names a longer window" not in said
    assert "except" in api_chat.EXPIRED_WORDS and "longer_window" in api_chat.EXPIRED_WORDS and "longer window" in ask_rates.OPEN_AND_EXPIRED
    assert "longer_until" in ask_query.TABLES["findings"] and "longer_window" in api_chat.DAYS_WORDS


def test_every_list_of_filing_dates_offers_it_in_the_same_words():
    """The Work list's choice, the Explorer's and Ask's title."""
    from remitwatch import api_chat
    words = api_chat.DEADLINE_WORDS["longer"]
    static = os.path.join(os.path.dirname(HERE), "remitwatch", "static")
    texts = {name: open(os.path.join(static, name), encoding="utf-8").read() for name in ("today.js", "index.html")}
    assert f"['longer','{words}']" in texts["today.js"] and texts["index.html"].count(f">{words}</option>") == 1
