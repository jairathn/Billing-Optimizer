"""
A payer no remittance of the practice's ever carries is priced by its own kind: the VA's community care by Medicare's fee.

The judge's reads of 11 Dec 2026: a VA referral denial only EMA showed (no 835 for VA community care ever reaches the
practice) was sized at about two thirds of what the VA pays here. The detector's rate for a line no remittance carries
(Detector._rate, and _rate_as_sent for the clinician and place of service the claim's 837 names) passed the payer group
alone; a group with no remittance lines of its own has no kind on file, so the rate read it as a commercial plan and
sized it by commercial plans' typical amounts, though the VA's community care pays the Medicare rate by regulation (the
yardstick's own design: Medicare's rate for Medicare, its Advantage plans, a supplement's share, the VA and TRICARE).

Now a group with no lines of its own keeps the kind its name gives where Medicare's fee prices that kind, so the VA's
lines are sized by Medicare's rate for the code (its PA and NP tier too). A group with lines keeps its own rate. Invented
payers, NPIs, claims and amounts; the detector on the server's file store and on the compact image.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_plan_rates import DR, NR, many, types  # noqa: E402
from tests.test_sizes_and_rates import DOC, NP, World  # noqa: E402

VA = "VA Community Care"
# Medicare KY's own 2026 amounts on its remittances (invented), and a commercial plan's (its class's typical amount)
MEDICARE = {"99212": "86.40", "17110": "58.20"}
COMMERCIAL = {"99212": "52.10", "17110": "47.30", "11102": "88.80"}      # 11102: no Medicare line prices it


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _world(tmp_path, kind: str) -> World:
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40))          # the physician and the NP typed by their Medicare visits
    claims, n = [], 100
    for code, amount in MEDICARE.items():
        claims += many(n, 12, code, "150.00", amount, cfi="MB", prov=DR)
        n += 20
    w.remit(claims, "20260501", payer="KY MEDICARE", payer_id="15102")
    claims = []
    for code, amount in COMMERCIAL.items():
        claims += many(n, 12, code, "150.00", amount)
        n += 20
    w.remit(claims, "20260501", payer="ANTHEM", payer_id="ANTTEST")
    return w


def test_the_vas_line_no_remittance_carries_is_sized_by_medicares_rate(tmp_path, kind):
    w = _world(tmp_path, kind)
    try:
        det = w.run(today="2026-06-15")
        for code, amount in MEDICARE.items():
            assert det._rate(VA, code, "2026") == round(float(amount) * 100), (code, det._rate(VA, code, "2026"))
        rate, basis, _r = det.usual_rate({"payer_group": VA, "payer_kind": det._priced_kind(VA), "year": "2026",
                                          "provider_tier": "unknown", "pos_class": "office"}, "99212")
        assert rate == 8640 and "the VA's community care pays the Medicare rate" in basis, (rate, basis)
        # the claim's 837 names an NP at the office: Medicare's rate for a PA or NP
        np_rate, words = det._rate_as_sent(VA, "99212", "2026", NP, "11", "KY")
        assert np_rate == round(8640 * 0.85) and "PA or NP" in words, (np_rate, words)
        # a code Medicare's own remittances do not price keeps the size it had (the typical amount, as before), never none
        assert det._rate(VA, "11102", "2026") == 8880
    finally:
        w.store.close()


def test_a_group_with_lines_of_its_own_keeps_its_own_rate(tmp_path, kind):
    """The commercial plan's own rate stands; its kind is the one its lines give, whatever its name says."""
    w = _world(tmp_path, kind)
    try:
        det = w.run(today="2026-06-15")
        assert det._rate("Anthem / BCBS", "99212", "2026") == 5210
        assert det._priced_kind("Anthem / BCBS") is None            # read from its own lines, as before
        assert det._priced_kind(VA) == "va" and det._priced_kind("Medicare (other)") == "medicare"
        assert det._priced_kind("Some Unnamed Plan") is None         # a name the rules do not know: the commercial class
    finally:
        w.store.close()


# ------------------------------------------------------------------------------------------------ a whole run, EMA's side
@pytest.fixture
def _ema_env(monkeypatch):
    from remitwatch import ema_checks as ec, ema_reports as er
    from tests import ema_fixtures as F
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()


def test_a_va_referral_denial_only_ema_shows_is_worth_medicares_rate_in_the_list_and_the_drawer(tmp_path, _ema_env):
    """The run on the server's store (EMA's reports are read there): the VA denied both lines of a visit for a missing
    referral (CO-288), EMA posted it on a $0 check and wrote it off, and no remittance of the VA's is on file. The item is
    worth Medicare's rate for each line (the VA's own payment for them), not the commercial plans' typical amounts, and the
    drawer says the same amount."""
    import datetime as dt

    from remitwatch import ema_ledger as el, ema_reports as er, story
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import SALT_HEX, adj, charge, load, one, pay, run
    w = _world(tmp_path, "file")
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        er.ensure_schema(w.store.conn)
        w.store.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        w.store.conn.commit()
        va, svc, posted = F.PAYERS["va"], dt.date(2026, 3, 9), dt.date(2026, 4, 20)
        kw = dict(patient=1, svc=svc, payer=va, primary=va)
        rows = []
        for code, billed in (("99212", 140), ("17110", 90)):
            rows += [charge(F.link_no(41), cpt=code, amount=billed, **kw), pay(F.link_no(41), F.check_no(41), 0, cpt=code, posted=posted, **kw),
                     adj(F.link_no(41), "CO-288", billed, cpt=code, posted=posted, **kw)]
        rows.append(charge(F.link_no(99), cpt="99212", patient=3, svc=dt.date(2026, 3, 20), posted=dt.date(2026, 5, 20),
                           status="Payment Pending"))
        load(w.store, lg, tmp_path, rows)
        run(w.store, today="2026-06-01")
        f = one(w.store, "signal='EMA_DENIED' AND COALESCE(stale,0)=0")
        assert f["payer_group"] == VA and f["carc"] == "288", (f["payer_group"], f["carc"])
        assert f["expected_cents"] == 8640 + 5820 and f["shortfall_cents"] == 8640 + 5820, (f["expected_cents"], f["evidence"])
        nxt = story.next_step(w.store.conn, f["finding_id"], ledger=lg, today="2026-06-01")
        assert nxt["expected_cents"] == f["expected_cents"], (nxt["expected_cents"], nxt["expected_basis"])
    finally:
        lg.close()
        w.store.close()
