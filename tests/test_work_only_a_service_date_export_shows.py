"""Work done in EMA that no weekly report shows (found on 29 Dec 2026, before the practice's new reports were pulled).

EMA's A/R lists only open balances. Its Production report by Posted Date lists only claims with something new posted. So an appeal sent on a claim
EMA has written off shows on neither until the payer answers; only an export of Production by Service Date shows it. While the weekly reports
arrive, everything looks fresh, and yet nobody can see that those items were worked. The banner has to say so, with the dollars and what to pull."""
import json
import sqlite3

import pytest

from remitwatch import selfcheck as sc
from tests.test_selfcheck import TODAY, _env, add_item, remit, store     # noqa: F401  (the store on both hosts; the self-check's own setting)

SERVICE = dict(scope="service", svc_lo="2025-01-01", svc_hi="2026-11-20")
POSTED = dict(scope="posted", svc_lo="2025-02-03", svc_hi="2026-11-19", posted_lo="2026-10-16", posted_hi="2026-11-20")


def report(c, fid, kind="production", *, as_of="2026-11-20", received=None, status="current", **box):
    row = dict({"file_id": fid, "report": kind, "status": status, "as_of": as_of, "received_at": f"{received or as_of}T12:00:00+00:00",
                "svc_lo": "2026-01-01", "svc_hi": "2026-11-20", "scope": "service"}, **box)
    c.execute(f"INSERT INTO ema_report_files ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    c.commit()


def on_the_ar(c, link, as_of="2026-11-20"):
    c.execute("INSERT INTO ema_ar (file_id, row_no, as_of, svc_year, link, balance_cents) VALUES ('a1', ?, ?, '2026', ?, 5000)",
              (link or 999, as_of, link))
    c.commit()


@pytest.fixture
def world(store):     # noqa: F811
    """Fresh remittances, a fresh A/R, and one item to work whose EMA claim the A/R does not list."""
    c = store.conn
    remit(c, "2026-11-18", "ZZ00T0001C001", [("99213", 150, 80)])
    report(c, "a1", "ar_report")
    on_the_ar(c, None)
    add_item(c, "F-off", shortfall_cents=7000, ema_link=11, service_date="2026-03-02")
    return c


def said(c, today=TODAY):
    b = sc.blindness(c, today=today)
    return next((s for s in b["sources"] if s["source"] == "service_date"), None), b


def test_a_month_of_posted_date_exports_alone_is_said_with_its_dollars(world):
    report(world, "p1", as_of="2026-09-30", **SERVICE)
    report(world, "p2", **POSTED)
    got, b = said(world)
    assert got and (got["items"], got["cents"], got["since"], got["years"]) == (1, 7000, "2026-09-30", ["2026"]), b
    assert got["text"] == ("EMA's A/R does not list the claim of 1 item to work ($70): only its Production report by Service Date shows an appeal sent "
                           "on it. The newest one on file runs to Sep 30, 2026. Pull it by Service Date for 2026."), got["text"]
    assert b["blind"] and got["text"] in b["banner"] and got["text"] in b["lines"] and b["cents"] == 7000 and b["since"] == "2026-09-30"
    assert sc.meta_get(world, sc.K_BLIND)["sources"] == json.loads(json.dumps(b["sources"]))


@pytest.mark.parametrize("days_old,said_so", [(35, False), (36, True)])
def test_a_months_grace_and_no_more(world, days_old, said_so):
    from remitwatch.ema_checks import _add
    report(world, "p1", as_of=_add(TODAY, -days_old), **SERVICE)
    report(world, "p2", **POSTED)
    assert bool(said(world)[0]) is said_so


def test_a_quiet_years_file_counts_from_the_day_it_was_pulled(world):
    """Few things are still posted on an older year, so the newest posting in its file can be weeks older than the export. The files that
    arrived with it show when it was pulled; the day it arrived does not (a file can lie around for weeks before anyone loads it)."""
    report(world, "p1", as_of="2026-10-10", received="2026-11-02", scope="service", svc_lo="2026-01-01", svc_hi="2026-06-30")
    report(world, "p2", **POSTED)
    assert said(world)[0]["since"] == "2026-10-10"
    report(world, "p3", as_of="2026-11-01", received="2026-11-02", scope="service", svc_lo="2026-07-01", svc_hi="2026-11-01")
    assert said(world)[0] is None
    world.execute("UPDATE ema_report_files SET as_of='2026-09-01' WHERE file_id='p1'")
    world.commit()                       # two months older than the file it came with: an old export
    assert said(world)[0]["since"] == "2026-09-01"
    world.execute("UPDATE ema_report_files SET as_of='2026-10-10' WHERE file_id='p1'")
    world.commit()
    assert said(world)[0] is None
    world.execute("UPDATE ema_report_files SET received_at=NULL WHERE file_id IN ('p1', 'p3')")
    world.commit()                       # nothing says that they arrived together
    assert said(world)[0]["since"] == "2026-10-10"


def test_an_export_of_another_year_shows_nothing_of_this_one(world):
    report(world, "p1", scope="service", svc_lo="2025-01-01", svc_hi="2025-12-31")
    report(world, "p2", **POSTED)
    got, b = said(world)
    assert (got["items"], got["since"], got["years"]) == (1, None, ["2026"])
    assert "No such report on file covers the visit" in got["text"] and "Pull it by Service Date for 2026" in got["text"], got["text"]
    assert b["blind"] and b["since"] is None


def test_the_years_are_named_and_the_oldest_day_counts(world):
    add_item(world, "F-older", shortfall_cents=3000, ema_link=12, service_date="2025-06-02")
    report(world, "p0", as_of="2026-08-31", scope="service", svc_lo="2025-01-02", svc_hi="2025-12-31")
    report(world, "p1", as_of="2026-09-30", scope="service", svc_lo="2026-01-02", svc_hi="2026-09-30")
    report(world, "p2", **POSTED)
    got, _b = said(world)
    assert (got["items"], got["cents"], got["since"], got["years"]) == (2, 10000, "2026-08-31", ["2025", "2026"])
    assert got["text"] == ("EMA's A/R does not list the claims of 2 items to work ($100): only its Production report by Service Date shows an appeal sent "
                           "on them. The newest one on file runs to Aug 31, 2026. Pull it by Service Date for 2025 and 2026, one file for each year."), got["text"]


def test_a_year_never_pulled_is_named_beside_an_old_one(world):
    for n, day in enumerate(("2023-05-02", "2024-06-03"), 20):
        add_item(world, f"F-{n}", shortfall_cents=1000, ema_link=n, service_date=day)
    report(world, "p1", as_of="2026-09-30", scope="service", svc_lo="2026-01-02", svc_hi="2026-09-30")
    report(world, "p2", **POSTED)
    got, _b = said(world)
    assert (got["items"], got["cents"], got["since"], got["years"]) == (3, 9000, "2026-09-30", ["2023", "2024", "2026"])
    assert ("The newest one on file runs to Sep 30, 2026; none covers the visits of 2023 and 2024. Pull it by Service Date for 2023, 2024 and 2026, "
            "one file for each year.") in got["text"], got["text"]


@pytest.mark.parametrize("change", [
    "the A/R lists the claim", "EMA has no such claim", "it waits", "it is finished", "the owner's question", "it left the archive", "money paid back",
    "the patient's own money"])
def test_only_items_a_biller_works_and_no_weekly_report_shows(world, change):
    report(world, "p1", as_of="2026-09-30", **SERVICE)
    report(world, "p2", **POSTED)
    if change == "the A/R lists the claim":
        on_the_ar(world, 11)
    else:
        world.execute("UPDATE findings SET " + {
            "EMA has no such claim": "ema_link = NULL", "it waits": "work_state = 'waiting'", "it is finished": "work_state = 'done', status = 'resolved'",
            "the owner's question": "signal = 'FEE_SKIM'", "it left the archive": "stale = 1", "money paid back": "category = 'overpayment'",
            "the patient's own money": "state_rule = 'patient_paid_co'"}[change])          # (no insurer owes it: it is not on the billers' page)
        world.commit()
    got, b = said(world)
    assert got is None and not b["blind"], b


def test_while_the_whole_report_is_old_the_banner_says_it_once(world):
    """Every item to work may then be worked already, these too: one sentence, one sum."""
    report(world, "p1", as_of="2026-09-30", **SERVICE)
    got, b = said(world)
    assert got is None and [s["source"] for s in b["sources"]] == ["production"] and b["cents"] == 7000


def test_beside_an_old_ar_the_same_items_count_once(world):
    report(world, "p1", as_of="2026-09-30", **SERVICE)
    report(world, "p2", **POSTED)
    world.execute("UPDATE ema_report_files SET as_of='2026-11-01' WHERE file_id='a1'")
    world.execute("UPDATE ema_ar SET as_of='2026-11-01'")
    world.commit()
    got, b = said(world)
    assert got and {s["source"] for s in b["sources"]} == {"ar", "service_date"} and b["cents"] == 7000, b


def test_a_practice_without_ema_reports_hears_nothing_of_them(store):     # noqa: F811
    c = store.conn
    remit(c, "2026-11-18", "ZZ00T0001C001", [("99213", 150, 80)])
    add_item(c, "F-off", shortfall_cents=7000, ema_link=11, service_date="2026-03-02")
    assert said(c)[0] is None


def test_the_pages_own_line_says_the_same_before_the_first_self_check(world, monkeypatch):
    """The banner of a store whose run stored no figure yet (api_ema.blind_spot)."""
    from remitwatch import api_ema, runtime
    monkeypatch.setattr(runtime, "practice_today", lambda offset=0: TODAY)
    report(world, "p1", as_of="2026-09-30", **SERVICE)
    report(world, "p2", **POSTED)
    world.row_factory = sqlite3.Row
    b = api_ema.blind_spot(world, {"n": 1, "cents": 7000})
    assert (b["source"], b["blind"], b["cents"], b["since"]) == ("run", True, 7000, "2026-09-30") and len(b["lines"]) == len(b["parts"]) == 1, b
    assert "Production report by Service Date" in b["lines"][0]
    world.execute("UPDATE ema_ar SET as_of='2026-11-01'")             # beside an old A/R the same items are counted once
    b = api_ema.blind_spot(world, {"n": 1, "cents": 7000})
    assert b["cents"] == 7000 and len(b["lines"]) == 2 and len(b["parts"]) == 1, b
    world.execute("UPDATE ema_ar SET as_of='2026-11-20'")
    world.execute("UPDATE ema_report_files SET as_of='2026-09-30' WHERE file_id='p2'")        # with the whole report old, its line says it all
    b = api_ema.blind_spot(world, {"n": 1, "cents": 7000})
    assert [f["feed"] for f in b["feeds"] if f["stale"]] == ["production"] and "by Service Date" not in json.dumps(b["lines"]), b["lines"]
    world.execute("UPDATE ema_report_files SET as_of='2026-11-20' WHERE file_id IN ('p1', 'p2')")
    b = api_ema.blind_spot(world, {"n": 1, "cents": 7000})
    assert not b["blind"] and b["lines"] == [] and b["cents"] == 0, b
