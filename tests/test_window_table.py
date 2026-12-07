"""
The windows codes.py gives against the researched table of payers' windows (plan step 3c, hole 4b; development only).

The weekly self-audit dates its lines with codes.py's windows, as detection dates its items: a window that is too short
drops the same money from both, and nothing in the product would show it. This test reads the researched table
(plans/tools/a17/payer_windows.json: each payer's filing, appeal and corrected-claim windows with the source and its words)
and, for every verified row with a number that it can map to codes.filing_rule, codes.appeal_rule or codes.corrected_rule,
checks that codes.py's window is at least as long as the researched one, counted from the same day (the last day the
product uses: its window or the payer's own limit, whichever is later). A row where codes.py is shorter is listed in
KNOWN_DIFFERENCES with its reason, or the test fails; a listed row that now agrees fails too, so the list only shrinks.
Sorting out the listed rows is a person's work (some depend on the participation agreement, which only the owner's
contracts answer). No patient data: payer names, windows and sources only.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import codes  # noqa: E402

TABLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plans", "tools", "a17", "payer_windows.json")
FUNCS = {"filing_rule": codes.filing_rule, "appeal_rule": codes.appeal_rule, "corrected_rule": codes.corrected_rule}
# the days a window is counted from: after the Kentucky statute's effective date (April 14, 2026: a window that applies
# from a day is compared on the day it applies), the end of a month, and a year whose window crosses February 29
STARTS = ("2026-06-15", "2026-08-31", "2027-03-15")
KY_PLAN = {"plan": "KENTUCKY MEDICAID"}
# what codes.py needs to tell the row's plan or route from the group's others (the facts the product passes for an item:
# codes.rule_facts, the remarks, the signal)
ROW_FACTS: dict[str, dict] = {
    "anthem_fep.reconsideration": {"plan": "FEDERAL EMPLOYEE PROGRAM"},
    "anthem_caid_in.first_filing": {"plan": "INDIANA MEDICAID"},
    "anthem_caid.first_filing": KY_PLAN, "anthem_caid.payment_appeal": KY_PLAN,
    "humana_caid.first_filing": KY_PLAN, "humana_caid.corrected_claim": KY_PLAN, "humana_caid.appeal": KY_PLAN,
    "wellcare_caid.first_filing": KY_PLAN, "wellcare_caid.appeal": KY_PLAN,
}
for _mac in ("medicare_ky", "medicare_in", "railroad"):
    ROW_FACTS[f"{_mac}.corrected_unprocessable"] = {"rarcs": "MA130"}      # a claim returned as unprocessable
    ROW_FACTS[f"{_mac}.reopening"] = {"signal": "DENIED_CODING"}            # a clerical error, fixed by a reopening
# rows where codes.py's window is shorter than the researched one, frozen on Dec 7, 2026 with the reason. Sorting them out
# is a to-do (a person, and the owner where the participation agreement decides): fix codes.py or the table, then take the
# row out of this list (the test fails while a listed row agrees)
KNOWN_DIFFERENCES: dict[str, str] = {
    "aetna.reconsideration_ky_in_fully_insured": (
        "Aetna's fully insured plans allow two years for a claim-payment dispute in Kentucky and Indiana; codes.py gives "
        "every Aetna plan 180 days, since a remittance does not say whether the member's plan is fully insured"),
    "wellcare_caid.appeal": (
        "WellCare of Kentucky allows 24 months from the remittance for a claim-payment appeal; codes.py gives the Kentucky "
        "statute's 120 days from receipt (KRS 205.534), the floor every Kentucky Medicaid plan must allow"),
}


def _research_end(row: dict, start: str) -> str:
    d = date.fromisoformat(start) + timedelta(days=int(row.get("receipt_days") or 0))
    if row.get("months"):
        return codes.add_months(d, int(row["months"])).isoformat()
    return (d + timedelta(days=int(row["days"]))).isoformat()


def _product_end(rule: dict, start: str) -> str | None:
    ends = [x for x in (codes.window_end(start, rule), codes.legal_deadline(start, rule)) if x]
    return max(ends) if ends else None


def _compared_rows() -> list[dict]:
    with open(TABLE, encoding="utf-8") as fh:
        table = json.load(fh)
    return [r for r in table["rows"] if r.get("verified") and (r.get("product") or {}).get("rule") in FUNCS
            and (r.get("days") or r.get("months"))]


def _shorter() -> dict[str, list]:
    """{row id: [(group, kind, start, codes.py's last day, the researched last day)]} where codes.py's is earlier."""
    out: dict[str, list] = {}
    for r in _compared_rows():
        fn = FUNCS[r["product"]["rule"]]
        for grp in r["groups"]:
            for kind in r["kinds"]:
                rule = fn(grp, kind, **ROW_FACTS.get(r["id"], {}))
                for start in STARTS:
                    mine = _product_end(rule, start) if rule else None
                    theirs = _research_end(r, start)
                    if not mine or mine < theirs:
                        out.setdefault(r["id"], []).append((grp, kind, start, mine, theirs))
    return out


def test_the_table_is_read_and_most_of_its_verified_rows_are_compared():
    rows = _compared_rows()
    assert len(rows) >= 50, len(rows)
    ids = {r["id"] for r in rows}
    assert set(ROW_FACTS) <= ids and set(KNOWN_DIFFERENCES) <= ids, (set(ROW_FACTS) - ids, set(KNOWN_DIFFERENCES) - ids)


def test_codes_py_never_gives_a_shorter_window_than_the_researched_table_but_the_known_differences():
    short = _shorter()
    new = {k: v for k, v in short.items() if k not in KNOWN_DIFFERENCES}
    assert not new, ("codes.py's window is shorter than the researched one: fix codes.py, or list the row in KNOWN_DIFFERENCES "
                     f"with its reason: {new}")


def test_a_known_difference_that_now_agrees_leaves_the_list():
    short = _shorter()
    agree = sorted(k for k in KNOWN_DIFFERENCES if k not in short)
    assert not agree, f"these rows agree now: take them out of KNOWN_DIFFERENCES (the list only shrinks): {agree}"
    for k, why in KNOWN_DIFFERENCES.items():
        assert why and "—" not in why, k
