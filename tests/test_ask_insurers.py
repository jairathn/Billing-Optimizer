"""Ask's tool for the Insurers page (remitwatch/ask_insurers.py, plugged into Ask by remitwatch/api_chat.py): every figure is the
one the page's own address answers with, and every price says what it rests on (how many payments, how many at that amount, few
patients). No claim's id, nor the map's own. Ask answers everyone signed in, though the page needs the owner's password (the owner's
decisions of 7 and 22 Dec 2026). The invented practice is tests/imap_world.py's; small maps by tests/test_insurer_map_read.py's Map
stand for the rest."""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import math
import os
import re
import shutil
import sys
import time
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import activity, api, api_chat, ask_insurers as AI, insurer_map as im, runtime  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402
from tests.test_chat import ASK, H, FakeClient, text, tool_results, tool_use  # noqa: E402
from tests.test_insurer_map_read import Map  # noqa: E402

LOGIN, KEY = ("oda", "a-long-password-for-tests"), "a-second-long-password-9"
SCRIPT = (Path(__file__).resolve().parents[1] / "remitwatch" / "static" / "insurers.js").read_text(encoding="utf-8")
MAPLE, BIRCH, CEDAR = (f"Aetna commercial PPO ({name} PPO)" for name in ("MAPLE", "BIRCH", "CEDAR"))
MAPLE_ID = world.plan_id("maple")
CHOICES = {"office": "Office", "facility": "Facility", "center": "Surgery center's own fee"}


def usd(cents):
    return None if cents is None else float(Decimal(cents) / 100)


def whole(x):
    """Math.round of a hundred times it, as the page writes a percent."""
    return None if x is None else math.floor(100 * x + 0.5)


def share(x):
    """The page's percent of a share, which writes a sliver as '<1%'."""
    return "under 1" if x is not None and 0 < x < 0.005 else whole(x)


def told(r) -> bool:
    """The page's rule, written again: the plan's own or its list's price, or few payments of which 60 percent agree."""
    return r["price_from"] in ("plan", "list") or r["price_from"] == "few" and r["price_share"] >= 0.6


def apart(rows) -> tuple[list, list, int]:
    """The rows with a price, those with no one price, and how many have too few payments for either."""
    some = [r for r in rows if r["price_from"] != "none"]
    return [r for r in some if told(r)], [r for r in some if not told(r)], len(rows) - len(some)


def way(r) -> str:
    part = {"26": "Reading only (26)", "TC": "Technical part only (TC)"}.get(r["part"])
    who = {"physician": "Physician", "pa_np": "PA or NP", "any": "Any", "unnamed": "Clinician not named"}[r["clinician"]]
    return ", ".join(x for x in (CHOICES[r["place"]], part, who) if x)


def said(**fields) -> dict:
    return {k: v for k, v in fields.items() if v is not None}


def compared(against: dict) -> str:
    return "the middle of your other insurers" if against["kind"] == "others" else against["words"]


@pytest.fixture
def bare(tmp_path, monkeypatch):
    """The app over a server's store with no map in it, with an owner's password set."""
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    db = str(tmp_path / "s.sqlite")
    Store(db).close()
    for name, value in (("DB_PATH", db), ("USERNAME", LOGIN[0]), ("PASSWORD", LOGIN[1]), ("OWNER_PASSWORD", KEY), ("SHOW_PHI", False),
                        ("_FAILED", {}), ("_OWNER_FAILED", {})):
        monkeypatch.setattr(api, name, value)
    return SimpleNamespace(web=TestClient(api.app), mp=monkeypatch)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The invented practice's store, written once."""
    db = str(tmp_path_factory.mktemp("made") / "s.sqlite")
    store = Store(db)
    world.write_rows(store.conn)
    store.close()
    return db


@pytest.fixture
def site(bare, made):
    """The app over a copy of it."""
    shutil.copyfile(made, api.DB_PATH)
    return bare


def with_store(do):
    store = Store(api.DB_PATH)
    try:
        out = do(store.conn)
        store.conn.commit()
        return out
    finally:
        store.close()


def page(site, path: str = "", **asked) -> dict:
    """What the page's own address answers the owner."""
    got = site.web.get("/api/insurers" + path + "?" + urlencode(asked), auth=LOGIN, headers={"X-Owner-Password": KEY})
    assert got.status_code == 200, got.text
    return got.json()


def ask(view: str, **args) -> dict:
    out, err = api_chat.run_tool("insurers", {"view": view, **args}, {"files": [], "blind": None})
    assert not err, out
    return out


def refused(**args) -> str:
    out, err = api_chat.run_tool("insurers", args, {"files": [], "blind": None})
    assert err is True and list(out) == ["error"] and out["error"] != api_chat.TOOL_FAILED, out
    return out["error"]


def every_plan(site) -> list[dict]:
    """Every plan on file, as the page names it: those with money, the quiet ones, and those that only pay second."""
    d = page(site, show="all")
    return [p for i in d["insurers"] for p in i["plans"]] + d["quiet"] + d["second"]


def every_call(site) -> list[dict]:
    """Every question the tool can be asked of this practice: each view, plan, code, way of billing and comparison."""
    calls = [{"view": "list", "show": show, "order": order, **more} for show in im.SHOW for order in ("money", "gain", "percent", "change")
             for more in ({}, {"against": "others"}, {"percent": 110})]
    calls += [{"view": "changes"}] + [{"view": "code", "code": code} for code in (*world.CODES, *world.NEVER_BILLED)]
    calls += [{"view": "code", "code": "99213", "clinician": c} for c in im.CLINICIANS]
    for p in every_plan(site):
        name = {"insurer": p["name"]}
        calls += [{"view": "plan", **name}, {"view": "plan", **name, "against": "others"}, {"view": "list", **name}, {"view": "changes", **name}]
        calls += [{"view": view, "code": code, **name} for view in ("code", "plan", "who", "payments") for code in world.CODES]
    calls += [{"view": "payments", "insurer": MAPLE, "code": "99213", "clinician": c} for c in im.CLINICIANS]
    return calls + [{"view": view, "insurer": MAPLE, "code": "99213", "year": "2025"} for view in ("who", "payments")]


# ============================================================================================ every figure is the page's own
def figures(p: dict, against: str) -> dict:
    return said(allowed=usd(p["year_allowed_cents"]), of_your_money_pct=share(p["share"]),
                paid_with_no_allowed_amount=usd(p["no_allowed_cents"]) or None, pct_of_comparison=share(p["pct"]),
                pct_of_your_other_insurers=None if against == "others" else share(p["others_pct"]),
                change_since_last_year_pct=whole(p["change"]), gain=usd(p["gain_cents"]),
                prices_compared_with_your_own_charge=p["at_charge_n"] or None, short_payments=p["open_n"] or None,
                short_dollars=usd(p["open_cents"]) if p["open_n"] else None, short_payments_waiting=p["waiting_n"] or None, note=p["note"])


@pytest.mark.parametrize("base", [{}, {"percent": 110}, {"against": "others"}], ids=["medicare", "110", "others"])
@pytest.mark.parametrize("show", list(im.SHOW))
def test_the_list_is_the_pages(site, show, base):
    sent = {"pct" if k == "percent" else k: v for k, v in base.items()}
    want, got, against = page(site, show=show, **sent), ask("list", show=show, **base), base.get("against", "medicare")
    plans = [p for i in want["insurers"] for p in i["plans"]]
    assert plans and {r["plan"]: r for r in got["plans"]} == {p["name"]: {"plan": p["name"], "insurer": p["insurer"], **figures(p, against),
                                                                          **said(holds_small_plans=p["folded"] or None)} for p in plans}
    assert got["insurers"] == [{"insurer": i["name"], "plans": len(i["plans"]), **figures(i, against)} for i in want["insurers"]]
    t = want["together"]
    assert got["together"] == said(allowed=usd(t["year_allowed_cents"]), of_your_money_pct=share(t["share"]), gain=usd(t["gain_cents"]),
                                   prices_compared_with_your_own_charge=t["at_charge_n"] or None,
                                   gain_from_the_insurer=usd(t["insurer_part_cents"]), short_payments=t["open_n"] or None,
                                   short_dollars=usd(t["open_cents"]) if t["open_n"] else None, short_payments_waiting=t["waiting_n"] or None)
    assert got["compared_with"] == compared(want["against"]) and got["shown"] == im.SHOW[show]
    assert got["paid_nothing_in_these_months"] == {"plans": len(want["quiet"])}
    assert got["pay_second"] == {"plans": len(want["second"]), "paid": usd(sum(r["year_paid_cents"] for r in want["second"]))}
    lead = want["lead"]
    assert lead["plans_n"] > 1 and lead["payer_kind"] == "commercial"
    assert {k: v for k, v in got["start_with"].items() if k != "words"} == said(prices_compared_with_your_own_charge=lead["at_charge_n"] or None) | {
        "with": f"{lead['insurer']}'s commercial plans", "pct_of_comparison": share(lead["pct"]), "gain": usd(lead["gain_cents"]),
        "gain_from_the_insurer": usd(lead["insurer_part_cents"]), "gain_from_patients": usd(lead["patient_part_cents"]),
        "plans_added_up": lead["plans_n"], "largest_part": {"plan": lead["name"], "gain": usd(lead["plan_gain_cents"])}}


@pytest.mark.parametrize("order,key", [("money", lambda p: -p["year_allowed_cents"]), ("gain", lambda p: -p["gain_cents"]),
                                       ("percent", lambda p: p["pct"]), ("change", lambda p: p["change"])])
def test_the_list_comes_in_the_order_asked_for(site, order, key):
    field = {"money": "year_allowed_cents", "gain": "gain_cents", "percent": "pct", "change": "change"}[order]
    real, others = AI.read.list_answer, {"Cigna commercial PPO": -0.04, "Humana commercial PPO": 0.0}

    def moved(*args, **kw):         # (the invented practice has one plan with a change since last year: with two more there is an order)
        d = real(*args, **kw)
        for p in (p for i in d["insurers"] for p in i["plans"]):
            p["change"] = others.get(p["name"], p["change"])
        return d
    site.mp.setattr(AI.read, "list_answer", moved)
    firms, d = page(site)["insurers"], ask("list", order=order)
    of = {p["name"]: p for i in firms for p in i["plans"]}
    got = [of[r["plan"]] for r in d["plans"]]
    known = [p for p in got if p[field] is not None]
    assert len(got) == len(of) and len(known) > 1 and got[:len(known)] == known        # the ones with no figure come last
    assert [key(p) for p in known] == sorted(key(p) for p in known)
    assert [i["insurer"] for i in d["insurers"]] == [i["name"] for i in sorted(firms, key=lambda i: (i[field] is None, i[field] and key(i)))]


def read_at(r: dict, year: str) -> dict:
    """What every row says of its price: the amount or the amounts, and what stands behind them."""
    same, some = None if r["price_share"] is None else math.floor(r["price_share"] * r["price_lines"] + 0.5), r["amounts"]
    if told(r):
        paid = dict(price=usd(r["price_cents"]), of_them_at_this_price=same,
                    read_from={"plan": "Its own payments", "list": "From the price list it shares", "few": "Few payments"}[r["price_from"]])
    elif some:
        paid = dict(no_one_price=said(amounts=[{"dollars": usd(a["per_cents"]), "payments": a["lines"]} for a in some["rows"]],
                                      other_amounts=some["n"] - len(some["rows"]) or None,
                                      half_of_the_payments_between=[usd(some["middle_from_cents"]), usd(some["middle_to_cents"])]))
    else:
        paid = dict(no_one_price={"paid_most_often": usd(r["price_cents"]), "on_payments": same})
    return dict(paid, payments_behind_it=r["price_lines"], price_read_in=None if r["price_year"] == year else r["price_year"],
                few_patients="fewer than 11 patients: for inside use, the meeting sheet leaves it out" if r["few_patients"] else None,
                medicares_fee=usd(r["medicare_cents"]), medicares_fee_is="What Medicare paid you" if r["medicare_from"] == "paid" else None,
                price_the_year_before=usd(r["last_cents"]), change_pct=whole(r["change"]))


def price(r: dict, year: str) -> dict:
    off = whole((r["price_cents"] - r["list_cents"]) / r["list_cents"]) if r["price_from"] == "plan" and r["list_cents"] else 0
    return said(code=r["code"], service=r["family"], billed_as=way(r), units=r["units"], allowed=usd(r["allowed_cents"]), **read_at(r, year),
                against_its_price_list_pct=off or None, comparison_price=usd(r["against_cents"]), pct_of_comparison=share(r["pct"]),
                middle_of_your_other_insurers=usd(r["others_cents"]), other_insurers_with_a_price=r["others_n"] or None,
                gain=usd(r["gain_cents"]), note=r["note"])


def at(d: dict, r: dict) -> dict:
    """A code's row of one or more plans."""
    return said(plans=[p["name"] for p in r["plans"]], insurer=r["insurer"], **read_at(r, d["price_year"]), pct_of_medicares_fee=share(r["pct"]),
                units=r["units"], allowed=usd(r["allowed_cents"]))


@pytest.mark.parametrize("base", [{}, {"percent": 80}, {"against": "others"}], ids=["medicare", "80", "others"])
def test_a_plan_is_its_own_page(site, base):
    sent, against = {"pct" if k == "percent" else k: v for k, v in base.items()}, base.get("against", "medicare")
    seen = 0
    for on_file in every_plan(site):
        want, got = page(site, "/plan", plan=on_file["plan_id"], **sent), ask("plan", insurer=on_file["name"], **base)
        p, whole_plan, asked = want["plan"], got["the_whole_plan"], sum(f["cents"] for f in want["questions"])
        assert (got["plan"], got["insurer"], got["patients"]) == (p["name"], p["insurer"], p["patients"]) and p["patients"] >= 11
        assert got["compared_with"] == compared(want["against"])
        assert whole_plan == figures(p, against) | said(
            pct_read_on_pct_of_its_services=None if p["pct"] is None else share(p["compared_share"]), other_insurers_compared=p["others_n"],
            medicares_change_pct=whole(p["medicare_change"]), one_flat_pct_of_medicares_fee=share((want["spread"] or {}).get("flat")),
            gain_where_it_pays_less=usd(p["below_cents"]), gain_where_it_pays_more=usd(p["above_cents"]),
            gain_from_the_insurer=usd(p["insurer_part_cents"]),
            gain_from_patients=None if p["gain_cents"] is None else usd(p["gain_cents"] - p["insurer_part_cents"]),
            contract_questions={"questions": len(want["questions"]), "dollars": usd(asked), "words": "These add up every year on file."}
            if want["questions"] else None)
        assert got.get("paid_under_the_names", []) == want["payer_names"]
        shared = [x["name"] for x in want["shares_with"]]
        assert got.get("price_list_shared_with") == ({"plans": len(shared), "names": shared} if shared else None)
        (priced, several, few), (drugs, more, fewer) = apart(want["rows"]), apart(want["apart"])
        assert got["prices"] == [price(r, want["price_year"]) for r in priced]
        assert got.get("no_one_price", []) == [price(r, want["price_year"]) for r in several]
        assert got.get("drugs_skin_substitutes_and_radiation", []) == [price(r, want["price_year"]) for r in drugs] and not more
        assert got.get("too_few_payments_for_a_price", {"codes": 0}) == {"codes": few + fewer}
        seen += len(got["prices"]) + 100 * len(several)
    assert seen > 120          # (more than 20 prices, and a code with no one price)


@pytest.mark.parametrize("code", [*world.CODES, *world.NEVER_BILLED])
def test_one_code_at_every_insurer_is_the_pages_lowest_price_first(site, code):
    want, got = page(site, "/code", code=code), ask("code", code=code)
    assert (got["code"], got["service"], got["billed_as"]) == (code, want["family"], way(want))
    assert got["medicares_published_fee"] == [{"state": m["state"], "dollars": usd(m["cents"])} for m in want["medicare"]]
    priced, several, few = apart(want["rows"])
    assert got["prices"] == [at(want, r) for r in priced] and got.get("no_one_price", []) == [at(want, r) for r in several]
    assert [r["price"] for r in got["prices"]] == sorted(r["price"] for r in got["prices"])
    assert got.get("too_few_payments_for_a_price", {"plans": 0})["plans"] == sum(len(r["plans"]) for r in want["rows"] if r["price_from"] == "none")
    assert bool(priced) == (code not in ("11305", "99215", "J3301")) and bool(several) == (code == "11305")


def test_the_changes_are_every_plans_own_table_of_them(site):
    want = []
    for p in every_plan(site):
        d = page(site, "/plan", plan=p["plan_id"])
        few = {(r["code"], r["part"], r["place"], r["clinician"]) for r in d["rows"] if r["few_patients"]}
        want += [said(plan=p["name"], insurer=d["plan"]["insurer"], code=c["code"], service=c["family"], billed_as=way(c),
                      price_the_year_before=usd(c["last_cents"]), price_now=usd(c["price_cents"]), change_pct=whole(c["change"]),
                      medicares_change_pct=whole(c["medicare_change"]), allowed=usd(c["allowed_cents"]),
                      few_patients=AI.FEW_PATIENTS if (c["code"], c["part"], c["place"], c["clinician"]) in few else None) for c in d["changes"]]
    got = ask("changes")
    assert len(want) == 2 and sorted(got["raises"], key=lambda r: r["plan"]) == sorted(want, key=lambda r: r["plan"])
    assert got["cuts"] == [] and got["plans_that_raised"] == 2 and got["plans_that_cut"] == 0
    # a plan with prices in both years that did not move is counted, so that "none" is no silence
    both = [(p["name"], r) for p in every_plan(site) for r in page(site, "/plan", plan=p["plan_id"])["rows"] if r["change"] is not None]
    assert got["compared"] == {"plans": len({name for name, _r in both}), "prices": len(both)} and len(both) > 2


@pytest.mark.parametrize("x,says", [(0.125, 13), (0.375, 38), (-0.125, -12), (-0.375, -37), (0.805, 81), (1.0, 100), (0.0, 0), (None, None)])
def test_a_percent_is_rounded_as_the_page_rounds_it(x, says):
    """Math.round takes a half up, below 0 too; Python's round takes it to the even number."""
    assert AI._pct(x) == says
    assert AI._share(0.0049) == "under 1" and AI._share(0.005) == 1 and AI._share(0.0) == 0


def test_a_row_says_what_a_reader_has_to_know_of_its_price(bare):
    """An older year's price, a fee that is what Medicare paid, a price that is another thing than Medicare's fee, a drug's."""
    def rows(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna commercial PPO")
        m.cell(plan, "99213", price=8050, price_year="2025", last_cents=8800, medicare_last_cents=9800)
        m.cell(plan, "99214", price=9000, medicare_from="paid")
        m.cell(plan, "11305", price=1000, allowed=50000)
        m.cell(plan, "J3301", price=250, fee=None, group_name="drugs", clinician="any")
        m.put("alerts", alert_id="alert-7", kind="RATE_CUT", severity="high", title="Aetna pays less", payer_group="Aetna", last_seen="2026-12-10", status="new")
    from remitwatch import alerts
    with_store(lambda conn: conn.executescript(alerts.ALERTS_DDL))
    with_store(rows)
    d = ask("plan", insurer="Aetna commercial PPO")
    of = {r["code"]: r for r in d["prices"]}
    assert of["99213"]["price_read_in"] == "2025" and of["99213"]["pct_of_comparison"] == 81 and "price_read_in" not in of["99214"]
    assert of["99214"]["medicares_fee_is"] == "What Medicare paid you" and "medicares_fee_is" not in of["99213"]
    assert of["11305"]["price"] == 10.0 and of["11305"]["note"].startswith("Not compared") and "pct_of_comparison" not in of["11305"]
    (drug,) = d["drugs_skin_substitutes_and_radiation"]
    assert (drug["code"], drug["service"], drug["price"], drug["billed_as"]) == ("J3301", "Drugs", 2.5, "Office, Any") and "medicares_fee" not in drug
    assert d["the_whole_plan"]["rate_cut_alert_open"] is True and "alert-7" not in json.dumps(d) and "Aetna pays less" not in json.dumps(d)
    assert ask("code", code="99213")["prices"][0]["price_read_in"] == "2025"
    (cut,) = ask("changes")["cuts"]
    assert (cut["code"], cut["price_read_in"], cut["price_the_year_before"], cut["price_now"]) == ("99213", "2025", 88.0, 80.5)


@pytest.mark.parametrize("code", list(world.CODES))
def test_who_is_paid_what_and_where_is_the_pages(site, code):
    """One code at one plan, by clinician and office, against the answer of the page's own address."""
    seen = 0
    for p in every_plan(site):
        ways = [r for r in (lambda d: d["rows"] + d["apart"])(page(site, "/plan", plan=p["plan_id"])) if r["code"] == code]
        got = ask("who", insurer=p["name"], code=code)
        if not ways:
            assert got["who"] == [] and code in got["words"] and "year_of_service" not in got
            continue
        want = page(site, "/who", plan=p["plan_id"], code=code)
        assert (got["plan"], got["code"], got["service"], got["billed_as"], got["year_of_service"]) == (p["name"], code, want["family"], "Office", want["year"])
        assert got["who"] == [said(clinician=r["name"], type={"physician": "Physician", "pa_np": "PA or NP", None: None}[r["clinician"]],
                                   office=office or "Office not known", paid_most_often=usd(c["per_cents"]), on_payments=c["lines"],
                                   of_payments=c["all_lines"], under_the_plans_price=usd(c["under_cents"]), open_item=c["finding_id"])
                              for r in want["rows"] for office, c in zip(want["offices"], r["cells"]) if c]
        assert got.get("the_plans_price", {}) == {{"physician": "Physician", "pa_np": "PA or NP", "any": "Any"}[k]: usd(v)
                                                  for k, v in want["prices"].items() if v is not None}
        assert got["amounts"] == [{"dollars": usd(a["per_cents"]), "payments": a["lines"], "from": a["from"], "to": a["to"]} for a in want["amounts"]]
        assert got.get("other_years_on_file", []) == [y for y in want["years"] if y != want["year"]]
        seen += len(got["who"])
    assert seen or code == "J3301"          # (billed by the dose here, never at full price)


def test_the_payments_behind_a_price_are_the_pages_the_newest_first(site):
    """25 of them and the count of all; the claim each is on is not told."""
    want, got = page(site, "/lines", plan=MAPLE_ID, code="99213"), ask("payments", insurer=MAPLE, code="99213")
    assert want["lines"] == got["payments_in_all"] == 66 and len(got["payments"]) == 25 and got["payments_left_out"]["payments"] == 41
    assert got["payments"] == [said(service_day=r["service_date"], clinician=r["clinician"] or None, office=r["office"] or "Office not known",
                                    units=r["units"], charge=usd(r["charge_cents"]), allowed=usd(r["allowed_cents"]), paid=usd(r["paid_cents"]),
                                    patients_part=usd(r["patient_cents"])) for r in want["rows"][:25]]
    assert [r["service_day"] for r in got["payments"]] == sorted((r["service_day"] for r in got["payments"]), reverse=True)
    assert got["the_plans_price"] == {"Physician": 72.0, "PA or NP": 61.2} and all(r["bill"] and r["bill"] not in json.dumps(got) for r in want["rows"])
    # one type of clinician, and another year
    got = ask("payments", insurer=MAPLE, code="99213", clinician="PA or NP")
    assert got["payments_in_all"] == 23 and "payments_left_out" not in got         # (one names no clinician, and was paid the PA's price)
    assert [r.get("clinician") for r in got["payments"]].count("Three, Assistant") == 22 and {r["allowed"] for r in got["payments"]} == {61.2}
    got = ask("payments", insurer=MAPLE, code="99213", year=2025)
    assert got["year_of_service"] == "2025" and {r["service_day"][:4] for r in got["payments"]} == {"2025"} and got["other_years_on_file"] == ["2026"]
    assert got["payments_in_all"] == page(site, "/lines", plan=MAPLE_ID, code="99213", year="2025")["lines"]
    d = ask("who", insurer=MAPLE, code="99213", year="2024")
    assert d["who"] == [] and d["words"] == "No payment at full price is on file for 2024." and d["other_years_on_file"] == ["2026", "2025"]


def test_a_code_too_rare_for_a_price_is_listed_payment_by_payment(bare):
    """Three payments tell no price: the plan's view counts the code, and the payments themselves can be asked for. One line is in the
    archive: counted, not listed."""
    def rare(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna PPO")
        cell = m.cell(plan, "11200", price=None, price_from="none", price_lines=4, price_share=None, price_year=None, units=4)
        for n, (day, per) in enumerate((("2026-02-03", 7000), ("2026-06-09", 7500), ("2026-04-01", 7500))):
            m.line(cell, f"r{n}", per, served=day, npi="1000000011" if n else None)
        m.line(cell, "gone", 7500, here=False)
    with_store(rare)
    d = ask("plan", insurer="Aetna", code="11200")
    assert d["prices"] == [] and d["too_few_payments_for_a_price"] == {"codes": 1} and "11200" in d["words"] and "payments view" in d["words"]
    assert not re.search(r"\b7[05]\.0\b|\b7[05]00\b", json.dumps(d)) and "no_one_price" not in d
    d = ask("payments", insurer="Aetna", code="11200")
    assert [(r["service_day"], r["allowed"]) for r in d["payments"]] == [("2026-06-09", 75.0), ("2026-04-01", 75.0), ("2026-02-03", 70.0)]
    assert d["payments_in_all"] == 4 and d["in_the_archive"] == 1 and "payments_left_out" not in d and "the_plans_price" not in d
    assert d["payments"][0]["clinician"] == "NPI 1000000011" and "clinician" not in d["payments"][2] and d["payments"][0]["office"] == "Office not known"


def test_the_place_a_code_is_paid_at_most_is_answered_unless_another_is_asked(bare):
    def places(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna PPO")
        for where, part, per, allowed in (("facility", "", 6000, 100000), ("office", "", 8000, 300000), ("office", "26", 3000, 50000)):
            m.line(m.cell(plan, "88305", price=per, allowed=allowed, place=where, part=part, clinician="any"), f"{where}{part}", per)
        m.cell(m.plan("Aetna HMO"), "99213")
    with_store(places)
    assert (lambda d: (d["billed_as"], d["the_plans_price"]))(ask("who", insurer="Aetna", code="88305")) == ("Office", {"Any": 80.0})
    for more, billed, per in (({"place": "facility"}, "Facility", 60.0), ({"part": "26"}, "Office, Reading only (26)", 30.0), ({"part": "whole"}, "Office", 80.0)):
        for view in ("who", "payments"):
            d = ask(view, insurer="Aetna", code="88305", **more)
            assert (d["billed_as"], d["the_plans_price"]) == (billed, {"Any": per}), (view, more)
    assert "88305" in ask("payments", insurer="Aetna", code="88305", place="center")["words"]


def test_a_plan_of_many_drugs_gives_the_most_money_and_counts_the_rest(bare):
    def drugs(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna PPO")
        for n in range(12):
            m.cell(plan, f"J{3301 + n}", price=250, fee=None, allowed=50000 - 1000 * n, group_name="drugs", clinician="any")
    with_store(drugs)
    d = ask("plan", insurer="Aetna")
    assert [r["code"] for r in d["drugs_skin_substitutes_and_radiation"]] == [f"J{3301 + n}" for n in range(10)] and d["prices"] == []
    assert d["drugs_skin_substitutes_and_radiation_left_out"] == {"codes": 2, "allowed": 790.0} and "words" not in d


def test_a_file_shorter_than_a_year_never_says_a_year(bare):
    def short(conn) -> None:
        m = Map(conn, months={"from": "2026-05", "to": "2026-11", "n": 7})
        m.cell(m.plan("Aetna PPO"), last_cents=9000)
    with_store(short)
    for call in ({"view": "list"}, {"view": "plan", "insurer": "Aetna"}, {"view": "code", "code": "99213"}, {"view": "changes"}):
        d = ask(**call)
        assert d["months_of_payments"] == {"from": "2026-05", "to": "2026-11", "months": 7}
        assert not re.search(r"\ba year\b|12 months", json.dumps(d))


# ================================================================================================== the questions a person types
def test_does_humana_pay_us_less_than_medicare_for_a_biopsy(bare):
    """Two plans fit "Humana", and each is answered for its biopsies alone. A third was never billed one."""
    def humana(conn) -> None:
        m = Map(conn)
        for kind, lob, biopsy in (("commercial PPO", "commercial", 7000), ("Medicare Advantage", "medicare_advantage", 9000), ("Medicaid", "medicaid_mco", None)):
            plan = m.plan(f"Humana {kind}", "Humana", lob=lob, kind=lob)
            m.cell(plan, "99213", price=7000, fee=8952, allowed=140000)
            if biopsy:
                m.cell(plan, "11102", price=biopsy, fee=8735, allowed=biopsy * 20)
        m.cell(m.plan("Cigna commercial PPO", "Cigna"), "11102", price=5000, fee=8735)
    with_store(humana)
    d = ask("plan", insurer="Humana", service="Biopsies")
    assert [(p["plan"], [(r["code"], r["price"], r["medicares_fee"], r["pct_of_comparison"], r["payments_behind_it"], r["units"]) for r in p["prices"]])
            for p in d["plans"]] == [("Humana Medicare Advantage", [("11102", 90.0, 87.35, 103, 20, 20)]), ("Humana commercial PPO", [("11102", 70.0, 87.35, 80, 20, 20)])]
    assert d["plans_not_paid_for_it"] == 1 and "plans_left_out" not in d and "the_whole_plan" not in d["plans"][0]
    assert d["months_of_payments"] == {"from": "2025-12", "to": "2026-11", "months": 12} and d["prices_read_in_year"] == "2026"
    assert d["compared_with"] == "Medicare's fee" and "at least 5 payments" in d["how_to_read"] and "fewer than 20 payments with its count" in d["how_to_read"]
    # the same of one code at all of Humana, and of the one plan
    rows = ask("code", code="11102", insurer="Humana")["prices"]
    assert [(r["plans"], r["price"], r["pct_of_medicares_fee"]) for r in rows] == [(["Humana commercial PPO"], 70.0, 80),
                                                                                  (["Humana Medicare Advantage"], 90.0, 103)]
    assert ask("plan", insurer="Humana commercial PPO", service="biopsy")["prices"] == d["plans"][1]["prices"]


def test_a_service_at_an_insurer_of_many_plans(bare):
    """Five plans are answered in one look, the most allowed first, each with a share of the rows; the rest are named."""
    def seven(conn) -> None:
        m = Map(conn)
        for n in range(7):
            plan = m.plan(f"Aetna commercial PPO (INVENTED {n})")
            for code in ("11102", "11104", "11106", "99213"):
                for place, clinician in (("office", "physician"), ("office", "pa_np"), ("facility", "physician")):
                    m.cell(plan, code, allowed=100000 - 1000 * n, place=place, clinician=clinician)
    with_store(seven)
    d = ask("plan", insurer="Aetna", service="Biopsies")
    assert [p["plan"] for p in d["plans"]] == [f"Aetna commercial PPO (INVENTED {n})" for n in range(5)] and "plans_not_paid_for_it" not in d
    assert d["plans_left_out"] == {"plans": 2, "names": ["Aetna commercial PPO (INVENTED 5)", "Aetna commercial PPO (INVENTED 6)"]}
    assert all(len(p["prices"]) == 8 and p["prices_left_out"]["prices"] == 1 for p in d["plans"])
    assert {r["code"] for p in d["plans"] for r in p["prices"]} == {"11102", "11104", "11106"}


def test_which_insurer_should_we_renegotiate_first(site):
    d = ask("list")
    first = d["start_with"]
    assert (first["with"], first["pct_of_comparison"], first["gain"], first["plans_added_up"]) == ("Aetna's commercial plans", 81, 4212.28, 3)
    assert first["largest_part"] == {"plan": MAPLE, "gain": 2624.76}
    assert first["gain_from_the_insurer"] + first["gain_from_patients"] == pytest.approx(first["gain"])
    assert "contract question" in first["words"] and "None of it can be appealed." in first["words"]
    assert d["compared_with"] == "Medicare's fee" and d["months_of_payments"]["months"] == 12
    assert "No practice gets all of this." in d["how_to_read"]


def test_who_pays_the_least_for_a_code(site):
    d = ask("code", code="99213")
    lowest = d["prices"][0]
    assert lowest["plans"] == ["Centene Medicaid managed care"] and lowest["price"] == 45.0 and lowest["payments_behind_it"] == 22
    assert d["medicares_published_fee"] == [{"state": "IN", "dollars": 90.09}, {"state": "KY", "dollars": 89.52}]
    # two plans with 11 and 12 payments were paid for it too: their prices are given with that count
    few = [(r["plans"], r["price"], r["payments_behind_it"], r["of_them_at_this_price"], r["read_from"]) for r in d["prices"] if r["payments_behind_it"] < 20]
    assert few == [(["Centene commercial HMO"], 50.0, 11, 11, "Few payments"), (["Aetna Medicare Advantage"], 89.52, 12, 12, "Few payments")]
    assert "with its count" in d["how_to_read"]


def test_did_any_plan_cut_its_prices_this_year(bare):
    def moved(conn) -> None:
        m = Map(conn)
        for name, code, now, last, allowed in (("Aetna PPO", "99213", 6800, 8000, 300000), ("Aetna PPO", "99214", 9900, 10000, 100000),
                                               ("Cigna PPO", "17000", 5000, 4000, 200000), ("Cigna PPO", "88305", 5100, 5130, 50000),
                                               ("Cigna PPO", "17110", 3600, 4000, 150000)):
            plan = m.of and next((p for p, row in m.of.items() if row["name"] == name), None) or m.plan(name, name.split()[0])
            m.cell(plan, code, price=now, last_cents=last, allowed=allowed, medicare_last_cents=10200)
    with_store(moved)
    d = ask("changes")
    assert [(r["plan"], r["code"], r["price_the_year_before"], r["price_now"], r["change_pct"], r["medicares_change_pct"], r["allowed"])
            for r in d["cuts"]] == [("Aetna PPO", "99213", 80.0, 68.0, -15, -2, 3000.0), ("Cigna PPO", "17110", 40.0, 36.0, -10, -2, 1500.0),
                                    ("Aetna PPO", "99214", 100.0, 99.0, -1, -2, 1000.0)]           # (the most allowed first, whoever pays it)
    assert [(r["plan"], r["code"], r["change_pct"]) for r in d["raises"]] == [("Cigna PPO", "17000", 25)]        # (under 1 percent is no move)
    assert (d["plans_that_cut"], d["plans_that_raised"], d["compared"]) == (2, 1, {"plans": 2, "prices": 5})
    assert [r["code"] for r in ask("changes", insurer="Aetna", code="99213")["cuts"]] == ["99213"]
    d = ask("changes", code="88305")
    assert d["cuts"] == d["raises"] == [] and d["words"] == "No price that can be compared with last year's moved by 1% or more. That takes 20 payments in both years."


def test_a_year_nothing_can_be_compared_with_is_never_called_no_move(bare):
    """A price on 20 payments with none a year ago: "no price moved" would be a guess."""
    with_store(lambda conn: (lambda m: m.cell(m.plan("Aetna PPO")))(Map(conn)))
    d = ask("changes")
    assert d["cuts"] == d["raises"] == [] and d["compared"] == {"plans": 0, "prices": 0}
    assert d["words"] == "No price here can be compared with last year's. That takes 20 payments in both years."


# ============================================================================================================= what a price rests on
def test_every_price_the_page_shows_is_given_with_what_it_rests_on(bare):
    """20 payments, 7 that agree, 7 that do not, 20 of many amounts, 4: what each row says, on the plan's page and the code's."""
    def rows(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna PPO")
        m.cell(plan, "99213", price=8000, price_lines=22, price_share=0.9091, few_patients=1, allowed=900000)
        m.cell(plan, "99214", price=9000, price_lines=7, price_share=0.8571, price_from="few", list_cents=None, allowed=800000)
        m.cell(plan, "17000", price=4500, price_lines=9, price_share=0.3333, price_from="few", list_cents=None, allowed=700000)
        many = m.cell(plan, "11305", price=None, price_from="differ", price_lines=21, price_share=None, list_cents=None, allowed=600000)
        for n in range(21):          # 7,000 on 6, then 7,100 on 3, and 12 other amounts once each
            m.line(many, f"d{n}", 7000 if n < 6 else 7100 if n < 9 else 7200 + 10 * n)
        m.cell(plan, "11200", price=None, price_from="none", price_lines=4, price_share=None, list_cents=None, allowed=500000)
    with_store(rows)
    d = ask("plan", insurer="Aetna PPO")
    of = {r["code"]: r for r in d["prices"] + d["no_one_price"]}
    assert [r["code"] for r in d["prices"]] == ["99213", "99214"] and [r["code"] for r in d["no_one_price"]] == ["17000", "11305"]
    assert (of["99213"]["price"], of["99213"]["payments_behind_it"], of["99213"]["of_them_at_this_price"]) == (80.0, 22, 20)
    assert of["99213"]["few_patients"] == "fewer than 11 patients: for inside use, the meeting sheet leaves it out" and "few_patients" not in of["99214"]
    assert (of["99214"]["price"], of["99214"]["payments_behind_it"], of["99214"]["of_them_at_this_price"], of["99214"]["read_from"]) == (90.0, 7, 6, "Few payments")
    assert of["17000"]["no_one_price"] == {"paid_most_often": 45.0, "on_payments": 3} and of["17000"]["payments_behind_it"] == 9
    assert not {"price", "of_them_at_this_price", "read_from", "gain"} & set(of["17000"]) and not {"price", "gain"} & set(of["11305"])
    several = of["11305"]["no_one_price"]
    assert several["amounts"][:2] == [{"dollars": 70.0, "payments": 6}, {"dollars": 71.0, "payments": 3}] and len(several["amounts"]) == 8
    assert several["other_amounts"] == 6 and several["half_of_the_payments_between"] == [70.0, 73.5] and of["11305"]["payments_behind_it"] == 21
    assert d["too_few_payments_for_a_price"] == {"codes": 1} and "11200" not in json.dumps(d) and "words" not in d
    # the same of each code at every insurer
    for code in ("99213", "99214"):
        (row,) = ask("code", code=code)["prices"]
        assert {k: v for k, v in of[code].items() if k in row} == {k: v for k, v in row.items() if k in of[code]} and row["plans"] == ["Aetna PPO"]
    for code in ("17000", "11305"):
        d = ask("code", code=code)
        assert d["prices"] == [] and d["no_one_price"][0]["no_one_price"] == of[code]["no_one_price"] and "words" not in d
    d = ask("code", code="11200")
    assert d["prices"] == [] and "no_one_price" not in d and d["too_few_payments_for_a_price"] == {"plans": 1} and "11200" in d["words"]


def test_a_plans_few_patients_are_said_and_its_price_lists_row_names_it(site):
    """17000 at Aetna: BIRCH PPO has three patients for it, at the price of the list it shares with MAPLE PPO."""
    d = ask("plan", insurer=BIRCH)
    assert {r["code"]: r.get("few_patients") for r in d["prices"]} == {"99214": None, "99213": None, "17000": AI.FEW_PATIENTS}
    got = next(r for r in ask("code", code="17000")["prices"] if r["insurer"] == "Aetna")
    assert sorted(got["plans"]) == [BIRCH, MAPLE] and got["price"] == 45.0 and "few_patients" not in got       # (enough behind the two together)
    assert ask("code", code="17000", insurer=BIRCH)["prices"] == [got]


def test_no_claims_id_and_none_of_the_maps_own_reaches_the_model(site):
    """Every question the tool can be asked of this practice, against every id its tables hold. An item's id is given where one is open:
    Ask's item tool takes it, as it takes the lists'."""
    secret: set[str] = {world.RUN, world.SHORT_TITLE, "TRICARE"}
    for rows in world.tables().values():
        for r in rows:
            secret |= {str(v) for k, v in r.items() if k in ("plan_id", "insurer_id", "list_id", "line_key", "patient_control_number") and v}
    calls = every_call(site)
    seen = "\n".join(json.dumps(ask(**call)) for call in calls)
    items = set(re.findall(r'"open_item": "([0-9a-f]{24})"', seen))
    assert len(calls) > 400 and [s for s in sorted(secret) if s in seen] == [] and items
    assert items <= {r[0] for r in with_store(lambda conn: conn.execute("SELECT finding_id FROM findings").fetchall())}
    assert not re.search(r"\b[0-9a-f]{12}\b|_cents|\bCB\d|\bM\d{8}\b|\b\d{10}\b", seen)


def rows_by(sql: str) -> list[list]:
    out, err = api_chat.run_tool("query", {"sql": sql}, {"files": [], "blind": None})
    assert not err, out
    return out["rows"]


def test_a_free_query_reads_the_maps_tables_as_they_join(site):
    """What no page asks of the map is asked of its tables, joined with the remittances as the schema tool says. The figures are the page's."""
    d = page(site, "/plan", plan=MAPLE_ID)
    one = next(r for r in d["rows"] if (r["code"], r["clinician"]) == ("99213", "physician"))
    ((price, lines, medicare),) = rows_by("SELECT c.price_cents, c.price_lines, c.medicare_cents FROM imap_cells c JOIN imap_plans p ON p.plan_id = c.plan_id "
                                          f"WHERE p.name = '{MAPLE}' AND c.code = '99213' AND c.clinician = 'physician'")
    assert (price, lines, medicare) == (one["price_cents"], one["price_lines"], one["medicare_cents"])
    # the payments behind it, with the remittance's own day and money, by office
    want = page(site, "/lines", plan=MAPLE_ID, code="99213")
    got = rows_by("SELECT o.name, count(*), sum(l.paid_cents) FROM imap_lines i JOIN imap_cells c ON c.cell_id = i.cell_id JOIN lines l ON l.line_key = i.line_key "
                  f"LEFT JOIN imap_offices o ON o.office_id = i.office_id WHERE c.plan_id = '{MAPLE_ID}' AND c.code = '99213' AND i.year = '2026' AND i.priced = 1 "
                  "GROUP BY o.name")
    assert sum(r[1] for r in got) == want["lines"] and sum(r[2] for r in got) == sum(r["paid_cents"] for r in want["rows"])
    assert {r[0] or "" for r in got} == {r["office"] for r in want["rows"]}
    # each table is listed with what it holds, and the schema's joins are columns of theirs
    listed, _err = api_chat.run_tool("schema", {}, {"files": []})
    have = {t["table"]: t for t in listed["tables"] if t["table"].startswith("imap_")}
    ddl = {t for t in world.tables() if t.startswith("imap_")}
    assert set(have) == ddl and len(ddl) == 8 and all(len(t["holds"]) > 40 and t["columns"] for t in have.values())
    for table, column in (("imap_lines", "line_key"), ("imap_lines", "cell_id"), ("imap_cells", "cell_id"), ("imap_cells", "plan_id"), ("imap_plans", "plan_id"),
                          ("imap_plans", "list_id"), ("imap_list_prices", "list_id"), ("imap_items", "finding_id"), ("imap_lines", "office_id")):
        assert column in have[table]["columns"] and column in have[table]["holds"] + have["imap_lines"]["holds"], (table, column)


def test_no_column_of_the_maps_tables_names_or_points_at_a_patient(site):
    """Planted names, birth dates, ids and claims' ids of the store: none is in any column of any of the eight tables. And a column that is
    added later has to be looked at here before Ask may read it."""
    columns = {
        "imap_plans": "plan_id insurer_id insurer lob kind negotiable ptype name short_name payer_names list_id fold folded patients first_month last_month",
        "imap_uses": "plan_id use lines paid_cents year_lines year_charge_cents year_allowed_cents year_paid_cents year_patient_cents",
        "imap_lists": "list_id base name apart plans",
        "imap_list_prices": "list_id year code part place price_cents lines share lines_all middle_cents pa_np_cents pa_np_how",
        "imap_cells": "cell_id plan_id code part place clinician group_name year_lines year_units year_charge_cents year_allowed_cents year_older_cents "
                      "year_paid_cents year_patient_cents price_year price_cents price_from price_lines price_share list_cents last_cents last_list_cents medicare_cents "
                      "medicare_last_cents medicare_next_cents medicare_from few_patients",
        "imap_lines": "cell_id year per_cents line_key priced npi office_id", "imap_offices": "office_id name state",
        "imap_items": "finding_id plan_id list_id code signal"}
    of_people = ("patient_last", "patient_first", "patient_id", "insured_id", "medical_record_number", "patient_control_number", "claim_key", "payer_claim_control")

    def planted(conn) -> set:
        have = [c for c in of_people if c in {r[1] for r in conn.execute("PRAGMA table_info(claims)")}]
        conn.execute("UPDATE claims SET " + ", ".join(f"{c} = 'ZZ{n}' || rowid" for n, c in enumerate(have) if c != "claim_key"))
        kept = {str(v) for r in conn.execute(f"SELECT {', '.join(have)} FROM claims") for v in r if v}
        return kept | {str(r[0]) for r in conn.execute("SELECT patient_control_number FROM lines")}
    secret = with_store(planted)
    assert len(secret) > 100
    for table, names in columns.items():
        assert next(t for t in api_chat.run_tool("schema", {"table": table}, {"files": []})[0]["tables"])["columns"] == names.split(), table
        got = with_store(lambda conn, table=table: conn.execute(f"SELECT * FROM {table}").fetchall())
        assert got and not secret & {str(v) for r in got for v in r}, table


def test_the_free_query_reads_no_meta_row(site):
    """The map's facts beside its tables are in meta, with the site's keys: no query reads or counts it, nor a join whose columns SQLite does
    not report to the guard (USING, NATURAL)."""
    for sql in ("SELECT * FROM meta", "SELECT key FROM meta", "SELECT count(*) FROM meta",
                "SELECT key FROM (SELECT NULL AS key) FULL JOIN meta USING (key)",
                "WITH q AS (SELECT key FROM (SELECT NULL AS key) NATURAL FULL JOIN meta) SELECT * FROM q",
                "SELECT count(*) FROM (SELECT 1 AS key) JOIN meta USING (key)"):
        out, err = api_chat.run_tool("query", {"sql": sql}, {"files": [], "blind": None})
        assert err is True, (sql, out)


# ================================================================================================================== the names
def test_a_plan_is_found_as_a_person_types_it(site):
    of = {p["name"] for p in every_plan(site)}
    aetna = {n for n in of if n.startswith("Aetna")}
    for typed, want in ((MAPLE, {MAPLE}), ("aetna  commercial ppo (maple ppo)", {MAPLE}), ("maple", {MAPLE}), ("Aetna", aetna), ("AETNA MA", None),
                        ("the Maple plan", {MAPLE}), ("Maple's PPO", {MAPLE}), ("Maple\u2019s", {MAPLE}), ("Aetna's PPO plans", {MAPLE, BIRCH, CEDAR}),
                        ("Aetna Medicare Advantage", {"Aetna Medicare Advantage"}), ("Aetna commercial PPO", {MAPLE, BIRCH, CEDAR}),
                        ("UHC", {"UnitedHealth commercial PPO"}), ("united healthcare", {"UnitedHealth commercial PPO"}),
                        ("BCBS", {"Anthem commercial PPO"}), ("Blue Cross", {"Anthem commercial PPO"}), ("wellcare", {"Centene Medicaid managed care"}),
                        ("Medicare", {n for n in of if n.startswith("Medicare ")}), ("Medicare Advantage", {n for n in of if "Advantage" in n}),
                        ("medigap", {"Mutual Of Omaha Medicare supplement indemnity"}), ("small plans of cigna", {"Small plans of Cigna, commercial"})):
        names = AI._Names
        got = with_store(lambda conn: (lambda n: {n.label[i] for i in n.matching(typed)})(names(conn)))
        if want is None:        # (two letters are a whole word: MA finds Medicare Advantage, and never MAPLE)
            assert got == {"Aetna Medicare Advantage"}, typed
        else:
            assert got == want, typed


def test_a_name_that_fits_several_plans_names_them_the_most_money_first(site):
    words = refused(view="plan", insurer="Aetna")
    assert [m for m in re.findall(r"Aetna [^;.]+", words) if m] and words.index("MAPLE") < words.index("CEDAR") < words.index("BIRCH")
    assert "4 plans" in words and "again" in words
    # the other views take all of them, and the insurer's own sum stands only over all of its plans
    d = ask("list", insurer="Aetna")
    assert {r["insurer"] for r in d["plans"]} == {"Aetna"} and d["insurers"] == [i for i in ask("list")["insurers"] if i["insurer"] == "Aetna"]
    assert "insurers" not in ask("list", insurer="maple")
    assert {r["insurer"] for r in ask("code", code="99213", insurer="Aetna")["prices"]} == {"Aetna"}
    # the clinicians and the payments are of one plan: asked which, among those that paid for the code, and never of one that did not
    for view in ("who", "payments"):
        words = refused(view=view, insurer="Aetna", code="99213")
        assert "4 plans that paid for 99213" in words and MAPLE in words and "again" in words
        assert ask(view, insurer="Aetna", code="88305")["plan"] == MAPLE and "Mohs" not in ask(view, insurer="Aetna", code="17311")["words"]


def test_many_plans_of_one_name_are_not_all_listed(bare):
    def many(conn) -> None:
        m = Map(conn)
        for n in range(30):
            m.cell(m.plan(f"Aetna commercial PPO (INVENTED {n:02d})", patients=100 - n))
    with_store(many)
    words = refused(view="plan", insurer="Aetna")
    assert "30 plans" in words and "INVENTED 00" in words and "INVENTED 29" not in words and "20 more" in words and len(words) < 1500


def test_an_insurer_that_is_not_there_and_one_too_small_to_name_get_the_same_words(site):
    """TRICARE has two patients here: that it exists is as much as the figures may say, and they do not."""
    for view in ("list", "plan", "code", "changes"):
        more = {"code": "99213"} if view == "code" else {}
        words = {refused(view=view, insurer=name, **more) for name in ("TRICARE", "Kaiser", "zzz", "Dr. Three", "1000000011")}
        assert len(words) == 1 and "11 patients" in words.pop()
    assert "; and more" not in refused(view="plan", insurer="zzz")
    site.mp.setattr(AI, "NAMED", 1)
    assert refused(view="plan", insurer="zzz").endswith("The insurers it names: Aetna; UnitedHealth; Cigna; and more.")


def test_a_long_list_of_names_is_counted(bare):
    """12 plans on one price list share a row; 12 paid nothing lately, and 12 only pay second."""
    def crowd(conn) -> None:
        m = Map(conn)
        for n in range(12):
            m.cell(m.plan(f"Aetna commercial PPO (LISTED {n:02d})", on="Aetna"), price_from="list")
            m.plan(f"Aetna commercial HMO (QUIET {n:02d})")
            m.use(m.plan(f"Aetna Medicare supplement (SECOND {n:02d})", lob="supplement", kind="supplement"), "second", paid=5000 + n)
        m.list_price(next(iter(m.of)), 8000)
    with_store(crowd)
    (row,) = ask("code", code="99213")["prices"]
    assert len(row["plans"]) == 10 and row["more_plans"] == 2 and row["units"] == 240 and row["payments_behind_it"] == 30
    d = ask("list", insurer="Aetna")
    assert len(d["paid_nothing_in_these_months"]) == 10 and d["paid_nothing_in_these_months_left_out"] == {"plans": 2}
    assert len(d["pay_second"]) == 10 and d["pay_second_left_out"] == {"plans": 2}
    d = ask("plan", insurer="Aetna commercial PPO (LISTED 00)")
    assert d["price_list_shared_with"]["plans"] == 11 and len(d["price_list_shared_with"]["names"]) == 10
    assert d["other_plans_of_the_same_insurer"]["plans"] == 35 and len(d["other_plans_of_the_same_insurer"]["names"]) == 10


def test_two_plans_of_one_name_are_told_apart(bare):
    """A fold of small plans on one price list and one across lists share their words; so do two plans that differ by price list."""
    def twins(conn) -> None:
        m = Map(conn)
        for on, now in (("Aetna list one", 7000), ("Aetna list two", 9000)):
            m.cell(m.plan("Aetna commercial PPO " + on, on=on), price=now)
        conn.execute("UPDATE imap_plans SET name = 'Aetna commercial PPO', short_name = 'Aetna commercial PPO'")
        m.cell(m.plan("Small plans of Aetna, commercial", on="Aetna list one", fold="list", folded=3))
        lone = m.plan("Small plans of Aetna, commercial, across", list_id=None, fold="lob", folded=2)
        m.cell(lone, price=6000)
        conn.execute("UPDATE imap_plans SET name = 'Small plans of Aetna, commercial' WHERE plan_id = ?", (lone,))
        for n, now in enumerate((5000, 4000)):
            m.cell(m.plan(f"Cigna PPO {n}", "Cigna", on="Cigna"), price=now, allowed=200000 - n)
        conn.execute("UPDATE imap_plans SET name = 'Cigna PPO', short_name = 'Cigna PPO' WHERE insurer = 'Cigna'")
    with_store(twins)
    labels = {r["plan"] for r in ask("list", insurer="Aetna")["plans"]}
    assert labels == {"Aetna commercial PPO, price list Aetna list one", "Aetna commercial PPO, price list Aetna list two",
                      "Small plans of Aetna, commercial, price list Aetna list one", "Small plans of Aetna, commercial, on several price lists"}
    assert "price list Aetna list one" in refused(view="plan", insurer="Aetna commercial PPO")
    assert {label: ask("plan", insurer=label)["prices"][0]["price"] for label in labels} == dict(zip(sorted(labels), (70.0, 90.0, 60.0, 80.0)))
    # not even the price list tells these two apart
    twin = [r["plan"] for r in ask("list", insurer="Cigna")["plans"]]
    assert twin == ["Cigna PPO, price list Cigna (1 of 2)", "Cigna PPO, price list Cigna (2 of 2)"]
    assert [ask("plan", insurer=label)["prices"][0]["price"] for label in twin] == [50.0, 40.0]


def test_other_plans_of_an_insurer_that_the_name_left_out_are_said(site):
    d = ask("changes", insurer="maple")
    assert d["other_plans_of_the_same_insurer"]["plans"] == 3 and CEDAR in d["other_plans_of_the_same_insurer"]["names"]
    assert "other_plans_of_the_same_insurer" not in ask("changes", insurer="Aetna")


def test_a_plan_with_no_money_in_the_months_is_answered_by_what_it_has(site):
    d = ask("list", insurer="Centene commercial HMO")
    assert d["plans"] == [] and "words" not in d and d["paid_nothing_in_these_months"] == [{"plan": "Centene commercial HMO", "last_payment": "2025-11"}]
    d = ask("list", insurer="Mutual of Omaha")
    assert d["plans"] == [] and d["pay_second"] == [{"plan": "Mutual Of Omaha Medicare supplement indemnity", "lines": 11, "paid": 176.0}]
    d = ask("list", insurer="Medicare")          # (not one to negotiate with, and shown as asked for by name)
    assert len(d["plans"]) == 2 and not {"start_with", "together", "shown"} & set(d)
    assert ask("list", insurer="Medicare", show="negotiable")["plans"] == [] and "show=all" in ask("list", insurer="Medicare", show="negotiable")["words"]
    d = ask("list", insurer="UMWA")
    assert d["plans"][0]["paid_with_no_allowed_amount"] > 0 and "allowed" in d["plans"][0]["note"]


# ============================================================================================= nobody billed it, or nobody pays it
def test_a_code_nobody_pays(site):
    d = ask("code", code="99215")
    assert d["prices"] == [] and "too_few_payments_for_a_price" not in d and d["words"] == "No insurer has paid you for 99215 billed this way."
    assert [m["state"] for m in d["medicares_published_fee"]] == ["IN", "KY"]
    d = ask("code", code="99213", place="center")
    assert d["billed_as"].startswith("Surgery center's own fee") and d["medicares_published_fee"] == [] and d["prices"] == []
    d = ask("code", code="99998")
    assert d["prices"] == [] and d["medicares_published_fee"] == [] and "99998" in d["words"]
    d = ask("code", code="17110", insurer="Humana")
    assert d["prices"] == [] and "Humana" not in d["words"] and "17110" in d["words"] and "too_few_payments_for_a_price" not in d
    d = ask("plan", insurer="Humana commercial PPO", service="Mohs")
    assert d["prices"] == [] and "Mohs" in d["words"] and d["the_whole_plan"]["allowed"] > 0
    d = ask("plan", insurer="Humana", service="Mohs")
    assert d["plans"] == [] and "Mohs" in d["words"]


def test_a_plan_with_too_few_payments_says_so(bare):
    def few(conn) -> None:
        m = Map(conn)
        m.cell(m.plan("Aetna Medicare Advantage", lob="medicare_advantage", kind="medicare_advantage"), price=None, price_from="none", price_lines=4,
               price_share=None)
    with_store(few)
    d = ask("plan", insurer="Aetna Medicare Advantage")
    assert d["prices"] == [] and d["the_whole_plan"]["note"] == "Too few payments to tell its prices" and "gain" not in d["the_whole_plan"]
    assert d["too_few_payments_for_a_price"] == {"codes": 1} and d["words"].startswith("Too few payments to tell a price.")


def test_a_plans_percent_counts_prices_on_few_payments_and_gives_them(site):
    """Five payments that agree count in what a plan's prices come to, as on the page. The price is given with its count."""
    d = ask("plan", insurer="Aetna Medicare Advantage")
    [plan] = [p for i in page(site)["insurers"] for p in i["plans"] if p["name"] == "Aetna Medicare Advantage"]
    assert (d["the_whole_plan"]["pct_of_comparison"], d["the_whole_plan"]["gain"]) == (share(plan["pct"]), usd(plan["gain_cents"])) == (100, 0.0)
    (row,) = d["prices"]
    assert (row["code"], row["payments_behind_it"], row["of_them_at_this_price"], row["read_from"]) == ("99213", 12, 12, "Few payments")


def test_how_a_code_is_billed_is_asked_and_the_other_ways_are_said(site):
    d = ask("code", code="99213")
    assert d["billed_as"] == "Office, Physician" and set(d["other_ways_billed"]) == {"Office, PA or NP", "Office, Clinician not named"}
    # asked of an insurer that was paid for it another way only: "billed this way", and the ways there are
    with_store(lambda conn: conn.execute("UPDATE imap_cells SET clinician = 'pa_np' WHERE code = '17110' AND plan_id = ?", (MAPLE_ID,)))
    d = ask("code", code="17110", insurer="maple", clinician="physician")
    assert d["prices"] == [] and "17110 billed this way" in d["words"] and "Office, PA or NP" in d["other_ways_billed"]
    assert [r["plans"] for r in ask("code", code="17110", insurer="maple", clinician="PA or NP")["prices"]] == [[MAPLE]]
    d = ask("code", code="99213", clinician="pa_np", part="whole", place="office")
    want = [r for r in page(site, "/code", code="99213", clinician="pa_np")["rows"] if told(r)]
    assert d["billed_as"] == "Office, PA or NP" and [r["price"] for r in d["prices"]] == [usd(r["price_cents"]) for r in want] and len(want) > 2


# ==================================================================================================== no map, an old one, the other site
def test_before_a_map_is_made_the_page_s_own_sentence_is_the_answer(bare):
    want = page(bare)
    assert want["ready"] is False
    for args in ({"view": "list"}, {"view": "plan", "insurer": "Humana"}, {"view": "code", "code": "99213"}, {"view": "changes"}, {}):
        out, err = api_chat.run_tool("insurers", args, {"files": [], "blind": None})
        assert not err and out == {"view": args.get("view", "list"), "page": "Insurers", "ready": False, "message": want["message"]}


def test_a_map_that_is_behind_is_answered_with_the_pages_sentence(bare):
    with_store(lambda conn: world.write_rows(conn, "behind"))
    want = page(bare)
    assert want["behind"] and "Dec 11" in want["message"]
    for call in ({"view": "list"}, {"view": "plan", "insurer": MAPLE}, {"view": "code", "code": "99213"}, {"view": "changes"}):
        d = ask(**call)
        assert d["ready"] and d["behind"] == want["message"] and d["made_days_ago"] == 1 and "run-" not in json.dumps(d)


def test_the_serverless_site_sends_to_the_servers_and_opens_nothing(site):
    site.mp.setenv("REMITWATCH_MODE", "serverless")
    site.mp.setattr(api, "db", lambda: pytest.fail("the dashboard's copy holds no map: it need not be fetched"))
    for call in ({"view": "list"}, {"view": "plan", "insurer": MAPLE}, {"view": "code", "code": "99213"}, {"view": "changes"}):
        out, err = api_chat.run_tool("insurers", call, {"files": [], "blind": None})
        assert not err and out["ready"] is False and out["message"] == im.ON_SERVER.format(site="") and len(out) == 4


def test_a_store_with_no_full_month_has_a_map_with_nothing_in_it(bare):
    with_store(lambda conn: Map(conn, months=None, price_year=None))
    d = ask("list")
    assert d["ready"] and d["plans"] == [] and "months_of_payments" not in d and d["words"]
    assert d["start_with"] == {"words": "No plan can be compared yet. A price is compared once at least 5 payments back it."}
    assert ask("changes")["cuts"] == [] and ask("code", code="99213")["prices"] == []


def test_one_plan_to_start_with_goes_by_its_own_name(bare):
    def one(conn) -> None:
        m = Map(conn)
        m.cell(m.plan("Aetna PPO"), price=8000)
        m.cell(m.plan("Aetna Medicare Advantage", lob="medicare_advantage", kind="medicare_advantage"), price=9000)
    with_store(one)
    first = ask("list")["start_with"]
    assert (first["with"], first["pct_of_comparison"]) == ("Aetna PPO", 80) and not {"plans_added_up", "largest_part"} & set(first)


@pytest.mark.parametrize("insurer,kind,said", [("Aetna", "commercial", "Aetna's commercial plans"), ("Harvest", "medicare_advantage", "Harvest's Medicare Advantage plans"),
                                               ("Mutual Benefits", "commercial", "Mutual Benefits' commercial plans")])
def test_an_insurers_plans_are_named_as_on_the_page(bare, insurer, kind, said):
    def two(price):
        def rows(conn) -> None:
            m = Map(conn)
            for name in ("ONE", "TWO"):
                m.cell(m.plan(f"{insurer} {name}", insurer, lob=kind, kind=kind), price=price)
        return rows
    with_store(two(8000))
    assert ask("list")["start_with"]["with"] == said
    with_store(lambda conn: conn.execute("UPDATE imap_cells SET price_cents = 11000"))
    assert ask("list")["start_with"] == {"words": "Every insurer you can negotiate with pays at least Medicare's fee, as far as its prices can be read. "
                                                  f"The lowest are {said}, at 110%."}


@pytest.mark.parametrize("unread,charged,held,more", [
    (0, 90000, "", ""),
    (1, 90000, "", " Nothing is known yet of 1 other: too little of what it paid has a price."),
    (2, 9500, ", or your own average charge where that is lower", " Nothing is known yet of 2 others: too little of what they paid has a price.")])
def test_where_no_plan_pays_under_the_comparison_the_lowest_is_said(bare, unread, charged, held, more):
    """The page's own words, and what they leave open: an insurer whose prices cannot be read, a price held to the practice's own charge."""
    def above(conn) -> None:
        m = Map(conn)
        for name, now, fee in (("Aetna PPO", 11000, 10000), ("Cigna PPO", 12000, 10000)):
            m.cell(m.plan(name, name.split()[0]), price=now, fee=fee)
        if held:            # (Medicare's fee is over what the practice charges, and this insurer pays the whole charge)
            m.cell(m.plan("Humana PPO", "Humana"), price=charged, fee=8636, year_charge_cents=20 * charged)
            m.cell(m.plan("Humana HMO", "Humana"), "99214", price=charged, fee=10000, year_charge_cents=20 * charged)
        for n in range(unread):
            m.cell(m.plan(f"Invented {n} PPO", f"Invented {n}"), price=None, price_from="none", price_lines=4, price_share=None, list_cents=None)
    with_store(above)
    first = ask("list")["start_with"]
    lowest = "The lowest is Aetna PPO, at 110%." if not held else "The lowest are Humana's commercial plans, at 105%."
    assert "with" not in first and first["words"] == (f"Every insurer you can negotiate with pays at least Medicare's fee{held}, as far as its prices "
                                                      f"can be read. {lowest}{more}")


# ========================================================================================================= what the model may send
def test_inputs_off_the_schema_are_told_in_words(site):
    """The API holds no tool call to its schema: every one of these is refused in words, never a failure of the question."""
    huge, deep = "9" * 5000, {"a": {"b": ["c"]}}
    for args, word in (({"view": ["list"]}, "view"), ({"view": "sheet"}, "view"), ({"view": deep}, "view"), ({"view": "list", "show": "everything"}, "show"),
                       ({"view": "list", "order": 5}, "order"), ({"view": "list", "against": "plan"}, "against"), ({"view": "list", "percent": 400}, "50"),
                       ({"view": "list", "percent": "a lot"}, "50"), ({"view": "list", "percent": True}, "50"), ({"view": "list", "percent": [110]}, "50"),
                       ({"view": "list", "percent": -110}, "50"), ({"view": "list", "percent": 110.5}, "50"), ({"view": "list", "percent": huge}, "50"),
                       ({"view": "list", "percent": 110, "against": "others"}, "percent"),
                       ({"view": "plan"}, "insurer"), ({"view": "plan", "insurer": ["Aetna"]}, "insurer"), ({"view": "plan", "insurer": deep}, "insurer"),
                       ({"view": "plan", "insurer": huge}, "characters"), ({"view": "plan", "insurer": "Aetna\x00\n"}, "plain text"),
                       ({"view": "plan", "insurer": "!!!"}, "11 patients"), ({"view": "plan", "insurer": MAPLE, "service": "surgery"}, "Biopsies"),
                       ({"view": "plan", "insurer": MAPLE, "service": deep}, "service"), ({"view": "plan", "insurer": MAPLE, "code": "Z"}, "code"),
                       ({"view": "code"}, "code"), ({"view": "code", "code": "99213-25"}, "code"), ({"view": "code", "code": huge}, "code"),
                       ({"view": "code", "code": ["99213"]}, "code"), ({"view": "code", "code": "17311' OR 1=1"}, "code"),
                       ({"view": "code", "code": "99213", "place": "home"}, "place"), ({"view": "code", "code": "99213", "part": 26.5}, "part"),
                       ({"view": "code", "code": "99213", "clinician": {"npi": 1}}, "clinician"), ({"view": "code", "code": "99213", "against": "others"}, "against"),
                       ({"view": "who", "insurer": MAPLE}, "code"), ({"view": "payments", "code": "99213"}, "insurer"),
                       ({"view": "who", "insurer": MAPLE, "code": "99213", "year": "last year"}, "year"),
                       ({"view": "who", "insurer": MAPLE, "code": "99213", "year": huge}, "characters"),
                       ({"view": "payments", "insurer": MAPLE, "code": "99213", "year": [2026]}, "year"),
                       ({"view": "who", "insurer": MAPLE, "code": "99213", "clinician": "physician"}, "clinician"),
                       ({"view": "code", "code": "99213", "year": "2026"}, "year"),
                       ({"view": "list", "code": "99213"}, "code"), ({"view": "changes", "order": "gain"}, "order"), ({"view": "list", "with": MAPLE}, "with"),
                       ({"view": "list", "npi": "1000000011"}, "npi")):
        words = refused(**args)
        assert word in words and huge[:200] not in words and len(words) < 900, (args, words)


def test_what_is_nearly_right_is_taken(site):
    assert ask("list", percent="110%")["compared_with"] == ask("list", percent=110.0)["compared_with"] == "110% of Medicare's fee"
    assert ask("code", code=" j3301 ")["code"] == "J3301" and ask("code", code=99213)["code"] == "99213"
    assert ask("code", code="99213", insurer="", place=None)["prices"] == ask("code", code="99213")["prices"]
    d = ask("plan", insurer=MAPLE, service="excision", code="")
    assert [r["code"] for r in d["prices"] + d["no_one_price"]] == ["11200", "11305"] and ask("plan", insurer=MAPLE, service="EST_VISIT")["prices"]
    assert ask("who", insurer=MAPLE, code="99213", year=2025)["who"] == ask("who", insurer=MAPLE, code="99213", year=" 2025 ")["who"]


# ================================================================================================ in the question box, and its size
def test_staff_without_the_owners_password_are_answered(site):
    """The page refuses them; Ask does not (the owner's decision of 7 Dec 2026)."""
    assert site.web.get("/api/insurers", auth=LOGIN).status_code == 403
    fake = FakeClient([([tool_use("insurers", {"view": "code", "code": "99213"})], "tool_use"), ([text("Centene pays the least.")], "end_turn")])
    site.mp.setattr(api_chat, "_client", lambda: fake)
    asked = {"messages": [{"role": "user", "text": "Who pays the least for 99213?"}], "screen": {"tab": "insurers"}}
    r = site.web.post(ASK, json=asked, headers=H, auth=LOGIN)
    assert r.status_code == 200 and r.json()["tools"] == ["insurers"], r.text
    ((err, got),) = tool_results(fake.sent)
    assert not err and got["prices"] == ask("code", code="99213")["prices"]
    assert fake.sent[0]["messages"][-1]["content"].startswith("[On screen: the Insurers page]")


def test_the_model_is_told_when_to_use_it(site):
    words = " ".join(api_chat.system_prompt().split())
    where = words.index("(insurers: the Insurers page")
    for hint in ("Medicare", "pays the least", "renegotiate", "changed since last year"):
        assert hint in words[where - 250:where + 250], hint
    # any question on a contract, a price or a payment: this tool first, then the tables it names, which a query may read
    where = words.index("Any question on an insurer, a plan, a contract, a price or a payment gets an answer: insurers first")
    part = words[where:words.index("What the tools hold")]
    readable = {t["table"]: t["columns"] for t in api_chat.run_tool("schema", {}, {"files": []})[0]["tables"]}
    assert set(re.findall(r"imap_[a-z_]+", part)) == {"imap_plans", "imap_cells", "imap_lines"} <= set(readable)
    assert {"claim_key", "transaction_key"} <= set(readable["lines"]) and {"claims", "transactions"} <= set(readable)
    assert "What a contract says is not on file" in part and "few payments with how many" in part
    # a report's tables are the server's, in Word unless another format is asked
    made = words[words.index("When the person asks for a report"):]
    assert "Word unless they ask for another format" in made and "3 to 5 sentences" in made and "insurers, list or query blocks" in made
    blocks = api_chat.TOOLS[[t["name"] for t in api_chat.TOOLS].index("make_document")]["input_schema"]["properties"]["blocks"]["items"]["properties"]
    assert {"insurers", "list", "query"} <= set(blocks)
    (tool,) = AI.TOOLS
    props = tool["input_schema"]["properties"]
    assert tool["name"] == "insurers" and set(props["view"]["enum"]) == set(AI.TAKES) == {"list", "plan", "code", "changes", "who", "payments"}
    assert set(props) == {"view"} | set().union(*AI.TAKES.values()) and all(p["description"] for p in props.values())
    assert props["service"]["enum"] == list(activity.FAMILY_LABEL.values())


def test_a_feed_that_is_behind_is_said_beside_the_figures(site, monkeypatch):
    from remitwatch import api_ema
    monkeypatch.setattr(api_ema, "blind_spot", lambda conn: {"blind": True, "cents": 123400, "lines": ["No remittance after Nov 30, 2026."]})
    out, err = api_chat.run_tool("insurers", {"view": "list"}, {"files": []})
    assert not err and out["blind_spot"]["dollars_the_site_cannot_check"] == 1234.0 and out["plans"]


def test_an_answer_is_of_one_map(site):
    """A build that lands between two reads of one answer is in none of them: the names and the figures are of one state of the store."""
    from remitwatch import insurer_map_read as read
    real = read.plan_answer

    def meanwhile(conn, *args, **kw):
        with_store(lambda other: other.execute("DELETE FROM imap_plans"))
        return real(conn, *args, **kw)
    site.mp.setattr(read, "plan_answer", meanwhile)
    assert ask("plan", insurer=MAPLE)["plan"] == MAPLE
    assert "11 patients" in refused(view="plan", insurer=MAPLE)


def test_the_answers_stay_short_and_quick_on_a_large_map(bare):
    """300 plans of 30 insurers with 60 codes each (18,000 code rows): what one look hands the model, and how long it takes."""
    def large(conn) -> None:
        m = Map(conn)
        for n in range(300):
            plan = m.plan(f"Insurer {n % 30:02d} commercial PPO (INVENTED GROUP {n:03d})", f"Insurer {n % 30:02d}", on=f"List {n % 90}", patients=20 + n)
            for c in range(60):
                m.cell(plan, f"{11000 + 7 * c}", price=5000 + 10 * n + c, allowed=100000 + n, last_cents=5200 + 9 * n)
    with_store(large)
    for call in ({"view": "list"}, {"view": "list", "order": "percent", "against": "others"}, {"view": "list", "insurer": "Insurer 07"},
                 {"view": "plan", "insurer": "Insurer 07 commercial PPO (INVENTED GROUP 007)"}, {"view": "code", "code": "11007"}, {"view": "changes"},
                 {"view": "changes", "insurer": "Insurer 07"}):
        began = time.perf_counter()
        d = ask(**call)
        took = time.perf_counter() - began
        assert len(json.dumps(d)) < 40_000 and took < 20, (call, len(json.dumps(d)), took)
    d = ask("list")
    assert {r["of_your_money_pct"] for r in d["plans"]} == {"under 1"} and len(d["insurers"]) == AI.MOST_INSURERS and d["insurers_left_out"]["insurers"] == 5
    assert len(d["plans"]) == AI.MOST_PLANS and d["plans_left_out"]["plans"] == 300 - AI.MOST_PLANS
    everything = page(bare)
    total = sum(p["year_allowed_cents"] for i in everything["insurers"] for p in i["plans"])
    assert sum(r["allowed"] for r in d["plans"]) + d["plans_left_out"]["allowed"] == pytest.approx(usd(total))
    d = ask("changes")
    moves = [100 * (now - last) / last for n in range(300) for c in range(60) for now, last in [(5000 + 10 * n + c, 5200 + 9 * n)]]
    assert len(d["cuts"]) == len(d["raises"]) == AI.MOST_CHANGES and d["compared"] == {"plans": 300, "prices": 18000}
    assert len(d["cuts"]) + d["cuts_left_out"]["prices"] == sum(x <= -1 for x in moves)
    assert len(d["raises"]) + d["raises_left_out"]["prices"] == sum(x >= 1 for x in moves)
    d = ask("plan", insurer="Insurer 07 commercial PPO (INVENTED GROUP 007)")
    assert len(d["prices"]) == AI.MOST_ROWS and d["prices_left_out"]["prices"] == 60 - AI.MOST_ROWS
    d = ask("code", code="11007")
    # (300 plans on 90 price lists are 90 rows)
    assert len(d["prices"]) == AI.MOST_ROWS and d["prices_left_out"] == {"prices": 90 - AI.MOST_ROWS, "words": "between the lowest 30 and the highest 10"}
    want = [r["price_cents"] / 100 for r in page(bare, "/code", code="11007")["rows"]]
    assert [r["price"] for r in d["prices"]] == want[:30] + want[-10:]


def test_the_pages_words_are_the_pages(site):
    """A sentence of the page that Ask repeats is the page's own (static/insurers.js), so the two never explain a figure two ways."""
    for words in AI.PAGE_WORDS:
        assert words in SCRIPT, words
    d = ask("plan", insurer=MAPLE)
    assert "your contract" in d["how_to_read"].lower() and AI.ENOUGH in d["how_to_read"]


# ================================================================================================ a document's insurers block
CLINICIAN = {"physician": "Physician", "pa_np": "PA or NP", "any": "Any", "unnamed": "Clinician not named", None: None}


def made_of(*blocks, fmt: str = "xlsx") -> tuple[dict, bytes]:
    """The document those blocks make: what the model is told, and the file."""
    ctx = {"files": [], "blind": None}
    out, err = api_chat.run_tool("make_document", {"format": fmt, "title": "What they pay", "blocks": list(blocks)}, ctx)
    assert not err, out
    (f,) = ctx["files"]
    return out, base64.b64decode(f["b64"])


def tables(data: bytes) -> list[list[tuple]]:
    """Each sheet of a workbook, heads first."""
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(data))
    return [list(book[name].iter_rows(values_only=True)) for name in book.sheetnames]


def words_of(data: bytes) -> list[str]:
    from docx import Document
    return [p.text for p in Document(io.BytesIO(data)).paragraphs]


def cells(*row) -> tuple:
    """A row as a workbook holds it: every figure a number (a code of digits too), nothing where there is none."""
    return tuple(float(x) if isinstance(x, (int, float)) or re.fullmatch(r"[1-9][0-9]*", x or "") else x or None for x in row)


def place(r) -> str:
    return ", ".join(x for x in (CHOICES[r["place"]], {"26": "Reading only (26)", "TC": "Technical part only (TC)"}.get(r["part"])) if x)


def test_a_documents_block_writes_every_row_of_the_list(site):
    d = page(site)
    out, data = made_of({"insurers": {}})
    insurers, plans = tables(data)
    heads = ("Insurer and plan", "Allowed, 12 months", "Of your money, %", "Of Medicare's fee, %", "Of your other insurers, %", "Since last year, %",
             "A year at Medicare's fee", "Short payments still open", "Worth", "Note")

    def row(r):
        paid = f"${r['no_allowed_cents'] / 100:,.2f} paid" if not r["year_allowed_cents"] and r["no_allowed_cents"] else usd(r["year_allowed_cents"])
        return cells(r["name"], paid, share(r["share"]), share(r["pct"]), share(r["others_pct"]), whole(r["change"]), usd(r["gain_cents"]), r["open_n"],
                     usd(r["open_cents"]) if r["open_n"] else None, r["note"] if "note" in r else None)
    assert insurers == [heads] + [row(i) for i in d["insurers"]]
    by_money = sorted((p for i in d["insurers"] for p in i["plans"]), key=lambda p: -p["year_allowed_cents"])
    assert plans[0] == heads and sorted(plans[1:], key=str) == sorted(map(row, by_money), key=str) and plans[1][0] == MAPLE
    assert out["rows_written"] == len(d["insurers"]) + len(by_money) and [t["rows"] for t in out["insurers"][0]["tables"]] == [len(d["insurers"]), len(by_money)]
    said_above = words_of(made_of({"insurers": {}}, fmt="docx")[1])
    assert "Payments of Dec 2025 to Nov 2026, compared with Medicare's fee." in said_above and "Insurers you can negotiate with." in said_above
    assert "1 plan paid nothing in these months. 1 plan paid as a second insurer only." in said_above
    assert f"No code is compared with more than your own average charge for it. That holds {d['together']['at_charge_n']} prices here." in said_above
    # against the other insurers the page has one column fewer, and the comparison is named
    _out, data = made_of({"insurers": {"view": "list", "against": "others", "order": "percent"}})
    heads = tables(data)[1][0]
    assert len(heads) == 9 and heads[3] == "Of your other insurers, %" and heads[5] == "A year at the middle of your other insurers"
    shares = [r[3] for r in tables(data)[1][1:] if r[3] is not None]
    assert shares == sorted(shares)


def rests(r, year: str, its_list: bool = False) -> tuple:
    """What the page writes of a price and under it (imPriced), with how many of the payments were that amount."""
    n, same = r["price_lines"], None if r["price_share"] is None else math.floor(r["price_share"] * r["price_lines"] + 0.5)
    of = f"{n:,} payment{'' if n == 1 else 's'}"
    if r["price_from"] == "none":
        return "too few payments", of
    if r["price_from"] == "differ":
        (a, b), more = r["amounts"]["rows"][:2], r["amounts"]["n"] - 3
        assert more <= 0
        return "no one price", f"${a['per_cents'] / 100:,.2f} on {a['lines']} lines, ${b['per_cents'] / 100:,.2f} on {b['lines']}"
    off = whole((r["price_cents"] - r["list_cents"]) / r["list_cents"]) if r["price_from"] == "plan" and r.get("list_cents") else 0
    return usd(r["price_cents"]), "; ".join(x for x in (
        f"{same:,} of {of}", "from the price list it shares" if r["price_from"] == "list" and not its_list else "",
        f"{abs(off)}% {'under' if off < 0 else 'over'} the price list it shares" if off else "",
        f"its {r['price_year']} price" if r["price_year"] != year else "", "fewer than 11 patients" if r["few_patients"] else "",
        "Medicare: what Medicare paid you" if r["medicare_from"] == "paid" else "") if x)


def test_a_documents_block_writes_every_row_of_a_plan(site):
    """The codes with no one price and those with too few payments have their rows too: the page shows them, so the report does."""
    seen = 0
    for p in every_plan(site):
        d = page(site, "/plan", plan=p["plan_id"])
        out, data = made_of({"insurers": {"view": "plan", "insurer": p["name"]}})
        both, rows = tables(data), [cells(r["code"], r["family"], place(r), CLINICIAN[r["clinician"]], r["units"], *rests(r, "2026"), usd(r["medicare_cents"]),
                                          share(r["pct"]), usd(r["others_cents"]), whole(r["change"]), usd(r["gain_cents"]), r["note"]) for r in d["rows"]]
        apart_rows = [cells(r["code"], r["family"], place(r), CLINICIAN[r["clinician"]], r["units"], usd(r["allowed_cents"]), *rests(r, "2026"),
                            usd(r["medicare_cents"])) for r in d["apart"]]
        assert out["rows_written"] == len(rows) + len(apart_rows) and [t[1:] for t in both] == [t for t in (rows, apart_rows) if t] or not rows + apart_rows
        if rows:
            assert both[0][0] == ("Code", "Service", "Where", "Clinician", "Units", "Price now", "What it rests on", "Medicare 2026", "Of Medicare's fee, %",
                                  "Other insurers", "Since 2025, %", "A year at Medicare's fee", "Note")
        seen += len(rows) + len(apart_rows)
    assert seen > 25
    # one code at every plan of an insurer, each row with its plan
    _out, data = made_of({"insurers": {"view": "plan", "insurer": "Aetna", "code": "99213"}})
    (rows,) = tables(data)
    assert rows[0][:2] == ("Plan", "Code") and {r[0] for r in rows[1:]} == {MAPLE, BIRCH, CEDAR, "Aetna Medicare Advantage"} and {r[1] for r in rows[1:]} == {99213}


@pytest.mark.parametrize("code", list(world.CODES))
def test_a_documents_block_writes_a_code_at_every_insurer(site, code):
    d = page(site, "/code", code=code)
    out, data = made_of({"insurers": {"view": "code", "code": code}})
    (rows,) = tables(data)
    assert rows[0] == ("Insurer and plan", "Price now", "What it rests on", "Of Medicare's fee, %", "Units, 12 months", "A year ago")
    assert rows[1:] == [cells("; ".join(p["name"] for p in r["plans"]), *rests(r, "2026", len(r["plans"]) > 1), share(r["pct"]), r["units"], usd(r["last_cents"]))
                        for r in d["rows"]]
    assert out["rows_written"] == len(d["rows"]) and out["insurers"][0]["tables"][0].get("words") == (
        None if d["rows"] else "No payment for 99215 billed this way by the plan you asked for is in these figures.")


def test_a_documents_block_writes_the_changes_the_clinicians_and_the_payments(site):
    out, data = made_of({"insurers": {"view": "changes"}}, {"insurers": {"view": "who", "insurer": MAPLE, "code": "99213"}},
                        {"insurers": {"view": "payments", "insurer": MAPLE, "code": "99213"}})
    changes, who, paid = tables(data)
    assert changes[0] == ("Insurer and plan", "Code", "Service", "Where", "Clinician", "Price 2025", "Price now", "Change, %", "Medicare's fee, %",
                          "Allowed, 12 months", "What it rests on")
    assert changes[1] == cells(MAPLE, "99214", "Established patient visits", "Office", "Physician", 95.0, 100.0, 5, 9, 3480.0, "33 of 33 payments")
    assert [r[0] for r in changes[1:]] == [MAPLE, BIRCH]
    assert who[0] == ("Clinician", "Type", "Office", "Allowed for one unit", "Lines", "Of lines", "Against the plan's price")
    want = [cells(c["clinician"], c.get("type"), c["office"], c["paid_most_often"], c["on_payments"], c["of_payments"]) for c in ask("who", insurer=MAPLE, code="99213")["who"]]
    assert [r[:6] for r in who[1:]] == want and [r[6] for r in who[1:]] == [
        "the same", "the same", "the same", "$14.40 under, an item is open", "the same", "the PA and NP price", "the physician price"]
    # every payment, not the newest 25 alone, and no claim's id
    lines = page(site, "/lines", plan=MAPLE_ID, code="99213")
    assert paid[0] == ("Service day", "Clinician", "Office", "Units", "Charge", "Allowed", "Paid", "Patient") and len(paid) == 67 == lines["lines"] + 1
    assert paid[1:] == [cells(r["service_date"], r["clinician"], r["office"] or "Office not known", r["units"], *(usd(r[k]) for k in (
        "charge_cents", "allowed_cents", "paid_cents", "patient_cents"))) for r in lines["rows"]]
    assert not re.search(r"CB\d", data.decode("latin-1")) and all(r["bill"] not in str(paid) for r in lines["rows"])
    assert out["rows_written"] == len(changes) + len(who) + len(paid) - 3 and [x["view"] for x in out["insurers"]] == ["changes", "who", "payments"]
    said_above = " ".join(words_of(made_of({"insurers": {"view": "who", "insurer": MAPLE, "code": "99213"}}, fmt="docx")[1]))
    assert "Service days of 2026. The plan's price that year: Physician $72.00, PA or NP $61.20." in said_above
    assert "Amounts allowed: $72.00 on 38 lines, Jan to Oct 2026." in said_above


def test_more_payments_than_a_page_are_all_written_and_a_cut_is_said(bare):
    """The page gives the payments a hundred at a time: 230 of them are 230 rows. Past what one table holds, the count of all is said."""
    def many(conn) -> None:
        m = Map(conn)
        cell = m.cell(m.plan("Aetna PPO"), price=8000, price_lines=231)
        for n in range(230):
            m.line(cell, f"p{n}", 8000, served=(dt.date(2026, 1, 1) + dt.timedelta(days=n)).isoformat())
        m.line(cell, "gone", 8000, here=False)
    with_store(many)
    block = {"insurers": {"view": "payments", "insurer": "Aetna", "code": "99213"}}
    out, data = made_of(block)
    (rows,) = tables(data)
    assert len(rows) == 231 and len({r[0] for r in rows}) == 231 and out["rows_written"] == 230 and "cut_at_rows_a_table" not in out
    assert "1 of them is in the archive: counted here, not listed." in words_of(made_of(block, fmt="docx")[1])
    bare.mp.setattr(AI, "MAX_ROWS", 120)
    out, data = made_of(block)
    assert len(tables(data)[0]) == 121 and out["insurers"][0]["tables"][0]["rows_left_out"] == 110 and out["cut_at_rows_a_table"]
    assert "The first 120 of 230 rows." in words_of(made_of(block, fmt="docx")[1])


SHEET_HEADS = ("Code", "Service", "Where", "Clinician", "Units, 12 months", "Price now", "Medicare 2026", "Of Medicare, %", "Medicare 2027", "Price in 2025", "Change, %")


@pytest.mark.parametrize("who, more", [(MAPLE, {"plan": MAPLE_ID}), ("Aetna", {"insurer": world.insurer_id("maple")})], ids=["plan", "insurer"])
def test_the_sheet_a_document_writes_is_the_pages_half_to_hand_over(site, who, more):
    """Its rows, its words, and nothing of the practice's own half: no other insurer, no clinician, no gain, no price on few payments."""
    d = page(site, "/sheet", **more)
    out, data = made_of({"insurers": {"view": "sheet", "insurer": who}})
    got = tables(data)
    assert len(got) == len(d["parts"]) >= 1 and all(t[0] == SHEET_HEADS for t in got)
    for rows, part in zip(got, d["parts"]):
        assert rows[1:] == [cells(r["code"], r["family"] + (f" ({r['plan']} only)" if r["plan"] else ""), place(r), CLINICIAN[r["clinician"]], r["units"],
                                  usd(r["price_cents"]), usd(r["medicare_cents"]), share(r["pct"]), usd(r["medicare_next_cents"]), usd(r["last_cents"]),
                                  whole(r["change"])) for r in part["hand"]["rows"]]
    said_there = words_of(made_of({"insurers": {"view": "sheet", "insurer": who}}, fmt="docx")[1])
    hand = d["parts"][0]["hand"]
    assert f"What {d['title']} pays us" in said_there and AI.READ_SO in said_there
    assert f"The services listed: ${hand['allowed_cents'] / 100:,.2f} allowed. The prices now are {share(hand['pct'])}% of Medicare's fee for the same services." in said_there
    assert f"From Aetna's own remittances, paid December 2025 to November 2026.{' Patients seen: 40.' if who == MAPLE else ''}" in said_there
    everything = " ".join(said_there) + str(got)
    others = [i["name"] for i in page(site, show="all")["insurers"] if i["name"] not in ("Aetna", "Medicare")]         # (its fee is the measure)
    assert len(others) >= 5 and not [w for w in (*others, "Doctor", "Assistant", "Office A", "own use", "few", "no one price", "11200", "11305") if w in everything]
    assert out["insurers"][0]["view"] == "sheet" and out["rows_written"] == sum(len(p["hand"]["rows"]) for p in d["parts"])


def test_the_sheets_words_for_a_plan_with_a_number_a_figure_of_our_own_and_an_older_price(bare):
    """A plan told apart by its number alone is never named by it: that can be an employer's group. A figure Medicare does not publish says
    that it is ours, and a price last read the year before has its year beside it."""
    def rows(conn) -> None:
        m = Map(conn)
        one = m.plan("Aetna commercial PPO (plan #d4e5f6)", on="Aetna, group #a1b2c3", short_name="Aetna commercial #d4e5f6")
        m.cell(one, medicare_next_cents=9500, last_cents=7800)
        m.cell(one, "88305", part="26", clinician="any", price=3000, fee=3600, allowed=50000, medicare_from="paid")
        m.cell(one, "17000", price=4000, fee=6000, allowed=40000, price_year="2025", medicare_next_cents=6100, last_cents=3900)
        m.cell(m.plan("Aetna commercial HMO", on="another list"), "99214", price=9000, allowed=30000)
    with_store(rows)
    bare.mp.setitem(AI.read.appeals.PRACTICE, "name", "Invented Skin Clinic")
    block = {"insurers": {"view": "sheet", "insurer": "Aetna"}}
    first, second = tables(made_of(block)[1])
    assert first[1] == cells("99213", "Established patient visits", "Office", "Physician", 20, 80.0, 100.0, 80, 95.0, 78.0, 3)
    assert first[2][3:9] == cells("Any", 20, 30.0, "$36.00, what Medicare paid us", 83, None)
    assert first[3][5:10] == cells("$40.00 in 2025", "$60.00 in 2025", 67, "$61.00 in 2026", "$39.00 in 2024") and len(second) == 2
    said_there = words_of(made_of(block, fmt="docx")[1])
    assert "Invented Skin Clinic, December 12, 2026" in said_there and "Price list 1 of 2: Aetna commercial." in said_there
    assert "Price list 2 of 2: Aetna commercial HMO." in said_there and "#" not in " ".join(said_there) + str(first + second)
    assert any(w.endswith("of Medicare's fee for the same services, or of what Medicare paid us where a row says so.") for w in said_there)
    assert said_there.count(AI.READ_SO) == 1


def test_the_model_is_told_what_was_written_and_never_a_row(site):
    """The names of the tables and how many rows each has: the figures are in the file alone."""
    for view, more in (("list", {}), ("plan", {"insurer": MAPLE}), ("code", {"code": "99213"}), ("changes", {}), ("who", {"insurer": MAPLE, "code": "99213"}),
                       ("payments", {"insurer": MAPLE, "code": "99213"}), ("sheet", {"insurer": MAPLE})):
        out, _data = made_of({"heading": "One"}, {"insurers": {"view": view, **more}}, fmt="docx")
        words = json.dumps({k: v for k, v in out.items() if k not in ("made", "bytes")})
        assert "$" not in words and not re.search(r"\d\.\d\d", words) and out["insurers"][0]["view"] == view and out["rows_written"] >= 2


@pytest.mark.parametrize("fmt", ["docx", "pdf", "csv", "xlsx"])
def test_every_format_takes_the_block(site, fmt):
    """Dollars under zero stay a figure in each (no apostrophe before them, as before a formula), and a wide table lies on its side."""
    out, data = made_of({"paragraph": "What matters most."}, {"insurers": {"view": "plan", "insurer": MAPLE}}, fmt=fmt)
    assert out["rows_written"] == 10 and len(data) > 500
    if fmt == "docx":
        from docx import Document
        doc = Document(io.BytesIO(data))
        page_of, t = doc.sections[0], doc.tables[0]
        assert page_of.page_width > page_of.page_height and "-$131.67" in [c.text for r in t.rows for c in r.cells]
        assert t.rows[0]._tr.xpath("./w:trPr/w:tblHeader") and not t.rows[1]._tr.xpath("./w:trPr/w:tblHeader")
        narrow = Document(io.BytesIO(made_of({"insurers": {"view": "code", "code": "99213"}}, fmt="docx")[1])).sections[0]
        assert narrow.page_width < narrow.page_height
    elif fmt == "csv":
        assert ",-$131.67," in data.decode("utf-8-sig") and "'-" not in data.decode("utf-8-sig")
    elif fmt == "xlsx":
        assert -131.67 in [v for r in tables(data)[0] for v in r]
        import openpyxl
        ws = openpyxl.load_workbook(io.BytesIO(data)).worksheets[0]
        assert ws.freeze_panes == "A2" and ws.column_dimensions["B"].width >= len("Destruction, premalignant") > ws.column_dimensions["A"].width
    else:
        assert data.startswith(b"%PDF") and re.search(rb"/MediaBox \[ 0 0 792 612 \]", data)


def test_the_words_of_a_table_and_its_rows_are_whole(site):
    """Every column was as wide as the next, so Word files broke "commercial", "Physician" and "Established" in the middle, on the paper
    handed to an insurer too, and a row ran over two pages. A column now holds its longest word, and a row stays on one page."""
    from docx import Document
    from docx.shared import Pt
    for block in ({"view": "plan", "insurer": MAPLE}, {"view": "list"}, {"view": "sheet", "insurer": MAPLE}, {"view": "code", "code": "99213"}):
        doc = Document(io.BytesIO(made_of({"insurers": block}, fmt="docx")[1]))
        page_of = doc.sections[0]
        for t in doc.tables:
            widths, size = [c.width for c in t.columns], t.rows[1].cells[0].paragraphs[0].style.font.size
            assert sum(widths) <= page_of.page_width - page_of.left_margin - page_of.right_margin + Pt(1)
            for n, r in enumerate(t.rows):
                assert r._tr.xpath("./w:trPr/w:cantSplit") and [c.width for c in r.cells] == widths and r.cells[0].paragraphs[0].style.font.size == size
                for c, width in zip(r.cells, widths):       # (half its height a letter, on average, and Word's margins of a cell)
                    longest = max(map(len, c.text.split()), default=0)
                    assert width >= longest * size / 2 + Pt(10.8), (block, n, c.text)


def test_a_column_is_as_wide_as_what_it_holds():
    told = api_chat._widths(["Code", "Insurer and plan", "Note"], [["99213", "Aetna commercial PPO (MAPLE PPO)", ""], ["11102"]], 300, 5, 10)
    assert sum(told) == pytest.approx(300) and told[1] > 2 * told[0] and told[1] > 2 * told[2]
    # codes run together with no space between them take what the other columns leave: "Testcare" stays whole beside them
    codes_, payer = api_chat._widths(["Codes", "Payer"], [["99213," * 60, "Testcare Health"]], 300, 5, 10)
    assert payer >= 10 + 5 * len("Testcare") and codes_ > payer and codes_ + payer == pytest.approx(300)
    # more columns than have room on the page: each has its part of it
    many = api_chat._widths([f"Column{n}" for n in range(60)], [], 300, 5, 10)
    assert sum(many) == pytest.approx(300) and min(many) > 4


def test_a_block_that_cannot_be_written_is_told_in_words(site):
    """The sheet is a document's alone; it is of one plan or of one insurer; and a name, an input or a shape that fits nothing is refused."""
    assert "view is one of" in refused(view="sheet", insurer=MAPLE) and "sheet" not in refused(view="sheet", insurer=MAPLE)
    for block, words in (({"view": "sheet"}, "needs insurer"), ({"view": "sheet", "insurer": "PPO"}, "one insurer by its own name"),
                         ({"view": "sheet", "insurer": "Aetna commercial PPO"}, "3 plans"), ({"view": "sheet", "insurer": "Nobody Health"}, "11 patients"),
                         ({"view": "sheet", "insurer": "Aetna", "code": "99213"}, "code"), ({"view": "sheet", "insurer": "UMWA"}, "enough payments to print"),
                         ({"view": "plan"}, "needs insurer"), ({"view": "plan", "insurer": "Aetna"}, "4 plans"), ({"view": "everything"}, "sheet"),
                         ({"view": "list", "payer": "Aetna"}, "does not take payer"), ({"view": "who", "insurer": "Aetna", "code": "99213"}, "4 plans that paid"),
                         ("Aetna", "takes the insurers tool's inputs"), (["Aetna"], "takes the insurers tool's inputs"), (7, "takes the insurers tool's inputs")):
        out, err = api_chat.run_tool("make_document", {"format": "docx", "title": "T", "blocks": [{"insurers": block}]}, {"files": [], "blind": None})
        assert err is True and words in out["error"], (block, out)


def test_a_block_where_there_is_no_map_to_read_says_so_and_makes_no_file(bare):
    ctx = {"files": [], "blind": None}
    call = {"format": "docx", "title": "T", "blocks": [{"insurers": {"view": "list"}}]}
    out, err = api_chat.run_tool("make_document", call, ctx)
    assert err is True and out["error"] == im.NOT_BUILT and not ctx["files"]
    bare.mp.setenv("REMITWATCH_MODE", "serverless")
    out, err = api_chat.run_tool("make_document", call, ctx)
    assert err is True and out["error"] == im.ON_SERVER.format(site="") and not ctx["files"]


def test_a_map_that_is_behind_and_a_feed_that_is_stale_are_said_beside_the_file(site):
    from remitwatch import api_ema
    with_store(lambda conn: conn.execute("UPDATE detection_runs SET run_id = 'a-later-run' WHERE run_id = ?", (world.RUN,)))
    site.mp.setattr(api_ema, "blind_spot", lambda conn: {"blind": True, "cents": 123400, "lines": ["No remittance after Nov 30, 2026."]})
    ctx = {"files": []}
    out, err = api_chat.run_tool("make_document", {"format": "docx", "title": "T", "blocks": [{"insurers": {"view": "list"}}]}, ctx)
    behind = page(site)["message"]
    assert not err and behind and out["insurers"][0]["behind"] == behind and out["blind_spot"]["dollars_the_site_cannot_check"] == 1234.0
    assert behind in words_of(base64.b64decode(ctx["files"][0]["b64"]))
    # the paper for the insurer says nothing of our own feeds
    out, data = made_of({"insurers": {"view": "sheet", "insurer": MAPLE}}, fmt="docx")
    assert out["insurers"][0]["behind"] == behind and behind not in " ".join(words_of(data)) and "own use" not in " ".join(words_of(data))


def test_an_id_a_number_would_change_stays_text_in_a_workbook(bare):
    """A code with a zero in front (00402) or an id of more digits than a spreadsheet keeps is written as it is; a figure is a number."""
    out, data = made_of({"table": {"columns": ["code", "id", "dollars", "zero", "share"], "rows": [["00402", "9" * 20, -1234.5, 0, "0.25"]]}})
    assert tables(data)[0][1] == ("00402", "9" * 20, -1234.5, 0, 0.25)


def test_a_block_too_large_for_the_format_is_refused_before_it_is_made(site):
    site.mp.setitem(api_chat.DOC_ROWS, "pdf", 40)
    ctx = {"files": [], "blind": None}
    out, err = api_chat.run_tool("make_document", {"format": "pdf", "title": "T", "blocks": [
        {"insurers": {"view": "payments", "insurer": MAPLE, "code": "99213"}}]}, ctx)
    assert err is True and "at most 40 table rows" in out["error"] and not ctx["files"]
