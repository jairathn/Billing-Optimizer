"""
Money on the table, the review's finding 6: the planted-name cycles of tests/test_runlog.py (the privacy test the owner
asked for) reach the weekly self-audit on both hosts, so the audit's logs, meta, alerts, the runs' status and the weekly
report are all scanned for every planted identifier. On Vercel only the chain's tidy run audits: the test drives the chain
by cloud.next_run, as tests/test_hook_review._chain does. Invented data only (tests/test_runlog.py's planted people).
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests import test_runlog as T  # noqa: E402
from tests.test_runlog import _env  # noqa: E402,F401


def _audits(monkeypatch) -> list:
    """The self-audits that ran (not skipped), by id: a spy on selfcheck.self_audit."""
    ran: list = []
    real = sc.self_audit

    def spy(*a, **k):
        out = real(*a, **k)
        if out and not out.get("skipped"):
            ran.append(out.get("audit_id"))
        return out
    monkeypatch.setattr(sc, "self_audit", spy)
    return ran


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_planted_name_cycle_runs_the_weekly_self_audit_on_each_host(tmp_path, monkeypatch, host):
    ran = _audits(monkeypatch)
    if host == "server":
        T.test_no_planted_identifier_reaches_any_log_byte_on_a_server(tmp_path, monkeypatch)
    else:
        T.test_no_planted_identifier_reaches_any_log_byte_on_a_serverless_host(tmp_path, monkeypatch)
    assert ran, f"the {host} planted-name cycle never ran the weekly self-audit"


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_planted_name_cycle_catches_a_planted_person_in_the_audits_own_meta(tmp_path, monkeypatch, host):
    """A leak planted on purpose where only the self-audit writes (its summary in meta selfcheck:audit, which no log, no
    bundle and no report carries) makes the planted-name test fail on each host: its scan reads the audit's outputs."""
    real = sc.self_audit

    def leaky(conn, *a, **k):
        out = real(conn, *a, **k)
        if out and not out.get("skipped"):
            au = sc.meta_get(conn, sc.K_AUDIT)
            au["latest"]["notes"] = list(au["latest"].get("notes") or []) + [f"{T.LAST} {T.MEMBER}"]
            sc.meta_set(conn, sc.K_AUDIT, au)
            conn.commit()
        return out
    monkeypatch.setattr(sc, "self_audit", leaky)
    test = (T.test_no_planted_identifier_reaches_any_log_byte_on_a_server if host == "server"
            else T.test_no_planted_identifier_reaches_any_log_byte_on_a_serverless_host)
    with pytest.raises(AssertionError, match="planted words found"):
        test(tmp_path, monkeypatch)


def test_the_scan_reads_the_audits_own_outputs(tmp_path):
    """audit_outputs (what the planted tests add to their scan) reads meta selfcheck:audit and the alerts, and refuses a
    store whose audit never ran: a planted cycle that stopped reaching the audit fails instead of passing quietly."""
    from remitwatch.alerts import ALERTS_DDL
    store = T.compact_store()
    try:
        store.conn.executescript(ALERTS_DDL)
        with pytest.raises(AssertionError):
            T.audit_outputs(store.conn)
        sc.self_audit(store.conn, today="2026-11-22", force=True)
        got = T.audit_outputs(store.conn)
        assert set(got) == {"meta:audit", "alerts"} and b'"latest"' in got["meta:audit"]
    finally:
        store.close()
