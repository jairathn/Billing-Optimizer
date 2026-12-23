"""The first run of the rules of 23 Dec 2026 (2.15) on a store the release before it analysed, where the parts of the release meet.

Every name, claim id, payer claim number, amount and date here is invented. Each test runs on both kinds of store: the server's
file and the serverless image held in memory."""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.alerts import AlertEngine  # noqa: E402
from tests.test_fx_ledger import World  # noqa: E402
from tests.test_sizes_and_rates import clean, clm, sv  # noqa: E402


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _short_payers_alerts(w, today: str) -> dict:
    return {a["kind"]: a["title"] for a in AlertEngine(w.store.conn, today=today, asof="2026-12-20").evaluate().values()
            if a["family"] == "underpayment"}


@pytest.mark.parametrize("payer,payer_id,cfi", [("CIGNA HEALTHCARE", "CIGNA", "CI"), ("WELLCARE OF KENTUCKY", "WELLC", "MC")])
def test_a_payer_that_always_left_units_out_has_not_started_to(tmp_path, kind, payer, payer_id, cfi):
    """Every two weeks since September 2025 the payer allowed two lines of ten units for five of them, and four lines of ten in
    full. The rules before listed none of the short ones. The first run of the new ones lists those still inside the payer's window
    only, and the alerts said that the payer 'has been climbing' or 'is ramping up'."""
    w, i, day = World(tmp_path, kind), 1, dt.date(2025, 9, 3)
    while day < dt.date(2026, 12, 20):
        dos, claims = (day - dt.timedelta(days=14)).strftime("%Y%m%d"), []
        for n, *line in ((6, "17003", "20.00", "5.00"), (20, "99214", "240.00", "120.00")):
            claims += clean(i, n, *line, dos=dos, cfi=cfi)
            i += n
        claims += clean(i, 4, "17003", "200.00", "50.00", units="10", dos=dos, cfi=cfi)
        claims += [clm(f"CB{i + k:07d}C017", "1", "200.00", "25.00", sv("17003", "200.00", "25.00", "25.00", "10", "CAS*CO*45*175.00~", dos),
                       i=i + k, dos=dos, cfi=cfi) for k in (4, 5)]
        i += 6
        w.remit(claims, day.strftime("%Y%m%d"), payer=payer, payer_id=payer_id)
        day += dt.timedelta(days=14)
    c = w.store.conn
    AlertEngine(c, today="2026-12-22")                  # (makes the tables)
    c.execute("INSERT INTO detection_runs (run_id, started_at, finished_at, version) VALUES ('before', '2026-12-22T10:00:00+00:00', "
              "'2026-12-22T10:05:00+00:00', '2.14-aaaaaaaaaaaa')")
    c.commit()
    w.run("first", today="2026-12-23")
    listed = w.rows("signal = 'UNDERPAID_VS_OWN_RATE'")
    assert listed and all(r["procedure_code"] == "17003" for r in listed)
    assert _short_payers_alerts(w, "2026-12-23") == {}
    # once these rules have read the whole comparison, the same items count as any other short payment does
    c.execute("INSERT INTO detection_runs (run_id, started_at, finished_at, version) VALUES ('long', '2025-01-02T10:00:00+00:00', "
              "'2025-01-02T10:05:00+00:00', '2.15-bbbbbbbbbbbb')")
    c.commit()
    assert _short_payers_alerts(w, "2026-12-23")
    w.store.close()
