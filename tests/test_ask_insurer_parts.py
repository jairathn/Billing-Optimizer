"""What Ask answers from the newer parts of the insurer map (remitwatch/ask_insurers.py): the practice's own contracts, the prices that moved and the
new plans, the clinicians a plan may not have set up, and the surgery center's fees. Each question a person asks of them is a tool call here, on an
invented practice, its answer worked out by hand and held to the page's own address; and each with nothing on file, where the answer is a sentence.
The practice is tests/imap_world.py's; the signs are tests/test_insurer_signs.py's and the center tests/test_insurer_center.py's."""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest
from docx import Document

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import (api, api_chat, ask_insurers as AI, contracts, insurer_map as im, insurer_map_read, insurer_moves, insurer_names, insurer_signs,  # noqa: E402
                        runtime)
from tests import imap_world as world  # noqa: E402
from tests.test_ask_insurers import (BIRCH, CEDAR, KEY, MAPLE, MAPLE_ID, UMWA, ask, bare, made, made_of, page, refused, site, tables, usd,  # noqa: E402,F401
                                     with_store, words_of)
from tests.test_insurer_center import FLAP, LEADS, OPEN, Books, lead_books, open_books, site as center_site  # noqa: E402,F401
from tests.test_insurer_map_read import Map  # noqa: E402
from tests.test_insurer_signs import site as signs_site  # noqa: E402,F401

STATIC = Path(__file__).resolve().parents[1] / "remitwatch" / "static"
AETNA, HUMANA = "Aetna schedule 2026", "Humana at 110%"
THEIRS = "every Aetna commercial plan"


def agree(conn, name: str, plan: str, starts: str, ends: str = "", *, fees: str = "", pct: int | None = None, scope: str = "insurer", use: bool = True,
          note: str = "") -> str:
    """A contract of the practice's as its page saves it: its fees from a file, or a percent of Medicare's. `scope`: for the insurer's plans of this
    one's line of business, or this plan alone."""
    p = world.PLANS[plan]
    target = {"insurer_id": world.insurer_id(plan), "lob": p.lob} | ({"plan_id": world.plan_id(plan)} if scope == "plan" else {})
    about = {"kind": "percent" if pct else "fees", "name": name, "starts": starts, "ends": ends, "target": target, "pct": pct, "medicare_year": "",
             "pa_np_pct": 85, "except": [], "note": note}
    got = None if pct else contracts.read_fees(None, "Code,Fee\n" + fees, "fees.csv", about)
    out = contracts.save(conn, about, got, "oda")
    if use:
        contracts.confirm(conn, out["contract_id"], "oda")
    return out["contract_id"]


@pytest.fixture(autouse=True)
def today(monkeypatch):
    """The invented practice's own day, for the signs and the center too: their files set it for their own tests alone."""
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))


@pytest.fixture
def agreed(site):  # noqa: F811
    """The invented practice with a contract of Aetna's by its fees, one of Humana's at a percent of Medicare's, and a draft of Cigna's."""
    def add(conn) -> None:
        agree(conn, AETNA, "maple", "2026-01-01", "2027-02-28", fees="99213,80\n99214,110\n11102,90\n")
        agree(conn, HUMANA, "humana", "2026-01-01", pct=110)
        agree(conn, "Cigna draft", "cigna", "2026-01-01", fees="99213,100\n", use=False)
    with_store(add)
    return site


# ================================================================================================================ the practice's contracts
def test_did_this_insurer_pay_what_our_contract_says(agreed):
    """Aetna's contract says $80.00 for 99213 and $110.00 for 99214 to a physician, 85% of it to a PA. By hand from the world's payments of 2026:
    99214 33 at MAPLE and 11 at BIRCH for $100.00, 22 at CEDAR for $96.00; 99213 38 at MAPLE and 11 at BIRCH for $72.00, 3 at MAPLE for $57.60, 22 at
    CEDAR for $69.12; a PA's 23 at MAPLE for $61.20 of $68.00; and 2 for $66.00 on lines that name nobody, which are held to the lower fee, a PA's."""
    d = ask("list", insurer="Aetna commercial", against="contract")
    short = {MAPLE: 33 * 10 + 38 * 8 + 3 * 22.4 + 23 * 6.8 + 2 * 2, BIRCH: 11 * 10 + 11 * 8, CEDAR: 22 * 14 + 22 * 10.88}
    assert {r["plan"]: r["short_of_your_contract"] for r in d["plans"]} == {plan: pytest.approx(x) for plan, x in short.items()}
    assert {r["plan"]: (r["checked_on"], r["allowed_pct_of_your_contract"]) for r in d["plans"]} == {
        MAPLE: ("2 codes, 99 payments", 90), BIRCH: ("2 codes, 22 payments", 91), CEDAR: ("2 codes, 44 payments", 87)}
    assert d["compared_with"] == "your contract" and sum(short.values()) == pytest.approx(1606.96)
    # it says what it rests on, and that it is no gain of a year
    for words in (AI.CHECKED_SO, AI.ITS_DAYS, AI.NOT_OFFSET, "never call it a gain", "never call the plan underpaid"):
        assert words in d["how_to_read"], words
    assert "gain" not in json.dumps({k: v for k, v in d.items() if k != "how_to_read"})

    # the one plan, code by code, is its own page's
    got, want = ask("plan", insurer=MAPLE, against="contract"), page(agreed, "/plan", plan=MAPLE_ID, against="contract")
    rows = {(r["code"], r["billed_as"].rpartition(", ")[2]): r for r in got["prices"]}
    assert {k: (r["your_contract_pays"], r["payments_checked_against_it"], r["under_your_contract"], r["short_of_your_contract"]) for k, r in rows.items()
            if "payments_checked_against_it" in r} == {
        ("99213", "Physician"): (80.0, 41, 41, pytest.approx(371.2)), ("99214", "Physician"): (110.0, 33, 33, 330.0), ("99213", "PA or NP"): (68.0, 23, 23, 156.4),
        ("99213", "Clinician not named"): (68.0, 2, 2, 4.0)}
    assert [(r["code"], r["contract_cents"], r["contract_lines"], r["gain_cents"]) for r in want["rows"] if r["contract_lines"]] == [
        (r["code"], round(100 * r["your_contract_pays"]), r["payments_checked_against_it"], round(100 * r["short_of_your_contract"]))
        for r in got["prices"] if "payments_checked_against_it" in r]
    (held,) = got["your_contracts"]
    assert (held["contract"], held["covers"], held["first_day"], held["last_day"], held["days_left"], held["payments_checked"], held["short"]) == (
        AETNA, THEIRS, "2026-01-01", "2027-02-28", 78, 99, pytest.approx(861.6))
    # a code the contract has no fee for is said to be so, and never said to be short
    without = [r for r in got["prices"] if "payments_checked_against_it" not in r]
    assert {r["code"] for r in without} == {"11200", "17000", "17110", "88305"} and {r["your_contract_pays"] for r in without} == {"no fee of yours is on file for it"}
    assert not any("short_of_your_contract" in r or "allowed_pct_of_your_contract" in r for r in without)


def test_how_much_is_it_short_on_which_codes(agreed):
    d = ask("contracts", insurer="Aetna")
    (one,) = d["contracts"]
    assert (one["contract"], one["insurer"], one["covers"], one["state"], one["payments_checked"], one["as_agreed"], one["under_it"], one["short"]) == (
        AETNA, "Aetna", THEIRS, "In use", 165, 0, 165, 1606.96)
    assert (one["services_from"], one["services_to"], one["doubt"]) == ("2026-01-02", "2026-11-14", AI.DOUBT)
    (codes,) = d["by_code"]
    assert [(r["code"], r["billed_as"], r["contract_pays"], r["payments_checked"], r["short"]) for r in codes["codes"]] == [
        ("99214", "Office, Physician", 110.0, 66, 748.0), ("99213", "Office, Physician", 80.0, 74, 698.56), ("99213", "Office, PA or NP", 68.0, 23, 156.4),
        ("99213", "Office, Clinician not named", 68.0, 2, 4.0)]
    # what these plans paid that the contract has no fee for is counted, and nothing is said of it
    page_of = next(c for c in page(agreed, "/contracts")["contracts"] if c["name"] == AETNA)
    assert one["paid_codes_it_has_no_fee_for"] == {"codes": page_of["check"]["without_codes"], "allowed": usd(page_of["check"]["without_cents"])}
    assert {r["code"] for r in codes["paid_without_a_fee"]} == {"11200", "11305", "17000", "17110", "88305"}


def test_what_does_our_contract_pay_for_this_code(agreed):
    d = ask("contracts", code="99213")
    of = {c["contract"]: c for c in d["by_code"]}
    assert of[AETNA]["its_fees"] == [{"billed_as": "Everywhere", "dollars": 80.0}] and of["Cigna draft"]["its_fees"] == [{"billed_as": "Everywhere", "dollars": 100.0}]
    assert of[HUMANA]["it_pays"] == "110% of Medicare's fee of the year of service" and {c["code"] for c in of[AETNA]["codes"]} == {"99213"}
    # a contract that has none for it says so, and one that was never billed for it says what it pays
    assert ask("contracts", code="17311", insurer="Aetna")["by_code"] == [{"contract": AETNA, "words": "It has no fee for 17311."}]
    assert ask("contracts", code="11102", insurer="Aetna")["by_code"] == [{"contract": AETNA, "its_fees": [{"billed_as": "Everywhere", "dollars": 90.0}]}]


def test_which_contracts_are_on_file_which_end_soon_and_which_plans_have_none(agreed):
    d = ask("contracts")
    assert d["on_file"] == {"in_use": 2, "drafts": 1}
    of = {c["contract"]: c for c in d["contracts"]}
    assert (of[AETNA]["last_day"], of[AETNA]["days_left"], of[HUMANA]["last_day"], of[HUMANA]["prices"]) == (
        "2027-02-28", 78, "none given", "110% of Medicare's fee of the year of service")
    # a draft is compared with nothing: how it would fit stands apart, and is in no sum
    assert "payments_checked" not in of["Cigna draft"] and of["Cigna draft"]["how_it_would_fit"]["payments_checked"] > 0 and of["Cigna draft"]["state"].startswith("Draft")
    assert d["together"] == {"payments_checked": 165 + 47, "as_agreed": 0, "under_it": 212, "short": pytest.approx(1606.96 + 714.97)}
    # the plans with none are the page's
    everything = page(agreed, show="all")
    plans = {p["name"]: p for i in everything["insurers"] for p in i["plans"]}
    none = d["plans_with_no_contract"]["names"]
    assert "UnitedHealth commercial PPO" in none and "Humana Medicare Advantage" in none and not {MAPLE, BIRCH, CEDAR, "Humana commercial PPO", "Cigna commercial PPO"} & set(none)
    assert set(d["plans_whose_contract_is_a_draft_or_starts_later"]["names"]) == {n for n in plans if "Cigna" in n and "ommercial" in n}
    assert d["plans_with_no_contract"]["allowed_in_these_months"] == pytest.approx(sum(usd(plans[n]["year_allowed_cents"]) for n in none if n in plans))
    assert d["plans_whose_prices_the_government_sets"] == with_store(lambda conn: conn.execute(
        "SELECT COUNT(*) FROM imap_plans WHERE negotiable = 'no'").fetchone()[0]) > 0


def test_a_plan_with_no_contract_is_never_called_underpaid(site, agreed):  # noqa: F811
    d = ask("plan", insurer="UnitedHealth commercial PPO", against="contract")
    assert d["words"] == AI.NO_CONTRACT_HERE and "your_contracts" not in d and "short_of_your_contract" not in json.dumps({k: v for k, v in d.items() if k != "how_to_read"})
    (row,) = ask("list", insurer="UnitedHealth", against="contract")["plans"]
    assert row["note"] == "No contract of yours is on file for it" and "allowed_pct_of_your_contract" not in row
    assert "never call the plan underpaid nor paid right" in d["how_to_read"]
    # beside every other comparison the model is told whether there is one to look at
    assert AI.ON_CONTRACT in ask("plan", insurer=MAPLE)["how_to_read"] and AI.ON_CONTRACT not in ask("plan", insurer="UnitedHealth commercial PPO")["how_to_read"]
    assert AI.NO_FEES in ask("plan", insurer="UnitedHealth commercial PPO")["how_to_read"]


def test_with_no_contract_on_file_it_says_so(site):  # noqa: F811
    d = ask("contracts")
    assert d["words"] == "No contract is on file yet. " + AI.WITH_ONE and not {"contracts", "on_file", "together"} & set(d)
    assert ask("contracts", insurer="Aetna")["words"] == d["words"]
    listed = ask("list", against="contract")
    assert {r["note"] for r in listed["plans"] if r["plan"] != UMWA} == {"No contract of yours is on file for it"} and "short" not in json.dumps(listed["start_with"]).lower()
    assert listed["start_with"]["words"].startswith(AI.NO_CHECK_YET)
    out, data = made_of({"insurers": {"view": "contracts"}}, fmt="docx")
    assert out["insurers"][0]["tables"][0]["words"] == d["words"] and d["words"] in " ".join(words_of(data))


def test_every_state_of_a_contract_is_told(site):  # noqa: F811
    """One that ended, one that has not begun, one whose dates hold no payment, and one of a plan's own, which counts before its insurer's."""
    def add(conn) -> None:
        agree(conn, "Old", "uhc", "2025-01-01", "2025-12-31", fees="99213,90\n")
        agree(conn, "Next", "cigna", "2027-01-01", fees="99213,90\n")
        agree(conn, "Never billed", "anthem", "2026-01-01", fees="17311,900\n")
        agree(conn, "All of them", "maple", "2026-01-01", fees="99213,80\n")
        agree(conn, "Maple's own", "maple", "2026-01-01", fees="99214,120\n", scope="plan")
    with_store(add)
    d = ask("contracts")
    of = {c["contract"]: c for c in d["contracts"]}
    assert d["on_file"] == {"in_use": 3, "ended": 1, "start_later": 1}
    assert (of["Old"]["last_day"], of["Next"]["first_day"]) == ("2025-12-31", "2027-01-01") and len({of[n]["state"] for n in ("Old", "Next", "Never billed")}) == 3
    assert "words" not in of["Next"] and "payments_checked" not in of["Next"] and of["Never billed"]["words"] == AI.NOT_CHECKED
    assert d["plans_whose_contract_has_ended"]["names"] == ["UnitedHealth commercial PPO"]
    assert (of["Maple's own"]["payments_checked"], of["Maple's own"]["short"]) == (33, 33 * 20.0)
    opened = {c["contract"]: c for c in ask("contracts", insurer=MAPLE)["by_code"]}
    assert opened["All of them"]["another_contract_counts_first"] == ["Maple's own"] and "another_contract_counts_first" not in opened["Maple's own"]


def test_the_fee_of_a_contract_is_todays_and_what_payments_were_held_to_before_is_said_beside_it(site):  # noqa: F811
    """$90.00 until the end of November and $99.00 since December 1; today is the 12th, and nothing was paid since. Before the new contract was added, the
    old fee is told as the last one and never as what the contract pays; after it, the payments short of $90.00 never stand beside $99.00 alone."""
    plan = "Anthem commercial PPO"

    def told() -> tuple[dict, tuple]:
        """The row of an office visit with a physician: Ask's, and of both files that have it the cells about the contract."""
        r, in_files = next(r for r in ask("plan", insurer=plan, against="contract")["prices"] if (r["code"], r["billed_as"]) == ("99213", "Office, Physician")), set()
        for view in ("plan", "prices"):
            rows = tables(made_of({"insurers": {"view": view, "insurer": plan, "against": "contract"}})[1])[0]
            of = next(d for d in (dict(zip(rows[0], x)) for x in rows[1:]) if (str(d["Code"]), d["Where"], d["Clinician"]) == ("99213", "Office", "Physician"))
            in_files.add((of["Your contract"], of["Payments checked"], of["Note"]))
        (one,) = in_files
        return r, one
    with_store(lambda conn: agree(conn, "The old one", "anthem", "2026-01-01", "2026-11-30", fees="99213,90\n", scope="plan"))
    r, of = told()
    assert r["your_contract_pays"] == "no fee today: the last one was $90.00, until 2026-11-30" and r["payments_checked_against_it"] == r["under_your_contract"] > 20
    n = r["payments_checked_against_it"]
    assert "their_fee_was" not in r and of == (90, n, "Your contract's fee was in force until 2026-11-30")
    with_store(lambda conn: agree(conn, "The new one", "anthem", "2026-12-01", fees="99213,99\n", scope="plan"))
    r, of = told()
    assert (r["your_contract_pays"], r["their_fee_was"], r["payments_checked_against_it"], r["under_your_contract"]) == (99.0, 90.0, n, n)
    assert of == (99, n, "The payments checked: the fee then was $90.00")
    # beside another comparison too: the page has the column there as well, and a file has none
    beside = next(r for r in ask("plan", insurer=plan)["prices"] if (r["code"], r["billed_as"]) == ("99213", "Office, Physician"))
    assert (beside["your_contract_pays"], beside["their_fee_was"]) == (99.0, 90.0)
    rows = tables(made_of({"insurers": {"view": "plan", "insurer": plan}})[1])[0]
    assert not re.search("contract|the fee then", " ".join(str(x) for x in (*rows[0], *(r[rows[0].index("Note")] for r in rows[1:]))))
    script = (STATIC / "insurers.js").read_text(encoding="utf-8")
    assert "`until ${dayName(r.contract_until)}`" in script and "`the fee then was ${money2(r.contract_held_cents)}`" in script


def test_payments_that_a_plans_own_contract_checks_are_never_said_to_be_missing(site):  # noqa: F811
    """Aetna's contract and Maple's own, both with a fee for the visit. Maple's own checks Maple's visits, and Aetna's those of the insurer's other plans.
    Of Aetna's, Ask said that no payment of Maple's was on file; and of a code that only Aetna's has a fee for, that it was paid without one."""
    def add(conn) -> None:
        agree(conn, "All of them", "maple", "2026-01-01", fees="99213,80\n99214,110\n")
        agree(conn, "Maple's own", "maple", "2026-01-01", fees="99213,90\n", scope="plan")
    with_store(add)
    on_page = {c["name"]: c for c in page(site, "/contracts")["contracts"]}
    ((_id, _name, n),) = [x.values() for x in on_page["All of them"]["elsewhere"]]
    assert n > 20 and on_page["All of them"]["check"]["lines"] > 20 and on_page["Maple's own"]["elsewhere"] == [], "the practice is what the test says it is"
    counts = "it has a fee for{} are checked against Maple's own, which counts first."
    field, told = "payments_another_contract_checks", {c["contract"]: c for c in ask("contracts")["contracts"]}
    assert told["All of them"][field] == f"{n} more payments {counts.format('')}" and field not in told["Maple's own"]
    # at the plan none is left for the wider one, but then its other visit is
    here = {c["contract"]: c for c in ask("plan", insurer=MAPLE)["your_contracts"]}
    assert here["All of them"]["payments_checked"] == 33 and here["All of them"][field] == f"{n} more payments {counts.format(' here')}"
    # a code the plan's own has no fee for, and the wider one has; and those that neither has
    own = next(c for c in ask("contracts", insurer=MAPLE)["by_code"] if c["contract"] == "Maple's own")
    fees = {r["code"]: r.get("another_contract_in_use_has_a_fee") for r in own["paid_without_a_fee"]}
    paid_bare = "codes_paid_with_no_fee_in_any_contract_in_use"
    assert fees["99214"] == "yes" and set(fees.values()) == {"yes", None} and own[paid_bare] == len(fees) - 1
    with_store(lambda conn: conn.execute("UPDATE contract_schedules SET starts = '2026-07-01' WHERE name = 'All of them'"))
    (row,) = (r for c in ask("contracts", code="99214", insurer=MAPLE)["by_code"] if c["contract"] == "Maple's own" for r in c["paid_without_a_fee"])
    since = with_store(lambda conn: conn.execute("""SELECT COUNT(*) FROM imap_lines i JOIN imap_cells c ON c.cell_id = i.cell_id
                                                    WHERE c.plan_id = ? AND c.code = '99214' AND i.priced = 1 AND i.day >= '2026-07-01'""", (MAPLE_ID,)).fetchone()[0])
    assert 0 < since < row["payments"] and row["another_contract_in_use_has_a_fee"] == f"for {since} of {row['payments']} payments"
    assert next(c for c in ask("contracts", insurer=MAPLE)["by_code"] if c["contract"] == "Maple's own")[paid_bare] == len(fees)       # (its visits before July)
    # a file says of the codes it has no fee for that this contract says nothing of them: never that nobody does
    rows = tables(made_of({"insurers": {"view": "contracts"}})[1])[0]
    note = {r[0]: r[rows[0].index("Note")] for r in rows[1:]}
    assert "more payments it has a fee for are checked against Maple's own, which counts first; It has no fee for" in note["All of them"]
    assert all(re.search(r"It has no fee for \d+ codes paid in those days \([^)]+ allowed\), so this contract says nothing of them$", x) for x in note.values())


def test_a_contract_whose_payments_another_one_checks_all_says_so(site):  # noqa: F811
    """Both with a fee for the visit alone, and the plan's own for each plan of the insurer: nothing is left for the wider one, though payments are there."""
    def add(conn) -> None:
        agree(conn, "All of them", "maple", "2026-01-01", fees="99213,80\n")
        for plan in ("maple", "cedar", "birch"):
            agree(conn, f"The {plan} plan's own", plan, "2026-01-01", fees="99213,90\n", scope="plan")
    with_store(add)
    theirs = next(c for c in page(site, "/contracts")["contracts"] if c["name"] == "All of them")
    assert theirs["check"] is None and len(theirs["elsewhere"]) == 3, "the practice is what the test says it is"
    n, (first, second, third) = sum(x["lines"] for x in theirs["elsewhere"]), [x["name"] for x in theirs["elsewhere"]]
    says = f"{n} payments it has a fee for are checked against {first}, {second} and {third}, which count first. No other payment can be checked against it yet."
    one = next(c for c in ask("contracts")["contracts"] if c["contract"] == "All of them")
    assert one["payments_another_contract_checks"] == says and "words" not in one and "payments_checked" not in one
    at = next(c for c in ask("plan", insurer=MAPLE)["your_contracts"] if c["contract"] == "All of them")["payments_another_contract_checks"]
    assert at.endswith("it has a fee for here are checked against The maple plan's own, which counts first. No other payment here can be checked against it yet.")
    # in a file too, beside the contract and over its codes
    rows = tables(made_of({"insurers": {"view": "contracts"}})[1])[0]
    note = {r[0]: r[rows[0].index("Note")] for r in rows[1:]}
    assert note["All of them"] == says.rstrip(".")
    text = " ".join(words_of(made_of({"insurers": {"view": "contracts", "code": "99213"}}, fmt="docx")[1]))
    assert f"No payment of this code is checked against it. {says}" in text and AI.NOT_CHECKED.partition(":")[0] not in text
    # the page's own sentences, piece by piece
    script = (STATIC / "contracts.js").read_text(encoding="utf-8")
    for piece in ("it has a fee for", "checked against", "'counts' : 'count'} first.", "No other payment", "can be checked against it yet.", "another contract counts first"):
        assert piece in script, piece


def test_of_many_contracts_the_first_five_are_opened_and_the_rest_counted(site):  # noqa: F811
    def add(conn) -> None:
        for year in range(2020, 2026):
            agree(conn, f"Aetna {year}", "maple", f"{year}-01-01", f"{year}-12-31", fees="99213,80\n")
    with_store(add)
    d = ask("contracts", insurer="Aetna")
    assert (len(d["contracts"]), len(d["by_code"]), d["contracts_not_opened"]) == (6, 5, 1) and AI.SEVERAL == 5


def test_a_second_procedure_of_a_day_is_not_called_short(site):  # noqa: F811
    """A biopsy done beside another procedure is paid at half, as insurers pay it. It is counted beside the check, in the page's words."""
    def add(conn) -> None:
        agree(conn, HUMANA, "humana", "2026-01-01", pct=110)
        some = [r[0] for r in conn.execute("""SELECT i.line_key FROM imap_lines i JOIN imap_cells c ON c.cell_id = i.cell_id JOIN imap_plans p ON p.plan_id = c.plan_id
                                              WHERE p.name = 'Humana commercial PPO' AND c.code = '11102' AND i.year = '2026' AND i.priced = 1 ORDER BY i.day LIMIT 2""")]
        conn.executemany("UPDATE imap_lines SET beside = 1, per_cents = per_cents / 2 WHERE line_key = ?", [(r,) for r in some])
    with_store(add)
    (one,) = ask("contracts")["contracts"]
    says = "2 more payments were for a procedure done beside another one that day, and came to about half its usual price, as insurers pay a second procedure. They are not counted here."
    assert one["not_counted"] == says and (one["payments_checked"], one["short"]) == (45, pytest.approx(714.97 - 2 * 16.09, abs=0.02))
    assert tables(made_of({"insurers": {"view": "contracts"}})[1])[0][1][-1] == f"{AI.DOUBT.rstrip('.')}; {says.rstrip('.')}"
    script = (STATIC / "contracts.js").read_text(encoding="utf-8")
    for piece in ("for a procedure done beside another one that day, and came to about half its usual price, as insurers pay a second procedure.", "not counted here."):
        assert piece in says and piece in script
    with_store(lambda conn: conn.execute("UPDATE imap_lines SET beside = 0, priced = 0 WHERE line_key = (SELECT MIN(line_key) FROM imap_lines WHERE beside = 1)"))
    assert ask("contracts")["contracts"][0]["not_counted"].startswith("1 more payment was for") and ask("contracts")["contracts"][0]["not_counted"].endswith("It is not counted here.")


def test_a_contract_is_doubted_only_where_fewer_than_half_were_as_agreed(bare):  # noqa: F811
    """$80.00 agreed. Two of four payments at it: half, so nothing speaks against it. A fifth under it, and most were not as agreed."""
    def four(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna commercial PPO")
        cell = m.cell(plan, medicare_years="{}")
        for k, per in enumerate((8000, 8000, 7000, 7000), 1):
            conn.execute("INSERT INTO imap_lines (cell_id, year, per_cents, line_key, priced, day, units, charge_cents) VALUES (?, '2026', ?, ?, 1, ?, 1, 16000)",
                         (cell, per, f"k{k}", f"2026-0{k}-03"))
        about = {"kind": "fees", "name": "Half of it", "starts": "2026-01-01", "ends": "", "target": {"insurer_id": m.of[plan]["insurer_id"], "lob": "commercial"},
                 "pct": None, "medicare_year": "", "pa_np_pct": 85, "except": [], "note": ""}
        contracts.confirm(conn, contracts.save(conn, about, contracts.read_fees(None, "Code,Fee\n99213,80\n", "fees.csv", about), "oda")["contract_id"], "oda")
    with_store(four)

    def told() -> tuple:
        (one,), rows = ask("contracts")["contracts"], tables(made_of({"insurers": {"view": "contracts"}})[1])[0]
        return one["payments_checked"], one["as_agreed"], one.get("doubt"), rows[1][rows[0].index("Note")]
    assert told() == (4, 2, None, None)
    with_store(lambda conn: conn.execute("INSERT INTO imap_lines (cell_id, year, per_cents, line_key, priced, day, units, charge_cents) SELECT cell_id, year, 7000, 'k5', 1, "
                                         "'2026-05-03', 1, 16000 FROM imap_lines WHERE line_key = 'k1'"))
    assert told() == (5, 2, AI.DOUBT, AI.DOUBT.rstrip("."))


def test_a_contract_in_a_document(agreed):
    out, data = made_of({"insurers": {"view": "contracts"}})
    (all_, theirs, humana, draft, none) = tables(data)
    row = dict(zip(all_[0], next(r for r in all_ if r[0] == AETNA)))
    assert (row["For"], row["First day"], row["Last day"], row["State"], row["Payments checked"], row["As agreed"], row["Under it"], row["Short"]) == (
        THEIRS, "2026-01-01", "2027-02-28", "In use", 165, 0, 165, 1606.96) and AI.DOUBT.rstrip(".") in row["Note"]
    assert [r[0] for r in theirs[1:]] == [99214, 99213, 99213, 99213] and sum(r[theirs[0].index("Short")] for r in theirs[1:]) == pytest.approx(1606.96)
    assert len(humana) > 1 and len(draft) > 1 and none[0] == ("Insurer", "Plan", "Allowed", "Why") and {r[3] for r in none[1:]} == {
        "No contract on file", "Its contract is a draft or starts later"}
    assert out["rows_written"] == sum(len(t) - 1 for t in (all_, theirs, humana, draft, none))
    # against the contract, the lists and the plan have its columns in place of the other insurers'
    listed = tables(made_of({"insurers": {"against": "contract"}})[1])[1]
    assert "Short of your contract" in listed[0] and "Of your contract, %" in listed[0]
    at = {h: n for n, h in enumerate(listed[0])}
    assert next(r for r in listed if r[0] == MAPLE)[at["Short of your contract"]] == pytest.approx(861.6)
    for block in ({"view": "plan", "insurer": MAPLE, "against": "contract"}, {"view": "prices", "insurer": MAPLE, "against": "contract"}):
        rows = tables(made_of({"insurers": block})[1])[0]
        at = {h: n for n, h in enumerate(rows[0])}
        assert {"Your contract", "Payments checked", "Under it", "Short of your contract"} <= set(at) and "Other insurers" not in at
        of = {(r[at["Code"]], r[at["Clinician"]]): r for r in rows[1:]}
        assert [of[99214, "Physician"][at[h]] for h in ("Your contract", "Payments checked", "Under it", "Short of your contract", "Of your contract, %")] == [110, 33, 33, 330, 91]
        said_there = " ".join(words_of(made_of({"insurers": block}, fmt="docx")[1]))
        assert AI.OF_ITS_DAYS in said_there
    assert AI.NO_CONTRACT_HERE in " ".join(words_of(made_of({"insurers": {"view": "plan", "insurer": "UnitedHealth", "against": "contract"}}, fmt="docx")[1]))


def test_a_drug_a_contract_has_a_fee_for_is_checked_in_the_file_too(site):  # noqa: F811
    """$3.00 a dose agreed and $2.00 allowed on Maple's eleven lines of four doses: $44.00 of what the plan was short. The file's table of drugs had no word
    of it, though the plan's percent and its money short are of both tables."""
    def add(conn) -> None:
        agree(conn, "With a drug", "maple", "2026-01-01", fees="99213,80\nJ3301,3\n")
        conn.execute("UPDATE imap_lines SET priced = 1 WHERE cell_id IN (SELECT cell_id FROM imap_cells WHERE code = 'J3301')")
    with_store(add)
    asked = {"view": "plan", "insurer": MAPLE, "against": "contract"}
    services, drugs = tables(made_of({"insurers": asked})[1])
    at = {h: n for n, h in enumerate(drugs[0])}
    (row,) = drugs[1:]
    assert [row[at[h]] for h in ("Code", "Your contract", "Payments checked", "Under it", "Short of your contract", "Of your contract, %")] == ["J3301", 3, 11, 11, 44, 67]
    short, want = services[0].index("Short of your contract"), page(site, "/plan", plan=MAPLE_ID, against="contract")
    assert sum(r[short] or 0 for r in services[1:]) + 44 == pytest.approx(usd(want["plan"]["gain_cents"]))
    said = " ".join(words_of(made_of({"insurers": asked}, fmt="docx")[1]))
    assert AI.DRUGS_CHECKED in said
    # beside another price they are in no percent, and a contract without a fee for one has nothing to say of it
    beside = tables(made_of({"insurers": {"view": "plan", "insurer": MAPLE}})[1])[1]
    assert not any("contract" in str(h).lower() for h in beside[0]) and beside[0].index("Code") == at["Code"]
    with_store(lambda conn: conn.execute("DELETE FROM contract_fees WHERE code = 'J3301'"))
    bare_ = tables(made_of({"insurers": asked})[1])[1]
    assert bare_[0] == beside[0] and AI.DRUGS_CHECKED not in " ".join(words_of(made_of({"insurers": asked}, fmt="docx")[1]))


def test_what_is_asked_of_a_contract_has_to_be_right(agreed):
    assert "leave it out with against=contract" in refused(view="list", against="contract", percent=110)
    assert refused(view="contracts", insurer="Nobody Mutual").startswith("No insurer or plan of that name is on the Insurers page")
    assert "against" in refused(view="contracts", against="contract")


# ============================================================================================================ prices that moved, and new plans
def test_which_plans_changed_their_prices_when_and_what_is_it_worth_a_year(site):  # noqa: F811
    """Humana's biopsy went from $80.00 to $72.00 in July; Aetna's visit from $95.00 to $100.00 at the turn of the year at MAPLE. (BIRCH is on its price list,
    but had no visit before.) By hand: 22 biopsies in the 12 months at $8.00 less, and 35 visits at $5.00 more."""
    d, want = ask("moves"), page(site, "/moves")
    (cut,), (raised,) = d["cuts"], d["raises"]
    assert (cut["plans"], cut["code"], cut["month"], cut["price_before"], cut["price_since"], cut["change_pct"], cut["medicares_change_pct"], cut["payments_before"],
            cut["payments_since"], cut["a_year"]) == (["Humana commercial PPO"], "11102", "2026-07", 80.0, 72.0, -10, 1, 13, 11, -22 * 8.0)
    assert (set(raised["plans"]), raised["code"], raised["month"], raised["price_before"], raised["price_since"], raised["change_pct"], raised["medicares_change_pct"],
            raised["a_year"]) == ({MAPLE}, "99214", "2026-01", 95.0, 100.0, 5, 9, 35 * 5.0)
    assert [(g["year_cents"], g["rows"][0]["lines_before"]) for k in ("down", "up") for g in want[k]] == [(-17600, 13), (17500, 22)]
    assert d["by_insurer"] == [{"insurer": "Humana", "cuts_a_year": -176.0, "raises_a_year": 0.0}, {"insurer": "Aetna", "cuts_a_year": 0.0, "raises_a_year": 175.0}]
    assert d["looks_back_to"] == want["since"] and d["about_new_plans"] == AI.NO_NEW and "not why" in d["how_to_read"]
    # by insurer, code and service
    assert "raises_in_all" not in ask("moves", insurer="Humana") and ask("moves", code="99214")["cuts"] == [] and ask("moves", service="Biopsies")["cuts"] == [cut]
    # the same move beside the price, wherever it is given: since when it is the price, and what it was
    (r,) = [r for r in ask("plan", insurer="Humana commercial PPO", code="11102")["prices"]]
    assert (r["price"], r["price_moved"], r["allowed_exactly_this_on"]) == (72.0, {"since": "2026-07", "before": 80.0}, "11 of 11 payments for services since Jul 2026")
    (row,) = tables(made_of({"insurers": {"view": "plan", "insurer": "Humana commercial PPO", "code": "11102"}})[1])[0][1:]
    assert "11 of 11 payments since Jul 2026, $80.00 before" in row


def test_a_move_names_the_plans_it_is_of_and_not_all_of_its_price_list(bare):  # noqa: F811
    """Two plans on one price list: a visit moved at the one, a biopsy at the other. The page has them in one group."""
    def two(conn) -> None:
        m = Map(conn)
        for name, code in (("Aetna PPO", "99213"), ("Aetna EPO", "11102")):
            plan = m.plan(name, on="One list")
            for each in ("99213", "11102"):
                moved = {"moved_month": "2026-06", "moved_from_cents": 9000} if each == code else {}
                cell = m.cell(plan, each, medicare_years='{"2025": 9900, "2026": 10000}', **moved)
                if moved:
                    m.put("imap_moves", cell_id=cell, month="2026-06", inside=1, day="2026-06-02", before_cents=9000, now_cents=8000, lines_before=9, lines_now=11,
                          year_cents=-20000)
    with_store(two)
    d = ask("moves")
    assert {(tuple(r["plans"]), r["code"]) for r in d["cuts"]} == {(("Aetna PPO",), "99213"), (("Aetna EPO",), "11102")}
    assert [r["code"] for r in ask("moves", insurer="Aetna EPO")["cuts"]] == ["11102"] and d["cuts_in_all"] == {"prices": 2, "plans": 2, "a_year": -400.0}


def test_the_worklists_question_is_of_the_plan_asked_about(bare):  # noqa: F811
    """Two plans on one price list, a visit $10.00 less since June at both. The Worklist asks for the difference on a payment of the one plan alone."""
    def two(conn) -> None:
        m = Map(conn)
        for name in ("Aetna PPO", "Aetna EPO"):
            plan = m.plan(name, on="One list")
            cell = m.cell(plan, moved_month="2026-06", moved_from_cents=9000, medicare_years='{"2025": 9900, "2026": 10000}')
            m.put("imap_moves", cell_id=cell, month="2026-06", inside=1, day="2026-06-02", before_cents=9000, now_cents=8000, lines_before=20, lines_now=30, year_cents=-10000)
            m.line(cell, name, 8000, "2026-07-04")
            if name == "Aetna PPO":
                m.item(plan, 1000, key=conn.execute("SELECT line_key FROM imap_lines WHERE cell_id = ?", (cell,)).fetchone()[0])
        conn.execute("UPDATE imap_lines SET day = (SELECT service_date FROM lines WHERE lines.line_key = imap_lines.line_key), units = 1, charge_cents = 16000")
    with_store(two)
    (both,), (one,), (other,) = ask("moves")["cuts"], ask("moves", insurer="Aetna PPO")["cuts"], ask("moves", insurer="Aetna EPO")["cuts"]
    assert both["doubt"] == one["doubt"] == "the worklist asks for the difference" and "doubt" not in other
    assert (other["plans"], other["moved_alike_at"], other["payments_since"]) == (["Aetna EPO"], ["Aetna PPO"], 30)


def test_each_kind_of_move_says_what_it_means(bare):  # noqa: F811
    """A visit raised by 25%, one that moved by 5% as Medicare's fee did, and a drug that went down, as Medicare's fee for it did: each in its own part, with
    the page's words."""
    def moved(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna PPO")
        for code, before, now, medicare in (("99213", 8000, 10000, '{"2025": 10000, "2026": 10100}'), ("99214", 10000, 10500, '{"2025": 10000, "2026": 10500}'),
                                            ("J3301", 200, 150, '{"2025": 200, "2026": 150}')):
            cell = m.cell(plan, code, price=now, last_cents=before, medicare_years=medicare, group_name="drugs" if code[0] == "J" else "services")
            m.put("imap_moves", cell_id=cell, month="2026-01", inside=0, day="2026-01-01", before_cents=before, now_cents=now, lines_before=30, lines_now=30,
                  year_cents=30 * (now - before))
    with_store(moved)
    d = ask("moves")
    assert [r["code"] for r in d["raises"]] == ["99213"] and d["cuts"] == [] and d["raises_in_all"]["words"] == AI.ABOUT_MOVES["up"]
    assert [r["code"] for r in d["moved_as_medicares_fee_did"]] == ["99214"] and d["moved_as_medicares_fee_did_in_all"]["words"] == AI.ABOUT_MOVES["medicare"]
    assert [r["code"] for r in d["drugs_skin_substitutes_and_radiation"]] == ["J3301"] and d["drugs_skin_substitutes_and_radiation_in_all"]["words"] == AI.ABOUT_MOVES["apart"]
    assert d["by_insurer"] == [{"insurer": "Aetna", "cuts_a_year": 0.0, "raises_a_year": 600.0}]          # (the other two are no part of it)
    of_it = ask("moves", insurer="Aetna PPO")
    assert {kind: [(r["code"], r["plans"], r["a_year"]) for r in of_it.get(kind, [])] for kind in AI.MOVES.values()} == {
        "cuts": [], "raises": [("99213", ["Aetna PPO"], 600.0)], "moved_as_medicares_fee_did": [("99214", ["Aetna PPO"], 150.0)],
        "drugs_skin_substitutes_and_radiation": [("J3301", ["Aetna PPO"], -15.0)]}
    _out, data = made_of({"insurers": {"view": "moves"}}, fmt="docx")
    assert not [w for w in (AI.NOT_WHY, *AI.ABOUT_MOVES.values()) if w not in " ".join(words_of(data))]


def test_a_clinician_paid_only_before_the_price_moved_is_held_to_the_price_then(bare):  # noqa: F811
    """The visit was $90.00 to the end of May and is $80.00 since. One physician was last paid in May, at the price of then: nothing is short there."""
    def moved(conn) -> None:
        m = Map(conn)
        cell = m.cell(m.plan("Aetna PPO"), clinician="any", price=8000, moved_month="2026-06", moved_from_cents=9000,
                      medicare_years='{"2025": 9900, "2026": 10000}')
        first, second = [p.npi for p in world.PEOPLE.values()][:2]
        m.put("imap_moves", cell_id=cell, month="2026-06", inside=1, day="2026-06-01", before_cents=9000, now_cents=8000, lines_before=6, lines_now=6, year_cents=-20000)
        for n in range(12):
            before = n < 6
            m.line(cell, f"{n}", 9000 if before else 8000, f"2026-0{1 + n % 5 if before else 6 + n % 3}-04", npi=first if before else second)
        conn.execute("UPDATE imap_lines SET day = (SELECT service_date FROM lines WHERE lines.line_key = imap_lines.line_key), units = 1, charge_cents = 16000")
    with_store(moved)
    d = ask("who", insurer="Aetna PPO", code="99213")
    assert d["its_price_moved_in"] == "2026-06" and [(r["allowed_most_often"], r.get("price_then"), r.get("all_paid_before_the_price_moved_in")) for r in d["who"]] == [
        (90.0, 90.0, "2026-06"), (80.0, None, None)] and not any("under_the_plans_price" in r for r in d["who"])
    (rows, *_more) = tables(made_of({"insurers": {"view": "who", "insurer": "Aetna PPO", "code": "99213"}})[1])
    assert "the price before Jun 2026" in {x for r in rows[1:] for x in r}
    (r,) = ask("plan", insurer="Aetna PPO")["prices"]
    assert r["price_moved"] == {"since": "2026-06", "before": 90.0}


def the_move(block: dict) -> dict:
    """The one row of the file's table of moved prices, by its column heads."""
    (heads, row), = [rows for rows in tables(made_of({"insurers": {"view": "moves"} | block})[1]) if "Price since" in rows[0]]
    return dict(zip(heads, row))


def test_a_move_asked_of_one_plan_is_that_plans_own(bare):  # noqa: F811
    """Aetna's visit moved alike at two plans of one price list, from $90.00 to $95.00, and the page adds the two up. One plan was given the payments and the
    dollars of both. By hand: 35 of the 46 visits at $5.00 more are MAPLE's and 11 BIRCH's."""
    def two(conn) -> None:
        m = Map(conn)
        for name, before, since, visits in ((MAPLE, 22, 33, 35), (BIRCH, 9, 11, 11)):
            moved(m, m.plan(name, on="Aetna"), before, since, 500 * visits, now=9500, day="2026-01-01", inside=0)
    with_store(two)
    for plan, other, before, since, year in ((MAPLE, BIRCH, 22, 33, 35 * 5.0), (BIRCH, MAPLE, 9, 11, 11 * 5.0)):
        d = ask("moves", insurer=plan)
        (r,) = d["raises"]
        assert (r["plans"], r["moved_alike_at"], r["payments_before"], r["payments_since"], r["a_year"]) == ([plan], [other], before, since, year)
        assert d["raises_in_all"] == {"prices": 1, "plans": 1, "a_year": year, "words": AI.ABOUT_MOVES["up"]}
        assert d["by_insurer"] == [{"insurer": "Aetna", "cuts_a_year": 0.0, "raises_a_year": year}]
        row = the_move({"insurer": plan})
        assert (row["Plans"], row["Payments before"], row["Payments since"], row["A year"]) == (plan, before, since, year)
        assert row["Note"] == (f"{AI.FEW_SINCE}; " if since < 20 else "") + f"The same at {other}, not counted here"
    # everybody's, and those of the insurer both are of, are the page's own: the two together
    d = ask("moves")
    assert ask("moves", insurer="Aetna")["raises"] == d["raises"]
    (r,), row = d["raises"], the_move({"code": "99213"})
    assert (set(r["plans"]), r["payments_before"], r["payments_since"], r["a_year"]) == ({MAPLE, BIRCH}, 31, 44, 230.0) and "moved_alike_at" not in r
    assert (set(row["Plans"].split("; ")), row["Payments before"], row["Payments since"], row["A year"], row["Note"]) == ({MAPLE, BIRCH}, 31, 44, 230, None)
    # and both say whose the figures are
    assert AI.WHOSE_MOVE in d["how_to_read"]
    assert AI.WHOSE_MOVE_THERE in " ".join(words_of(made_of({"insurers": {"view": "moves"}}, fmt="docx")[1]))


def moved(m: Map, plan: str, before: int, since: int, year: int, code: str = "99213", now: int = 8000, day: str = "2026-01-12", inside: int = 1, **row) -> None:
    """A change of a price from $90.00 at a plan's code row, with its payments on each side and what it comes to a year."""
    m.put("imap_moves", cell_id=m.cell(plan, code, now, **{"medicare_years": "{}"} | row), month=day[:7], inside=inside, day=day, before_cents=9000, now_cents=now,
          lines_before=before, lines_now=since, year_cents=year)


def test_two_moves_alike_in_all_but_their_day_stay_two(bare):  # noqa: F811
    """From $90.00 to $80.00 in January at two plans of one price list: at ALPHA between the two years, at BETA on the twelfth. They were taken for one,
    and ALPHA alone was told both. At GAMMA it went so in March. The table may hold changes older than the page shows: they are nobody's here."""
    def three(conn) -> None:
        m = Map(conn)
        alpha, beta, gamma = (m.plan(f"Aetna commercial PPO ({name})", on="Aetna") for name in ("ALPHA", "BETA", "GAMMA"))
        moved(m, alpha, 9, 11, -10000, day="2026-01-01", inside=0)
        moved(m, beta, 7, 13, -3000)
        moved(m, gamma, 8, 12, -2000, day="2026-03-05")
    with_store(three)
    of = {f"Aetna commercial PPO ({name})": figures for name, figures in (("ALPHA", (9, 11, -100.0)), ("BETA", (7, 13, -30.0)), ("GAMMA", (8, 12, -20.0)))}

    def told(d: dict) -> dict:
        assert not any("moved_alike_at" in r for r in d["cuts"]) and len(d["cuts"]) == d["cuts_in_all"]["prices"]
        return {plan: (r["payments_before"], r["payments_since"], r["a_year"]) for r in d["cuts"] for plan in r["plans"]}
    assert told(ask("moves")) == of
    assert ask("moves")["cuts_in_all"] == {"prices": 3, "plans": 3, "a_year": -150.0}
    with_store(lambda conn: conn.execute("""INSERT INTO imap_moves (cell_id, month, inside, day, before_cents, now_cents, lines_before, lines_now, year_cents)
                                            SELECT cell_id, '2025-01', inside, '2025-01-0' || (1 + inside), before_cents, now_cents, 40, 50, -70000 FROM imap_moves"""))
    assert told(ask("moves")) == of
    for plan, figures in of.items():
        d = ask("moves", insurer=plan)
        assert told(d) == {plan: figures} and d["cuts_in_all"] == {"prices": 1, "plans": 1, "a_year": figures[2]}
        row = the_move({"insurer": plan})
        assert (row["Plans"], row["Payments before"], row["Payments since"], row["A year"], row["Note"]) == (plan, *figures, AI.FEW_SINCE)


def test_a_day_of_second_procedures_alone_is_not_called_under_the_price(bare):  # noqa: F811
    """A biopsy at $100.00. ONE was paid $45.00 twice, each beside another procedure of the day, and did no others there: that is what insurers pay for a
    second one. TWO was paid $45.00 for two done alone, and that is under the price. THREE's one at half stands beside a whole one."""
    def three(conn) -> None:
        m = Map(conn)
        cell = m.cell(m.plan("Aetna commercial PPO", on="Aetna"), "11102", 10000, medicare_years="{}")
        for who, lines in {"one": [(4500, 1), (4500, 1)], "two": [(4500, 0), (4500, 0)], "three": [(10000, 0), (4500, 1)]}.items():
            m.put("provider_roster", provider_id=who, name=f"{who.upper()}, Doctor", kind="person", tier="physician")
            for n, (cents, beside) in enumerate(lines):
                m.line(cell, f"{who}{n}", cents, npi=who)
                conn.execute("UPDATE imap_lines SET beside = ? WHERE line_key = ?", (beside, f"{who}{n}"))
    with_store(three)
    asked = {"view": "who", "insurer": "Aetna", "code": "11102"}
    d = ask(**asked)
    got = {r["clinician"].split(",")[0]: r for r in d["who"]}
    assert {who: (r["allowed_most_often"], r["on_payments"], r["of_payments"], r.get("under_the_plans_price"), r.get("paid_about_half"))
            for who, r in got.items()} == {"ONE": (45.0, 2, 2, None, AI.ABOUT_HALF), "TWO": (45.0, 2, 2, 55.0, None), "THREE": (100.0, 1, 2, None, None)}
    assert "never call that clinician paid under the price" in d["how_to_read"]
    (table,) = tables(made_of({"insurers": asked})[1])
    at = table[0].index("Against the plan's price")
    assert {r[0].split(",")[0]: r[at] for r in table[1:]} == {"ONE": f"$55.00 under: {AI.ABOUT_HALF}", "TWO": "$55.00 under", "THREE": "the same"}


def test_a_price_that_moved_twice_in_one_month_is_one_change(bare):  # noqa: F811
    """On January 1 from $90.00 to $85.00, and on the fifteenth to $80.00: one cut of $10.00, as the page tells it, on the payments before the first change
    and since the second, with what both come to a year."""
    def twice(conn) -> None:
        m = Map(conn)
        cell = m.cell(m.plan("Aetna PPO"), "99213", 8000, medicare_years="{}", moved_month="2026-01", moved_from_cents=8500)
        for day, inside, before, now, lines, year in (("2026-01-01", 0, 9000, 8500, (40, 6), -5000), ("2026-01-15", 1, 8500, 8000, (6, 30), -4000)):
            m.put("imap_moves", cell_id=cell, month="2026-01", inside=inside, day=day, before_cents=before, now_cents=now, lines_before=lines[0], lines_now=lines[1],
                  year_cents=year)
    with_store(twice)
    for asked in ({}, {"insurer": "Aetna PPO"}):
        d = ask("moves", **asked)
        assert [(r["plans"], r["price_before"], r["price_since"], r["payments_before"], r["payments_since"], r["a_year"]) for r in d["cuts"]] == [
            (["Aetna PPO"], 90.0, 80.0, 40, 30, -90.0)]
        assert d["cuts_in_all"] == {"prices": 1, "plans": 1, "a_year": -90.0}


def test_a_price_that_moved_with_medicares_fee_at_one_plan_only_is_told_at_each(bare):  # noqa: F811
    """Medicare's own fee is another one where a plan's patients are seen in another state: the same cut of 99213 went with it at ALPHA and not at BETA. Each is
    told once, in its own place, though both plans have other rows in both places. So is GAMMA's, whose fee went down too, but not by enough."""
    def three(conn) -> None:
        m = Map(conn)
        alpha, beta = (m.plan(f"Aetna commercial PPO ({name})", on="Aetna") for name in ("ALPHA", "BETA"))
        down, still = '{"2025": 10000, "2026": 8889}', '{"2025": 10000, "2026": 10000}'
        for code, at_alpha, at_beta in (("99213", down, still), ("99214", down, down), ("99215", still, still)):
            moved(m, alpha, 9, 11, -10000, code, medicare_years=at_alpha)
            moved(m, beta, 7, 13, -3000, code, medicare_years=at_beta)
        moved(m, m.plan("Aetna commercial PPO (GAMMA)", on="Aetna"), 8, 12, -2000, "99213", medicare_years='{"2025": 10000, "2026": 9200}')
    with_store(three)
    want = page(bare, "/moves")
    assert [(k, r["code"], r["plans_n"], r["year_cents"]) for k in ("down", "medicare") for g in want[k] for r in g["rows"]] == [
        ("down", "99215", 2, -13000), ("down", "99213", 2, -5000), ("medicare", "99214", 2, -13000), ("medicare", "99213", 1, -10000)]
    alpha, beta, gamma = (f"Aetna commercial PPO ({name})" for name in ("ALPHA", "BETA", "GAMMA"))

    def told(name: str, **asked) -> dict:
        return {r["code"]: (r["plans"], r["a_year"]) for r in ask("moves", **asked).get(name, [])}
    assert told("cuts") == {"99215": ([alpha, beta], -130.0), "99213": ([beta, gamma], -50.0)}
    assert told("moved_as_medicares_fee_did") == {"99214": ([alpha, beta], -130.0), "99213": ([alpha], -100.0)}
    assert told("cuts", insurer=alpha) == {"99215": ([alpha], -100.0)} and told("moved_as_medicares_fee_did", insurer=alpha) == {
        "99214": ([alpha], -100.0), "99213": ([alpha], -100.0)}
    assert told("cuts", insurer=beta) == {"99215": ([beta], -30.0), "99213": ([beta], -30.0)} and told("moved_as_medicares_fee_did", insurer=beta) == {"99214": ([beta], -30.0)}
    assert told("cuts", insurer=gamma) == {"99213": ([gamma], -20.0)} and told("moved_as_medicares_fee_did", insurer=gamma) == {}
    # and beside a plan's own change stands what Medicare's fee did there, not at another plan of the row
    for plan, medicares in ((beta, 0.0), (gamma, -8.0)):
        assert [r["medicares_change_pct"] for r in ask("moves", insurer=plan)["cuts"] if r["code"] == "99213"] == [medicares]
        assert the_move({"insurer": plan, "code": "99213"})["Medicare's fee, %"] == medicares


def test_a_move_read_on_few_patients_says_so_of_the_plan_asked_about(bare):  # noqa: F811
    """The page marks a row where each of its plans has few patients behind it. Of one plan alone, its own count is what matters."""
    def three(conn) -> None:
        m = Map(conn)
        few, more = (m.plan(f"Aetna commercial PPO ({name})", on="Aetna") for name in ("FEW", "MORE"))
        moved(m, few, 5, 6, -500, few_patients=1)
        moved(m, more, 30, 40, -9000)
        moved(m, few, 5, 6, -400, "99214", few_patients=1)
    with_store(three)
    of = {r["code"]: r.get("few_patients") for r in ask("moves")["cuts"]}
    assert of == {"99213": None, "99214": AI.FEW_PATIENTS}
    assert [r["few_patients"] for r in ask("moves", insurer="Aetna commercial PPO (FEW)")["cuts"]] == [AI.FEW_PATIENTS] * 2
    assert "few_patients" not in ask("moves", insurer="Aetna commercial PPO (MORE)")["cuts"][0]
    assert the_move({"code": "99214"})["Note"] == f"{AI.FEW_SINCE}; fewer than 11 patients" and the_move({"code": "99213"})["Note"] is None


def test_that_no_price_moved_is_said_of_what_was_asked_for_alone(bare):  # noqa: F811
    """Aetna's price moved and Zeta's plan is new. Asked for one of the two, the other was told not to have: "No plan is new", "No price moved"."""
    def two(conn) -> None:
        m = Map(conn)
        moved(m, m.plan("Aetna commercial PPO"), 9, 11, -10000)
        zeta = m.plan("Zeta commercial PPO", "Zeta", patients=14)
        m.cell(zeta, last_cents=8000)
        conn.execute("INSERT INTO imap_new_plans VALUES (?, '2026-10', NULL, NULL, 1)", (zeta,))
    with_store(two)
    on_each_side = " A move shows once at least 5 payments on each side of it are at one amount."
    at = " at the plans that name fits"
    for asked, words, new in (({"insurer": "Aetna"}, None, "None of the plans that name fits is new."), ({"insurer": "Zeta"}, at, AI.NEW_IS),
                              ({"code": "11102"}, " for 11102", None), ({"service": "Biopsies"}, " for Biopsies", None),
                              ({"code": "11102", "insurer": "Aetna"}, " for 11102" + at, None)):
        d = ask("moves", **asked)
        assert d.get("words") == (words and f"No price that can be told moved in these months{words}.{on_each_side}"), asked
        assert d.get("about_new_plans") == new, asked
        there = " ".join(words_of(made_of({"insurers": {"view": "moves"} | asked}, fmt="docx")[1]))
        assert "No price that can be told moved" not in there if words is None else d["words"] in there, asked
    # the same of the prices of two years: Zeta's was the same in both, and nothing is known of Aetna's
    same = "No price that can be compared with last year's moved by 1% or more{}. That takes 20 payments in both years."
    nothing = "No price{} can be compared with last year's. That takes 20 payments in both years."
    for asked, words in (({}, same.format("")), ({"insurer": "Zeta"}, same.format(at)), ({"code": "99213"}, same.format(" for 99213")),
                         ({"insurer": "Aetna"}, nothing.format(at)), ({"code": "99213", "insurer": "Aetna"}, nothing.format(" for 99213" + at))):
        assert ask("changes", **asked)["words"] == words, asked
        assert words in " ".join(words_of(made_of({"insurers": {"view": "changes"} | asked}, fmt="docx")[1])), asked


def test_no_move_no_new_plan_and_a_part_that_failed_are_sentences(bare):  # noqa: F811
    def quiet(conn) -> None:
        m = Map(conn)
        m.cell(m.plan("Aetna PPO"))
    with_store(quiet)
    d = ask("moves")
    assert d["words"].startswith("No price that can be told moved in these months. A move shows once at least 5 payments on each side") and d["cuts"] == d["raises"] == []
    assert insurer_moves.SIDE_LINES == 5 and d["about_new_plans"] == "No plan with 11 patients or more paid you for the first time in the last months."
    said_there = " ".join(words_of(made_of({"insurers": {"view": "moves"}}, fmt="docx")[1]))
    assert d["words"] in said_there

    def failed(conn) -> None:
        about = im.info(conn) | {"parts": {"insurer_moves": "ValueError"}}
        conn.execute("UPDATE meta SET value = ? WHERE key = ?", (json.dumps(about), im.INFO_KEY))
    with_store(failed)
    d = ask("moves")
    assert d["words"] == "The newest analysis could not work out the price changes (ValueError). The next one tries again."
    assert "cuts" not in d and "about_new_plans" not in d


def test_which_plans_are_new(bare):  # noqa: F811
    def two(conn) -> None:
        m = Map(conn)
        old = m.plan("Aetna commercial PPO", patients=60)
        for name, was in (("Aetna commercial Choice", old), ("Zeta commercial PPO", None)):
            plan = m.plan(name, name.split()[0], patients=14)
            m.cell(plan, allowed=120000)
            conn.execute("INSERT INTO imap_new_plans VALUES (?, '2026-10', ?, ?, ?)", (plan, was, 12 if was else None, 0 if was else 1))
        m.cell(old)
    with_store(two)
    d = ask("moves")
    of = {n["plan"]: n for n in d["new_plans"]}
    assert of["Aetna commercial Choice"] == {"plan": "Aetna commercial Choice", "insurer": "Aetna", "first_paid_in": "2026-10", "patients": 14, "allowed": 1200.0,
                                             "its_patients_before": "12 of them were paid for by Aetna commercial PPO before."}
    assert of["Zeta commercial PPO"]["its_patients_before"] == "Nothing from Zeta is on file before that month." and "under a new name" in d["about_new_plans"]
    assert [n["plan"] for n in ask("moves", insurer="Zeta")["new_plans"]] == ["Zeta commercial PPO"]
    fresh = tables(made_of({"insurers": {"view": "moves"}})[1])[1]
    assert {r[1]: r[5] for r in fresh[1:]} == {name: n["its_patients_before"] for name, n in of.items()}
    # in its first month nothing of it is in the months yet: no "allowed $0"
    with_store(lambda conn: conn.execute("UPDATE imap_new_plans SET first_month = '2099-01'"))
    late = ask("moves")["new_plans"]
    assert {n["its_payments"] for n in late} == {"All of them came after these months."} and not any("allowed" in n for n in late)
    assert {r[4] for r in tables(made_of({"insurers": {"view": "moves"}})[1])[1][1:]} == {"All of them came after these months"}


def test_a_change_on_few_payments_or_one_the_worklist_asks_for_says_so(bare):  # noqa: F811
    """19 payments since are few and 20 are not; and a price that fell is asked for on the Worklist where its short payments are listed."""
    def moved(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna PPO")
        for code, now in (("99213", 19), ("99214", 20), ("11102", 20)):
            cell = m.cell(plan, code, moved_month="2026-06", moved_from_cents=9000, medicare_years='{"2025": 9900, "2026": 10000}')
            m.put("imap_moves", cell_id=cell, month="2026-06", inside=1, day="2026-06-02", before_cents=9000, now_cents=8000, lines_before=20, lines_now=now, year_cents=-10000)
    with_store(moved)
    real = insurer_map_read.moves_answer

    def asked(conn) -> dict:
        d = real(conn)
        return d | {"down": [g | {"rows": [r | {"asked": r["code"] == "11102"} for r in g["rows"]]} for g in d["down"]]}
    assert {r["code"]: r.get("doubt") for r in ask("moves")["cuts"]} == {"99213": "few: a change, or a mistake?", "99214": None, "11102": None}
    bare.mp.setattr(insurer_map_read, "moves_answer", asked)
    assert {r["code"]: r.get("doubt") for r in ask("moves")["cuts"]} == {"99213": "few: a change, or a mistake?", "99214": None,
                                                                        "11102": "the worklist asks for the difference"}
    (rows, *_more) = tables(made_of({"insurers": {"view": "moves"}})[1])
    assert {str(r[3]): r[-1] for r in rows[1:]} == {"99213": "few: a change, or a mistake?", "99214": None, "11102": "the worklist asks for the difference"}


def test_the_worklists_question_is_said_of_the_plan_it_is_about(bare):  # noqa: F811
    """Two plans of one price list went from $90.00 to $80.00 in June, and the worklist asks for the difference on a payment of BIRCH's in July. The page's
    row is of both and says so. Of MAPLE alone nothing is asked for."""
    def two(conn) -> None:
        m = Map(conn)
        for name in ("MAPLE", "BIRCH"):
            plan = m.plan(f"Aetna commercial PPO ({name})", on="Aetna")
            moved(m, plan, 30, 40, -5000, day="2026-06-02", moved_month="2026-06", moved_from_cents=9000)
            m.line(conn.execute("SELECT MAX(cell_id) FROM imap_cells").fetchone()[0], name, 8000, "2026-07-06")
        conn.execute("UPDATE imap_lines SET day = '2026-07-06'")
        m.item(plan, 1000, key="BIRCH")
    with_store(two)
    (row,) = [r for g in page(bare, "/moves")["down"] for r in g["rows"]]
    assert row["asked"] and row["plans_n"] == 2, "the practice is what the test says it is"
    for asked, doubt in (({}, AI.ASKS_FOR_IT), ({"insurer": "Aetna commercial PPO (BIRCH)"}, AI.ASKS_FOR_IT), ({"insurer": "Aetna commercial PPO (MAPLE)"}, None)):
        (r,) = ask("moves", **asked)["cuts"]
        assert r.get("doubt") == doubt
        assert (AI.ASKS_FOR_IT in (the_move(asked)["Note"] or "")) == bool(doubt)


# ============================================================================================== clinicians a plan may not have set up
@pytest.fixture
def signs(signs_site):  # noqa: F811
    return SimpleNamespace(web=signs_site)


def test_which_clinicians_may_not_be_set_up_with_a_plan(signs):
    """Three visits of a second physician refused by the one plan in April, $160.00 each, none paid since; it pays such a visit $72.00."""
    d, (want,) = ask("signs"), page(signs, "/signs")["signs"]
    (s,) = d["signs"]
    assert (s["clinician"], s["plan"], s["state"]) == (want["name"], "Anthem commercial PPO", insurer_signs.STATES["now"])
    assert (s["services_refused"], s["charged"], s["put_right_later"], s["still_unpaid"], s["still_unpaid_charged"], s["about_worth"], s["services_paid_in_full_since"]) == (
        3, 480.0, 0, 3, 480.0, "about $216.00 at the plan's own price", 0)
    assert (s["first_answered_so_in"], s["last_answered_so_in"], s["codes"]) == ("2026-04", "2026-04", ["99213 (3)"]) and s["ask_the_plan"] == want["ask"]
    (now,) = d["by_state"]
    assert (now["clinicians_and_plans"], now["services_refused"], now["charged"]) == (1, 3, 480.0) and now["means"].endswith("Worth a call.")
    # it never says that a clinician is off the list: only the plan can
    assert AI.ONLY_THE_PLAN in d["how_to_read"] and AI.SIGNS_ARE in d["how_to_read"]
    assert ask("signs", insurer="Anthem")["signs"] == [s]
    (rows, *_left) = tables(made_of({"insurers": {"view": "signs"}})[1])
    of = dict(zip(rows[0], rows[1]))
    assert (of["Plan"], of["Clinician"], of["Services refused"], of["Charged"], of["Still unpaid"], of["Worth"]) == (
        "Anthem commercial PPO", want["name"], 3, 480, 3, "about $216.00 at the plan's own price")


def test_a_plan_that_leaves_more_to_the_patients_of_one_clinician(bare):  # noqa: F811
    """Nothing refused: patients paid 40% or more on 9 of 10 services of one clinician, and on 2 of 50 of the others."""
    def share(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna PPO")
        m.cell(plan)
        m.put("imap_signs", sign_id="s1", plan_id=plan, who="1", kind="share", state="now", lines=9, charge_cents=0, claims=0, answered=0, unpaid_cents=0, worth_lines=0,
              worth_cents=0, worth_own=0, first_month="2026-05", last_month="2026-11", before_n=0, between_n=0, since_n=1, few_patients=0, detail=json.dumps(
                  {"seen": 10, "others": 50, "theirs": 2, "allowed_cents": 72000, "patient_cents": 36000, "codes": {"99213": 9}}))
    with_store(share)
    (s,) = ask("signs")["signs"]
    assert (s["patients_paid_40_pct_or_more_on_services"], s["of_services"], s["allowed_on_them"], s["patients_part_of_it"], s["with_your_other_clinicians"]) == (
        9, 10, 720.0, 360.0, "2 of 50 services") and "services_refused" not in s and insurer_signs.SHARE == 0.4
    (rows,) = tables(made_of({"insurers": {"view": "signs"}})[1])
    assert "Patients paid 40% or more on 9 of 10 services" in rows[1]


def test_a_refused_service_another_insurer_paid_since_has_its_own_count(bare):  # noqa: F811
    """Six visits of $160.00 refused: the plan paid one later, another insurer two, and three are unpaid. The counts add up to what was refused."""
    def paid(conn) -> None:
        m = Map(conn)
        plan = m.plan("Aetna PPO")
        m.cell(plan)
        m.put("imap_signs", sign_id="s1", plan_id=plan, who="1", kind="refused", state="now", lines=6, charge_cents=6 * 16000, claims=6, answered=1, elsewhere=2,
              unpaid_cents=3 * 16000, worth_lines=3, worth_cents=3 * 8000, worth_own=3, first_month="2026-05", last_month="2026-11", before_n=0, between_n=0,
              since_n=0, few_patients=0, detail=json.dumps({"reasons": {"B7": 6}, "codes": {"99213": 6}}))
    with_store(paid)
    (s,) = ask("signs")["signs"]
    assert (s["services_refused"], s["put_right_later"], s["paid_by_another_insurer_since"], s["still_unpaid"], s["still_unpaid_charged"], s["about_worth"]) == (
        6, 1, 2, 3, 480.0, "about $240.00 at the plan's own price")
    rows = tables(made_of({"insurers": {"view": "signs"}})[1])[0]
    of = dict(zip(rows[0], rows[1]))
    assert (of["Services refused"], of["Put right later"], of["Paid by another insurer"], of["Still unpaid"]) == (6, 1, 2, 3)
    with_store(lambda conn: conn.execute("UPDATE imap_signs SET elsewhere = 0, unpaid_cents = 80000"))
    assert "paid_by_another_insurer_since" not in ask("signs")["signs"][0] and ask("signs")["signs"][0]["still_unpaid"] == 5


def test_the_signs_of_one_insurer_are_of_its_own_plans(bare):  # noqa: F811
    def two(conn) -> None:
        m = Map(conn)
        for n, name in enumerate(("Aetna PPO", "Cigna PPO"), 1):
            plan = m.plan(name, name.split()[0])
            m.cell(plan)
            m.put("imap_signs", sign_id=f"s{n}", plan_id=plan, who="1", kind="share", state="now", lines=9, charge_cents=0, claims=0, answered=0, unpaid_cents=0,
                  worth_lines=0, worth_cents=0, worth_own=0, first_month="2026-05", last_month="2026-11", before_n=0, between_n=0, since_n=1, few_patients=0,
                  detail=json.dumps({"seen": 10, "others": 50, "theirs": 2, "allowed_cents": 72000, "patient_cents": 36000, "codes": {"99213": 9}}))
    with_store(two)
    all_, one = ask("signs"), ask("signs", insurer="Cigna")
    assert sorted(s["plan"] for s in all_["signs"]) == ["Aetna PPO", "Cigna PPO"] and [s["plan"] for s in one["signs"]] == ["Cigna PPO"]
    assert (all_["by_state"][0]["clinicians_and_plans"], one["by_state"][0]["clinicians_and_plans"]) == (2, 1)


def test_of_services_the_plan_put_right_in_part_nothing_says_that_none_was(bare):  # noqa: F811
    """Three visits of $160.00 refused, still happening. The plan paid one of them since: then not "nothing since says it was put right", but that nothing
    says so of all of it. So for each state, and where any sign under it has such a visit. What it still refuses is told as that."""
    def one(conn) -> None:
        m = Map(conn, newest_payment="2026-11-30")
        plan = m.plan("Aetna PPO")
        m.cell(plan)
        for who in ("007", "008"):
            m.put("imap_signs", sign_id=who, plan_id=plan, who=who, kind="refused", state="now", lines=3, charge_cents=48000, claims=3, answered=0, unpaid_cents=48000,
                  worth_lines=3, worth_cents=21600, worth_own=3, first_month="2026-05", last_month="2026-11", before_n=0, between_n=0, since_n=1, few_patients=0,
                  detail=json.dumps({"reasons": {"B7": 3}, "codes": {"99213": 3}}))
    with_store(one)
    says = {"now": "nothing since says {}. Worth a call.", "some": "and has not paid {} since.", "untold": "nothing since tells whether {}. Ask when you have"}
    none = {"now": "it was put right", "some": "them", "untold": "it was put right"}
    part = {"now": "that all of it was put right", "some": "all of them", "untold": "all of it was put right"}
    for state in says:
        with_store(lambda conn: conn.execute("UPDATE imap_signs SET state = ?, answered = 0", (state,)))
        d = ask("signs")
        assert says[state].format(none[state]) in d["by_state"][0]["means"], state
        assert [("codes_still_refused" in s, "codes" in s) for s in d["signs"]] == [(state == "some", state != "some")] * 2
        with_store(lambda conn: conn.execute("UPDATE imap_signs SET answered = 1 WHERE who = '008'"))
        (told,) = ask("signs")["by_state"]
        assert says[state].format(part[state]) in told["means"] and told["clinicians_and_plans"] == 2, state


def test_what_a_refusal_is_worth_says_at_which_price(bare):  # noqa: F811
    for unpaid, lines, own, says in ((3, 3, 3, "about $216.00 at the plan's own price"), (3, 2, 0, "about $216.00 at its price list, with no price for 1"),
                                     (4, 3, 1, "about $216.00 at its price list (2) and the plan's own price (1), with no price for 1"),
                                     (3, 0, 0, "no price here for them"), (0, 0, 0, None)):
        assert AI._worth({"unpaid": unpaid, "worth_lines": lines, "worth_own": own, "worth_cents": 21600}) == says


def test_what_was_put_right_what_is_still_unpaid_and_at_which_price(bare):  # noqa: F811
    """Aetna refused five visits of $160.00, two of them were put right later, and the three left are read at the plan's own $72.00. Zeta refused four, one
    put right; of the three left one is priced by the plan, one by its price list, and one has no price. Asked for one of them, the other is not told."""
    def two(conn) -> None:
        m = Map(conn, newest_payment="2026-11-30")
        for insurer, row in (("Aetna", {"lines": 5, "charge_cents": 80000, "answered": 2, "worth_lines": 3, "worth_own": 3, "worth_cents": 21600}),
                             ("Zeta", {"lines": 4, "charge_cents": 64000, "answered": 1, "worth_lines": 2, "worth_own": 1, "worth_cents": 15000})):
            m.put("imap_signs", sign_id=insurer, plan_id=m.plan(f"{insurer} commercial PPO", insurer), who="007", kind="refused", state="now", claims=row["lines"],
                  unpaid_cents=48000, first_month="2026-10", last_month="2026-11", before_n=0, between_n=0, since_n=0, few_patients=0,
                  detail=json.dumps({"reasons": {"B7": row["lines"]}, "codes": {"99213": row["lines"]}}), **row)
    with_store(two)
    told = lambda s: (s["plan"], s["services_refused"], s["charged"], s["put_right_later"], s["still_unpaid"], s["still_unpaid_charged"], s["about_worth"])        # noqa: E731
    aetna = ("Aetna commercial PPO", 5, 800.0, 2, 3, 480.0, "about $216.00 at the plan's own price")
    zeta = ("Zeta commercial PPO", 4, 640.0, 1, 3, 480.0, "about $150.00 at its price list (1) and the plan's own price (1), with no price for 1")
    d = ask("signs")
    assert [told(s) for s in d["signs"]] == [aetna, zeta]
    states = lambda d: [(r["clinicians_and_plans"], r["services_refused"], r["charged"], r["still_unpaid_charged"]) for r in d["by_state"]]        # noqa: E731
    assert states(d) == [(2, 9, 1440.0, 960.0)]
    for name, one in (("Aetna", aetna), ("Zeta", zeta)):
        d = ask("signs", insurer=name)
        assert [told(s) for s in d["signs"]] == [one] and states(d) == [(1, one[1], one[2], one[5])]
        rows = tables(made_of({"insurers": {"view": "signs", "insurer": name}})[1])[0]
        at = {h: n for n, h in enumerate(rows[0])}
        assert [tuple(r[at[h]] for h in ("Plan", "Services refused", "Charged", "Put right later", "Still unpaid", "Unpaid, charged", "Worth")) for r in rows[1:]] == [one]


def test_with_no_sign_it_says_so_and_what_that_means(site):  # noqa: F811
    d = ask("signs")
    assert d["words"] == AI.NO_SIGN + AI.NO_SIGN_MEANS and "signs" not in d and "by_state" not in d
    assert ask("signs", insurer="Humana")["words"] == AI.NO_SIGN + " at the plans that name fits" + AI.NO_SIGN_MEANS
    assert d["words"] in " ".join(words_of(made_of({"insurers": {"view": "signs"}}, fmt="docx")[1]))


# ======================================================================================================== the surgery center's own fees
@pytest.fixture
def center(center_site, monkeypatch):  # noqa: F811
    """Aetna allows $900.00 for a flap done on 12 people, Humana $2,100.00 on 11; two bills of Aetna's are open."""
    def more(conn) -> None:
        books = Books(conn)
        books.bills("Aetna", range(12), (FLAP, 900_00))
        books.bills("Humana", range(20, 31), (FLAP, 2100_00))
        for p in (40, 41):
            books.bill("Aetna", p, "2026-10-05", (FLAP, 0, {"balance": 3000_00}), status="open")
        books.made()
    with_store(lambda conn: [conn.execute(f"DELETE FROM {t}") for t in ("ema_lines", "ema_line_payments", "imap_center", "imap_center_payers", "imap_center_open",
                                                                       "imap_center_uses")])
    with_store(more)
    monkeypatch.setattr(api, "OWNER_PASSWORD", KEY)
    return SimpleNamespace(web=center_site)


def test_how_does_the_surgery_center_compare_with_medicares_center_fees(center):
    d, want = ask("center"), page(center, "/center")
    of = {i["insurer"]: i for i in d["insurers"]}
    fee = next(c["fee_cents"] for i in want["insurers"] for c in i["codes"]) / 100
    assert (of["Aetna"]["allowed"], of["Aetna"]["pct_of_medicares_center_fee"], of["Humana"]["pct_of_medicares_center_fee"]) == (
        12 * 900.0, AI._pct(900 / fee), AI._pct(2100 / fee))
    assert [(c["insurer"], c["code"], c["allowed_for_one_unit"], c["medicares_center_fee"]) for c in d["codes"]] == sorted(
        [("Aetna", FLAP, 900.0, fee), ("Humana", FLAP, 2100.0, fee)], key=lambda r: -abs(fee - r[2]) * (12 if r[0] == "Aetna" else 11))
    assert ask("center", code=FLAP, insurer="Humana")["codes"] == [c for c in d["codes"] if c["insurer"] == "Humana"]
    # what is open there, and why no more can be said
    open_ = d["open_on_the_centers_bills"]
    assert (open_["dollars"], open_["lines"]) == (usd(want["open"]["cents"]), want["open"]["lines"]) and open_["dollars"] == 6000.0
    assert open_["why_it_is_open"] == AI.CENTER_WHY and AI.CENTER_CANNOT in d["how_to_read"]
    assert (d["year_of_service"], d["emas_report_made_on"]) == (want["year"], want["as_of"])


def test_what_is_open_at_the_center_is_told_by_age_and_year(center):
    """Beside the two bills of October: one refused in March, one of 2025, one EMA calls void, one paid $30.00 too much, one of Humana's; and EMA's report
    is of Nov 19."""
    def more(conn) -> None:
        books = Books(conn)
        books.bills("Aetna", range(12), (FLAP, 900_00))
        for p, day, cents, status in ((40, "2026-10-05", 3000_00, "open"), (41, "2026-10-05", 3000_00, "open"), (42, "2026-03-02", 1000_00, "denied"),
                                      (43, "2025-06-02", 500_00, "denied"), (44, "2026-06-01", 700_00, "void")):
            books.bill("Aetna", p, day, (FLAP, 0, {"balance": cents}), status=status)
        books.bill("Aetna", 45, "2026-06-01", (FLAP, 900_00, {"balance": -30_00}))
        books.bills("Humana", range(60, 71), (FLAP, 2100_00))
        books.bill("Humana", 71, "2026-10-05", (FLAP, 0, {"balance": 400_00}), status="open")
        books.report("2026-11-19")
        books.made()
    with_store(lambda conn: [conn.execute(f"DELETE FROM {t}") for t in ("ema_lines", "ema_line_payments", "imap_center", "imap_center_payers", "imap_center_open",
                                                                       "imap_center_uses")])
    with_store(more)
    d = ask("center")
    open_ = d["open_on_the_centers_bills"]
    assert {k: open_[k] for k in ("dollars", "lines", "up_to_90_days", "up_to_a_year", "older")} == {
        "dollars": 7900.0, "lines": 5, "up_to_90_days": 6400.0, "up_to_a_year": 1000.0, "older": 500.0}
    assert [(y["year"], y["dollars"]) for y in open_["by_year_of_service"]] == [("2026", 7400.0), ("2025", 500.0)]
    assert [(i["insurer"], i["dollars"]) for i in open_["by_insurer_in_the_year_shown"]] == [("Aetna", 7000.0), ("Humana", 400.0)]
    assert open_["balances_below_zero"] == {"lines": 1, "dollars": -30.0} and open_["not_counted_on_void_or_repeated_bills"] == {"lines": 1, "dollars": 700.0}
    assert d["report_is_old"] == "EMA's Production report is 23 days old. Nothing billed or paid after 2026-11-19 is in these figures."
    # of one insurer: what is open there in the year shown, with EMA's own words for it
    (theirs,) = ask("center", insurer="Aetna")["open_on_the_centers_bills"]["by_insurer_in_the_year_shown"]
    assert theirs["dollars"] == 7000.0 and sum(s["dollars"] for s in theirs["what_emas_status_says"]) == 7000.0
    said_there = tables(made_of({"insurers": {"view": "center"}})[1])[-1]
    assert sum(r[said_there[0].index("Open")] for r in said_there[1:]) == 7900 and "2025" in {str(r[0]) for r in said_there[1:]}
    assert d["report_is_old"] in " ".join(words_of(made_of({"insurers": {"view": "center"}}, fmt="docx")[1]))


def test_nothing_open_is_said_only_where_ema_shows_no_balance_at_all(center):
    left, none = {"not_counted_on_void_or_repeated_bills": {"lines": 1, "dollars": 3000.0}}, {"words": AI.NONE_COUNTED_OPEN + "."}
    for name, want in {"billed_twice": none | left, "a_credit": none | {"balances_below_zero": {"lines": 1, "dollars": -45.0}},
                       "a_credit_on_a_void_claim": none | {"balances_below_zero": {"lines": 1, "dollars": -45.0}},
                       "nothing_at_all": {"words": "EMA shows nothing open on the center's bills."}}.items():
        books_of(open_books(OPEN[name]))
        assert ask("center")["open_on_the_centers_bills"] == want, name
    # of one insurer in the year shown: what is left out is not told by insurer, so it says that there can be some
    books_of(open_books(OPEN["open_in_another_year"]))
    d, theirs = ask("center")["open_on_the_centers_bills"], ask("center", insurer="Aetna")["open_on_the_centers_bills"]
    assert (d["dollars"], d["lines"]) == (500.0, 1) and d.items() >= left.items() and "words" not in d
    assert theirs == {"words": "Nothing that is counted here is open for them in the year shown. A void claim, or another bill of a service that is counted once, "
                               "is not counted."}


def test_a_year_medicare_has_no_fees_for_and_one_with_too_few_patients_say_so(center):
    def years(conn) -> None:
        books = Books(conn)
        books.bills("Aetna", range(12), (FLAP, 900_00))
        books.bills("Aetna", range(50, 62), (FLAP, 850_00), year="2025")
        books.bills("Cigna", range(70, 75), (FLAP, 980_00), year="2024")
        books.made()
    with_store(lambda conn: [conn.execute(f"DELETE FROM {t}") for t in ("ema_lines", "ema_line_payments", "imap_center", "imap_center_payers", "imap_center_open",
                                                                       "imap_center_uses")])
    with_store(years)
    now, last, few = ask("center"), ask("center", year="2025"), ask("center", year="2024")
    assert now["years_on_file"] == ["2026", "2025", "2024"] and "no_comparison" not in now and "words" not in now
    assert last["no_comparison"] == "Medicare's surgery center fees are on file for 2026 and 2027. The prices of 2025 have no comparison."
    assert [(c["allowed_for_one_unit"], c.get("pct_of_comparison")) for c in last["codes"]] == [(850.0, None)] and "furthest_from_medicares_fee" not in last
    assert few["words"] == "No insurer has enough patients at the center in this year to be shown." and not {"insurers", "codes"} & set(few)


def test_what_medicares_fee_would_bring_is_told_as_a_difference(center):
    """Medicare's center fee is $1,113.17. Aetna allowed 12 flaps at $900.00, $213.17 under it each: $2,558.04 more a year. Humana's 11 at $2,100.00 are
    $986.83 over it each: $10,855.13 less. The two were named "the year's services at it", as if they came to that at the fee."""
    fee, more, less = 1113.17, 2558.04, -10855.13
    assert (round(12 * (fee - 900), 2), round(11 * (fee - 2100), 2)) == (more, less)
    d = ask("center")
    assert {c["insurer"]: (c["medicares_center_fee"], c["more_for_the_years_services_at_it"]) for c in d["codes"]} == {"Aetna": (fee, more), "Humana": (fee, less)}
    assert {i["insurer"]: (i["more_at_medicares_fee_where_it_pays_less"], i["less_at_it_where_it_pays_more"]) for i in d["insurers"]} == {
        "Aetna": (more, 0.0), "Humana": (0.0, less)}
    assert d["furthest_from_medicares_fee"] == {
        "insurers_compared": 2, "under": {"insurer": "Aetna", "pct_of_medicares_center_fee": 81, "on_operations": 12, "more_at_medicares_fee": more},
        "over": {"insurer": "Humana", "pct_of_medicares_center_fee": 189, "on_operations": 11}}
    assert "at_it" not in " ".join(k for c in d["codes"] for k in c if not k.startswith("more_for")) and AI.CENTER_BRINGS in d["how_to_read"]
    assert "never what the services come to" in d["how_to_read"] and "below zero" in d["how_to_read"].lower()
    # a file has the page's plus and minus, and heads that say it is a difference
    of = {"docx": lambda data: [[[c.text for c in r.cells] for r in t.rows] for t in Document(io.BytesIO(data)).tables],
          "csv": lambda data: [list(csv.reader(io.StringIO(part))) for part in data.decode("utf-8-sig").split("\r\n\r\n")]}
    for fmt, read_in in of.items():
        insurers, codes, _open = read_in(made_of({"insurers": {"view": "center"}}, fmt=fmt)[1])
        rows = {r[0]: dict(zip(insurers[0], r)) for r in insurers[1:]}
        assert [(rows[i]["More at Medicare's fee, where it pays less"], rows[i]["Less there, where it pays more"]) for i in ("Aetna", "Humana")] == [
            ("+$2,558.04", "$0.00"), ("$0.00", "-$10,855.13")], fmt
        rows = {r[0]: dict(zip(codes[0], r)) for r in codes[1:]}
        assert [rows[i]["More the year would bring at Medicare's fee"] for i in ("Aetna", "Humana")] == ["+$2,558.04", "-$10,855.13"], fmt
    said_there = " ".join(words_of(made_of({"insurers": {"view": "center"}}, fmt="docx")[1]))
    assert f"{AI.CENTER_BRINGS} Below zero it would bring less." in said_there


def books_of(more) -> None:
    """The center's books as `more` fills them, and nothing of the fixture's."""
    def fill(conn) -> None:
        for t in ("ema_lines", "ema_line_payments", "ema_patient_side", "imap_center", "imap_center_payers", "imap_center_open", "imap_center_uses"):
            conn.execute(f"DELETE FROM {t}")
        books = Books(conn)
        more(books)
        books.made()
    with_store(fill)


def test_who_pays_the_center_least_is_told_over_all_the_codes_its_percent_is_of(center):
    """Aetna allowed 20 flaps at $700.00 and 8 of another code at $1,700.00: 86% of Medicare's fees for the 28, which is $4,513.96 more. The dollars beside
    the 86% were of the flaps alone."""
    books_of(lambda b: (b.bills("Aetna", range(20), (FLAP, 700_00)), b.bills("Aetna", range(20, 28), ("20680", 1700_00))))
    d, want = ask("center"), page(center, "/center")["lead"]["under"]
    assert d["furthest_from_medicares_fee"] == {"insurers_compared": 1, "under": {
        "insurer": "Aetna", "pct_of_medicares_center_fee": 86, "on_operations": 28, "more_at_medicares_fee": 4513.96, "of_it_more_where_it_pays_less": 8263.40,
        "of_it_less_where_it_pays_more": -3749.44}}
    assert usd(want["below_cents"] + want["above_cents"]) == 4513.96 and round(8263.40 - 3749.44, 2) == 4513.96


def test_what_it_says_of_no_insurer_is_true_of_the_small_ones_too(center):
    """The page's first box and Ask in the same words (tests/center_view_check.js has the page's), for each way there is none to name."""
    small = [{"insurers": "Small commercial insurers", "how_many": 2, "pct_of_medicares_center_fee": 63}]
    no_one, over = AI.NO_CENTER_UNDER + ".", {"insurer": "Aetna", "pct_of_medicares_center_fee": 135, "on_operations": 12}
    for name, want in {
            "small_ones_under": {"words": no_one, "insurers_compared": 1, "over": over, "small_insurers_together_under_it": small},
            "small_ones_over": {"words": no_one, "insurers_compared": 1, "over": over},
            "at_the_fee": {"words": no_one, "insurers_compared": 1}, "at_the_fee_but_for_a_rounding": {"words": no_one, "insurers_compared": 1},
            "nobody_to_negotiate_with": {"words": AI.NO_CENTER_LEAD + "."},
            "only_small_ones": {"words": AI.NO_CENTER_NAMED_LEAD + ".", "small_insurers_together_under_it": small},
            "a_mixed_row": {"words": AI.NO_CENTER_LEAD + "."}, "nobody_compared": {"words": AI.NO_CENTER_COMPARED + "."}}.items():
        books_of(lead_books(LEADS[name]))
        assert ask("center")["furthest_from_medicares_fee"] == want, name


def test_a_center_price_nobody_saw_in_full_is_said_as_the_page_says_it(center):
    """The repair stood beside a flap each time and was allowed Medicare's full fee: nothing says it was cut."""
    said = "Paid only beside a larger procedure of the day, so its full price is not known."
    books_of(lambda b: b.bills("Aetna", range(12), (FLAP, 900_00), ("12032", 206_94)))
    (repair,) = ask("center", code="12032")["codes"]
    assert repair["no_one_price"] == {"why": said} and repair["allowed"] == 2483.28 and "pct_of_comparison" not in repair
    _insurers, codes = tables(made_of({"insurers": {"view": "center"}})[1])
    assert [r[codes[0].index("Read on")] for r in codes[1:] if str(r[1]) == "12032"] == [said]


def test_a_figure_the_pages_draw_with_a_plus_has_it_in_a_file(site):  # noqa: F811
    """What a plan would pay more, and what a moved price is worth: the page writes +$2,625, and a file had $2,624.76. In a workbook the cell is still a number.
    What a payment was short of a contract has none on the page either, nor has a price."""
    def rows(**block) -> list[dict]:
        """The rows of the file's first table, each cell with how the workbook shows it."""
        ws = openpyxl.load_workbook(io.BytesIO(made_of({"insurers": block})[1])).worksheets[0]
        return [{h.value: (c.value, c.number_format) for h, c in zip(ws[1], r)} for r in ws.iter_rows(min_row=2)]
    plus, plain, gain = api_chat.SIGNED_CENTS, api_chat.DOLLARS_CENTS, "More a year at Medicare's fee"
    assert plus == '+"$"#,##0.00;-"$"#,##0.00;"$"#,##0.00' and plain == '"$"#,##0.00' and api_chat.SIGNED == '+"$"#,##0;-"$"#,##0;"$"#,##0'
    (maple,) = [r for r in rows(view="list", insurer=MAPLE)]
    assert maple[gain] == (2624.76, plus) and [h for h, (_value, form) in maple.items() if form == plus] == [gain]
    want = [(usd(r["gain_cents"]), plus if r["gain_cents"] > 0 else plain) for r in page(site, "/plan", plan=MAPLE_ID)["rows"] if r["gain_cents"]]
    assert (-131.67, plain) in want and len(want) > 4
    for view in ("plan", "prices"):
        assert sorted(r[gain] for r in rows(view=view, insurer=MAPLE) if r[gain][0]) == sorted(want), view
    (cut,), (raised,) = ([r for r in rows(view="moves") if r["What"][0] == what] for what in ("Cut", "Raised"))
    assert (raised["A year"], cut["A year"], raised["Price since"]) == ((175, plus), (-176, plain), (100, plain))
    words = [c.text for t in Document(io.BytesIO(made_of({"insurers": {"view": "list"}}, fmt="docx")[1])).tables for r in t.rows for c in r.cells]
    assert "+$2,624.76" in words and not [w for w in words if w.startswith("'")]


def test_what_was_short_of_a_contract_has_no_plus(agreed):
    rows = [[c.text for c in r.cells] for t in Document(io.BytesIO(made_of({"insurers": {"view": "list", "insurer": MAPLE, "against": "contract"}}, fmt="docx")[1])).tables
            for r in t.rows]
    assert dict(zip(rows[0], rows[1]))["Short of your contract"] == "$861.60"


def test_only_dollars_with_a_plus_are_a_figure_with_a_sign():
    """An amount keeps its plus and stays a number; what a spreadsheet would run, or a number with a plus that is no amount, stays text as before."""
    for text, value in (("+$1,234.50", 1234.5), ("+$3", 3.0), ("-$3", -3.0), ("$3", 3.0)):
        assert api_chat._cell(text) == text and api_chat._num(text) == value
    for text in ("+1", "+12", "+$1+2", "+$A1", "+", "+$", "+=1", "=+$1", "+$1,2x", "@$1"):
        assert api_chat._cell(text) == "'" + text and api_chat._num(api_chat._cell(text)) == "'" + text, text


def test_asked_for_one_insurer_only_its_open_bills_are_told(center):
    """Aetna's two bills are open, $6,000.00, and none of Humana's."""
    d = ask("center", insurer="Aetna")["open_on_the_centers_bills"]
    assert [(i["insurer"], i["dollars"], i["lines"]) for i in d["by_insurer_in_the_year_shown"]] == [("Aetna", 6000.0, 2)] and "dollars" not in d
    none = ask("center", insurer="Humana")["open_on_the_centers_bills"]
    assert list(none) == ["words"] and none["words"].startswith(f"{AI.NONE_COUNTED_OPEN} for them in the year shown.")
    said_there = made_of({"insurers": {"view": "center", "insurer": "Humana"}}, fmt="docx")[1]
    assert not [c for t in Document(io.BytesIO(said_there)).tables for r in t.rows for c in r.cells if "6,000" in c.text]


def test_only_an_old_report_of_emas_is_said_to_be_old(center):
    """EMA's report is of the day itself; then the newest is of September 1, 102 days before December 12; then nobody knows its day."""
    def newest(day: str | None) -> dict:
        with_store(lambda conn: conn.execute("UPDATE ema_report_files SET as_of = ? WHERE report = 'production'", (day,)))
        got = page(center, "/center")
        assert ("report_is_old" in ask("center")) == got["old"]
        return got
    assert not newest(world.TODAY)["old"] and newest("2026-09-01")["days_old"] == 102
    says = "EMA's Production report is 102 days old. Nothing billed or paid after 2026-09-01 is in these figures."
    assert ask("center")["report_is_old"] == says and says in " ".join(words_of(made_of({"insurers": {"view": "center"}}, fmt="docx")[1]))
    newest(None)
    assert ask("center")["report_is_old"] == "The day of EMA's newest Production report is not known, so these figures may be old."


def test_the_center_in_a_document(center):
    insurers, codes, open_ = tables(made_of({"insurers": {"view": "center"}})[1])
    assert {r[0] for r in insurers[1:]} == {"Aetna", "Humana"} and {(r[0], str(r[1]), r[5]) for r in codes[1:]} == {("Aetna", FLAP, 900), ("Humana", FLAP, 2100)}
    assert sum(r[open_[0].index("Open")] for r in open_[1:]) == 6000
    assert AI.CENTER_WHY in " ".join(words_of(made_of({"insurers": {"view": "center"}}, fmt="docx")[1]))


def test_the_centers_answers_with_nothing_there(site, center):  # noqa: F811
    assert "The insurers it names: " in refused(view="center", insurer="Nobody Mutual") and "never names one with fewer than 11 patients" in refused(
        view="center", insurer="Nobody Mutual")
    assert refused(view="center", year="2019").startswith("No bill of the surgery center is on file for services of that year. The years on file: 2026")
    assert ask("center", code="99213")["words"] == "No insurer named here has paid the center for 99213 in 2026."


def test_before_emas_report_was_read_it_says_why(site):  # noqa: F811
    d = ask("center")
    assert d["words"] == "EMA's Production report has not been read yet. The surgery center's bills are in it." and "insurers" not in d
    assert d["words"] in " ".join(words_of(made_of({"insurers": {"view": "center"}}, fmt="docx")[1]))


# ============================================================================================================================ the names
def test_a_plan_goes_by_the_practices_own_name(site):  # noqa: F811
    """The pages show it first, so Ask does; a person may type either."""
    before = ask("plan", insurer=MAPLE)
    with_store(lambda conn: insurer_names.save(conn, MAPLE_ID, "The big one", "oda"))
    d, name = ask("plan", insurer="the big one"), next(p["name"] for i in page(site)["insurers"] for p in i["plans"] if p["plan_id"] == MAPLE_ID)
    assert name.startswith("The big one") and d["plan"] == name and d["prices"] == before["prices"] and ask("plan", insurer=MAPLE)["plan"] == name
    assert name in {r["plan"] for r in ask("list")["plans"]} and MAPLE not in {r["plan"] for r in ask("list")["plans"]} and name in ask("moves")["raises"][0]["plans"]
    assert ask("plan", insurer="Aetna Maple")["plan"] == name           # (by a part of the app's name, which its own no longer shows)
    # a name of the practice's own that is a word in many plans' names is this plan's alone
    with_store(lambda conn: insurer_names.save(conn, MAPLE_ID, "PPO", "oda"))
    assert ask("plan", insurer="PPO")["prices"] == before["prices"]


def found(typed: str) -> set[str]:
    """The plans a typed name fits."""
    return with_store(lambda conn: (lambda n: {n.label[i] for i in n.matching(typed)})(AI._Names(conn)))


def name_it(name: str) -> str:
    """Gives MAPLE a name of the practice's own, and says how the pages then show it."""
    with_store(lambda conn: insurer_names.save(conn, MAPLE_ID, name, "oda"))
    return f"{name} (Aetna commercial PPO)"


def sheet(insurer: str) -> tuple[dict, list[str]]:
    out, data = made_of({"insurers": {"view": "sheet", "insurer": insurer}}, fmt="docx")
    return out, words_of(data)


def test_an_insurers_name_is_that_insurers_whatever_a_plan_is_called(agreed):
    """The guide says to read a plan's name off the patient's insurance card, and a card can say Humana where Aetna pays. Asked about Humana, Ask then
    answered with Aetna's plan alone, and the paper to hand to Humana held the prices agreed with Aetna."""
    humana, advantage = {"Humana commercial PPO", "Humana Medicare Advantage"}, {"Humana Medicare Advantage"}
    calls = {"list": {}, "contracts": {}, "moves": {}, "code": {"code": "99213"}}
    before, paper = {view: ask(view, insurer="Humana", **more) for view, more in calls.items()}, sheet("Humana")[1]
    assert {r["plan"] for r in before["list"]["plans"]} == humana and [c["contract"] for c in before["contracts"]["contracts"]] == [HUMANA]
    label = name_it("Humana")
    also = {"also_called_so": f"You call another insurer's plan by that name too: {label}. It is not in these figures. Ask for it by that whole name."}
    for view, d in before.items():
        assert "also_called_so" not in d and ask(view, insurer="Humana", **calls[view]) == d | also, view
    # the paper is Humana's, as it was; that a plan is called so is told to who asked, and never printed on it. A paper of our own says it
    out, now = sheet("Humana")
    assert now == paper and "What Humana pays us" in paper and "Aetna" not in " ".join(paper) and out["insurers"][0]["also_called_so"] == also["also_called_so"]
    assert also["also_called_so"] in words_of(made_of({"insurers": {"view": "list", "insurer": "Humana"}}, fmt="docx")[1])
    # however the insurer is written, and with the kind of plan beside it
    for typed, want, so in (("humana", humana, True), ("Humana's plans", humana, True), ("HUMANA INC", humana, True), ("Humana PPO", humana - advantage, True),
                            ("Humana Medicare Advantage", advantage, False), ("Humana MA", advantage, False)):
        assert found(typed) == want and ("also_called_so" in ask("list", insurer=typed)) == so, typed
    # the plan itself goes by its whole name, by the app's, and by a word of its own
    for typed in (label, MAPLE, "Maple", "Aetna Maple"):
        assert found(typed) == {label} and "also_called_so" not in ask("list", insurer=typed), typed
    # the same where the practice's name is the short one everybody uses, or says the kind of plan too
    for name, typed, want in (("UHC", "UHC", "UnitedHealth commercial PPO"), ("Humana PPO", "Humana PPO", "Humana commercial PPO"),
                              ("Humana PPO", "the humana ppo plan", "Humana commercial PPO")):
        label = name_it(name)
        assert found(typed) == {want} and label in ask("list", insurer=typed)["also_called_so"], (name, typed)
    with_store(lambda conn: insurer_names.save(conn, world.plan_id("uhc"), "Humana by United", "oda"))
    assert found("Humana") == humana and ask("list", insurer="Humana")["also_called_so"] == (
        f"You call plans of other insurers by that name too: {label}; Humana by United (UnitedHealth commercial PPO). They are not in these figures. Ask for one by its "
        "whole name.")


def test_a_plans_own_name_that_says_more_than_an_insurers_is_that_plans(site):  # noqa: F811
    """Humana House is what the practice calls MAPLE, and no plan of Humana's goes by it. A paper by that name could be handed to Humana all the same, so
    the plan's whole name is asked for first."""
    label = name_it("Humana House")
    for typed in ("Humana House", "humana house", "the Humana House plan"):
        assert found(typed) == {label}, typed
        out, err = api_chat.run_tool("make_document", {"format": "docx", "title": "T", "blocks": [{"insurers": {"view": "sheet", "insurer": typed}}]},
                                     {"files": [], "blind": None})
        assert err and out["error"] == f"That is your own name for a plan of Aetna's: {label}. Its sheet has the prices Aetna pays. Ask again with that whole name.", typed
    assert found("Humana") == {"Humana commercial PPO", "Humana Medicare Advantage"}
    for typed in (label, MAPLE, "House"):
        paper = " ".join(sheet(typed)[1])
        assert "What Aetna commercial PPO pays us" in paper and "Humana" not in paper, typed
    # a name that is no insurer's here is the plan's: nobody on file is called Kaiser, and Medicare Advantage is a kind of plan
    for name in ("Kaiser", "Medicare Advantage"):
        assert found(name) != {f"{name} (Aetna commercial PPO)"}
        assert name_it(name) and found(name) == {f"{name} (Aetna commercial PPO)"}, name


def test_the_other_pages_words_are_theirs():
    """A sentence Ask repeats is that page's own, so that the two never explain a figure two ways."""
    for name, sentences in AI.OTHER_WORDS.items():
        script = (STATIC / name).read_text(encoding="utf-8").replace("\\'", "'")
        for words in sentences:
            assert words in script, (name, words)
    states = re.search(r"const SG_MEANS = .*?\n\S*\}\)?;", (STATIC / "insurer_signs.js").read_text(encoding="utf-8"), re.S).group(0).replace("\\'", "'")
    for state, words in {**AI._sign_states({"lately": "2026-10"}, False), **{f"{k}, in part": w for k, w in AI._sign_states({"lately": "2026-10"}, True).items()}}.items():
        for piece in re.split(r"Oct 2026|\b\d+\b", words):
            assert piece.strip() in states, (state, piece)
    assert len(re.findall("Worth a call|and has not paid|Ask when you have|Something since", states)) == 7 == len(
        {w for part in (False, True) for w in AI._sign_states({"lately": "2026-10"}, part).values()})
    assert re.search(r"settled: \(\) => '(.+)',\n", states)[1] == AI._sign_states({"lately": "2026-10"}, False)["settled"]


# ================================================================================================================ what is never told
def test_no_id_and_nothing_written_beside_a_contract_reaches_the_model(site):  # noqa: F811
    """Every new answer, for every plan and code, and its document: no id of a plan, a price list, an insurer or a contract, no key of a line, no provider
    number, no name of a file, no note."""
    def add(conn) -> None:
        agree(conn, AETNA, "maple", "2026-01-01", "2027-02-28", fees="99213,80\n99214,110\n", note="Asked Marigold about it")
        agree(conn, "Maple's own", "maple", "2026-01-01", fees="99214,120\n", scope="plan", note="Asked Marigold about it")
        conn.execute("UPDATE contract_schedules SET source = 'marigold fees.csv'")
    with_store(add)
    ids = with_store(lambda conn: {str(r[0]) for sql in (
        "SELECT plan_id FROM imap_plans", "SELECT list_id FROM imap_plans", "SELECT insurer_id FROM imap_plans", "SELECT contract_id FROM contract_schedules",
        "SELECT line_key FROM imap_lines", "SELECT npi FROM imap_lines", "SELECT sign_id FROM imap_signs") for r in conn.execute(sql) if r[0]})
    assert len(ids) > 600 and with_store(lambda conn: conn.execute("SELECT COUNT(*) FROM contract_schedules WHERE note LIKE '%Marigold%'").fetchone()[0]) == 2
    plans = with_store(lambda conn: [r[0] for r in conn.execute("SELECT name FROM imap_plans")])
    blocks = [{"view": v} for v in ("contracts", "moves", "signs")] + [{"view": v, "insurer": p} for v in ("contracts", "moves", "signs") for p in plans] + [
        {"view": v, "insurer": p, "against": "contract"} for v in ("list", "plan", "prices") for p in plans] + [
        {"view": "contracts", "code": c} for c in ("99213", "99214", "17311")]
    for block in blocks:
        said_there = json.dumps(ask(**block))
        assert "arigold" not in said_there and not [i for i in ids if len(i) > 5 and i in said_there], block
    for block in ({"view": "contracts"}, {"view": "moves"}, {"view": "signs"}, {"view": "prices", "against": "contract"}):
        said_there = " ".join(words_of(made_of({"insurers": block}, fmt="docx")[1]))
        assert "arigold" not in said_there and not [i for i in ids if len(i) > 5 and i in said_there], block


# ============================================================================================================================ the sizes
def test_the_answers_stay_short_on_a_large_map(bare):  # noqa: F811
    """A contract with 900 codes for 60 plans that paid under it, 700 prices that moved, 300 signs and a center paid by 60 insurers for 40 codes: every
    answer is short enough for the model, and counts what it leaves out."""
    def large(conn) -> None:
        m = Map(conn)
        plans = [m.plan(f"Aetna commercial PPO (INVENTED GROUP {n:02d})", patients=30 + n) for n in range(60)]
        codes, cell = [f"{11000 + 7 * c}" for c in range(900)], 0
        for n, plan in enumerate(plans):
            for code in codes[15 * n: 15 * n + 15]:
                cell = m.cell(plan, code, allowed=100000 + n, medicare_years='{"2025": 9900, "2026": 10000}')
                conn.executemany("INSERT INTO imap_lines (cell_id, year, per_cents, line_key, priced, day, units, charge_cents) VALUES (?, '2026', 7000, ?, 1, ?, 1, 50000)",
                                 [(cell, f"k{cell}-{k}", f"2026-0{k}-03") for k in range(1, 6)])
                if cell % 9 < 7:
                    m.put("imap_moves", cell_id=cell, month="2026-06", inside=1, day="2026-06-02", before_cents=9000 if cell % 2 else 7000, now_cents=8000,
                          lines_before=9, lines_now=11, year_cents=-1000 * cell if cell % 2 else 1000 * cell)
        people = [f"{n:03d}" for n in range(300)]
        for n, who in enumerate(people):
            m.put("imap_signs", sign_id=who, plan_id=plans[n % 60], who=who, kind="refused", state=("now", "some", "untold", "settled")[n % 4], lines=3, charge_cents=48000,
                  claims=3, answered=0, unpaid_cents=48000, worth_lines=3, worth_cents=21600, worth_own=3, first_month="2026-03", last_month="2026-09", before_n=0,
                  between_n=0, since_n=0, few_patients=0, detail=json.dumps({"reasons": {"B7": 3}, "codes": {"99213": 3}}))
        for n in range(60):
            m.put("imap_center_payers", year="2026", payer_id=f"p{n:02d}", name=f"Insurer {n:02d}", kind="commercial", negotiable="yes", fold="", folded=0, patients=12 + n,
                  operations=20, compared_operations=20)
            m.put("imap_center_open", year="2026", payer_id=f"p{n:02d}", status="open", lines=2, cents=5000, new_cents=5000, year_cents=0, old_cents=0, few_patients=0)
            for code in codes[:40]:
                m.put("imap_center", year="2026", payer_id=f"p{n:02d}", code=code, lines=5, units=5, operations=5, charge_cents=900000, allowed_cents=300000,
                      price_cents=60000 + n, price_from="plan", price_lines=5, price_share=1.0, amounts=None, fee_cents=70000, no_fee=None, next_cents=71000,
                      against_cents=70000, at_charge=0, gain_cents=50000, few_patients=0)
        fees = "".join(f"{code},90\n" for code in codes)
        target = {"insurer_id": m.of[plans[0]]["insurer_id"], "lob": "commercial"}
        for k in range(30):
            about = {"kind": "fees", "name": f"Contract {k:02d}", "starts": "2026-01-01", "ends": "", "target": target, "pct": None, "medicare_year": "", "pa_np_pct": 85,
                     "except": [], "note": ""}
            got = contracts.save(conn, about, contracts.read_fees(None, "Code,Fee\n" + fees, "fees.csv", about), "oda")
            if not k:
                contracts.confirm(conn, got["contract_id"], "oda")
    with_store(large)
    for call in ({"view": "contracts"}, {"view": "contracts", "insurer": "Aetna"}, {"view": "contracts", "code": "11000"}, {"view": "list", "against": "contract"},
                 {"view": "plan", "insurer": "INVENTED GROUP 07", "against": "contract"}, {"view": "prices", "against": "contract"}, {"view": "moves"},
                 {"view": "moves", "insurer": "Aetna"}, {"view": "signs"}, {"view": "center"}, {"view": "center", "code": "11000"}):
        d = ask(**call)
        assert len(json.dumps(d)) < 40_000, (call, len(json.dumps(d)))
    d = ask("moves")
    assert len(d["cuts"]) + d["cuts_left_out"]["prices"] + len(d["raises"]) + d["raises_left_out"]["prices"] == 700 == d["cuts_in_all"]["prices"] + d["raises_in_all"]["prices"]
    d = ask("contracts")
    assert len(d["contracts"]) == AI.MOST_CONTRACTS and d["contracts_left_out"]["contracts"] == 30 - AI.MOST_CONTRACTS and d["on_file"] == {"in_use": 1, "drafts": 29}


# ================================================================================================================ what the guide says of these pages
def in_the_guide(title: str) -> str:
    """The part of docs/OPERATIONS.md under a heading of the third level."""
    guide = (STATIC.parents[1] / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    assert guide.count(f"\n### {title}\n") == 1
    return guide.split(f"\n### {title}\n")[1].split("\n### ")[0]


def from_the_pages(pattern: str) -> dict[str, str]:
    """What the page scripts say in the places `pattern` finds (its two groups: which one, and the words): the words, or the constant that holds them."""
    out = {}
    for script in sorted(STATIC.glob("*.js")):
        js = script.read_text(encoding="utf-8")
        for which, word in re.findall(pattern, js):
            out[which] = word.strip("'") if word.startswith("'") else re.search(rf"const {word} = '([^']+)'", js)[1]
    return out


def test_the_guide_says_what_a_change_of_a_price_is_and_what_is_none():
    """The numbers the finder goes by (insurer_moves), in the guide's words."""
    part = in_the_guide("Price changes and new plans, on the Insurers tab").split("**What counts as a change.**")[1].split("**When a price went down:**")[0]
    part = " ".join(part.split())
    near, half = ([n for n in range(100) if rule(n, 100)] for rule in (insurer_moves.near_half, insurer_moves.about_half))
    for words in (f"At least {insurer_moves.SIDE_LINES} payments at full price on each side of a day, at least {insurer_moves.SIDE_SHARE:.0%} of each side at one",
                  f"the two amounts more than {im.SAME_PRICE:.0%} apart, and no more than one payment in {insurer_moves.WRONG_SIDE} on the wrong side",
                  f"Under {im.PRICE_LINES} payments since, the row asks",
                  f"one is half of the other ({near[0]} to {near[-1]}%), or about half ({half[0]} to {half[-1]}%) on payments that are mostly for a procedure done beside",
                  f"Only where {insurer_moves.FACE_LINES} or {insurer_moves.SIDE_LINES - 1} payments on a side are at one full price"):
        assert words in part, words


def test_the_guide_calls_the_pages_of_insurers_by_the_words_of_their_buttons():
    """It called one "Price changes", which is what that page is headed. Its button says "Price changes and new plans". Every button over the list is in
    the guide's own list, by the button's words, and has a part of the guide."""
    buttons = sorted(from_the_pages(r"IM_MORE\.push\(\{act: '(\w+)', words: (\w+|'[^']+')\}\)").values())
    assert len(buttons) == 5
    listed = in_the_guide("The Insurers tab").split("**What to do with it.**")[0]
    assert sorted(re.findall(r"^- \*\*(.+?)\*\*: ", listed, re.M)) == buttons
    heads = [h.lower() for h in re.findall(r"^### (.+)$", (STATIC.parents[1] / "docs" / "OPERATIONS.md").read_text(encoding="utf-8"), re.M)]
    assert [b for b in buttons if not any(b.lower() in h for h in heads)] == []


def test_the_guide_says_what_ask_can_answer_of_these_pages():
    """It said that no contract is on file, named none of the four new answers, and gave two pages the names they had before."""
    said = " ".join(in_the_guide("Ask: questions about the data").split())
    names = dict(re.findall(r"(\w+): '([^']+)'", (STATIC / "shell.js").read_text(encoding="utf-8").split("const NAMES = {")[1].split("};")[0]))
    assert names["rates"] in said and names["payers"] in said
    assert not re.search(r"Rates tab|Payers & |Payers and rates|is not on file", said)
    pages = {view: name for view, name in from_the_pages(r"IM_VIEWS\.(\w+) = \{.+? name: \(\) => (\w+|'[^']+')").items() if view in AI.TAKES}
    assert set(pages) == {"contracts", "moves", "signs", "center"}
    assert [name for name in pages.values() if f"- {name}, a page of Insurers: " not in said] == []


def test_the_guide_names_every_reason_and_state_the_page_on_clinicians_tells():
    """A code the page gives is in the guide's table, with what to ask; so are the codes that a plan's own rule goes by."""
    part = in_the_guide("Clinicians not set up with a plan, on the Insurers tab")
    table = "".join(line.split("|")[1] for line in part.splitlines() if line.startswith("| "))
    assert sorted(re.findall(r"\b[A-Z]?\d+\b", " ".join(re.findall(r"\(([^()]*\d[^()]*)\)", table)))) == sorted(insurer_signs.SAYS)
    assert all(f"({code})" in part for code in insurer_signs.PRACTICE)
    assert sorted(re.search(r"type of clinician \(([^)]+)\)", " ".join(part.split()))[1].split(", ")) == sorted(insurer_signs.RULE)
    assert re.findall(r"^- \*\*(.+?)\.\*\*", part, re.M) == [insurer_signs.STATES[k] for k in ("now", "some", "untold", "settled")]
    built = (STATIC.parents[1] / "ARCHITECTURE.md").read_text(encoding="utf-8").split("### Clinicians a plan may not have set up")[1].split("\n### ")[0]
    listed = re.search(r"\(`REASONS`, `REMARKS`: ([^)]+)\)", built)[1].split(", ")
    assert listed == [*insurer_signs.REASONS, *listed[len(insurer_signs.REASONS):]] and sorted(listed) == sorted(insurer_signs.SAYS)
