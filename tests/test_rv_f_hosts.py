"""Review F (the two hosts, self-running and self-checks), 2026-11-30: failing tests for the findings. Invented data only
(tests.test_cloud's fake Dropbox and visits, tests.test_features' builders)."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import cloud, selfcheck  # noqa: E402
from tests.test_cloud import DATA, box, raw_conn, visits_with_downcodes, write_remits  # noqa: E402,F401


def _cloud(state, client, **kw):
    kw.setdefault("budget_s", 600)
    return cloud.run_cloud_cycle(state, client, email=False, log=lambda *a: None, **kw)


# ------------------------------------------------------------------------------------------------------------ F-serving
def test_the_serverless_copy_check_is_kept_and_read_by_the_next_runs_checks(box):
    """CHECKS['serving_copy'] (critical): "The dashboard's copy shows what the store holds". cloud.save_serving runs
    selfcheck.check_serving, which writes meta selfcheck:serving into the store, after the run has already saved the store
    image (save_raw comes first). The in-memory store is then thrown away, so the result never reaches the image: the next
    run's after_detection (_stored_results) finds no selfcheck:serving and the check is in no run's results, on the only
    host that has a copy."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    first = _cloud(state, client)
    assert "detect" in first and "serving" in first and "store" in first
    second = _cloud(state, client, force_detect=True)          # a press: analyses again and reads the stored checks
    assert "detect" in second
    conn = raw_conn(state)
    assert selfcheck.meta_get(conn, "selfcheck:serving") is not None, "the copy's check never reached the saved store"
    ids = [c["id"] for c in (selfcheck.meta_get(conn, selfcheck.K_LAST) or {}).get("checks") or []]
    assert "serving_copy" in ids, ids


def test_a_copy_that_differs_from_the_store_is_said_on_the_data_tab(box, monkeypatch):
    """The same guard, broken copy: a copy that lost an item (a filter bug in build_serving, invented here by deleting a
    row after the copy is built) must fail the serving_copy check in the next run's results; on main the failure is
    written to the in-memory store after its save and lost, so no page or alert ever says the copy differs."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    _cloud(state, client)
    real = cloud.build_serving

    def lossy(conn, path):
        size = real(conn, path)
        import sqlite3
        c = sqlite3.connect(path)
        c.execute("DELETE FROM findings WHERE rowid = (SELECT MIN(rowid) FROM findings WHERE COALESCE(stale,0)=0)")
        c.commit()
        c.close()
        return size
    monkeypatch.setattr(cloud, "build_serving", lossy)
    _cloud(state, client, force_detect=True)                   # builds the lossy copy (and checks it)
    monkeypatch.setattr(cloud, "build_serving", real)
    _cloud(state, client, force_detect=True)                   # the next run reads the stored result
    conn = raw_conn(state)
    got = {c["id"]: c["status"] for c in (selfcheck.meta_get(conn, selfcheck.K_LAST) or {}).get("checks") or []}
    assert got.get("serving_copy") == "fail", got


# ------------------------------------------------------------------------------------------- F-analysed (Vercel today)
@pytest.fixture
def vsite(box, monkeypatch):
    """The API in serverless mode over a state folder one cycle loaded (tests.test_cloud's site fixture)."""
    import base64

    from fastapi.testclient import TestClient

    from remitwatch import api
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    _cloud(state, client)
    pw = "correct-horse-battery-7"
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.delenv("REMITWATCH_ALLOW_OPEN", raising=False)
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root / "RemitWatch-state"))
    monkeypatch.setenv("CRON_SECRET", "s3cret-value-for-the-scheduler")
    monkeypatch.setenv("REMITWATCH_PASSWORD", pw)
    monkeypatch.setattr(api, "PASSWORD", pw)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    auth = {"Authorization": "Basic " + base64.b64encode(f"oda:{pw}".encode()).decode()}
    return TestClient(api.app), auth, state


def test_a_status_written_before_decision_1_still_says_when_the_site_last_analysed(vsite):
    """Vercel's state folder today holds the status.json and the dashboard copy (build 7) of the last scheduled run before
    the 2026-11-27 release: that status has no 'analysed' key (a run of the f601b6c code writes started, detect, totals,
    finished..., never 'analysed'). The pages read 'analysed' from the status alone (api._cloud_sync_status,
    api_ops.analysis_status, cloud.setup_status), so the header says "Analysis: not analysed yet" and the Data tab "This
    site has not analysed yet." above lists that analysis made (shell.js pill, ops.js opAnalysisHtml). cloud._last_detection
    exists for exactly this status ("for a status written before runs kept 'analysed'") but only the run and stopped_note
    use it. Expected: the pages name the analysis the copy holds."""
    tc, auth, state = vsite
    st = json.loads(state.get(cloud.STATUS))
    assert st.get("analysed")                       # the current code writes it...
    st.pop("analysed")                              # ...a pre-decision-1 run did not
    state.put(cloud.STATUS, json.dumps(st).encode())
    cloud.SERVING_COPY._status = (0.0, None)
    sync = tc.get("/api/sync/status", headers=auth).json()
    panel = tc.get("/api/ops/panels", headers=auth).json()["analysis"]
    assert tc.get("/api/findings?status=all", headers=auth).json()["total"] > 0     # the copy holds that analysis's items
    assert (sync.get("analysed") or {}).get("at"), sync.get("analysed")
    assert (panel.get("analysed") or {}).get("at"), panel.get("analysed")


# --------------------------------------------------------------------------------- F-bundle: hosts-3's cut-short image
@pytest.mark.parametrize("keep", [0.5, 0.9])
def test_diagnose_makes_a_bundle_for_a_state_folder_whose_image_is_cut_short(box, tmp_path, keep):
    """hosts-3's fix (fx-hosts progress: "a cut-short one makes a bundle from the logs"): diagnose.main catches only
    cloud.StoreImageProblem around load_raw(state, check=False), but load_raw raises that only for a missing image or one
    the status does not name; with check=False a cut-short gzip is inflated as far as it goes (zlib's decompressobj does
    not raise on a truncated stream) and the partial database goes to Store.from_bytes, which raises sqlite3.DatabaseError
    (or the DDL after it does). The bundle is needed most when the runs stop over their image; it must be made."""
    from remitwatch import diagnose
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    assert "error" not in _cloud(state, client)
    raw = state.get(cloud.RAW)
    state.put(cloud.RAW, raw[: int(len(raw) * keep)])     # cut short (a failed upload, a disk that filled)
    out = _cloud(state, client)
    assert out.get("error"), out                         # the runs stop over it
    bundle = tmp_path / "bundle.zip"
    rc = diagnose.main(["--state-dir", str(root / "RemitWatch-state"), "--out", str(bundle), "--days", "7"])
    assert rc == 0 and bundle.exists()


def test_an_image_whose_gzip_end_is_cut_is_never_taken_as_the_store(box):
    """The rest of F-bundle: an image cut in its last 8 bytes (the gzip trailer, whose checksum proves every byte before it)
    still inflates to a database that opens, without a word from zlib. Nobody can prove its bytes whole, so it is refused
    like any image cut short (cloud.IMAGE_UNREADABLE): by the tools that read a copy (check=False) and by a person's
    Accept, which would otherwise make it the store."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    assert "error" not in _cloud(state, client)
    raw = state.get(cloud.RAW)
    state.put(cloud.RAW, raw[:-8])
    with pytest.raises(cloud.StoreImageProblem) as read:
        cloud.load_raw(state, check=False)
    assert str(read.value) == cloud.IMAGE_UNREADABLE
    with pytest.raises(cloud.StoreImageProblem) as accept:
        cloud.accept_image(state)
    assert str(accept.value) == cloud.IMAGE_UNREADABLE
    state.put(cloud.RAW, raw)                            # the whole image is read as before
    store, existed = cloud.load_raw(state)
    assert existed and store.conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] > 0
    store.close()


# ------------------------------------------------------------------- F-held-heir: safe mode and an heir made in the run
@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_held_run_leaves_the_item_it_puts_back_with_its_fax_and_its_history(tmp_path, kind, monkeypatch):
    """Detector.save moves an item's history (finding_events) and faxes to its heir BEFORE the self-check runs (replay-fix-2a
    r1-a2), and carry_to_heirs moves its packets and writes finding_heirs. When that run is held (safe mode), _hold puts the
    findings back as they were (the old id, status Sent) and deletes only the run's own events: the person's history line
    and the appeal's fax stay filed under the heir, an id that is in no list. While safe mode holds: the item on the
    worklist shows no fax and no history, the follow-ups do not chase it (fax.followups reads faxes by item), and the
    guard against a second appeal (a fax on file for the item) no longer sees the first one."""
    from remitwatch import fax
    from remitwatch import selfcheck as sc
    from remitwatch.detect import Detector
    from tests.test_hotfix2d import _claim_files_arrive, _downcode_store, _fax_the_appeal, _first_downcode
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s = _downcode_store(tmp_path, kind)                 # r1: three downcodes, the self-check's first run (its baseline)
    c = s.conn
    old = _first_downcode(c)
    _fax_the_appeal(c, old)                             # a person faxed the appeal: Sent, with the fax on file
    assert [d["finding_id"] for d in fax.followups(c, today="2026-11-20")] == [old]
    # the next run reads the claim files (the line's money gets a new id) and a money check fails: the run is held
    sc.meta_set(c, sc.K_MONEY, {"checks": [sc._result("ledger_store", [("cell-1", 500, None)])]})
    c.commit()
    _claim_files_arrive(s)
    out = Detector(s, run_id="r2").run()
    assert sc.safe_mode(c)["on"], "the run is held"
    assert c.execute("SELECT status FROM findings WHERE finding_id=?", (old,)).fetchone()[0] == "appealed"   # put back
    assert c.execute("SELECT COUNT(*) FROM faxes WHERE finding_id=?", (old,)).fetchone()[0] == 1, \
        "the item on the held worklist lost its fax: " + repr(c.execute("SELECT finding_id FROM faxes").fetchall())
    hist = [r[0] for r in c.execute("SELECT kind FROM finding_events WHERE finding_id=?", (old,))]
    assert "manual" in hist, hist
    assert [d["finding_id"] for d in fax.followups(c, today="2026-11-20")] == [old], "its appeal is no longer chased"
    s.close()


# ------------------------------------------------------------- F-answered-day: the vanished check's day of an answer
@pytest.mark.parametrize("answered_on, kept", [("2026-11-19", False), ("2026-11-18", True)])
def test_a_claim_answered_on_the_practice_day_it_was_raised_is_a_route_out_whatever_the_utc_day(tmp_path, monkeypatch,
                                                                                               answered_on, kept):
    """selfcheck._answered_since compares the answer's payment date with the UTC day of the item's first_seen
    (str(first_seen)[:10]); its sibling _sent_again uses the practice's day (runtime.practice_date, replay-fix-2b
    r1-b1), as fix7d's rule asks of every day count. A NEVER-ANSWERED item raised by an evening run (8:30 PM Eastern on
    Nov 19 is Nov 20 01:30 UTC) whose bill's answer is dated Nov 19 has no route out when a later run (one that compares
    no facts: a build whose fingerprints changed) stops listing it: it is kept on Work now as "nothing explains why",
    chased again though the payer answered. The control (an answer dated the day before) stays kept."""
    from tests.test_vanished_posted_or_sent_again import Kind, add_item, listed, remit, run, vanished
    from remitwatch import ema_reports as er
    from tests import ema_fixtures as F
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    k = Kind("file", tmp_path)
    c = k.conn
    remit(c, answered_on, "ZZ00T0051C001", 5000, trace="770000051")          # the payer's answer on the item's bill
    add_item(c, "F-noanswer", signal="NO_ANSWER", category="denial", patient_control_number="ZZ00T0051C001",
             shortfall_cents=15000, first_seen="2026-11-20T01:30:00+00:00", state_rule="chase",
             evidence={"sent": "2026-09-15"})
    out1 = run(c, None, "r1")
    assert out1["kept"] == 0 and "F-noanswer" in listed(c)
    selfcheck.meta_set(c, selfcheck.K_FACTS_VERSION, "an older build")      # this run compares no facts
    c.commit()
    out = run(c, lambda cn: cn.execute("DELETE FROM findings WHERE finding_id='F-noanswer'"), "r2")
    van = vanished(c)
    assert ("F-noanswer" in listed(c)) is kept, (out["kept"], van["info"].get("routes"))
    k.store.close()
