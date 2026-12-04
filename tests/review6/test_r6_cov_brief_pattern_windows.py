"""A routine-rate finding (SECOND_RATE) stands for many claims, each with its own filing deadline. ARCHITECTURE.md: the
summary, the "due" filter, Progress, the deadline alert and the weekly report count its claims by their own deadlines,
and count it as still appealable only for the claims whose windows are open. /api/brief counts the whole finding on the
date on its row, which is its last claim's deadline: claims due in three days are not "due in 7 days", and the cents of
claims whose windows have closed are counted as still in window. On the archive: 19 patterns, $7,120 counted in window
where $4,918 is; the brief's 30-day figure (319, $25,949) differs from the Appeals tab's (325, $25,442).
Since 1 Dec 2026 a routine-rate finding is the owner's work (detect.OWNER_WORK_SIGNALS): out of the home screen's plan,
and counted by its claims' own deadlines where the owner's work is counted (the deadline alert's own line for it).
Invented data only."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from r6cov_h import add_file, client, clm, pcn, sv  # noqa: E402

from remitwatch import insights  # noqa: E402
from remitwatch.detect import Detector, pattern_windows  # noqa: E402
from remitwatch.store import Store  # noqa: E402

TODAY = "2026-11-13"


def visit(n, allowed, dos):
    # each visit its own (invented) patient: the routine rate is one payer's amount across many patients; one patient's
    # several Mohs stages on one day are a multiple-procedure day the same-day ranking reads (guard DE), not this
    co = f"{1200 - float(allowed):.2f}"
    return clm(pcn(n), "1", sv("17311", "1200.00", allowed, allowed, f"CAS*CO*45*{co}~", dos=dos), dos=dos, charge="1200.00", paid=allowed,
               who=f"SAMPLE{n:03d}*PAT****MI*M{n:08d}")


def test_a_routine_rate_finding_counts_its_claims_by_their_own_deadlines(tmp_path, monkeypatch):
    db = str(tmp_path / "s.sqlite")
    # Aetna (180 days from the remittance): usual $700 in January, then $400 on every visit since (a rate change)
    add_file(tmp_path, db, [visit(i, "700.00", "20260105") for i in range(1, 26)], "20260115", payer="AETNA", payer_id="AETNA")
    add_file(tmp_path, db, [visit(i, "400.00", "20260427") for i in range(30, 33)], "20260507", payer="AETNA", payer_id="AETNA")   # closed 2026-11-03
    add_file(tmp_path, db, [visit(i, "400.00", "20260510") for i in range(40, 43)], "20260520", payer="AETNA", payer_id="AETNA")   # closes 2026-11-16
    add_file(tmp_path, db, [visit(i, "400.00", "20261014") for i in range(50, 53)], "20261024", payer="AETNA", payer_id="AETNA")   # closes 2027-04-22
    st = Store(db)
    # the finding is made on 30 Oct, while every claim was inside its window: a finding on file keeps the claims it lists
    # past their windows, and a new one lists only the claims inside theirs (release check of rv-fix, F1)
    Detector(st, run_id="r6-made", today="2026-10-30").run()
    Detector(st, run_id="r6").run()
    rows = st.conn.execute("SELECT finding_id, appeal_deadline, shortfall_cents, status FROM findings WHERE signal='SECOND_RATE'").fetchall()
    assert len(rows) == 1 and rows[0][1] == "2027-04-22" and rows[0][2] == 9 * 30000 and rows[0][3] == "open", rows
    windows = sorted((d, n, c) for _f, _g, _code, d, n, c in pattern_windows(st.conn))
    assert windows == [("2026-11-03", 3, 90000), ("2026-11-16", 3, 90000), ("2027-04-22", 3, 90000)]
    b = insights.brief(st.conn, today=TODAY)
    # a routine-rate finding is the owner's work since 1 Dec 2026 (detect.OWNER_WORK_SIGNALS): one question to the payer,
    # never a biller's money, so the home screen's plan holds none of it, neither its claims in window nor its closed ones
    rate = next((t for t in b["work"]["types"] if t["key"] == "rate"), {"cents": 0, "due7_cents": 0, "due30_cents": 0})
    got = {"due7_cents": rate["due7_cents"], "due30_cents": rate["due30_cents"], "cents": rate["cents"], "expired_cents": b["work"]["expired_cents"]}
    assert got == {"due7_cents": 0, "due30_cents": 0, "cents": 0, "expired_cents": 0}, got
    st.close()
    # where it is counted (the Worklist's owner's part, after every claim), its claims count by their own deadlines: the
    # $900 due on Nov 16 within 7 days, $1,800 in window, the $900 whose windows closed on Nov 3 as missed; never its row's
    # date (Apr 22) or its every claim, and never in the billers' part of the count line
    from datetime import datetime, timezone

    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: datetime(2026, 11, 13, 17, 0, tzinfo=timezone.utc))
    tc, auth = client(monkeypatch, db)
    for rng, cents in (("week", 90000), ("month", 90000), ("valid", 180000), ("missed", 90000)):
        got = tc.get("/api/findings", params={"category": "underpayment", "live": 1, "status": "open,in_progress", "deadline": rng,
                                              "owner_last": 1}, auth=auth).json()
        assert got["owner_work"] == {"n": 1, "cents": cents} and got["work"] == {"n": 0, "cents": 0}, (rng, got["owner_work"], got["work"])
