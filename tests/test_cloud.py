"""
Tests for the serverless mode (remitwatch.cloud): the store kept in a state folder, time-boxed cycles that continue in a
fresh run, the journal of status changes, the dashboard's copy, packets as files, the lock and the setup checks.
A local folder stands in for Dropbox (tests.fakes.FakeDropbox). Everything here is synthetic.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import sqlite3
import sys
import time
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import cloud  # noqa: E402
from remitwatch.state import Conflict, DropboxState, LocalState  # noqa: E402
from tests.fakes import FakeDropbox  # noqa: E402
from tests.test_features import claim, clean_visits, svc  # noqa: E402
from tests.test_remitwatch import remit  # noqa: E402

DATA = "Trizetto Data"
PW = "correct-horse-battery-7"      # a deployed site refuses a password shorter than twelve characters


def visits_with_downcodes(n_down: int = 3) -> list[str]:
    """Anthem Medicare Advantage: enough clean 99214 and 99213 visits for a baseline, then level-of-care reductions."""
    claims = clean_visits(1, 25, "99214", "223.65", "127.80", cfi="16") + clean_visits(100, 25, "99213", "156.66", "76.09", cfi="16")
    claims += [claim(200 + i, svc("99214", "223.65", "76.09", "76.09", "CAS*CO*186*51.71~CAS*CO*45*95.85~"), cfi="16") for i in range(n_down)]
    return claims


def write_remits(folder, claims: list[str], prefix: str = "r", per_file: int = 10, start_ctrl: int = 1) -> list[str]:
    os.makedirs(folder, exist_ok=True)
    names = []
    for n, i in enumerate(range(0, len(claims), per_file)):
        name = f"{prefix}{n:03d}.RMT"
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(remit("".join(claims[i:i + per_file]), "100.00", seg_count=99, isa_ctrl=f"{start_ctrl + n:09d}", pay_date="20260415"))
        names.append(name)
    return names


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A fake Dropbox with a data folder, the state kept inside it the way the deployment keeps it, and clean settings."""
    for k in ("DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "ALERT_WEBHOOK_URL", "REPORT_TO", "CRON_SECRET",
              "REMITWATCH_STATE_DIR", "ANTHROPIC_API_KEY", "VERCEL", "VERCEL_ENV", "VERCEL_PROJECT_PRODUCTION_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    monkeypatch.setenv("DROPBOX_ROOT_PATH", f"/{DATA}")
    # the weekly self-audit takes the first run that does not analyse and saves the store for it: these tests are about
    # what idle runs leave alone, so it is not due here (tests/test_hooks.py tests it on this host)
    from remitwatch import selfcheck
    monkeypatch.setattr(selfcheck, "audit_due", lambda *a, **k: False)
    root = tmp_path / "dbx"
    client = FakeDropbox(str(root))
    state = DropboxState(client, "/RemitWatch-state")
    return root, client, state


def cycle(state, client, **kw):
    kw.setdefault("budget_s", 600)
    return cloud.run_cloud_cycle(state, client, email=False, log=lambda *a: None, **kw)


def raw_conn(state) -> sqlite3.Connection:
    store, existed = cloud.load_raw(state)
    assert existed
    return store.conn


# --------------------------------------------------------------------------- the cycle

def test_first_load_then_nothing_new_then_one_new_file(box):
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    out = cycle(state, client)
    assert out["ingest"]["remits"] == 6 and out["ingest"]["mode"] == "full" and out["detect"]["findings"] >= 3
    assert out["more"] is False and out["serving"]["gz_bytes"] > 0 and out["store"]["gz_bytes"] > 0 and out["memory_mb"]["peak"]
    names = {m["name"] for m in state.list()}
    assert {cloud.RAW, cloud.SERVING, cloud.STATUS, cloud.CURSOR} <= names and cloud.LOCK not in names
    assert json.loads(state.get(cloud.STATUS))["finished"]
    conn = raw_conn(state)
    assert conn.execute("SELECT COUNT(*) FROM findings WHERE signal='DOWNCODE_LEVEL_REDUCED'").fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM dropbox_seen").fetchone()[0] == 6
    # files keep their own names in the store (the link step reads them), not the names of the scratch copies
    assert sorted(r[0] for r in conn.execute("SELECT source_name FROM transactions")) == [f"r{n:03d}.RMT" for n in range(6)]
    # the compact store carries only the indexes the rules cannot do without (remitwatch.store.COMPACT_INDEXES): the rest
    # would double what has to be held in memory
    assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL AND name LIKE 'ix_%' AND tbl_name='lines'")] == ["ix_lines_claim"]

    # the chain's last run: a run that analyses leaves the Results figures to it (cloud.tidy_due, review rv3-hosts-1)
    assert "results" in out["tidy"]
    tidy = cycle(state, client)
    assert "detect" not in tidy and "results" in tidy and not tidy.get("tidy")

    # nothing new: no download of data, no detection, and neither the store nor the dashboard's copy is uploaded again
    revs = (state.meta(cloud.RAW)["rev"], state.meta(cloud.SERVING)["rev"], state.get(cloud.CURSOR))
    paths: list = []
    real_upload = client.upload
    client.upload = lambda path, data, **kw: (paths.append(path), real_upload(path, data, **kw))[1]
    time.sleep(0.01)
    again = cycle(state, client)
    del client.upload
    assert again["ingest"]["mode"] == "delta" and again["ingest"]["downloaded"] == 0 and "detect" not in again
    assert again["more"] is False and again["changed"] is False and "store" not in again and "serving" not in again
    assert (state.meta(cloud.RAW)["rev"], state.meta(cloud.SERVING)["rev"], state.get(cloud.CURSOR)) == revs
    assert len([p for p in paths if "/logs/" not in p]) == 2 and paths     # the lock and the status (and the run's own logs)
    status = json.loads(state.get(cloud.STATUS))
    assert status["started"] == again["started"] and status["last_change"] == tidy["finished"]
    assert status["totals"] == {"remit_files": 6, "findings": out["detect"]["findings"], "newest_payment": "2026-04-15"}

    # a release that changed the rules re-analyses once with nothing new, and saves what it found for the dashboard
    store, _existed = cloud.load_raw(state)
    store.conn.execute("UPDATE detection_runs SET version='0.9'")
    store.conn.commit()
    cloud.save_raw(state, store)
    store.close()
    redo = cycle(state, client)
    assert "detect" in redo and "store" in redo and "serving" in redo and redo["changed"] is True
    assert "detect" not in cycle(state, client)

    # one new remittance: only that file is fetched, detection runs again and the dashboard's copy changes
    rev = state.meta(cloud.SERVING)["rev"]
    time.sleep(0.01)
    write_remits(root / DATA, [claim(300, svc("99214", "223.65", "76.09", "76.09", "CAS*CO*186*51.71~CAS*CO*45*95.85~"), cfi="16")], prefix="new", start_ctrl=50)
    third = cycle(state, client)
    assert third["ingest"]["remits"] == 1 and third["ingest"]["downloaded"] == 1 and third["detect"]["findings"] >= 4
    assert state.meta(cloud.SERVING)["rev"] != rev
    assert raw_conn(state).execute("SELECT COUNT(*) FROM findings WHERE signal='DOWNCODE_LEVEL_REDUCED'").fetchone()[0] == 4


def test_archive_is_read_once_and_loose_copies_are_not_downloaded(box):
    root, client, state = box
    names = write_remits(root / DATA / "Trizetto", visits_with_downcodes())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in names:
            zf.write(root / DATA / "Trizetto" / n, f"Trizetto/{n}")
    (root / DATA / "Trizetto.zip").write_bytes(buf.getvalue())
    write_remits(root / DATA / "week", [claim(300, svc("99213", "156.66", "76.09", "76.09", "CAS*CO*45*80.57~"), cfi="16")], prefix="w", start_ctrl=70)
    out = cycle(state, client)
    assert out["ingest"]["from_archive"] == 6 and out["ingest"]["remits"] == 7
    assert out["ingest"]["downloaded"] == 1          # the six loose copies of the archive's files were recognised by their hash
    conn = raw_conn(state)
    assert conn.execute("SELECT value FROM meta WHERE key='cloud:zip_done'").fetchone()
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 7


@pytest.mark.parametrize("older_name, newer_name", [("a.RMT", "b.RMT"), ("b.RMT", "a.RMT")])
def test_the_newer_file_wins_a_repeated_payment_whatever_order_they_are_read_in(box, older_name, newer_name):
    root, client, state = box
    folder = root / DATA
    os.makedirs(folder)
    first = remit("".join(clean_visits(1, 2, "99213", "156.66", "76.09", cfi="16")), "152.18", seg_count=99, isa_ctrl="000000007", pay_date="20260415")
    again = remit("".join(clean_visits(1, 3, "99213", "156.66", "76.09", cfi="16")), "228.27", seg_count=99, isa_ctrl="000000007", pay_date="20260415")
    (folder / older_name).write_bytes(first)
    (folder / newer_name).write_bytes(again)
    os.utime(folder / older_name, (1_776_000_000, 1_776_000_000))
    os.utime(folder / newer_name, (1_776_500_000, 1_776_500_000))
    cycle(state, client)
    rows = raw_conn(state).execute("SELECT source_name, superseded FROM transactions ORDER BY source_name").fetchall()
    assert {r[0]: r[1] for r in rows} == {older_name: 1, newer_name: 0}


def test_a_run_out_of_time_saves_what_it_has_and_the_next_run_continues(box, monkeypatch):
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes(), per_file=1)       # 53 files
    store, _ = cloud.load_raw(state)
    from remitwatch.alerts import ALERTS_DDL
    from remitwatch.detect import ensure_schema
    ensure_schema(store.conn)
    store.conn.executescript(ALERTS_DDL + cloud.CLOUD_DDL)
    # the deadline has already passed: everything is listed, nothing is taken, and the Dropbox position is not advanced
    first = cloud.sync_and_ingest(store, client, state, deadline=time.time() - 1, log=lambda *a: None)
    assert first["remaining"] == 53 and first["downloaded"] == 0 and "cursor" not in first
    second = cloud.sync_and_ingest(store, client, state, deadline=time.time() + 600, log=lambda *a: None)
    assert second["remaining"] == 0 and second["remits"] == 53 and second["cursor"]
    assert state.get(cloud.CURSOR) is None           # the position is written by the cycle, after the store is saved
    store.close()

    # a large batch hands detection to a fresh run: the first saves and asks to be continued, the second detects
    monkeypatch.setattr(cloud, "DEFER_DETECT_AFTER_FILES", 5)
    one = cycle(state, client)
    assert one["ingest"]["remits"] == 53 and one["deferred"] == "detection" and "detect" not in one
    assert one["more"] is True and one["progress"] is True and "serving" in one
    two = cycle(state, client)
    assert two["ingest"]["downloaded"] == 0 and two["detect"]["findings"] >= 3 and two["more"] is False
    assert raw_conn(state).execute("SELECT 1 FROM meta WHERE key='cloud:detect_pending'").fetchone() is None


def test_lock_one_cycle_at_a_time_and_a_dead_run_is_taken_over(tmp_path, monkeypatch):
    monkeypatch.delenv("REMITWATCH_MAX_SECONDS", raising=False)
    state = LocalState(str(tmp_path / "state"))
    token = cloud.acquire(state)
    assert token and cloud.acquire(state) is None
    assert cloud.run_cloud_cycle(state, None, email=False) == {"skipped": "another cycle is running"}
    assert cloud.lock_state(state)[0] and cloud.lock_state(state)[1] is None
    cloud.release(state, "someone-else")                     # only the cycle that took the lock can release it
    assert state.meta(cloud.LOCK) is not None
    cloud.release(state, token)
    assert state.meta(cloud.LOCK) is None and cloud.lock_state(state) == (None, None)
    # a lock older than any run can be: reported as a run that died, and taken over by the next one
    token = cloud.acquire(state)
    old = time.time() - cloud.lock_stale_seconds() - 5
    os.utime(os.path.join(state.root, cloud.LOCK), (old, old))
    running, stalled = cloud.lock_state(state)
    assert running is None and stalled and stalled["since"]
    new = cloud.acquire(state)
    assert new and new != token
    cloud.release(state, token)                              # the dead run's token no longer opens it
    assert state.meta(cloud.LOCK) is not None
    cloud.release(state, new)
    with pytest.raises(Conflict):
        state.put("x", b"1")
        state.put("x", b"2", mode="add")
    assert cloud.lock_stale_seconds() >= 360


def test_webhook_check_ignores_the_apps_own_writes(box):
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    assert cloud.has_new_files(state, client) is False           # before the first complete sync, notifications start nothing
    cycle(state, client)
    assert json.loads(state.get(cloud.CURSOR))["root"] == f"/{DATA}"
    assert cloud.has_new_files(state, client) is False
    state.put("status.json", b"{}")                              # the app writing to its own folder
    cloud.record_action(state, {"kind": "alert_ack", "alert_id": "x"})
    (root / DATA / "notes.pdf").write_bytes(b"%PDF")             # a file the app does not read
    assert cloud.has_new_files(state, client) is False
    time.sleep(0.01)
    write_remits(root / DATA, [claim(400, svc("99213", "156.66", "76.09", "76.09", "CAS*CO*45*80.57~"), cfi="16")], prefix="late", start_ctrl=90)
    assert cloud.has_new_files(state, client) is True


# --------------------------------------------------------------------------- the journal and the dashboard's copy

def test_status_changes_show_at_once_survive_and_reach_the_next_run(box, monkeypatch):
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    cycle(state, client)
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root / "RemitWatch-state"))      # the same folder, read as local files
    here, elsewhere = cloud.ServingCopy(), cloud.ServingCopy()
    c = here.connection()
    fid = c.execute("SELECT finding_id FROM findings WHERE signal='DOWNCODE_LEVEL_REDUCED' ORDER BY finding_id").fetchone()[0]
    assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
    assert json.loads(c.execute("SELECT value FROM meta WHERE key='cache:meta'").fetchone()[0])["remits"]["n"] == 6
    c.close()
    elsewhere.connection().close()

    here.record({"kind": "status", "finding_id": fid, "status": "appealed", "notes": "sent 4/20", "actor": "biller"})
    row = lambda sc: sc.connection().execute("SELECT status, notes, appealed_at FROM findings WHERE finding_id=?", (fid,)).fetchone()   # noqa: E731
    assert tuple(row(here))[:2] == ("appealed", "sent 4/20") and row(here)[2]
    assert len(state.list(cloud.ACTIONS)) == 1
    assert row(elsewhere)[0] == "open"                 # another instance has not looked at the journal yet
    elsewhere.ensure(force=True)
    assert row(elsewhere)[0] == "appealed"
    # reading the journal again does not apply an entry twice
    here.ensure(force=True)
    elsewhere.ensure(force=True)
    events = here.connection().execute("SELECT COUNT(*) FROM finding_events WHERE finding_id=? AND kind='manual'", (fid,)).fetchone()[0]
    assert events == 1

    # the next run folds the journal into the store, publishes a new copy and clears the journal; a person's status set
    # since the last analysis has the run analyse again, so the stored work states catch up (the review of unit C1)
    rev = state.meta(cloud.SERVING)["rev"]
    time.sleep(0.01)
    out = cycle(state, client)
    assert out["actions_folded"] == 1 and out.get("people_changed") and "detect" in out and state.list(cloud.ACTIONS) == []
    assert state.meta(cloud.SERVING)["rev"] != rev
    conn = raw_conn(state)
    assert conn.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "appealed"
    assert conn.execute("SELECT COUNT(*) FROM finding_events WHERE finding_id=? AND kind='manual'", (fid,)).fetchone()[0] == 1
    fresh = cloud.ServingCopy()
    assert row(fresh)[0] == "appealed"
    old_path = here.path
    here.ensure(force=True)                            # picks up the new copy under a new file name; the old file is removed
    assert here.path != old_path and not os.path.exists(old_path) and row(here)[0] == "appealed"

    # detection run again keeps the work recorded by people
    out = cycle(state, client, force_detect=True)
    assert out["detect"]["findings"] >= 3
    assert raw_conn(state).execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "appealed"


def test_dashboard_copy_is_empty_but_working_before_the_first_load_and_without_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    for k in ("DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "REMITWATCH_STATE_DIR"):
        monkeypatch.delenv(k, raising=False)
    sc = cloud.ServingCopy()
    assert sc.state() is None
    assert sc.connection().execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 0
    assert sc.status() == {"configured": False}
    with pytest.raises(RuntimeError):
        sc.record({"kind": "alert_ack", "alert_id": "x"})
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
    assert sc.state() is not None
    assert sc.connection().execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 0
    st = sc.status()
    assert st["configured"] and st["last_cycle"] is None and st["has_data"] is False and st["running"] is None


def test_packets_are_kept_as_files(tmp_path):
    state = LocalState(str(tmp_path / "state"))
    pid = cloud.save_packet(state, {"packet_id": "abc123", "finding_id": "F1", "created_at": "2026-11-12T10:00:00+00:00", "mode": "template",
                                    "subject": "Appeal", "note_name": "note.pdf", "letter_full": "Patient: SAMPLE PAT", "letter_redacted": "Patient: [name]"},
                            b"%PDF-1.4 packet")
    assert pid == "F1.abc123"
    assert cloud.get_packet(state, pid)["letter"] == "Patient: [name]"
    assert cloud.get_packet(state, pid, reveal=True)["letter"] == "Patient: SAMPLE PAT"
    assert cloud.get_packet(state, pid, with_pdf=True)["pdf"] == b"%PDF-1.4 packet"
    assert [p["packet_id"] for p in cloud.list_packets(state, "F1")] == [pid] and cloud.list_packets(state, "F2") == []
    cloud.mark_packet_emailed(state, pid, "billing@example.com")
    assert cloud.list_packets(state, "F1")[0]["emailed_to"] == "billing@example.com"
    for bad in ("../../lock", "F1/../x.y", "nodot", ""):
        assert cloud.get_packet(state, bad) is None


# --------------------------------------------------------------------------- the web layer in serverless mode

@pytest.fixture
def site(box, monkeypatch):
    """The API in serverless mode over a loaded state folder, with a password and a scheduler secret."""
    from fastapi.testclient import TestClient

    from remitwatch import api
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    cycle(state, client)
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.delenv("REMITWATCH_ALLOW_OPEN", raising=False)       # the deployed site: never a developer's machine
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root / "RemitWatch-state"))
    monkeypatch.setenv("CRON_SECRET", "s3cret-value-for-the-scheduler")
    monkeypatch.setenv("REMITWATCH_PASSWORD", PW)
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    auth = {"Authorization": "Basic " + base64.b64encode(f"oda:{PW}".encode()).decode()}
    return TestClient(api.app), auth, api, state


def test_site_is_closed_until_a_password_is_set(site, monkeypatch):
    tc, auth, api, _state = site
    monkeypatch.setattr(api, "PASSWORD", "")
    assert tc.get("/", follow_redirects=False).headers["location"] == "/setup"
    assert tc.get("/setup").status_code == 200
    assert tc.get("/api/summary").status_code == 503 and tc.get("/api/findings").status_code == 503
    locked = tc.get("/api/setup/status").json()
    assert locked["locked"] and [c["key"] for c in locked["checks"]] == ["password"] and "webhook_url" not in locked
    assert tc.get("/api/cron/cycle").status_code == 401                 # the scheduler address is never open
    assert tc.post("/api/setup/dropbox-token", json={"code": "x"}, headers={"X-Requested-With": "remitwatch"}).status_code == 503
    monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")                    # a developer's own machine may opt in to running open
    assert tc.get("/api/summary").status_code == 200
    monkeypatch.delenv("REMITWATCH_ALLOW_OPEN")
    monkeypatch.setattr(api, "PASSWORD", PW)
    assert tc.get("/api/summary").status_code == 401 and tc.get("/setup").status_code == 401
    assert tc.get("/api/summary", headers=auth).status_code == 200 and tc.get("/setup", headers=auth).status_code == 200
    h = tc.get("/api/health").json()
    assert h["mode"] == "serverless" and h["runtime"]["in_memory_store"] is True and h["selftest"]["ok"] is True
    assert tc.get("/robots.txt").text.startswith("User-agent: *\nDisallow: /")


def test_dashboard_reads_the_copy_and_changes_go_through_the_journal(site):
    tc, auth, _api, state = site
    xhr = dict(auth, **{"X-Requested-With": "remitwatch"})
    meta = tc.get("/api/meta", headers=auth).json()
    assert meta["mode"] == "serverless" and meta["remits"]["n"] == 6 and meta["lines"]["n"] == 53
    listing = tc.get("/api/findings?signal=DOWNCODE_LEVEL_REDUCED", headers=auth).json()
    assert listing["total"] == 3
    fid = listing["items"][0]["finding_id"]
    detail = tc.get(f"/api/findings/{fid}", headers=auth).json()
    assert detail["claim"]["patient"] == "PS" and "patient_last" not in detail["claim"] and len(detail["lines"]) == 1 and detail["remit"]
    assert tc.get("/api/breakdown?dim=payer&family=downcoding", headers=auth).json()["rows"][0]["lines"] == 53
    assert tc.post(f"/api/findings/{fid}/status", json={"status": "appealed", "notes": "faxed"}, headers=xhr).json() == {"ok": True}
    assert tc.get(f"/api/findings/{fid}", headers=auth).json()["finding"]["status"] == "appealed"
    assert len(state.list(cloud.ACTIONS)) == 1
    assert tc.post("/api/findings/nope/status", json={"status": "appealed"}, headers=xhr).status_code == 404
    others = [i["finding_id"] for i in listing["items"][1:]]
    assert tc.post("/api/findings/bulk-status", json={"ids": others + ["nope"], "status": "dismissed", "notes": "below the cost to chase"},
                   headers=xhr).json()["updated"] == 2           # letting items go needs a reason (C1)
    assert tc.get("/api/findings?signal=DOWNCODE_LEVEL_REDUCED&status=dismissed", headers=auth).json()["total"] == 2
    csv_text = tc.get("/api/findings.csv?status=all", headers=auth).text
    assert csv_text.splitlines()[0].startswith("finding_id,") and len(csv_text.splitlines()) > 3
    st = tc.get("/api/sync/status", headers=auth).json()
    assert st["mode"] == "serverless" and st["has_data"] and st["cron_ready"] and st["last_cycle"]["finished"] and not st["running"]
    assert st["memory_mb"]["peak"]


def test_provider_tables_are_built_by_the_run_served_from_the_copy_and_rebuilt_after_an_upgrade(site, box, monkeypatch):
    from remitwatch import activity
    tc, auth, _api, state = site
    _root, client, _state = box
    first = json.loads(state.get(cloud.STATUS))
    assert first["activity"]["people"] == 1 and first["memory_mb"]["activity"]
    ov = tc.get("/api/activity/overview", headers=auth).json()
    assert ov["ready"] is True and len(ov["providers"]) == 1 and ov["providers"][0]["visits"] >= 1
    assert tc.get("/api/activity/trend", headers=auth).json()["ready"] is True
    assert tc.get("/api/activity/recent", headers=auth).json()["providers"] == []
    assert tc.get("/api/activity/overview").status_code == 401
    # the chain's last run works out the Results figures the run that analysed left to it (cloud.tidy_due)
    assert "results" in (first.get("tidy") or []) and "activity" not in cycle(state, client)
    # nothing new in Dropbox: the tables are not rebuilt and nothing is uploaded again
    idle = cycle(state, client)
    assert "activity" not in idle and idle["changed"] is False
    # a release that changes how the tables are built: the next run rebuilds them and saves, with no new file and no detection
    monkeypatch.setattr(activity, "ACTIVITY_VERSION", "next")
    monkeypatch.setattr(activity, "READABLE_VERSIONS", {"next"})       # an upgrade whose old tables cannot be read
    assert tc.get("/api/activity/overview", headers=auth).json()["ready"] is False          # the old layout is not read as if it were the new
    rev = state.meta(cloud.SERVING)["rev"]
    time.sleep(0.01)
    up = cycle(state, client)
    assert up["activity"]["people"] == 1 and "detect" not in up and up["changed"] is True and state.meta(cloud.SERVING)["rev"] != rev
    again = cycle(state, client)
    assert "activity" not in again and again["changed"] is False


def test_scheduler_address_runs_one_cycle_and_needs_the_secret(site, monkeypatch):
    tc, auth, api, state = site
    assert tc.get("/api/cron/cycle").status_code == 401
    assert tc.get("/api/cron/cycle", headers={"Authorization": "Bearer wrong"}).status_code == 401
    calls = []
    monkeypatch.setattr(cloud, "trigger_cycle", lambda base, trigger="webhook", delay=0, **kw: calls.append((base, trigger, delay)) or True)
    cloud.record_action(state, {"kind": "alert_ack", "alert_id": "none"})
    out = tc.get("/api/cron/cycle", headers={"Authorization": "Bearer s3cret-value-for-the-scheduler"}).json()
    assert out["trigger"] == "cron" and out["actions_folded"] == 1 and out["more"] is False and calls == []
    assert out["ingest"] == {"skipped": "Dropbox credentials are not configured"}
    # the button starts a run through the same address, on the site's own public name (a press: the owner's decision 1;
    # each press below stands for another day, so the hold a press keeps until its run starts is left out)
    monkeypatch.setattr(cloud, "PRESS_HOLD_SECONDS", 0)
    xhr = dict(auth, **{"X-Requested-With": "remitwatch"})
    assert tc.post("/api/sync/run", headers=xhr).json()["started"] is True
    assert calls == [("http://testserver", "button", 0)]
    monkeypatch.setenv("VERCEL_ENV", "production")
    monkeypatch.setenv("VERCEL_PROJECT_PRODUCTION_URL", "remitwatch.example.com")
    tc.post("/api/sync/run", headers=xhr)
    assert calls[-1][0] == "https://remitwatch.example.com"
    monkeypatch.setattr(cloud, "trigger_cycle", lambda *a, **k: False)
    # the run could not be asked for although the secret is set: a 502 that does not blame the secret (review hook-r2-6)
    refused = tc.post("/api/sync/run", headers=xhr)
    assert refused.status_code == 502 and "CRON_SECRET is not set" not in refused.json()["detail"], refused.text
    # the site's own pages may also call it with the login, but only with the header a cross-site page cannot send:
    # a browser attaches a saved login to requests another site's page causes, a GET for an image included
    assert tc.post("/api/cron/cycle", headers=auth).status_code == 400 and tc.get("/api/cron/cycle", headers=auth).status_code == 400
    assert tc.post("/api/cron/cycle", headers=xhr).status_code == 200


def test_webhook_is_verified_and_starts_no_run_on_vercel(site, monkeypatch):
    """The notification is still verified (a bad signature is a 403), but on Vercel it starts nothing: the site analyses
    only when someone presses Run the analysis now (the owner's decision 1, 2026-11-26; until then a notification with
    new files started a run)."""
    tc, _auth, api, _state = site
    monkeypatch.setenv("DROPBOX_APP_SECRET", "appsecret")
    assert tc.get("/api/dropbox/webhook?challenge=abc123").text == "abc123"
    body = b'{"list_folder": {"accounts": ["dbid:x"]}}'
    seen = []
    monkeypatch.setattr(cloud, "trigger_cycle", lambda *a, **k: seen.append(a) or True)
    assert tc.post("/api/dropbox/webhook", content=body, headers={"X-Dropbox-Signature": "bad"}).status_code == 403
    assert seen == []
    sig = hmac.new(b"appsecret", body, hashlib.sha256).hexdigest()
    assert tc.post("/api/dropbox/webhook", content=body, headers={"X-Dropbox-Signature": sig}).text == "ok"
    assert seen == []


def test_setup_checklist_reports_what_is_missing(site, monkeypatch):
    tc, auth, _api, _state = site
    s = tc.get("/api/setup/status", headers=auth).json()
    by = {c["key"]: c for c in s["checks"]}
    assert by["password"]["ok"] and by["cron_secret"]["ok"] and by["dropbox_app"]["ok"] is False and by["runtime"]["ok"]
    assert s["ready"] is False and s["connect_needed"] is False and "authorize_url" not in s
    assert s["webhook_url"] == "http://testserver/api/dropbox/webhook" and s["has_data"] and s["last_cycle"]["finished"]
    monkeypatch.setenv("CRON_SECRET", "short")
    by = {c["key"]: c for c in tc.get("/api/setup/status", headers=auth).json()["checks"]}
    assert by["cron_secret"]["ok"] is False and "16 characters" in by["cron_secret"]["detail"]
    monkeypatch.setenv("DROPBOX_APP_KEY", "key123")
    monkeypatch.setenv("DROPBOX_APP_SECRET", "sec")
    s = tc.get("/api/setup/status", headers=auth).json()
    assert s["connect_needed"] is True and "client_id=key123" in s["authorize_url"] and "token_access_type=offline" in s["authorize_url"]
    xhr = dict(auth, **{"X-Requested-With": "remitwatch"})
    assert tc.post("/api/setup/dropbox-token", json={"code": ""}, headers=xhr).status_code == 400
    from remitwatch.dropbox_sync import DropboxClient
    monkeypatch.setattr(DropboxClient, "exchange_code", staticmethod(lambda k, s_, c: {"refresh_token": "RT", "scope": "account_info.read files.metadata.read files.content.read"}))
    got = tc.post("/api/setup/dropbox-token", json={"code": "abc"}, headers=xhr)
    assert got.json() == {"refresh_token": "RT", "missing_permissions": ["files.content.write"]} and got.headers["cache-control"] == "no-store"


def test_the_setup_checklist_says_this_site_sends_no_faxes_while_the_server_does(site, monkeypatch):
    """The fax line's settings copied to the Vercel site: its checklist says the server sends the faxes and this site sends
    none (REMITWATCH_FAX_SENDER), as a note, not a fault; named as the sender, it is the one that sends."""
    tc, auth, _api, _state = site
    for k, v in {"SRFAX_ACCESS_ID": "100", "SRFAX_ACCESS_PWD": "invented-fax-pw", "SRFAX_CALLER_ID": "2705550101",
                 "SRFAX_SENDER_EMAIL": "fax-notices@example.com"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("REMITWATCH_FAX_SENDER", raising=False)
    s = tc.get("/api/setup/status", headers=auth).json()
    fx = next(c for c in s["checks"] if c["key"] == "fax")
    assert fx["ok"] is None and fx["fix"] == "" and "sent by the practice's server, not by this site" in fx["detail"]
    assert s["fax"]["sends"] is False and s["fax"]["not_here"].startswith("Faxes are sent by the practice's server")
    monkeypatch.setenv("REMITWATCH_FAX_SENDER", "serverless")
    s = tc.get("/api/setup/status", headers=auth).json()
    fx = next(c for c in s["checks"] if c["key"] == "fax")
    assert fx["ok"] is True and fx["detail"].startswith("set: faxes go out from") and s["fax"] == {"configured": True, "sends": True, "not_here": None}


def test_missing_permission_is_reported_in_plain_words():
    from remitwatch.dropbox_sync import DropboxAuthError, DropboxClient

    class Reply:
        status_code = 401
        headers: dict = {}
        text = json.dumps({"error_summary": "missing_scope/..", "error": {".tag": "missing_scope", "required_scope": "files.content.write"}})

    class Session:
        calls = 0

        def post(self, *a, **k):
            Session.calls += 1
            return Reply()

    c = DropboxClient("k", "s", "r", session=Session())
    c._token, c._token_exp = "t", time.time() + 3600
    with pytest.raises(DropboxAuthError) as err:
        c.upload("/x", b"1")
    assert "files.content.write" in str(err.value) and Session.calls == 1        # no retry: it cannot succeed


# --------------------------------------------------------------------------- what an independent review found

def test_an_unreadable_file_is_remembered_and_starts_nothing_again(box, monkeypatch):
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    cycle(state, client)
    time.sleep(0.01)
    (root / DATA / "Claim Status 11-2-26.xlsx").write_bytes(b"this is not a spreadsheet")
    position, store_rev = state.get(cloud.CURSOR), state.meta(cloud.RAW)["rev"]
    assert cloud.has_new_files(state, client) is True
    out = cycle(state, client)
    assert out["ingest"]["errors"] == 1 and out["ingest"]["failed"] == ["Claim Status 11-2-26.xlsx (could not be read)"]
    assert out["ingest"]["download_errors"] == 0 and "detect" not in out and out["more"] is False
    # the position moved past it and the store remembers it, so neither the next run nor a notification asks for it again
    assert state.get(cloud.CURSOR) != position and state.meta(cloud.RAW)["rev"] != store_rev
    assert cloud.has_new_files(state, client) is False
    read: list = []
    real_get = client.download_bytes
    client.download_bytes = lambda path, *a, **kw: (read.append(path), real_get(path, *a, **kw))[1]
    again = cycle(state, client)
    del client.download_bytes
    assert again["ingest"]["downloaded"] == 0 and again["ingest"]["errors"] == 0
    # the store and a few small state files (status.json, which the release reads for the image it saved, the how-to
    # boxes, the serving mark, the position (once more for the run's log of the feed positions), the mail marks, the
    # lock), and the run's own logs, never the bad file
    assert len([p for p in read if "/logs/" not in p]) <= 10 and not any("Claim Status" in p for p in read), read
    # a file far larger than any remittance is not read at all
    monkeypatch.setattr(cloud, "MAX_FILE_BYTES", 200)
    time.sleep(0.01)
    write_remits(root / DATA, clean_visits(500, 3, "99213", "156.66", "76.09", cfi="16"), prefix="huge", start_ctrl=120)
    big = cycle(state, client)
    assert big["ingest"]["failed"] == ["huge000.RMT (too large)"] and big["ingest"]["downloaded"] == 0 and big["ingest"]["remits"] == 0
    assert cloud.has_new_files(state, client) is False


def test_an_ar_report_in_the_data_folder_is_read_as_a_report_and_remembered(box):
    """An A/R report in the data folder is read by its own reader (remitwatch.ema_reports): it becomes the current A/R
    snapshot, none of its rows goes to the weekly exports' table, and the file is remembered as seen, so neither a listing
    of what changed nor a listing of the whole folder fetches it again."""
    from remitwatch import ema_reports
    from tests import ema_fixtures as F
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    folder = root / DATA / "AR and Collections Reports from EMA"
    folder.mkdir(parents=True)
    rows = [F.ar_row(claim=F.claim_id(i), link=F.link_no(i), svc=__import__("datetime").date(2026, 10, 5)) for i in range(1, 5)]
    data = F.ar_xlsx(rows)
    (folder / "AR 2026.xlsx").write_bytes(data)
    out = cycle(state, client)
    assert (out["ingest"]["downloaded"], out["ingest"]["remits"], out["ingest"]["ema"]) == (7, 6, 1)
    assert out["ingest"]["failed"] == [] and out["ingest"]["errors"] == 0
    conn = raw_conn(state)
    fid = hashlib.sha256(data).hexdigest()
    assert tuple(conn.execute("SELECT status, report FROM ema_report_files WHERE file_id=?", (fid,)).fetchone()) == ("current", "ar_report")
    assert conn.execute("SELECT COUNT(*) FROM ema_rows").fetchone()[0] == 0 and conn.execute("SELECT COUNT(*) FROM ema_ar").fetchone()[0] == 4
    assert conn.execute("SELECT kind FROM files WHERE sha256=?", (fid,)).fetchone()[0] == "ema:ar"
    assert any(p.endswith("AR 2026.xlsx") for (p,) in conn.execute("SELECT path FROM dropbox_seen"))
    assert ema_reports.catalog(conn)["files"][0]["via"] == "dropbox"
    again = cycle(state, client)
    assert again["ingest"]["mode"] == "delta" and again["ingest"]["downloaded"] == 0
    state.delete(cloud.CURSOR)                          # Dropbox dropped the position: the whole folder is listed again
    full = cycle(state, client)
    assert (full["ingest"]["mode"], full["ingest"]["downloaded"], full["ingest"]["ema"]) == ("full", 0, 0)


def test_a_report_in_the_first_load_archive_is_read_once_and_its_loose_copy_is_not_fetched(box):
    """The same report inside the archive read on the first load: it is read as a report from the archive, and its loose
    copy in the folder (the same bytes) is passed over without a download."""
    from tests import ema_fixtures as F
    root, client, state = box
    names = write_remits(root / DATA / "Trizetto", visits_with_downcodes())
    rows = [F.ar_row(claim=F.claim_id(i), link=F.link_no(i), svc=__import__("datetime").date(2026, 10, 5)) for i in range(1, 5)]
    report = F.ar_xlsx(rows)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in names:
            zf.write(root / DATA / "Trizetto" / n, f"Trizetto/{n}")
        zf.writestr("Reports/AR 2026.xlsx", report)
    (root / DATA / "Trizetto.zip").write_bytes(buf.getvalue())
    (root / DATA / "Reports").mkdir()
    (root / DATA / "Reports" / "AR 2026.xlsx").write_bytes(report)
    out = cycle(state, client)
    assert (out["ingest"]["from_archive"], out["ingest"]["remits"], out["ingest"]["ema"], out["ingest"]["downloaded"]) == (7, 6, 1, 0)
    conn = raw_conn(state)
    assert [tuple(r) for r in conn.execute("SELECT status FROM ema_report_files")] == [("current",)]
    assert conn.execute("SELECT COUNT(*) FROM dropbox_seen").fetchone()[0] == 14          # the seven archived files and their loose copies
    assert conn.execute("SELECT COUNT(*) FROM ema_rows").fetchone()[0] == 0


def test_a_download_that_may_work_later_holds_the_position_and_one_that_cannot_does_not(box):
    import requests
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    cycle(state, client)
    time.sleep(0.01)
    write_remits(root / DATA, [claim(300, svc("99214", "223.65", "76.09", "76.09", "CAS*CO*186*51.71~CAS*CO*45*95.85~"), cfi="16")], prefix="late", start_ctrl=50)
    position = state.get(cloud.CURSOR)
    client.broken = {"late000": requests.exceptions.ConnectionError("connection dropped")}
    out = cycle(state, client)
    assert out["ingest"]["download_errors"] == 1 and out["ingest"]["remits"] == 0 and state.get(cloud.CURSOR) == position
    client.broken = {}
    out = cycle(state, client)
    assert out["ingest"]["remits"] == 1 and out["detect"]["findings"] >= 4 and state.get(cloud.CURSOR) != position
    # Dropbox refusing the file itself is final: it is noted, remembered and passed over
    time.sleep(0.01)
    write_remits(root / DATA, clean_visits(600, 1, "99213", "156.66", "76.09", cfi="16"), prefix="locked", start_ctrl=60)
    client.broken = {"locked000": RuntimeError("download id:x failed 409: path/restricted_content/")}
    position = state.get(cloud.CURSOR)
    out = cycle(state, client)
    assert out["ingest"]["failed"] == ["locked000.RMT (cannot be downloaded)"] and out["ingest"]["download_errors"] == 0
    assert state.get(cloud.CURSOR) != position and cloud.has_new_files(state, client) is False


def test_the_store_is_saved_before_the_dashboard_copy_and_a_copy_left_behind_is_rebuilt(box, monkeypatch):
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    cycle(state, client)
    rev = state.meta(cloud.SERVING)["rev"]
    assert json.loads(state.get(cloud.SERVING_MARK))["data_rev"] == "1"
    time.sleep(0.01)
    write_remits(root / DATA, [claim(300, svc("99214", "223.65", "76.09", "76.09", "CAS*CO*186*51.71~CAS*CO*45*95.85~"), cfi="16")], prefix="new", start_ctrl=50)
    real = cloud.save_serving
    monkeypatch.setattr(cloud, "save_serving", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("upload failed")))
    with pytest.raises(RuntimeError):
        cycle(state, client)
    # the run died after the store was saved: the record has the new finding, the dashboard still shows the old copy
    assert raw_conn(state).execute("SELECT COUNT(*) FROM findings WHERE signal='DOWNCODE_LEVEL_REDUCED'").fetchone()[0] == 4
    assert state.meta(cloud.SERVING)["rev"] == rev and json.loads(state.get(cloud.STATUS))["error"].startswith("RuntimeError")
    assert state.meta(cloud.LOCK) is None
    monkeypatch.setattr(cloud, "save_serving", real)
    # nothing new to read, but the copy is behind the store: it is rebuilt. The run that died had analysed and left the
    # Results figures to the chain's next run (cloud.tidy_due): this run works them out, so the store is saved again for
    # them alone, and the copy carries the store's newest data_rev
    out = cycle(state, client)
    assert out["ingest"]["remits"] == 0 and "detect" not in out and "serving" in out and "results" in out
    assert state.meta(cloud.SERVING)["rev"] != rev and json.loads(state.get(cloud.SERVING_MARK))["data_rev"] == "3"
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root / "RemitWatch-state"))
    assert cloud.ServingCopy().connection().execute("SELECT COUNT(*) FROM findings WHERE signal='DOWNCODE_LEVEL_REDUCED'").fetchone()[0] == 4
    assert "serving" not in cycle(state, client)        # and not rebuilt again after that


def test_a_status_for_a_finding_the_store_does_not_hold_is_kept_not_dropped(box):
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    cycle(state, client)
    fid = raw_conn(state).execute("SELECT finding_id FROM findings WHERE signal='DOWNCODE_LEVEL_REDUCED' LIMIT 1").fetchone()[0]
    cloud.record_action(state, {"kind": "status", "finding_id": fid, "status": "appealed", "actor": "biller"})
    kept = cloud.record_action(state, {"kind": "status", "finding_id": "not-in-the-store-yet", "status": "appealed", "actor": "biller"})
    cloud.record_action(state, {"kind": "bulk_status", "ids": [fid, "also-missing"], "status": "in_progress", "actor": "biller"})
    old = f"{cloud.ACTIONS}/20200101T000000000000-abc123.json"       # recorded long ago and never matched: given up
    state.put(old, json.dumps({"kind": "status", "finding_id": "gone-for-good", "status": "lost", "at": "2020-01-01T00:00:00+00:00"}).encode())
    out = cycle(state, client)
    assert out["actions_folded"] == 1 and out["actions_waiting"] == 3
    left = sorted(m["name"] for m in state.list(cloud.ACTIONS))
    assert len(left) == 2 and kept in left and old not in left
    assert client.calls.get("delete_batch", 0) >= 1                  # cleared in one call, not one call per entry
    assert raw_conn(state).execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "in_progress"
    assert cloud.expired(old) and not cloud.expired(kept)


def test_alert_mail_and_the_weekly_report_go_out_once(box, monkeypatch):
    from remitwatch import report
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    sent: list[str] = []
    working = {"on": False}

    def fake_email(text, subject="RemitWatch summary"):
        if not working["on"]:
            return False                                             # mail is not set up yet
        sent.append(subject)
        return True
    monkeypatch.setattr(report, "email_report", fake_email)
    run = lambda: cloud.run_cloud_cycle(state, client, budget_s=600, email=True, log=lambda *a: None)      # noqa: E731
    first = run()
    assert first["alerts"]["new"] >= 1 and first["notified"]["sent"] == 0 and sent == []
    # the weekly report waits for the Results figures the chain's last run works out, and goes out with that run (mail is
    # not set up yet: nothing is sent)
    assert first["report_waits"] == "results" and "results" in first["tidy"]
    last = run()
    assert "results" in last and "report_emailed" in last and sent == []
    working["on"] = True                                             # mail is set up a day later
    second = run()
    assert second["notified"]["sent"] >= 1 and len(sent) == 1 and sent[0].startswith("RemitWatch alert")
    assert "store" not in second                                     # an idle run: what was mailed is kept in its own small file
    marks = json.loads(state.get(cloud.MARKS))
    assert marks["alerts"] and marks["last_report"]
    for _ in range(3):
        again = run()
        assert again["notified"] == {"sent": 0}
    assert len(sent) == 1                                            # four idle runs later, still one mail
    # the report is due again after a week, and then goes out once
    marks["last_report"] = "2026-01-01T00:00:00+00:00"
    state.put(cloud.MARKS, json.dumps(marks).encode())
    run()
    run()
    assert [s for s in sent if "summary" in s.lower()] == ["RemitWatch summary"] and len(sent) == 2


def test_notifications_do_not_restart_a_run_that_failed_or_died(box):
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    cycle(state, client)
    time.sleep(0.01)
    write_remits(root / DATA, clean_visits(700, 1, "99213", "156.66", "76.09", cfi="16"), prefix="more", start_ctrl=80)
    assert cloud.webhook_should_start(state, client) is True
    ok = json.loads(state.get(cloud.STATUS))
    state.put(cloud.STATUS, json.dumps(dict(ok, error="OperationalError: boom", finished=cloud._now())).encode())
    assert cloud.webhook_should_start(state, client) is False        # the run just failed: its own writes must not restart it
    state.put(cloud.STATUS, json.dumps(dict(ok, error="OperationalError: boom", finished="2026-01-01T00:00:00+00:00")).encode())
    assert cloud.webhook_should_start(state, client) is True         # long ago: worth another try
    token = cloud.acquire(state)
    assert cloud.webhook_should_start(state, client) is False        # a run is going
    old = time.time() - cloud.lock_stale_seconds() - 5
    os.utime(os.path.join(str(root), "RemitWatch-state", cloud.LOCK), (old, old))
    assert cloud.webhook_should_start(state, client) is False        # a run died: left to the daily run or a person
    cloud.release(state, token)
    # a check that cannot be made is not a reason to start a run, unless Dropbox says the position is gone
    real = client._rpc
    client._rpc = lambda endpoint, body: (_ for _ in ()).throw(RuntimeError("Dropbox files/list_folder/continue failed 500"))
    assert cloud.has_new_files(state, client) is False
    client._rpc = lambda endpoint, body: (_ for _ in ()).throw(RuntimeError("Dropbox files/list_folder/continue failed 409: reset/"))
    assert cloud.has_new_files(state, client) is True
    client._rpc = lambda endpoint, body: (_ for _ in ()).throw(ConnectionResetError("Connection reset by peer"))
    assert cloud.has_new_files(state, client) is False               # a dropped connection is not Dropbox's "reset"
    client._rpc = real


def test_runs_follow_one_another_only_so_many_times_and_only_while_getting_somewhere(site, monkeypatch):
    tc, _auth, _api, _state = site
    bearer = {"Authorization": "Bearer s3cret-value-for-the-scheduler"}
    calls = []
    monkeypatch.setattr(cloud, "trigger_cycle", lambda base, trigger="webhook", delay=0, **kw: calls.append((trigger, delay, kw)) or True)
    monkeypatch.setattr(cloud, "run_cloud_cycle", lambda *a, **k: {"more": True, "progress": True})
    assert tc.get("/api/cron/cycle?hop=3", headers=bearer).json()["continued"] is True
    assert calls == [("continue", 0, {"hop": 4})]
    halted = tc.get(f"/api/cron/cycle?hop={cloud.MAX_HOPS}", headers=bearer).json()
    assert "halted" in halted and "continued" not in halted and len(calls) == 1
    monkeypatch.setattr(cloud, "run_cloud_cycle", lambda *a, **k: {"more": True, "progress": False})
    assert "continued" not in tc.get("/api/cron/cycle", headers=bearer).json() and len(calls) == 1
    # a file that could not be fetched is tried twice more, a minute and a half apart, and then left to the daily run
    monkeypatch.setattr(cloud, "run_cloud_cycle", lambda *a, **k: {"more": False, "ingest": {"download_errors": 1}})
    tc.get("/api/cron/cycle", headers=bearer)
    tc.get("/api/cron/cycle?hop=1", headers=bearer)
    assert calls[1:] == [("retry", 90, {"hop": 1}), ("retry", 90, {"hop": 2})]
    assert "continued" not in tc.get("/api/cron/cycle?hop=2", headers=bearer).json() and len(calls) == 3


def test_dropbox_client_asks_again_when_told_to_and_fails_fast_when_asked_to(monkeypatch):
    from remitwatch.dropbox_sync import DropboxClient
    from remitwatch.state import state_from_env

    class Reply:
        def __init__(self, status, text):
            self.status_code, self.text, self.headers = status, text, {}

        def json(self):
            return json.loads(self.text)

    class Session:
        def __init__(self, replies):
            self.replies, self.calls = list(replies), 0

        def post(self, *a, **k):
            self.calls += 1
            return self.replies.pop(0)

    monkeypatch.setattr(time, "sleep", lambda s: None)
    busy = Reply(409, '{"error_summary": "too_many_write_operations/..", "error": {".tag": "too_many_write_operations"}}')
    s = Session([busy, busy, Reply(200, '{"rev": "0123456789ab", "size": 1}')])
    c = DropboxClient("k", "s", "r", session=s)
    c._token, c._token_exp = "t", time.time() + 3600
    assert c.upload("/x", b"1")["rev"] == "0123456789ab" and s.calls == 3
    s = Session([Reply(503, "busy")])
    quick = DropboxClient("k", "s", "r", session=s, attempts=1, timeout=8)
    quick._token, quick._token_exp = "t", time.time() + 3600
    with pytest.raises(RuntimeError):
        quick.get_metadata("/x")
    assert s.calls == 1
    for k, v in (("DROPBOX_APP_KEY", "k"), ("DROPBOX_APP_SECRET", "s"), ("DROPBOX_REFRESH_TOKEN", "r")):
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("REMITWATCH_STATE_DIR", raising=False)
    assert state_from_env(fast=True).client.attempts == 1 and state_from_env().client.attempts == 6


def test_follow_up_review_points(box, monkeypatch):
    """Four things a second look at the fixes turned up."""
    import requests

    from remitwatch import report
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    sent: list[str] = []
    monkeypatch.setattr(report, "email_report", lambda text, subject="RemitWatch summary": sent.append(subject) or True)
    run = lambda **kw: cloud.run_cloud_cycle(state, client, budget_s=600, email=True, log=lambda *a: None, **kw)     # noqa: E731
    run()
    alert_mails = lambda: [s for s in sent if s.startswith("RemitWatch alert")]      # noqa: E731
    assert len(alert_mails()) == 1

    # 1. a bulk change with one finding missing: the others are written and saved now, and not saved again on every run
    fids = [r[0] for r in raw_conn(state).execute("SELECT finding_id FROM findings WHERE signal='DOWNCODE_LEVEL_REDUCED'")]
    cloud.record_action(state, {"kind": "bulk_status", "ids": fids + ["gone-since-the-click"], "status": "dismissed", "actor": "b"})
    out = run()
    assert out["actions_folded"] == 0 and out["actions_waiting"] == 1 and "store" in out and "serving" in out
    assert raw_conn(state).execute("SELECT COUNT(*) FROM findings WHERE status='dismissed'").fetchone()[0] == len(fids)
    if out.get("tidy"):
        run()                   # the chain's last run (the Results figures the run that analysed left to it)
    idle = run()
    assert idle["actions_waiting"] == 1 and "store" not in idle and "serving" not in idle

    # 2. an alert that cleared and is raised again is a new alert and is mailed again
    def set_feed(days_ago: int) -> None:
        from datetime import date, timedelta
        d = (date.today() - timedelta(days=days_ago)).isoformat()
        store, _ = cloud.load_raw(state)
        store.conn.execute("UPDATE transactions SET payment_date=?", (d,))
        store.conn.execute("UPDATE files SET ingested_at=?", (d + "T00:00:00+00:00",))
        store.conn.commit()
        cloud.save_raw(state, store)
        store.close()
    set_feed(0)
    cleared = run()
    assert cleared["alerts"]["cleared"] >= 1 and len(alert_mails()) == 1
    set_feed(40)
    time.sleep(1.1)                                 # the alert's own timestamps have one-second resolution
    back = run()
    assert back["alerts"]["new"] >= 1 and back["notified"]["sent"] >= 1 and len(alert_mails()) == 2
    run()
    assert len(alert_mails()) == 2

    # 3. a download that keeps timing out leaves the position where it was; the run's own writes must not restart it
    time.sleep(0.01)
    write_remits(root / DATA, clean_visits(800, 1, "99213", "156.66", "76.09", cfi="16"), prefix="slow", start_ctrl=140)
    client.broken = {"slow000": requests.exceptions.ReadTimeout("timed out")}
    out = run()
    assert out["ingest"]["download_errors"] == 1 and "error" not in json.loads(state.get(cloud.STATUS))
    assert cloud.has_new_files(state, client) is True and cloud.webhook_should_start(state, client) is False
    client.broken = {}

    # 4. the dashboard reads through a client that gives up at once and writes through one that tries again
    for k, v in (("DROPBOX_APP_KEY", "k"), ("DROPBOX_APP_SECRET", "s"), ("DROPBOX_REFRESH_TOKEN", "r")):
        monkeypatch.setenv(k, v)
    sc = cloud.ServingCopy()
    assert sc.state().client.attempts == 6 and sc.state(fast=True).client.attempts == 1


def test_a_cold_start_that_cannot_reach_storage_says_so_instead_of_showing_nothing(site, monkeypatch):
    tc, auth, _api, _state = site
    real_meta = LocalState.meta
    broken = {"on": True}
    monkeypatch.setattr(LocalState, "meta", lambda self, name: (_ for _ in ()).throw(RuntimeError("Dropbox files/get_metadata: too many retries"))
                        if broken["on"] else real_meta(self, name))
    monkeypatch.setattr(cloud, "RETRY_SECONDS", 0)
    first = tc.get("/api/findings?signal=DOWNCODE_LEVEL_REDUCED", headers=auth)
    assert first.status_code == 503 and "storage" in first.json()["detail"]         # not "0 findings"
    assert tc.get("/api/sync/status", headers=auth).status_code == 503
    broken["on"] = False                                                             # Dropbox answers again
    assert tc.get("/api/findings?signal=DOWNCODE_LEVEL_REDUCED", headers=auth).json()["total"] == 3
    # once this process holds a real copy, a later failure keeps serving it and reports the error on the Data tab
    broken["on"] = True
    cloud.SERVING_COPY.checked = 0
    cloud.SERVING_COPY._status = (0.0, None)
    assert tc.get("/api/findings?signal=DOWNCODE_LEVEL_REDUCED", headers=auth).json()["total"] == 3
    assert "too many retries" in (tc.get("/api/sync/status", headers=auth).json()["storage_error"] or "")


def test_self_test_passes_when_many_requests_ask_at_once(monkeypatch):
    import threading

    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_SELFTEST", None)
    results: list[dict] = []
    threads = [threading.Thread(target=lambda: results.append(runtime.selftest())) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(results) == 6 and all(r["ok"] for r in results)
    # a failure is not remembered for ever
    monkeypatch.setattr(runtime, "_SELFTEST", {"ok": False, "error": "x"})
    monkeypatch.setattr(runtime, "_SELFTEST_AT", time.time() - 120)
    assert runtime.selftest()["ok"] is True


def test_every_address_needs_the_login_except_the_public_ones(site):
    import re
    tc, auth, api, _state = site
    public = {("GET", "/api/health"), ("GET", "/robots.txt"), ("GET", "/api/dropbox/webhook")}
    # the public key ModMed checks the app's sign-in against: public by design (only the public half), 404 until a key is
    # set (tests/test_modmed.py serves it with one)
    public_404 = {("GET", "/.well-known/jwks.json")}
    seen = 0
    for r in api.app.routes:
        path, methods = getattr(r, "path", None), getattr(r, "methods", None) or []
        if not path or path.startswith("/static"):
            continue
        for m in sorted(methods):
            if m in ("HEAD", "OPTIONS"):
                continue
            seen += 1
            got = tc.request(m, re.sub(r"\{[^}]+\}", "x", path), headers={"X-Requested-With": "remitwatch"}, follow_redirects=False).status_code
            want = 200 if (m, path) in public else 404 if (m, path) in public_404 else (403 if (m, path) == ("POST", "/api/dropbox/webhook") else 401)
            assert got == want, (m, path, got)
    assert seen >= 35
    assert tc.get("/openapi.json").status_code == 404 and tc.get("/docs").status_code == 404


def test_login_is_hard_to_guess_and_guessing_is_slowed(site, monkeypatch):
    tc, auth, api, _state = site
    basic = lambda u, p: {"Authorization": "Basic " + base64.b64encode(f"{u}:{p}".encode()).decode()}     # noqa: E731
    # a deployed site treats a short password, or one a browser cannot send, as no password: locked, and it says why
    for bad, why in (("hunter2", "shorter than 12"), ("pässword-long-enough", "browser cannot send")):
        monkeypatch.setattr(api, "PASSWORD", bad)
        assert tc.get("/api/summary", headers=basic("oda", "whatever-is-typed")).status_code == 503
        assert tc.get("/api/summary").status_code == 503
        locked = tc.get("/api/setup/status").json()
        assert locked["locked"] and why in locked["checks"][0]["detail"]
        assert tc.get("/", follow_redirects=False).headers["location"] == "/setup"
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "_FAILED", {})
    # ten wrong logins from one address and it is refused for ten minutes, right password or not
    for i in range(api.FAIL_LIMIT):
        assert tc.get("/api/summary", headers=basic("oda", f"guess-{i}")).status_code == 401
    assert tc.get("/api/summary", headers=basic("oda", "one-more")).status_code == 429
    assert tc.get("/api/summary", headers=auth).status_code == 429
    assert tc.get("/api/summary").status_code == 429
    monkeypatch.setattr(api, "_FAILED", {})
    assert tc.get("/api/summary", headers=auth).status_code == 200
    # a request with no login at all is not a guess and does not count
    for _ in range(api.FAIL_LIMIT + 3):
        assert tc.get("/api/summary").status_code == 401
    assert tc.get("/api/summary", headers=auth).status_code == 200
    # text that is not plain ASCII is refused, not a crash
    monkeypatch.setenv("DROPBOX_APP_SECRET", "appsecret")
    assert tc.post("/api/dropbox/webhook", content=b"{}", headers={"X-Dropbox-Signature": "caf\xe9".encode("latin-1")}).status_code == 403
    # no page may be framed by another site, and nothing with data may be kept by a browser
    r = tc.get("/api/summary", headers=auth)
    assert r.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"
    assert tc.get("/setup", headers=auth).headers["x-frame-options"] == "DENY"


def test_secret_never_follows_a_redirect_off_the_site_and_packets_stay_in_the_practice(site, monkeypatch):
    tc, auth, _api, _state = site
    same = cloud._same_site
    assert same("https://site.example/api/cron/cycle", "https://www.site.example/api/cron/cycle?x=1")
    assert same("https://www.site.example/a", "https://site.example/a")
    for bad in ("https://evil.example\\\\@site.example/a", "https://site.example@evil.example/a", "https://evil.example/a",
                "http://site.example/a", "/relative", "", "https://site.example .evil.example/a"):
        assert not same("https://site.example/a", bad), bad
    # an appeal packet holds a name, a member number and the visit note: without named domains it is not mailed at all
    from remitwatch import notes
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.delenv("APPEAL_EMAIL_DOMAINS", raising=False)
    out = notes.send_pdf(b"%PDF", "F1.abc", "someone@gmail.com", "")
    assert out["sent"] is False and "APPEAL_EMAIL_DOMAINS" in out["reason"]
    monkeypatch.setenv("APPEAL_EMAIL_DOMAINS", "practice.example")
    assert "outside the allowed domains" in notes.send_pdf(b"%PDF", "F1.abc", "someone@gmail.com", "")["reason"]
    # a finding id becomes part of a storage path: anything but a plain token lists nothing
    assert tc.get("/api/packets?finding_id=../actions", headers=auth).json() == []
    # a build of another branch never runs a cycle, even if it were given the production settings
    monkeypatch.setenv("VERCEL_ENV", "preview")
    assert tc.get("/api/cron/cycle", headers={"Authorization": "Bearer s3cret-value-for-the-scheduler"}).status_code == 409
    assert tc.post("/api/sync/run", headers=dict(auth, **{"X-Requested-With": "remitwatch"})).status_code == 409


def test_the_dashboard_copy_holds_every_claim_of_a_bill_that_has_an_item(tmp_path):
    """needs_D: the copy used to keep only the item's own 835 claim, so the dashboard could not see another submission's
    payment and showed the stored state instead of working it out. It now keeps every claim (with its lines, adjustments
    and remarks) of each bill an item names, and no claim of any other bill."""
    from remitwatch import cloud
    from remitwatch.detect import ensure_schema
    from remitwatch.store import Store
    s = Store(str(tmp_path / "store.sqlite"))
    c = s.conn
    ensure_schema(c)
    # bill ZZ00T0001: the item's claim (C001) and the corrected claim the payer paid (C002); bill ZZ00T0002: no item
    for ck, pcn in (("k1", "ZZ00T0001C001"), ("k2", "ZZ00T0001C002"), ("k3", "ZZ00T0002C001")):
        c.execute("INSERT INTO claims (claim_key, patient_control_number) VALUES (?, ?)", (ck, pcn))
        c.execute("INSERT INTO lines (line_key, claim_key, procedure_code, paid_cents) VALUES (?, ?, '99213', 5000)", (ck + "L", ck))
        c.execute("INSERT INTO adjustments (claim_key, line_key, group_code, reason_code, amount_cents) VALUES (?, ?, 'CO', '45', 10)",
                  (ck, ck + "L"))
        c.execute("INSERT INTO remarks (claim_key, line_key, code) VALUES (?, ?, 'N130')", (ck, ck + "L"))
    cols = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
    row = {"finding_id": "f1", "claim_key": "k1", "line_key": "k1L", "patient_control_number": "ZZ00T0001C001", "signal": "DENIED",
           "status": "open"}
    row = {k: v for k, v in row.items() if k in cols}
    c.execute(f"INSERT INTO findings ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
    c.commit()
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(c, path)
    s.close()
    copy = sqlite3.connect(path)
    try:
        for table in ("claims", "lines", "adjustments", "remarks"):
            keys = {r[0] for r in copy.execute(f"SELECT claim_key FROM {table}")}
            assert keys == {"k1", "k2"}, table             # the whole bill, and nothing of the bill with no item
    finally:
        copy.close()
