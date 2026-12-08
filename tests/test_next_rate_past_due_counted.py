"""A rate item (detect.RATE_SIGNALS: a short payment against the payer's own rate, a routine-rate review, a clinician's rate
gap, a repricing request) that is new to an analysis after our target date for it has passed is not made (detect.save,
trace finding T-N4: a baseline that moved would turn old remittances into items no one can still raise). Its dollars went
with it: no item, no decision-log row, no count, so a payment short of the payer's own rate could leave every list unseen,
even while the payer's own last day was still ahead (the owner's rule 1: a dollar that does not reconcile is a visible gap
with an amount, never a silent drop).

The rule now: each analysis counts what it does not make, by signal and payer group (detect.RATE_PAST_DUE_META), the
dollars still inside the payer's own last day apart, and the Data tab's checks name the total. Whether such an item is
listed while the payer's own window is open is the owner's question (plans/HANDOFF.md); until it is answered it is not.

Every claim, payer, amount and date here is invented. Both store kinds."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import RATE_PAST_DUE_META, Detector  # noqa: E402
from remitwatch.insights import data_health  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_features import claim, clean_visits, svc  # noqa: E402

FEP = "FEDERAL EMPLOYEE PROGRAM"    # the federal plan: our target date is 180 days after the payment, its own last day 2 years
PAID = "20260415"                   # every claim paid the same day: our target date 2026-10-12, the plan's own 2028-04-15
SHORT = 2760                        # the one visit paid $90.00 where the plan pays $117.60 on 25 others


def _world(tmp_path, kind):
    s = _store(tmp_path, kind)
    claims = clean_visits(1, 25, "99214", "223.65", "117.60", plan=FEP)
    claims.append(claim(200, svc("99214", "223.65", "90.00", "90.00", "CAS*CO*45*133.65~"), plan=FEP))
    _remits(s, tmp_path, claims, PAID)
    return s


def _run(s, today: str) -> None:
    Detector(s, run_id=f"run-{today}", today=today).run()


def _short_items(s) -> list[dict]:
    return [dict(r) for r in s.query("SELECT * FROM findings WHERE COALESCE(stale,0)=0 AND signal='UNDERPAID_VS_OWN_RATE'")]


def _counted(s) -> dict:
    row = s.conn.execute("SELECT value FROM meta WHERE key=?", (RATE_PAST_DUE_META,)).fetchone()
    return json.loads(row[0]) if row else {}


def _check(s, today: str) -> dict | None:
    return {h["key"]: h for h in data_health(s.conn, "2026-04-15", today)}.get("rate_past_due")


@pytest.mark.parametrize("kind", KINDS)
def test_a_short_payment_found_after_our_target_date_is_counted_with_its_dollars(tmp_path, kind):
    """Found on 2 November: past our target date (12 October), inside the plan's own last day (15 April 2028). Not listed
    (the default until the owner answers), and counted: one item, $27.60, all of it still inside the payer's window."""
    s = _world(tmp_path, kind)
    _run(s, "2026-11-02")
    assert _short_items(s) == [], "the default stays: not listed"
    got = _counted(s)
    assert {k: got.get(k) for k in ("items", "cents", "open_items", "open_cents")} == \
        {"items": 1, "cents": SHORT, "open_items": 1, "open_cents": SHORT}, got
    assert [(r["signal"], r["items"], r["cents"], r["open_cents"]) for r in got["by"]] == \
        [("UNDERPAID_VS_OWN_RATE", 1, SHORT, SHORT)], got["by"]
    assert got["by"][0]["payer_group"].startswith("Anthem"), got["by"]
    check = _check(s, "2026-11-02")
    assert check and check["ok"] is False and check["cents"] == SHORT and check["open_cents"] == SHORT, check
    assert "$27.60" in check["title"], check["title"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_past_the_payers_own_last_day_too_it_is_counted_as_past_every_window(tmp_path, kind):
    s = _world(tmp_path, kind)
    _run(s, "2028-05-01")
    assert _short_items(s) == []
    got = _counted(s)
    assert (got.get("items"), got.get("cents"), got.get("open_items"), got.get("open_cents")) == (1, SHORT, 0, 0), got
    check = _check(s, "2028-05-01")
    assert check and check["cents"] == SHORT and check["open_cents"] == 0, check
    # nothing of it can still be raised: shown with its dollars, as no one's work (no warning mark on the Data tab)
    assert check["ok"] is True and "$27.60" in check["title"] and "every window" in check["title"], check
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_found_inside_our_target_date_it_is_listed_and_nothing_is_counted(tmp_path, kind):
    """The control: found on 1 June, the item is listed, and no gap is counted. Kept on file past our target date (it
    expires there), it is still never counted: it is on a list."""
    s = _world(tmp_path, kind)
    _run(s, "2026-06-01")
    items = _short_items(s)
    assert len(items) == 1 and items[0]["shortfall_cents"] == SHORT and items[0]["work_state"] == "work_now", items
    assert _counted(s) == {} and _check(s, "2026-06-01") is None
    _run(s, "2026-11-02")
    assert len(_short_items(s)) == 1
    assert _counted(s) == {} and _check(s, "2026-11-02") is None
    s.close()



OLD_ID = "0123456789abcdef01234567"     # an invented id, as an older build named the same item


@pytest.mark.parametrize("worked", [False, True], ids=["untouched", "appealed"])
@pytest.mark.parametrize("kind", KINDS)
def test_an_item_whose_id_changed_stays_listed_under_its_old_id_and_nothing_is_counted(tmp_path, kind, worked):
    """The item is listed on 1 June; then its id changes (an older build's id) and the same money comes back on 2 November,
    past our target date, under its new id: not made. The item under its old id stays on the list (a person's appeal is
    never dropped; an untouched item the save drops, the check of vanished items puts back), so its line is listed and
    nothing is counted. Counted before those checks, the same $27.60 read as on no list while it was in Work now."""
    s = _world(tmp_path, kind)
    _run(s, "2026-06-01")
    (fid,) = [f["finding_id"] for f in _short_items(s)]
    s.conn.execute("UPDATE findings SET finding_id=? WHERE finding_id=?", (OLD_ID, fid))
    if worked:
        s.conn.execute("UPDATE findings SET status='appealed', appealed_at='2026-06-10T15:00:00+00:00' WHERE finding_id=?", (OLD_ID,))
    s.conn.commit()
    _run(s, "2026-11-02")
    items = _short_items(s)
    assert [f["finding_id"] for f in items] == [OLD_ID], items
    assert _counted(s) == {} and _check(s, "2026-11-02") is None, _counted(s)
    s.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_clinicians_rate_gap_found_past_every_window_is_counted_with_its_whole_gap(tmp_path, kind):
    """A clinician's rate gap ($261.00 over 12 claims, tests/test_rate_reviews_expire_past_every_window's world) found only
    once every claim's window had closed is not made. Its own amount is what is still inside a window ($0.00), so it was
    counted at $0.00: the count now takes its claims' own rows, all $261.00 of them, none still open."""
    from tests.test_rate_reviews_expire_past_every_window import World, _feed_gap
    w = World(tmp_path, kind)
    _feed_gap(w)
    w.run("2028-06-02")
    assert not w.store.query("SELECT 1 FROM findings WHERE COALESCE(stale,0)=0 AND signal='PROVIDER_RATE_GAP'")
    got = _counted(w.store)
    rows = [(r["items"], r["cents"], r["open_items"], r["open_cents"]) for r in got.get("by") or []
            if r["signal"] == "PROVIDER_RATE_GAP"]
    assert rows == [(1, 26100, 0, 0)], got
    check = _check(w.store, "2028-06-02")
    assert check and check["cents"] == got["cents"] and check["open_cents"] == 0 and check["ok"] is True, check
    w.store.close()
