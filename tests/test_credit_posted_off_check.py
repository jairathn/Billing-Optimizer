"""The independent check of 4 Dec 2026 on the fourth release (invented data only): credits that once.credit_posted_off calls a posting problem in EMA (#700).

Every case runs on the server's file store and on the compact in-memory image (the world fixture), with no 835 on file
(the only case the rule reads).
"""
from __future__ import annotations

import datetime as dt

import pytest

from tests import ema_fixtures as F
from tests.test_guard_credit import credit_state, load_claims
from tests.test_guard_unposted_claims import _env, charge, kind, load, pay, run, world  # noqa: F401

D = dt.date
FIRST, SECOND = "Testcare Health", "Supplement Test Life"


def _day(svc, n):
    return svc + dt.timedelta(days=n)


def duplicate_claim(n, svc, reason, patient):
    """EMA claim n is a second copy of a visit (17311, $1,000.00) the payer paid on another claim: the payer answered it
    `reason` (B13 previously paid, or 18 duplicate) for the whole charge, paying $0.00, and EMA posted that answer as an
    adjustment, which rightly takes the copy's charge off. The patient paid `patient` dollars on this copy."""
    link = F.link_no(n)
    rows = [charge(link, "17311", 1000, svc=svc, pat_paid=patient, primary=FIRST),
            pay(link, f"77100{n}01", 0, "17311", svc=svc, posted=_day(svc, 21), payer=FIRST, noncontractual=1000,
                reason=reason, primary=FIRST)]
    return rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=svc, current=0, aging=_day(svc, 160))]


@pytest.mark.parametrize("reason", ["CO-B13", "CO-18"])
def test_a_patients_payment_on_a_copy_the_payer_answered_b13_or_18_is_still_owed_back(world, tmp_path, reason):
    """The copy's charge is written off by the payer's own B13/18 (right: the service was paid on the other claim), and the
    patient paid $120.00 on the copy: EMA's $120.00 credit is the patient's money. The adjustment 'holds' the credit only
    because it is larger; it did not make it. The item must not say nobody is owed, nor tell the poster to reverse the
    write-off (that puts the copy's $1,000.00 back on the A/R) and not to refund."""
    store, lg = world
    n, svc, today = 91, D(2025, 12, 31), "2026-07-01"
    load_claims(store, lg, tmp_path, [duplicate_claim(n, svc, reason, 120)], svc)
    run(store, today=today)
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert ev["credit_cents"] == 12000, ev["credit_cents"]
    assert "posted_off" not in ev and ev["overpaid_by"] != "nobody", (ev["overpaid_by"], ev.get("posted_off"), r["title"])
    assert st["rule"] != "credit_posting_gap" and st["credit_cents"] > 0, (st["rule"], st["credit_cents"], st["state_basis"])


def test_an_adjustment_partly_taken_back_on_another_line_is_not_reversed_whole(world, tmp_path):
    """The second payer's OA-23 of $880.00 was posted on 17311 and $500.00 of it taken back on 11102: EMA shows a credit
    of $380.00, the part still posted. The next step must not tell the poster to reverse the $880.00 adjustment (that
    leaves the claim $500.00 in debit)."""
    from remitwatch import story
    from tests.test_credit_posted_off import ema_claim
    store, lg = world
    n, svc, today = 92, D(2025, 12, 31), "2026-07-01"
    load_claims(store, lg, tmp_path, [ema_claim(n, svc, second_adj=880, taken_back=("11102", 500))], svc)
    run(store, today=today)
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert ev["credit_cents"] == 38000, ev["credit_cents"]
    nxt = story.explain(store.conn, r["finding_id"], today=today)["next_step"]
    assert "adjustment of $880.00" not in nxt["action"], (nxt["action"], st["state_basis"])
    # what is still posted is the part to reverse, and the item says what was taken back
    assert (st["rule"], st["credit_cents"]) == ("credit_posting_gap", 0), (st["rule"], st["state_basis"])
    assert st["state_basis"] == ("EMA shows a credit of $380.00 only because it posted the payer's OA-23 of $880.00 as an adjustment "
                                 "($500.00 of it since taken back): that reason reports the earlier payer's own payment and adjustments, "
                                 "never money off the claim. Reverse the $380.00 still posted in EMA; nobody is owed the credit"), st["state_basis"]
    assert nxt["action"].startswith("Posting problem in EMA: reverse the $380.00 still posted of Supplement Test Life's OA-23 "
                                    "adjustment on this claim ($880.00 posted, $500.00 of it taken back since)."), nxt["action"]
    assert nxt["steps"][0].endswith("and reverse the $380.00 still posted."), nxt["steps"]
    took = [x for x in st["evidence"] if x.get("kind") == "adjustment" and int(x.get("cents") or 0) < 0]
    assert [(x["cents"], x["text"]) for x in took] == [(-50000, "EMA took back $500.00 of Supplement Test Life's OA-23 adjustment on 11102")], took


def test_a_payers_second_payment_on_a_copy_it_later_answered_b13_is_still_owed_back(world, tmp_path):
    """EMA claim n is a copy of a visit the payer already paid on another claim, and the payer paid this copy too ($480.00,
    CO-45 $400.00): a duplicate payment. Later it answered a resend of the copy B13 (previously paid, $0.00, no takeback),
    and EMA posted the B13 of $1,000.00 as an adjustment. The copy's $880.00 credit holds the payer's $480.00 paid twice:
    money owed back to the payer (Medicare's 60 days where it is Medicare). The B13 'holds' the credit because it is
    larger, so the rule calls it nobody's money."""
    store, lg = world
    n, svc, today = 93, D(2025, 12, 31), "2026-07-01"
    link = F.link_no(n)
    rows = [charge(link, "17311", 1000, svc=svc, contractual=400, reason="CO-45", primary=FIRST),
            pay(link, f"77100{n}01", 480, "17311", svc=svc, posted=_day(svc, 21), payer=FIRST, primary=FIRST),
            pay(link, f"77100{n}02", 0, "17311", svc=svc, posted=_day(svc, 60), payer=FIRST, noncontractual=1000,
                reason="CO-B13", primary=FIRST)]
    load_claims(store, lg, tmp_path, [(rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=svc, current=0,
                                                       aging=_day(svc, 160))])], svc)
    run(store, today=today)
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert ev["credit_cents"] == 88000, ev["credit_cents"]
    assert ev["overpaid_by"] != "nobody" and ev["insurance_over_cents"] >= 48000, (ev["overpaid_by"], ev["insurance_over_cents"], r["title"])
    assert st["rule"] != "credit_posting_gap" and st["credit_cents"] > 0, (st["rule"], st["credit_cents"], st["state_basis"])
