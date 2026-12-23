"""Open and Expired on Who & what and Payers & rates (GET /api/breakdown, /api/payers, /api/providers), on Progress by payer,
on the Overview's tiles and in the weekly summary: what can still be asked for, and beside it what is past every date to
ask for it. "Open" on these pages held both, so money that nobody can get back read as money to chase. What each test
holds, on the server's store and on the serverless host's copy:
- Open less Expired and Expired add up to every open dollar, on each row and in the totals, and nothing is in both;
- what the analysis found done or accepted is in neither, though nobody closed it: it asks for no work, and "what can still be
  asked for" held it (about half of the figure on real money). It is a part of its own, named and listed, so what nobody closed
  is always in exactly one part;
- a click on a figure lists the very items the figure counts, whatever the page is narrowed to and whatever the row is
  (a row with no value too), and the export of that list holds the same items and says which of them expired;
- the rows go by what is left without the expired money, so no payer or clinician leads on money that is gone;
- a figure that does not read is refused in words, and never answered with every item.

The rows are invented and written in by hand, the way the analysis writes them."""
from __future__ import annotations

import csv
import hashlib
import inspect
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import types
import urllib.request

import pytest

from remitwatch import report
from tests.test_ask_rates import _host, built, get     # noqa: F401  (built: a store the analysis has run on)
from tests.test_runlog import make_store

STATIC = os.path.join(os.path.dirname(report.__file__), "static")

HERE = os.path.dirname(os.path.abspath(__file__))
NPI_A, NPI_B = "1777777772", "1999999999"
ACORN, BIRCH, CEDAR = "Acorn Health", "Birch Mutual", "Cedar Plan"
KIND = {ACORN: "commercial", BIRCH: "medicare_advantage", CEDAR: "commercial"}
STILL = ("open", "in_progress", "appealed")
SETTLED = ("done", "accepted")          # the analysis's own words for an item that asks for no work, whatever its status
CLAIMS = ("downcoding", "bundling", "denial", "underpayment")
# (signal, category, code billed): the owner's work among them (DENIED_ENROLLMENT, SECOND_RATE, CONTRACT_RATE_GAP)
KINDS = (("DENIED_OTHER", "denial", "99213"), ("DENIED_ENROLLMENT", "denial", "99214"), ("DOWNCODE_SVC06", "downcoding", "99214"),
         ("DOWNCODE_SVC06", "downcoding", "11102"), ("CODE_CHANGED", "downcoding", "17000"), ("BUNDLED_EM", "bundling", "99213"),
         ("UNDERPAID_VS_OWN_RATE", "underpayment", "17000"), ("SECOND_RATE", "underpayment", "99213"),
         ("CONTRACT_RATE_GAP", "contract", None), ("PAYMENT_FEE", "fees", None))
STATUSES = ("open", "open", "open", "open", "in_progress", "appealed", "resolved", "lost", "dismissed")


def rows_of() -> list[dict]:
    """180 findings: every kind at every status, about a fifth of what nobody closed done or accepted all the same and a third of
    the rest expired, over three payers, two clinicians and none, two years paid, a plan on some, every mix the same on each run.
    One of each closed status still holds the state
    the run gave it while it was open: a closed item is never money that expired. Then one the rules no longer find and one
    with no payment date, which no figure on Who & what counts."""
    out = []
    for i in range(180):
        def pick(what: str, of: tuple):
            return of[int(hashlib.sha256(f"{what}-{i}".encode()).hexdigest(), 16) % len(of)]
        signal, category, code = KINDS[i % len(KINDS)]
        status, payer, month = pick("status", STATUSES), pick("payer", (ACORN, BIRCH, CEDAR)), pick("month", ("2025-11", "2026-02", "2026-03"))
        state = {"resolved": "done", "lost": "accepted", "dismissed": "accepted"}.get(status) or \
            pick("settled", (None, None, None, "done", None, None, None, None, "accepted", None)) or \
            pick("state", ("expired", "waiting" if status == "appealed" else "work_now", "cant_check"))
        out.append({"finding_id": f"{0xE0000 + i:024x}", "signal": signal, "category": category, "severity": "medium",
                    "actionable": "correct_and_resubmit" if signal in ("BUNDLED_EM", "CODE_CHANGED") else "appeal",
                    "title": f"Invented {signal.lower()}", "payer_group": payer, "payer_kind": KIND[payer], "status": status, "work_state": state,
                    "rendering_provider_npi": None if category in ("contract", "fees") else pick("who", (NPI_A, NPI_B, None)),
                    "rendering_provider_name": None, "provider_tier": "physician", "procedure_code": code, "billed_code": code,
                    "original_procedure_code": None, "plan": pick("plan", (None, "PPO", "")), "month": month, "year": month[:4], "service_month": month,
                    "service_date": month + "-05", "payment_date": month + "-20", "shortfall_cents": 1000 + 100 * i, "charge_cents": 90000,
                    "appeal_deadline": "2025-01-01" if state == "expired" else pick("until", ("2099-01-01", None, "2099-01-01", "2025-06-01")),
                    "recovered_cents": 700 + i if status == "resolved" else None, "stale": 0, "line_key": f"line-{i:03d}",
                    "modifier_class": pick("modifier", ("25", None)), "pos_class": "office", "code_category": "visit" if code and code[0] == "9" else None,
                    "carc": pick("carc", ("50", "97", None)), "level_drop": 1 if signal == "DOWNCODE_SVC06" and code == "99214" else None,
                    "code_pair": "99214>99213" if signal == "DOWNCODE_SVC06" and code == "99214" else None, "location": None, "diagnosis": None})
    for status in ("resolved", "lost", "dismissed"):
        for act in ("appeal", "correct_and_resubmit"):
            next(r for r in out if (r["status"], r["actionable"]) == (status, act) and r["category"] in CLAIMS and not owners(r))["work_state"] = "expired"
    out.append(dict(out[0], finding_id=f"{0xF0001:024x}", stale=1, status="open", work_state="expired", shortfall_cents=50000))
    out.append(dict(out[0], finding_id=f"{0xF0002:024x}", month=None, status="open", work_state="expired", shortfall_cents=60000))
    return out


def put(conn, items: list[dict]) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    conn.execute("DELETE FROM findings")
    for r in items:
        r = {k: v for k, v in r.items() if k in cols}
        conn.execute(f"INSERT INTO findings ({','.join(r)}) VALUES ({','.join('?' * len(r))})", tuple(r.values()))


def fill(db: str, items: list[dict]) -> None:
    with sqlite3.connect(db) as conn:
        put(conn, items)
    conn.close()


@pytest.fixture(params=["server", "serverless"])
def site(request, built, tmp_path, monkeypatch):      # noqa: F811
    db = str(tmp_path / "s.sqlite")
    shutil.copyfile(built, db)
    items = rows_of()
    fill(db, items)
    host = _host(monkeypatch, db, tmp_path, request.param)
    return types.SimpleNamespace(**vars(host), items=items, db=db)


def fig(page: str, part: str = "all", **kw) -> str:
    return json.dumps(dict({"page": page, "part": part}, **kw))


def listed(site, figure: str, **kw) -> tuple[int, int]:
    got = get(site, "/api/findings", figure=figure, status="all", limit=1, **kw)
    return got["total"], got["shortfall_cents"] or 0


def held(site, figure: str) -> tuple[int, int]:
    """The same list without the rest of the answer (the filter every list, count and export shares), for the long rounds."""
    w, params = site.api._filters(None, None, None, None, "all", None, None, None, None, None, None, figure=figure)
    got = site.api.one(f"SELECT COUNT(*) n, COALESCE(SUM(shortfall_cents),0) cents FROM findings{w}", tuple(params))
    return got["n"], got["cents"]


def owners(r: dict) -> bool:
    return r["signal"] in ("DENIED_ENROLLMENT", "SECOND_RATE", "CONTRACT_RATE_GAP")


def asks(r: dict) -> bool:
    """Nobody closed it, and the analysis did not find it done or accepted: what a page may call open, what expired with it."""
    return r["status"] in STILL and r["work_state"] not in SETTLED


def add(items) -> tuple[int, int]:
    items = list(items)
    return len(items), sum(r["shortfall_cents"] for r in items)


def who_parts(r: dict) -> dict:
    """The figures of a row of Who & what, as the page draws them: (items, dollars) of each part."""
    return {"all": (r["n"], r["cents"]), "open": (r["open_n"] - r["expired_n"], r["open_cents"] - r["expired_cents"]),
            "expired": (r["expired_n"], r["expired_cents"]), "settled": (r["settled_n"], r["settled_cents"]), "live": (r["live_n"], r["live_cents"])}


# ---------------------------------------------------------------------------------------------------------- Who & what
def test_open_and_expired_add_up_to_every_open_dollar_on_who_and_what(site):
    base = [r for r in site.items if r["category"] in CLAIMS and r["month"] and not r["stale"]]
    for status, want in (("open", [r for r in base if r["status"] == "open"]), ("active", [r for r in base if r["status"] != "dismissed"])):
        page = get(site, "/api/breakdown", dim="payer", family="all", status=status)
        still = [r for r in want if asks(r)]
        gone = [r for r in still if r["work_state"] == "expired"]
        assert gone and len(gone) < len(still)
        over = [r for r in want if r["status"] in STILL and r not in still]                  # done or accepted: in neither, its own part
        assert {r["work_state"] for r in over} == set(SETTLED)
        t = page["total"]
        assert (t["n"], t["cents"]) == add(want) and (t["open_n"], t["open_cents"]) == add(still)
        assert (t["expired_n"], t["expired_cents"]) == add(gone) and (t["settled_n"], t["settled_cents"]) == add(over)
        for k in ("n", "cents", "open_n", "open_cents", "expired_n", "expired_cents", "settled_n", "settled_cents"):
            assert sum(r[k] for r in page["rows"]) == t[k], k
        for r in page["rows"]:
            mine = [x for x in still if x["payer_group"] == r["k1"]]
            assert who_parts(r)["open"] == add(x for x in mine if x["work_state"] != "expired") and who_parts(r)["expired"] == \
                add(x for x in mine if x["work_state"] == "expired")
            assert who_parts(r)["settled"] == add(x for x in over if x["payer_group"] == r["k1"])


DIMS = ("provider", "payer", "payer_kind", "plan", "billed_code", "paid_code", "code_pair", "level_drop", "signal", "category", "month", "quarter",
        "year", "modifier", "pos", "tier", "location", "diagnosis", "carc", "status", "code_category", "action", "handling")


def test_a_click_on_a_figure_of_who_and_what_lists_the_items_it_counts(site):
    """Every way to cut the table, every row of it, the ones with no value too: the list behind each figure is as long and
    as large as the figure."""
    assert set(DIMS) == set(get(site, "/api/breakdown", dim="payer")["dims"])
    for dim in DIMS:
        page = get(site, "/api/breakdown", dim=dim, family="all", status="active")
        assert page["rows"], dim
        for r in page["rows"]:
            row = dict(family="all", status="active", keys=[[dim, r["k1"]]])
            want = who_parts(r)
            for part in ("all", "open", "expired", "settled"):
                assert held(site, fig("who", part, **row)) == want[part], (dim, r["k1"], part)
            if dim == "payer":              # every part, through the list as the page asks for it
                assert all(listed(site, fig("who", part, **row)) == want[part] != (0, 0) for part in want), (r, want)
                assert listed(site, fig("who", "lost", **row))[0] == r["lost_n"] > 0
                paid = get(site, "/api/findings", status="all", figure=fig("who", "paid", **row))       # what came back, beside what was asked for
                assert (paid["total"], paid["parts"]["paid"]) == (r["resolved_n"], {"n": r["resolved_n"], "cents": r["recovered_cents"]}) and paid["total"]


NARROWED = [dict(family="denial", status="open"), dict(family="downcoding", status="active"), dict(family="code_change", status="active"),
            dict(family="bundling", status="open", year="2026"), dict(family="all", status="open", payer=ACORN, year="2025"),
            dict(family="all", status="active", provider=NPI_A, month_from="2026-02", month_to="2026-02"),
            dict(family="all", status="open", plan="PPO"), dict(family="underpayment", status="open", code="17000"),
            dict(family="all", status="resolved"), dict(family="all", status="dismissed"), dict(family="all", status="open", signal="DENIED_OTHER")]


def test_the_list_behind_a_figure_follows_what_the_page_is_narrowed_to(site):
    """The list under the table left out the months, took another year (the service's, not the payment's), held every status
    and what the rules no longer find, and read another set of downcoding than the table's."""
    seen = set()
    for filters in NARROWED:
        page = get(site, "/api/breakdown", dim="payer", dim2="signal", **filters)
        assert page["rows"], filters
        for part, want in who_parts(dict(page["total"], live_n=None, live_cents=None)).items():
            if part != "live":
                assert held(site, fig("who", part, **filters)) == want, (filters, part)
        for r in page["rows"]:
            for part, want in who_parts(r).items():
                assert held(site, fig("who", part, keys=[["payer", r["k1"]], ["signal", r["k2"]]], **filters)) == want, (filters, r["k1"], r["k2"], part)
                seen.add((part, bool(want[0])))
    assert {(p, True) for p in ("all", "open", "expired", "settled", "live")} <= seen


def test_the_rows_go_by_their_money_without_what_expired(site):
    """Acorn has the most dollars nobody closed, and nearly all of them expired or are done: it comes last, on Who & what and on
    Payers & rates."""
    row = dict(rows_of()[0], signal="DENIED_OTHER", category="denial", status="open", month="2026-03", year="2026")
    fill_live(site, [dict(row, finding_id=f"{0xAA0 + i:024x}", payer_group=p, payer_kind=KIND[p], rendering_provider_npi=npi,
                          work_state=state, shortfall_cents=cents)
                     for i, (p, npi, state, cents) in enumerate(((ACORN, NPI_A, "expired", 900000), (ACORN, NPI_A, "work_now", 1000), (ACORN, NPI_A, "done", 800000),
                                                                 (BIRCH, NPI_B, "work_now", 50000), (CEDAR, None, "waiting", 30000)))])
    assert [r["k1"] for r in get(site, "/api/breakdown", dim="payer", family="denial", status="open")["rows"]] == [BIRCH, CEDAR, ACORN]
    assert [r["payer_group"] for r in get(site, "/api/payers")] == [BIRCH, CEDAR, ACORN]
    assert [r["npi"] for r in get(site, "/api/providers")] == [NPI_B, NPI_A]


def test_a_row_of_nothing_but_expired_money_is_never_left_out_for_being_last(site):
    """The answer keeps 400 rows, and two dimensions make more of them. Kept in the order of the money without what expired, the
    first ones left out were those with the most that expired: here the largest amount of all, a dot in the table. The 400 rows
    with the most dollars are kept, as they always were, and then stand in the page's order."""
    row = dict(rows_of()[0], signal="DENIED_OTHER", category="denial", status="open", month="2026-03", year="2026", work_state="work_now")
    items = [dict(row, finding_id=f"{0xD0000 + i:024x}", payer_group=f"Plan {i // 20:02d}", billed_code=f"99{i % 20:03d}", shortfall_cents=1000 + i)
             for i in range(420)]
    items[7].update(work_state="expired", shortfall_cents=9000000)
    fill_live(site, items)
    page = get(site, "/api/breakdown", dim="payer", dim2="billed_code", family="denial", status="open")
    kept = sorted(items, key=lambda r: -r["shortfall_cents"])[:400]
    assert {(r["k1"], r["k2"]) for r in page["rows"]} == {(r["payer_group"], r["billed_code"]) for r in kept}
    assert page["rows"][-1]["expired_cents"] == 9000000 == page["total"]["expired_cents"]
    left = [r["cents"] - r["expired_cents"] - r["settled_cents"] for r in page["rows"]]
    assert left == sorted(left, reverse=True)


def fill_live(site, items: list[dict]) -> None:
    """Other rows on the site at hand: the server reads them at once, the serverless host from a new dashboard copy."""
    fill(site.db, items)
    if site.kind == "serverless":
        import os
        from remitwatch import cloud
        from remitwatch.state import LocalState
        conn = sqlite3.connect(site.db)
        try:
            cloud.save_serving(LocalState(os.environ["REMITWATCH_STATE_DIR"]), conn)
        finally:
            conn.close()
        site.mp.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())


# ------------------------------------------------------------------------------------------------------ Payers & rates
def test_payers_and_rates_splits_every_open_dollar_and_lists_the_items_of_each_figure(site):
    base = [r for r in site.items if not r["stale"]]
    pages = (("payers", "/api/payers", base, lambda r: {"payer": r["payer_group"], "kind": r["payer_kind"]}, lambda r: r["payer_group"]),
             ("providers", "/api/providers", [r for r in base if r["category"] in CLAIMS and r["rendering_provider_npi"]],
              lambda r: {"npi": r["npi"]}, lambda r: r.get("npi") or r["rendering_provider_npi"]))
    for page, path, counted, key, who in pages:
        rows = get(site, path)
        assert {who(r) for r in rows} == {who(r) for r in counted}, page
        for r in rows:
            mine = [x for x in counted if who(x) == who(r)]
            nobody = [x for x in mine if x["status"] == "open"]
            left = [x for x in nobody if x["work_state"] not in (*SETTLED, "expired")]
            # what expired and what is done or accepted, whoever's work it was, and what can still be asked for: the billers', the owner's
            want = {"all": mine, "open": [x for x in left if not owners(x)], "expired": [x for x in nobody if x["work_state"] == "expired"],
                    "settled": [x for x in nobody if x["work_state"] in SETTLED], "owner": [x for x in left if owners(x)]}
            assert sum(len(want[k]) for k in ("open", "expired", "settled", "owner")) == len(nobody)
            assert all(want.values()), (page, who(r))
            shown = {"all": r["shortfall_cents"], "open": r["open_cents"] - r["expired_cents"], "expired": r["expired_cents"],
                     "settled": r["settled_cents"], "owner": r["owner_cents"]}
            assert shown == {k: add(v)[1] for k, v in want.items()} and r["findings"] == len(mine), (page, who(r))
            assert (r["open_n"] - r["expired_n"], r["expired_n"], r["settled_n"], r["owner_n"]) == \
                tuple(len(want[k]) for k in ("open", "expired", "settled", "owner"))
            for part, items in want.items():
                assert listed(site, fig(page, part, **key(r))) == add(items), (page, who(r), part)


# ----------------------------------------------------------------------------------------------- the list and its export
def test_the_export_of_a_figure_holds_its_items_and_says_which_of_them_expired(site):
    figure = fig("who", "all", family="denial", status="active", keys=[["payer", BIRCH]])
    r = site.c.get("/api/findings.csv", params={"figure": figure, "status": "all"})
    assert r.status_code == 200, r.text
    got = {x["finding_id"]: x["Open or expired"] for x in csv.DictReader(io.StringIO(r.text))}
    want = {x["finding_id"]: "" if x["status"] not in STILL else {"expired": "Expired", "done": "Done or accepted",
                                                                  "accepted": "Done or accepted"}.get(x["work_state"], "Open")
            for x in site.items if x["category"] == "denial" and x["status"] != "dismissed" and x["payer_group"] == BIRCH and not x["stale"] and x["month"]}
    assert got == want and {"", "Expired", "Open", "Done or accepted"} == set(got.values())
    page = get(site, "/api/findings", figure=figure, status="all")
    for part, word in (("open", "Open"), ("expired", "Expired"), ("settled", "Done or accepted")):
        assert (page["parts"][part]["n"], page["parts"][part]["cents"]) == add(x for x in site.items if got.get(x["finding_id"]) == word), part
    # a list that no figure opened is as it was
    assert "parts" not in get(site, "/api/findings")
    assert "Open or expired" not in site.c.get("/api/findings.csv").text.splitlines()[0]


def test_the_lists_own_filters_still_narrow_the_items_of_a_figure(site):
    figure = fig("who", "expired", family="all", status="open")
    want = [r for r in site.items if r["status"] == "open" and r["work_state"] == "expired" and r["category"] in CLAIMS and r["month"] and not r["stale"]]
    assert listed(site, figure) == add(want)
    assert listed(site, figure, signal="DENIED_OTHER") == add(r for r in want if r["signal"] == "DENIED_OTHER") != (0, 0)


def test_an_item_a_person_took_up_since_the_run_is_open_again(site):
    """The newest run called one expired and one done; a person set both to Started since. The lists hold them in Work now, so
    nothing of them is gone or settled, on the figures and in the lists behind them alike."""
    items = rows_of()
    gone, done = (next(r for r in items if r["status"] == "in_progress" and r["work_state"] == state and r["category"] in CLAIMS and r["month"])
                  for state in ("expired", "done"))
    before = get(site, "/api/breakdown", dim="payer", family="all", status="active")["total"]
    for mine in (gone, done):
        mine["status_changed_at"] = "2999-01-01T00:00:00+00:00"
    fill_live(site, items)
    after = get(site, "/api/breakdown", dim="payer", family="all", status="active")["total"]
    assert (before["expired_n"] - after["expired_n"], before["expired_cents"] - after["expired_cents"]) == (1, gone["shortfall_cents"])
    assert (after["open_n"] - before["open_n"], after["open_cents"] - before["open_cents"]) == (1, done["shortfall_cents"])
    assert (before["settled_n"] - after["settled_n"], before["settled_cents"] - after["settled_cents"]) == (1, done["shortfall_cents"])
    for part in ("open", "expired", "settled"):
        assert listed(site, fig("who", part, family="all", status="active")) == who_parts(dict(after, live_n=None, live_cents=None))[part]


def test_what_expired_is_never_counted_as_still_appealable_too(site):
    """The rules call an item expired while its own last day is still ahead where another payer answered the claim and that
    payer's window to dispute its answer closed (tests/test_states.py, rebilled to the right payer). Its dollars stood under
    Expired and under Still appealable at once, on Who & what, in the list behind it and on Progress. Still appealable is
    always a part of Open."""
    row = dict(rows_of()[0], signal="DENIED_OTHER", category="denial", month="2026-03", year="2026", payer_group=ACORN,
               payer_kind=KIND[ACORN], rendering_provider_npi=NPI_A, appeal_deadline="2099-01-01")
    items = [dict(row, finding_id=f"{0xAB0 + i:024x}", status=("open", "in_progress")[i % 2], shortfall_cents=1000 + i, line_key=f"line-{i:03d}",
                  work_state="expired" if i < 10 else "work_now") for i in range(30)]
    fill_live(site, items)
    ahead, gone = items[10:], items[:10]
    r = get(site, "/api/breakdown", dim="payer", family="denial", status="active")["rows"][0]
    assert who_parts(r) == {"all": add(items), "open": add(ahead), "expired": add(gone), "settled": (0, 0), "live": add(ahead)}
    assert listed(site, fig("who", "live", family="denial", status="active", keys=[["payer", ACORN]])) == add(ahead)
    p = get(site, "/api/progress")["by_payer"][0]
    assert (p["open_cents"] - p["expired_cents"], p["expired_cents"], p["live_cents"]) == (add(ahead)[1], add(gone)[1], add(ahead)[1])


def test_open_is_what_the_worklist_holds_and_never_what_is_done_or_accepted(site):
    """The analysis finds an item settled (Done) or let go (Accepted) and leaves its status Open: a person closes it. Both pages called
    such an item open, what can still be asked for, and Ask was told to give Open for money to chase: $157 where the Worklist had $7 to
    work. Now the pages, the lists behind them, Ask and the Worklist say the same, and what is settled is named beside."""
    from remitwatch import api_chat, ask_rates
    row = dict(rows_of()[0], signal="DENIED_OTHER", category="denial", status="open", month="2026-03", year="2026", payer_group=ACORN,
               payer_kind=KIND[ACORN], rendering_provider_npi=NPI_A, appeal_deadline="2099-01-01")
    items = [dict(row, finding_id=f"{0xAC0 + i:024x}", work_state=state, shortfall_cents=cents)
             for i, (state, cents) in enumerate((("done", 10000), ("accepted", 5000), ("work_now", 700), ("expired", 30)))]
    fill_live(site, items)
    r = get(site, "/api/breakdown", dim="payer", family="denial", status="open")["rows"][0]
    p = get(site, "/api/payers")[0]
    assert who_parts(r) == {"all": (4, 15730), "open": (1, 700), "expired": (1, 30), "settled": (2, 15000), "live": (1, 700)}
    assert (p["open_cents"] - p["expired_cents"], p["expired_cents"], p["settled_cents"], p["owner_cents"]) == (700, 30, 15000, 0)
    for page, more in (("who", dict(family="denial", status="open", keys=[["payer", ACORN]])), ("payers", dict(payer=ACORN, kind=KIND[ACORN]))):
        for part, want in (("open", (1, 700)), ("expired", (1, 30)), ("settled", (2, 15000))):
            assert listed(site, fig(page, part, **more)) == want, (page, part)
    assert api_chat.tool_count({"list": "all_listed", "payer": ACORN}, {})["dollars"] == 7
    who, payers = (ask_rates.tool_breakdown(args, {}) for args in ({"by": "payer", "family": "denial"}, {"view": "payers"}))
    assert (who["total"]["open"]["dollars"], who["total"]["done_or_accepted"]["dollars"]) == (7, 150)
    assert (payers["by_payer"][0]["open_dollars"], payers["by_payer"][0]["done_or_accepted_dollars"]) == (7, 150)


def test_what_is_due_in_30_days_can_still_be_asked_for(site):
    """The Overview's Due in 30 days went by an item's own date alone: an item the analysis found done or let go counted as an appeal to
    send within the month, and one that expired by another window too. What is done or accepted is in none of the four figures, and what
    expired is with the dates that passed."""
    from remitwatch import ask_rates, runtime
    row = dict(rows_of()[0], signal="DENIED_OTHER", category="denial", status="open", month="2026-03", year="2026", payer_group=ACORN,
               payer_kind=KIND[ACORN], rendering_provider_npi=NPI_A, actionable="appeal")
    soon, passed = runtime.practice_today(10), "2025-06-01"
    fill_live(site, [dict(row, finding_id=f"{0xAE0 + i:024x}", work_state=state, appeal_deadline=day, shortfall_cents=cents)
                     for i, (state, day, cents) in enumerate((("done", soon, 10000), ("accepted", soon, 5000), ("work_now", soon, 700), ("waiting", soon, 200),
                                                              ("expired", soon, 30), ("done", passed, 9000), ("expired", passed, 500)))])
    dl = {r["bucket"]: (r["n"], r["shortfall_cents"]) for r in get(site, "/api/summary")["deadlines"]}
    assert dl == {"due_30d": (2, 900), "expired": (2, 530)}
    tile = next(t for t in ask_rates.tool_breakdown({"view": "overview"}, {})["tiles"] if t["tile"] == "Due in 30 days")
    assert (tile["dollars"], tile["appeals"], tile["date_passed_dollars"]) == (9, 2, 5.3)


@pytest.mark.parametrize("bad", ["", "not json", "[]", "{}", '{"page":"who"}', '{"page":"who","part":"secret"}', '{"page":"elsewhere","part":"open"}',
                                 '{"page":"who","part":"open","family":"nothing"}', '{"page":"who","part":"open","keys":[["finding_id","1"]]}',
                                 '{"page":"who","part":"open","keys":[["payer","A"],["payer","A"],["signal","B"]]}',
                                 '{"page":"who","part":"open","keys":[["payer",["A"]]]}', '{"page":"who","part":"open","payer":{"a":1}}',
                                 '{"page":"who","part":"open","keys":"payer"}', '{"page":"payers","part":"live","payer":"A","kind":"B"}',
                                 '{"page":"who","part":"open","payr":"A"}', '{"page":"who","part":"open","payer":"%s"}' % ("A" * 1500)])
def test_a_figure_that_does_not_read_is_refused_and_never_answered_with_every_item(site, bad):
    for path in ("/api/findings", "/api/findings.csv"):
        r = site.c.get(path, params={"figure": bad, "status": "all"})
        if bad == "":
            assert r.status_code == 200         # no figure asked
            continue
        assert r.status_code == 400, (path, bad, r.text[:200])
        assert r.json()["detail"] == "That figure did not read. Reload the page and click it again."


def test_a_list_that_ask_reads_asks_for_no_figure(site):
    """Ask reads the Worklist by calling the route's own function (api_chat._findings; ask_money for the takebacks), where a
    parameter it does not name keeps its default. The figure's default there was the route's declaration, which read as a
    figure, so every such list was refused."""
    from remitwatch import api_chat
    want = [r for r in site.items if r["status"] == "open" and not r["stale"] and not owners(r)]
    got = api_chat._findings({"status": "open", "category": ",".join(sorted({r["category"] for r in want}))}, "value", 5)
    assert (got["total"], got["shortfall_cents"]) == add(want) and "parts" not in got
    assert all(inspect.signature(f).parameters["figure"].default is None for f in (site.api.findings, site.api.findings_csv))


# ------------------------------------------------------------------------------------------------------------ Progress
def test_progress_by_payer_draws_what_expired_apart_too(site):
    rows = get(site, "/api/progress")["by_payer"]
    assert rows
    for r in rows:
        mine = [x for x in site.items if x["payer_group"] == r["payer_group"] and x["category"] in CLAIMS and not x["stale"]
                and asks(x) and not owners(x)]
        gone = [x for x in mine if x["work_state"] == "expired"]
        assert gone and (r["open_cents"], r["expired_cents"]) == (add(mine)[1], add(gone)[1])
        live = [x for x in mine if x["status"] != "appealed" and (x["appeal_deadline"] or "") >= "2026"]
        assert live and r["live_cents"] == add(live)[1]


def test_progress_counts_as_still_to_get_back_only_what_can_be_asked_for(site):
    """The tile Window open said "items you can still get back" of every item whose own date is ahead, done and accepted ones too, and
    one that another window had closed; Window closed held the done and accepted ones whose date passed. Each goes by the state the
    Worklist shows: the second is what expired, the first everything else in Work now, Waiting and Can't be checked. One past our own
    date and still inside the payer's (the most urgent money there is) was in neither, and so was one with no date."""
    from remitwatch import runtime
    row = dict(rows_of()[0], signal="DENIED_OTHER", category="denial", status="open", month="2026-03", year="2026", payer_group=ACORN,
               payer_kind=KIND[ACORN], rendering_provider_npi=NPI_A, actionable="appeal")
    soon, passed = runtime.practice_today(10), "2025-06-01"
    fill_live(site, [dict(row, finding_id=f"{0xAF0 + i:024x}", work_state=state, appeal_deadline=day, shortfall_cents=cents)
                     for i, (state, day, cents) in enumerate((("done", soon, 10000), ("accepted", soon, 5000), ("work_now", soon, 700), ("waiting", soon, 200),
                                                              ("cant_check", soon, 40), ("expired", soon, 30), ("done", passed, 9000), ("expired", passed, 500),
                                                              ("work_now", passed, 6)))]        # its date passed since the newest analysis
              + [dict(row, finding_id=f"{0xB00:024x}", work_state="work_now", appeal_deadline=passed, legal_deadline=soon, shortfall_cents=1000),
                 dict(row, finding_id=f"{0xB01:024x}", work_state="waiting", appeal_deadline=None, legal_deadline=None, closes_on=None, shortfall_cents=60)])
    p = get(site, "/api/progress")
    assert (p["live"]["n"], p["live"]["cents"]) == (5, 2000) and (p["expired"]["n"], p["expired"]["cents"]) == (3, 536), (p["live"], p["expired"])
    # each card opens the list of its own number, as the page asks the server for it (features.js KPI_GO, today.js goWork)
    go = re.search(r"const KPI_GO = \{(.+)\};", open(os.path.join(STATIC, "features.js"), encoding="utf-8").read())[1]
    for card, figure in (("open", p["live"]), ("closed", p["expired"])):
        asked = dict({"status": "open,in_progress", "deadline": "valid"}, **dict(re.findall(r"(\w+):'([^']*)'", re.search(rf"\b{card}:\{{([^}}]*)\}}", go)[1])))
        got = get(site, "/api/findings", live=1, limit=50, owner_last=1, category=site.api.CLAIM_CATEGORIES, **asked)["work"]
        assert (got["n"], got["cents"]) == (figure["n"], figure["cents"]), (card, asked, got, figure)


# ------------------------------------------------------------------------------------------------------- the Overview
def test_what_the_overview_calls_appealable_can_still_be_appealed(site):
    """The tiles Appealable and Correctable billing errors held what is past every date to ask for it, and what the analysis found
    done or accepted. The answer gives those parts of each, and of every dollar on the page, so the two tiles leave them out and
    name them beside what is left."""
    for status in ("open", "all", "resolved"):
        s = get(site, "/api/summary", status=status)
        base = [r for r in site.items if not r["stale"] and status in ("all", r["status"])]
        assert {r["actionable"] for r in s["by_actionable"]} == {"appeal", "correct_and_resubmit"}
        for r in s["by_actionable"]:
            mine = [x for x in base if x["actionable"] == r["actionable"] and not owners(x)]
            gone = [x for x in mine if x["status"] in STILL and x["work_state"] == "expired"]
            over = [x for x in mine if x["status"] in STILL and x["work_state"] in SETTLED]
            assert (r["n"], r["shortfall_cents"], r["expired_n"], r["expired_cents"]) == (*add(mine), *add(gone)), (status, r)
            assert (r["settled_n"], r["settled_cents"]) == add(over), (status, r)
            assert bool(gone) == bool(over) == (status != "resolved") and len(gone) + len(over) < len(mine)
        assert (s["expired"]["n"], s["expired"]["cents"]) == add(x for x in base if x["status"] in STILL and x["work_state"] == "expired")
        assert (s["settled"]["n"], s["settled"]["cents"]) == add(x for x in base if x["status"] in STILL and x["work_state"] in SETTLED)


@pytest.mark.parametrize("state", ["expired", "window_closed", None])
def test_a_filing_date_over_a_list_counts_what_was_filed_too_late_as_closed(site, state):
    """A claim that reached the payer too late is Expired while the days to send an appeal still run, and its row says "Window closed: filed
    too late". Over the Expired list the filing date "Window closed" left it out, and "Window still open", "Closes in 7 days" and "Due" held
    it. One still to work with the same day stays under those, and so does one of any other state."""
    from remitwatch import runtime
    row = dict(rows_of()[0], signal="DENIED_TIMELY_FILING", category="denial", carc="29", status="open", actionable="appealable", work_state="expired",
               legal_deadline=None, stale=0)
    ids = [f"{0xAE1 + i:024x}" for i in range(4)]
    d = runtime.practice_today
    with sqlite3.connect(site.db) as conn:
        conn.execute("DELETE FROM findings")
    conn.close()
    fill_live(site, [dict(row, finding_id=ids[0], state_rule="filed_late", appeal_deadline=d(3), closes_on=d(3), shortfall_cents=700),
                     dict(row, finding_id=ids[1], state_rule="expired", appeal_deadline=d(-40), closes_on=d(-10), shortfall_cents=500),
                     dict(row, finding_id=ids[2], work_state="work_now", state_rule="open", appeal_deadline=d(3), closes_on=d(3), shortfall_cents=300),
                     dict(row, finding_id=ids[3], work_state="done", state_rule="paid", appeal_deadline=d(3), closes_on=d(3), shortfall_cents=200)])
    for deadline in ("expired", "valid", "week", "month", "due"):
        got = get(site, "/api/findings", status="all", deadline=deadline, limit=10, **({"state": state} if state else {}))
        want = set(ids[:2]) if deadline == "expired" else set() if state else set(ids[2:])
        assert {r["finding_id"] for r in got["items"]} == want and got["total"] == len(want), (deadline, [r["finding_id"] for r in got["items"]])


def test_the_write_off_policy_page_never_counts_a_claim_filed_too_late_as_still_appealable(site):
    """The page said "$1,000 still appealable" of a pattern where $700 were claims the payer refused as filed too late, whose days to send an
    appeal still run. Today's tile over the same items, and the list it opens, said $300. One a person started since the run counts again
    in all of them, as it is in Work now."""
    from remitwatch import runtime
    d = runtime.practice_today
    ev = json.dumps({"writeoff_pattern": "Acorn Health|99213||29", "writeoff_carcs": ["29"]})
    row = dict(rows_of()[0], signal="DENIED_TIMELY_FILING", category="denial", carc="29", status="open", actionable="appealable", legal_deadline=None, stale=0,
               ema_outcome="auto_written_off", written_off_on=d(-3), written_off_when="at_posting", evidence=ev)
    said = {}
    lost = dict(row, finding_id=f"{0xC1:024x}", work_state="expired", state_rule="filed_late", appeal_deadline=d(20), closes_on=d(20), shortfall_cents=70_000)
    others = [dict(lost, finding_id=f"{0xC2:024x}", appeal_deadline=d(-9)),       # (only a later window holds this one)
              dict(row, finding_id=f"{0xC3:024x}", work_state="work_now", state_rule="open", appeal_deadline=d(20), closes_on=d(20), shortfall_cents=30_000)]
    for when, by in (("run", {}), ("started", {"status": "in_progress", "status_changed_at": "2999-01-01T00:00:00+00:00"})):
        fill_live(site, [dict(lost, **by), *others])
        t, tile = get(site, "/api/ema/policy"), get(site, "/api/ema/today")["auto_written_off"]
        own = get(site, "/api/findings", ema="auto_written_off", status="open,in_progress", deadline="valid", limit=5)
        p = next(p for p in t["patterns"] if p.get("items"))
        assert (p["items"], p["cents"], p["open"], p["later_only"]) == (3, 170_000, 3, 0), p
        said[when] = (p["appealable"], p["appealable_cents"])
        assert said[when] == (t["totals"]["appealable"], t["totals"]["appealable_cents"]) == (tile["n"], tile["cents"]) == (own["total"], own["shortfall_cents"]), t["totals"]
    assert said == {"run": (1, 30_000), "started": (2, 100_000)}, said


# -------------------------------------------------------------------------------------------------- the weekly summary
@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_weekly_summary_gives_what_expired_a_row_of_its_own(kind, tmp_path):
    """Items by status, in the owner's email: To do, Started and Sent held what is past every date to ask for it, and what the
    analysis found done or accepted. Each is a row of its own now, after them, and the rows still add up to every item. An item a
    person took up since the run is theirs again, whatever the run said of it."""
    items = rows_of()
    mine = [next(r for r in items if r["status"] == "in_progress" and r["work_state"] == state and r["category"] in CLAIMS and not owners(r))
            for state in ("expired", "done")]
    for r in mine:
        r["status_changed_at"] = "2026-04-01T09:00:00+00:00"
    store = make_store(kind, tmp_path)
    try:
        store.conn.execute("INSERT INTO detection_runs (run_id, started_at) VALUES ('r1', '2026-04-01T06:00:00+00:00')")
        put(store.conn, items)
        text = report.build_report(store, today="2026-04-02")
    finally:
        store.close()
    got = [tuple(x.strip() for x in line.strip("|").split("|")) for line in
           text.split("## Items by status", 1)[1].split("\n\n", 1)[0].strip().splitlines()[2:]]
    base = [r for r in items if r["category"] in CLAIMS and not r["stale"] and not (r["status"] in STILL and owners(r))]
    gone = [r for r in base if r["status"] in STILL and r["work_state"] == "expired" and r not in mine]
    over = [r for r in base if r["status"] in STILL and r["work_state"] in SETTLED and r not in mine]
    assert {r["status"] for r in gone} == {r["status"] for r in over} == set(STILL)

    def row(word: str, of, cents: str = "shortfall_cents") -> tuple:
        of = list(of)
        return word, str(len(of)), f"${sum(r[cents] for r in of) / 100:,.0f}"
    rest = [r for r in base if r not in gone and r not in over]
    assert all(r in rest for r in mine)
    assert got == [row(word, (r for r in rest if r["status"] == status)) for word, status in (("To do", "open"), ("Started", "in_progress"), ("Sent", "appealed"))] + [
        row("Expired (past every date to ask for it)", gone), row("Done or accepted (nothing left to ask for)", over), row("Paid", (r for r in rest if r["status"] == "resolved"), "recovered_cents"),
        row("Lost", (r for r in rest if r["status"] == "lost")), row("Let go", (r for r in rest if r["status"] == "dismissed"))]


# ---------------------------------------------------------------------------------------------------- in a browser
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_in_a_browser_every_figure_opens_the_list_of_its_own_items(built, tmp_path):     # noqa: F811
    """Who & what and Payers & rates in Chromium (tests/open_expired_browser.js), on a server over the invented rows: every
    figure is pressed as a person does, and the list it opens says the same count or dollars as the figure."""
    if subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("needs Playwright for node")
    db = str(tmp_path / "s.sqlite")
    shutil.copyfile(built, db)
    fill(db, rows_of())
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "ANTHROPIC_", "MODMED_", "SMTP_", "VERCEL"))
           and k not in ("REMITWATCH_STATE_DIR", "REMITWATCH_SHOW_PHI", "REMITWATCH_SYNC_INTERVAL_MINUTES", "REPORT_TO", "ALERT_WEBHOOK_URL")}
    env.update(REMITWATCH_MODE="server", REMITWATCH_DB=db, REMITWATCH_PASSWORD="pw-invented-7", REMITWATCH_USER="staff",
               REMITWATCH_TMP=str(tmp_path / "scratch"), PYTHONDONTWRITEBYTECODE="1")
    srv = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "remitwatch.api:app", "--host", "127.0.0.1", "--port", str(port),
                            "--log-level", "warning"], cwd=os.path.dirname(HERE), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(200):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        args = ["node", os.path.join(HERE, "open_expired_browser.js"), str(port), "staff", "pw-invented-7"]
        if os.environ.get("RW_SHOTS"):                  # a folder for a person's own look at the pages: never committed
            args.append(os.environ["RW_SHOTS"])
        run = subprocess.run(args, capture_output=True, text=True, timeout=600)
        out = json.loads((run.stdout.strip().splitlines() or ["{}"])[-1])
    finally:
        srv.terminate()
        srv.wait(timeout=10)
    assert run.returncode == 0 and out.get("fails") == [], (out, run.stderr[-2000:])
    assert set(out["checks"]) == {"who_open", "who_all", "who_adds_up", "who_row", "who_cells", "who_many", "who_unlisted", "who_clear", "who_export", "pay_figures",
                                  "pay_worklist", "overview", "other_tables", "focus", "sideways"}, out["checks"]
