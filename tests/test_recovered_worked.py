"""
The owner, 29 Nov 2026: "RemitWatch hasn't saved us any money because nothing has been worked on the platform yet."

What RemitWatch claims as its own (the scoreboard's Recovered, the Results headline, the return on cost, Today's Recovered
and the weekly email) is the money paid after a person's work in RemitWatch on the item, inside the payer's answer time
(results' bucket a). Money paid after RemitWatch flagged an item with nobody working it in RemitWatch (money the practice's
own systems had missed, bucket b, and everything else, bucket c) stays visible as what came back after the flag, never as
RemitWatch's. Before this, every one of those figures added the three together, and the Results page's estimate of what
"may have come back anyway" credited RemitWatch with most of the rest.

Every patient, claim, check, payer and amount is invented (the builders of tests/test_results.py).
"""
from __future__ import annotations

import os
import re

from remitwatch import results
from tests.test_results import TODAY, _env, dash, denial, fax, paid, run  # noqa: F401  (_env: the practice in US Eastern time)
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static")


def _costs(store):
    return results.save_settings({"costs": {"hosting_month": 40, "fax_page": 0.10, "ai_call": 0.50, "other_month": 10}}, who="o",
                                 base_version="", conn=store.conn)


def test_money_paid_after_the_flag_with_nobody_working_it_in_remitwatch_is_not_recovered(store):
    denial(store, 1)
    paid(store, 1, on="2026-04-20")
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"], m["c_cents"]) == (9000, 0, 9000)      # it came back, after the flag
    sb = results.scoreboard(store.conn, TODAY)
    assert (sb["recovered_cents"], sb["counts"]["recovered"]) == (0, 0)
    assert sb["keys"]["recovered"] == "returned:a"
    assert "worked the item in RemitWatch" in sb["basis"]["recovered"] and "not counted" in sb["basis"]["recovered"]


def test_money_paid_after_a_persons_work_in_remitwatch_is_recovered_and_opens_its_own_list(store):
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05")
    paid(store, 1, on="2026-04-20")
    other, _ = denial(store, 2)
    paid(store, 2, on="2026-04-25", amount=50)
    run(store)
    sb = results.scoreboard(store.conn, TODAY)
    assert (sb["recovered_cents"], sb["counts"]["recovered"]) == (9000, 1)
    assert results.list_entries(store.conn, sb["keys"]["recovered"], TODAY) == [[fid, 9000]]


def test_the_return_on_cost_counts_only_money_after_work_in_remitwatch(store):
    fid, _ = denial(store, 1)
    fax(store, fid, "2026-04-05", pages=10)
    paid(store, 1, on="2026-04-20", amount=150)
    other, _ = denial(store, 2)
    paid(store, 2, on="2026-04-25", amount=50)
    run(store)
    rec = _costs(store)
    r = results.roi(dash(store), rec, TODAY)
    april = next(x for x in r["months"] if x["month"] == "2026-04")
    assert april["cost_cents"] == 5000 + 100                  # hosting and other, ten fax pages
    assert april["returned_cents"] == 15000 and april["roi"] == round(15000 / 5100, 2)
    assert results.list_entries(store.conn, "returned:a_month:2026-04", TODAY) == [[fid, 15000]]
    # with enough cases, the return counting only what the work added is the worked money's share, never money found
    enough = dict(dash(store), lift=dict(dash(store)["lift"], enough=True),
                  money=dict(dash(store)["money"], by_month=[dict(x, b=x.get("b", 0) + 7000) for x in dash(store)["money"]["by_month"]]))
    lf = enough["lift"]
    factor = max(0.0, min(1.0, lf["incremental_cents"] / lf["worked"]["returned_cents"]))
    april2 = next(x for x in results.roi(enough, rec, TODAY)["months"] if x["month"] == "2026-04")
    assert april2["conservative_cents"] == round(15000 * factor)


def test_with_nothing_worked_in_remitwatch_the_return_is_zero(store):
    denial(store, 1)
    paid(store, 1, on="2026-04-20", amount=150)
    run(store)
    r = results.roi(dash(store), _costs(store), TODAY)
    april = next(x for x in r["months"] if x["month"] == "2026-04")
    assert (april["returned_cents"], april["roi"], r["returned_cents"], r["roi"]) == (0, 0.0, 0, 0.0)


def test_the_weekly_email_never_counts_unworked_money_as_remitwatchs(store):
    denial(store, 1)
    paid(store, 1, on="2026-04-20")
    run(store)
    lines = results.email_lines(store.conn, TODAY)
    assert lines[0] == "Recovered through work in RemitWatch: $0.00 on 0 items."
    came = [ln for ln in lines if "with no work in RemitWatch" in ln]
    assert came and "$90.00" in came[0] and "not counted as RemitWatch's" in came[0]
    assert not any("may have come back anyway" in ln for ln in lines)


def test_the_pages_say_recovered_through_remitwatch_from_the_worked_money():
    """Results' headline and its return, and Today's Recovered, read the worked money and say so; the money that came back
    with no work keeps its own words."""
    page = open(os.path.join(STATIC, "results.js"), encoding="utf-8").read()
    today = open(os.path.join(STATIC, "today.js"), encoding="utf-8").read()
    money = page[page.index("function rsMoneyHtml"):page.index("function", page.index("function rsMoneyHtml") + 10)]
    # the big number at the top of the panel is the worked money (the three groups below it are a breakdown)
    assert "Recovered through RemitWatch" in money and '<span class="rs-big">${rsBig(m.a_cents)}</span>' in money
    assert "Money returned on claims RemitWatch flagged or worked" not in page
    assert "may have come back anyway: similar items" not in money
    assert re.search(r"recovered through RemitWatch for \$\{rsBig\(r\.cost_cents\)\}", page)
    assert "['recovered_cents', 'Recovered through RemitWatch'" in today
    assert "flagged or worked" not in today
