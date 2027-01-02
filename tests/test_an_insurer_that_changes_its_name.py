"""
An insurer that prints a new name overnight (2 Jan 2027).

In June 2026 Humana's remittances went from HUMANA to HUMANA CARE PLAN, its payer id and its codes staying as they were. The name rules read the
new name as another kind of plan, and 483 answers of its Medicare supplement were filed under a plan they were none of. Nothing said so for half a
year. The site names such a change by itself now: one payer id, one filing indicator, the old name ends where the new one begins, and the rules read
the two as different kinds of plan (selfcheck.check_payer_names). Data health shows it.

Every row is invented.
"""
from __future__ import annotations

import datetime as dt
import itertools

import pytest

from remitwatch import codes
from remitwatch import selfcheck as sc
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import _env, w  # noqa: F401
from tests.test_ema_wiring import remit

D = dt.date
TODAY = "2026-09-10"
OLD, NEW = "AETNA", "AETNA MEDICARE"        # the rules read the new one as the company's Medicare Advantage plan, whatever the indicator says
_N = itertools.count(10)


def answers(w, name, *days, pid="99301", cfi="15", claims=1):
    """One remittance of `claims` claims a day under that name, payer id and filing indicator."""
    for on in days:
        tk = remit(w.s, trace=F.check_no(300 + next(_N)), paid_on=on, payer=name, claims=[
            {"pcn": F.claim_id(next(_N)), "last": "OTHER", "first": "ECHO", "lines": [("2026-01-05", "99212", 90, 30, [("CO", "45", 60)])]} for _ in range(claims)])
        w.conn.execute("UPDATE claims SET payer_id = ?, claim_filing_indicator = ? WHERE transaction_key = ?", (pid, cfi, tk))
    w.conn.commit()


def month(m, *days):
    return [f"2026-{m:02d}-{d:02d}" for d in days or (3, 9, 15, 21, 27)]


def told(w, today=TODAY):
    got = sc.check_payer_names(w.conn, today)
    return got["status"], got["n"], got["info"].get("names")


def test_a_new_name_read_as_another_kind_of_plan_is_named(w):
    answers(w, OLD, *month(4), *month(5))
    answers(w, NEW, *month(6), *month(7))
    got = sc.check_payer_names(w.conn, TODAY)
    assert (got["status"], got["n"], got["severity"]) == ("fail", 1, "warning")
    assert got["info"]["names"] == [{"was": "Aetna", "now": "Aetna Medicare Advantage", "indicator": "15", "since": "2026-06-03", "claims": 10}]
    assert got["text"] == ("An insurer prints a new name since June 2026: what came as Aetna is read as Aetna Medicare Advantage now (10 claims)")
    sc.meta_set(w.conn, sc.K_LAST, {"checks": [got]})
    (row,) = [x for x in sc.data_health(w.conn, TODAY) if x["key"] == "selfcheck_payer_names"]
    assert row["title"] == got["text"] and "codes.py" in row["who"]


@pytest.mark.parametrize("how", ["the old name goes on", "read as the same plan", "another payer id", "another indicator", "four claims", "two years ago",
                                 "the new name is the small one", "the old name was the small one", "no payer id", "not superseded"])
def test_what_is_no_change_of_name(w, how):
    new, when, pid, cfi, n = NEW, [*month(6), *month(7)], "99301", "15", 1
    answers(w, OLD, *month(4), *month(5))
    if how == "the old name goes on":
        answers(w, OLD, *month(6), *month(7), *month(8))
    elif how == "read as the same plan":
        new = "AETNA LIFE INSURANCE"
    elif how == "another payer id":
        pid = "99302"
    elif how == "another indicator":
        cfi = "12"
    elif how == "four claims":
        when = month(6, 3, 9, 15, 21)
    elif how == "the new name is the small one":
        answers(w, "AETNA LIFE INSURANCE", *month(6), *month(7), claims=3)
    elif how == "the old name was the small one":
        answers(w, "AETNA PARTNERS MEDICARE", *month(4), *month(5), claims=3)
    elif how == "no payer id":
        w.conn.execute("UPDATE claims SET payer_id = NULL")
        pid = None
    answers(w, new, *when, pid=pid, cfi=cfi, claims=n)
    if how == "not superseded":
        w.conn.execute("UPDATE transactions SET superseded = 1 WHERE payer_name = ?", (NEW,))
        w.conn.commit()
    assert told(w, "2028-01-10" if how == "two years ago" else TODAY)[0] == "ok"


def test_a_few_days_of_both_names_are_still_a_change(w):
    """The last remittances under the old name can be younger than the first ones under the new one."""
    answers(w, OLD, *month(4), *month(5), "2026-06-05", "2026-07-02")
    answers(w, NEW, *month(6), *month(7))
    assert told(w)[:2] == ("fail", 1)


def test_an_old_name_that_goes_on_beside_the_new_one_is_no_change(w):
    """The new name takes most of the claims, and the old one is still printed three months later: two plans under one payer id."""
    answers(w, OLD, *month(4), *month(5), "2026-06-20", "2026-09-01")
    answers(w, NEW, *month(6), *month(7))
    assert told(w)[0] == "ok"


def test_a_change_of_more_than_a_year_ago_is_not_told_any_more(w):
    answers(w, OLD, *month(4), *month(5))
    answers(w, NEW, *month(6), *month(7))
    assert told(w, "2027-05-30")[:2] == ("fail", 1) and told(w, "2027-06-10")[0] == "ok"


def test_humanas_new_name_is_known(w):
    answers(w, "HUMANA", *month(4), *month(5))
    answers(w, "HUMANA CARE PLAN", *month(6), *month(7))
    assert told(w)[0] == "ok"
    assert codes.normalize_payer("HUMANA CARE PLAN") != codes.normalize_payer("HUMANA")         # (the name alone still says another plan)


def test_every_run_looks(w):
    answers(w, OLD, *month(4), *month(5))
    answers(w, NEW, *month(6), *month(7))
    (got,) = [x for x in sc.run_checks(w.conn, today=TODAY) if x["id"] == "payer_names"]
    assert got["status"] == "fail" and "payer_names" not in sc.CRITICAL


def test_an_empty_store_is_not_checked(w):
    assert told(w)[0] in ("skip", "ok")
