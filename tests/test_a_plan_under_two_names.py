"""
One plan whose name EMA gives in one way and its remittances in another is one payer.

Wellcare's Medicare plan was not: EMA's name for it is read as the company's group, and its remittances as that group's Medicare
Advantage plan (codes.GROUP_TWINS knows the pair). So its own answer was taken for another payer's. Its refusal of a second copy of
a claim as a duplicate "answered" the second insurer's share, and a deductible it left was "another payer's first". Found on 1 Jan
2027 by reading why two shares had left the lists of one whole run.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from remitwatch import codes, states
from remitwatch import ema_checks as ec
from tests.test_detect_second_payer_more import S, _env, ar, ema_claim, first_payer, late, w  # noqa: F401

D = dt.date
TODAY = "2026-05-20"
WELLCARE, ON_PAPER = "Wellcare Sample Medicare", "WELLCARE SAMPLE HEALTH PLANS"     # EMA's name, and the one on its remittances


@pytest.mark.parametrize("one,other", sorted(codes.GROUP_TWINS.items()))
def test_the_two_names_of_one_plan_are_one_payer(one, other):
    assert ec._same_payer(one, other) and states._same_payer(one, other)


def test_the_plans_of_one_company_stay_apart():
    """Its Medicaid plan and its marketplace plan are other payers, under either name of its Medicare plan."""
    assert (codes.normalize_payer(WELLCARE)[0], codes.payer_group_kind(ON_PAPER, "16")[0]) in codes.GROUP_TWINS.items()
    others = codes.normalize_payer("Wellcare Sample Medicaid")[0], codes.normalize_payer("Ambetter")[0]
    for mine in (codes.normalize_payer(WELLCARE)[0], codes.payer_group_kind(ON_PAPER, "16")[0]):
        assert not any(ec._same_payer(mine, x) for x in (*others, "Anthem / BCBS Medicare Advantage", "Medicare KY (CGS J15)", "", None)), mine


def test_the_stores_own_sql_reads_them_alike():
    conn = sqlite3.connect(":memory:")
    conn.create_function("rw_payer_family", 1, ec._family, deterministic=True)
    for one, other in codes.GROUP_TWINS.items():
        assert conn.execute("SELECT rw_payer_family(?) = rw_payer_family(?)", (one, other)).fetchone() == (1,), one


def wellcares(n=8, **kw):
    """EMA's claim n, charged to Wellcare's Medicare plan, with Cigna as the second insurer."""
    return ema_claim(n, primary=WELLCARE, payer=WELLCARE, **kw)


def listed(w):
    return [(f["shortfall_cents"], f["work_state"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")]


def test_the_first_insurers_own_refusal_of_a_copy_is_no_answer_of_the_second(w):
    """EMA alone shows that Wellcare allowed $90.00 and paid $72.00, by a check of no remittance on file. We sent it the claim twice, and its refusal
    of the copy (CO-18) is on file. Cigna, the second insurer, was never billed: its $18.00 is listed, and the weekly check holds it at the same money."""
    w.load(wellcares(paid=72, co45=60, allowed=90) + [late(D(2026, 5, 19))], [ar(8, current=18, primary=WELLCARE)])
    first_payer(w, 8, paid_on="2026-04-09", status="4", payer=ON_PAPER, lines=[(S, "99213", 150, 0, [("CO", "18", 150)])], trace="0000777000")
    w.run(TODAY)
    assert listed(w) == [(1800, "work_now")], (listed(w), w.wiring())
    lists = w.audit(TODAY)
    assert lists["gap"] == [] and [x[2] for x in lists["listed"]] == [1800], lists


def test_a_deductible_on_its_own_remittance_is_the_second_insurers(w):
    """Wellcare's remittance puts the whole $90.00 it allowed on the patient, and EMA charges the visit to it under its other name."""
    w.load(wellcares(paid=0, co45=60, allowed=90) + [late(D(2026, 5, 19))], [ar(8, current=90, primary=WELLCARE)])
    first_payer(w, 8, payer=ON_PAPER, lines=[(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})])
    w.run(TODAY)
    assert listed(w) == [(9000, "work_now")], (listed(w), w.wiring())
    lists = w.audit(TODAY)
    assert lists["gap"] == [] and [x[2] for x in lists["listed"]] == [9000], lists
