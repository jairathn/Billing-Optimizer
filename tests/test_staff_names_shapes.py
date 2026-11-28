"""Staff names of every shape stay out of the logs, the decision log and the bundle (review p-1, p-2, p-3, p-4, p-6):
a name of two words one of which the code also uses (Grace Le, Wu, Mark), a name typed in lower case, a name first used
while a server cycle runs, a person who only attaches notes, a name with a possessive; and the one-word names that
held. Every name is invented."""


from __future__ import annotations

import pytest
import re
import sqlite3

from urllib.parse import quote
from remitwatch import actions, diagnose, pipeline, runlog
from remitwatch.store import Store
from tests.conftest import _own_scratch_folder  # noqa: F401,F811  (fixtures, as the suite imports them)
from tests.test_fax import site, XHR  # noqa: F401,F811  (fixtures, as the suite imports them)
from tests.test_hotfix2 import OWN_NOTE
from tests.test_runlog import _env, all_log_bytes, denial_files, log_tables, PLANTED  # noqa: F401,F811  (fixtures, as the suite imports them)


# ------------------------------------------------------------------------------------------------ two-word names (p-1)

def _hits(files, word):
    rx = re.compile(rb"(?<![A-Za-z])" + word.encode() + rb"(?![A-Za-z])")
    return sorted(k for k, b in files.items() if rx.search(b))


def _scrubber_for(name):
    rl = runlog.Scrubber()
    conn = sqlite3.connect(":memory:")
    conn.executescript("""CREATE TABLE finding_events (id INTEGER PRIMARY KEY, finding_id TEXT, at TEXT, kind TEXT, actor TEXT, note TEXT);
                          CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);""")
    conn.execute("INSERT INTO finding_events (finding_id, kind, actor) VALUES ('f', 'manual', ?)", (name,))
    rl.learn(conn)
    return rl


# a first name the code uses as a word beside a two-letter surname, the surname first, a title, a particle (the
# lower-case name is uiv-p-2's, tests/test_uivp_lowercase_name.py)
TWO_WORD = [("Grace Le", "Grace"), ("Mark Wu", "Mark"), ("Will Ng", "Will"), ("Pat Vu", "Pat"), ("Le Grace", "Grace"),
            ("Wu, Mark", "Mark"), ("Dr Grace", "Grace"), ("Mark O\u2019Grace", "Grace"), ("Grace van Dyke", "Grace")]


@pytest.mark.parametrize("name,word", TWO_WORD)
def test_unit_every_word_of_a_staff_name_is_masked_in_the_decision_log_line(name, word):
    rl = _scrubber_for(name)
    out = rl.text(f"Marked Paid by {name} on Nov 28, 2026 (recovered $1.00)")
    assert not re.search(rf"(?<![A-Za-z]){word}(?![A-Za-z])", out), out
    assert out.startswith("Marked Paid by")


def _status_changes(c, fids, name):
    h = {"X-Requested-With": "remitwatch", "X-RemitWatch-Person": quote(name)}
    for fid, st in zip(fids, ("resolved", "dismissed", "in_progress")):
        body = {"status": st, "notes": "invented note"}
        if st == "resolved":
            body["recovered_cents"] = 100
        r = c.post(f"/api/findings/{fid}/status", json=body, headers=h)
        assert r.status_code == 200, r.text


@pytest.mark.parametrize("name,word", [("Grace Le", "Grace"), ("Mark Wu", "Mark")])
def test_server_decision_log_and_bundle_hold_no_word_of_a_two_part_staff_name(name, word, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    feed = tmp_path / "feed"
    denial_files(feed)
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a: None)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", "")
    c = TestClient(api.app)
    fids = [r[0] for r in sqlite3.connect(db).execute("SELECT finding_id FROM findings WHERE status='open' ORDER BY finding_id")]
    assert fids
    _status_changes(c, fids, name)
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a: None, force_detect=True)
    store = Store(db)
    try:
        basis = [r[0] for r in store.conn.execute("SELECT state_basis FROM findings WHERE finding_id=?", (fids[0],))]
        assert any(f"by {name} on" in (b or "") for b in basis), basis
        files = log_tables(store.conn)
        assert b"Marked Paid by" in files["item_decisions"]
    finally:
        store.close()
    res = diagnose.build_bundle(db_path=db, days=2, known=PLANTED)
    files.update({f"bundle:{n}": b for n, b in diagnose.unpack(res["bytes"]).items()})
    files.update(all_log_bytes(runlog.logs_dir_for(db)))
    assert not _hits(files, word), _hits(files, word)


@pytest.mark.parametrize("name,word", [("Grace Le", "Grace"), ("Will Ng", "Will")])
def test_serverless_decision_log_and_bundle_hold_no_word_of_a_two_part_staff_name(name, word, tmp_path, monkeypatch):
    from remitwatch import cloud
    from remitwatch.state import DropboxState
    from tests.fakes import FakeDropbox
    from tests.test_runlog import DATA
    root = tmp_path / "dbx"
    client = FakeDropbox(str(root))
    state = DropboxState(client, "/RemitWatch-state")
    denial_files(root / DATA)
    for _ in range(6):
        if not cloud.run_cloud_cycle(state, client, budget_s=600, email=False).get("more"):
            break
    store, _existed = cloud.load_raw(state)
    try:
        fids = [r[0] for r in store.conn.execute("SELECT finding_id FROM findings WHERE status='open' ORDER BY finding_id")]
    finally:
        store.close()
    assert fids
    cloud.record_action(state, {"kind": "status", "finding_id": fids[0], "status": "resolved", "recovered_cents": 100,
                                "notes": "invented note", "actor": name, "seen": "open"})
    for _ in range(4):
        if not cloud.run_cloud_cycle(state, client, budget_s=600, email=False, force_detect=True).get("more"):
            break
    store, _existed = cloud.load_raw(state)
    try:
        files = all_log_bytes(str(root / "RemitWatch-state" / "logs"))
        files.update(log_tables(store.conn))
        assert b"Marked Paid by" in files["item_decisions"]
        res = diagnose.build_bundle(conn=store.conn, state=state, days=2, known=PLANTED)
    finally:
        store.close()
    files.update({f"bundle:{n}": b for n, b in diagnose.unpack(res["bytes"]).items()})
    assert not _hits(files, word), _hits(files, word)


# ------------------------------------------------------------------------------------ a name typed in lower case (p-2)

def test_a_name_typed_in_lower_case_keeps_a_name_s_capitals():
    assert actions.person_name("grace") == "Grace"
    assert actions.person_name("mark wu") == "Mark Wu"
    assert actions.person_name("o'brien-nyx") == "O'Brien-Nyx"
    assert actions.person_name("Grace") == "Grace" and actions.person_name("李明") == "李明"


def test_server_decision_log_holds_no_lower_case_first_name(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    feed = tmp_path / "feed"
    denial_files(feed)
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a: None)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", "")
    c = TestClient(api.app)
    fids = [r[0] for r in sqlite3.connect(db).execute("SELECT finding_id FROM findings WHERE status='open' ORDER BY finding_id")]
    r = c.post(f"/api/findings/{fids[0]}/status", json={"status": "resolved", "recovered_cents": 100, "notes": "invented"},
               headers={"X-Requested-With": "remitwatch", "X-RemitWatch-Person": quote("grace")})
    assert r.status_code == 200, r.text
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a: None, force_detect=True)
    conn = sqlite3.connect(db)
    try:
        files = log_tables(conn)
    finally:
        conn.close()
    assert b"Marked Paid by" in files["item_decisions"]
    res = diagnose.build_bundle(db_path=db, days=2, known=PLANTED)
    files.update({f"bundle:{n}": b for n, b in diagnose.unpack(res["bytes"]).items()})
    files.update(all_log_bytes(runlog.logs_dir_for(db)))
    hits = sorted(k for k, b in files.items() if re.search(rb"(?i)\bby grace\b", b))
    assert not hits, hits


# ----------------------------------------------------------------------- a name first used during a server cycle (p-3)

NAME = "Quillonde"          # invented: one word, not a word of the code's own


def test_a_name_first_used_while_a_server_cycle_runs_is_masked_in_that_cycle_s_decision_log(tmp_path, monkeypatch):
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    feed = tmp_path / "feed"
    denial_files(feed)
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a: None)
    fids = [r[0] for r in sqlite3.connect(db).execute("SELECT finding_id FROM findings WHERE status='open' ORDER BY finding_id")]
    assert fids

    def mid_cycle(store, *a, **kw):
        # a person marks an item Paid in the app while the cycle runs (after start_run learned the store's names)
        assert actions.apply_status(store.conn, fids[0], "resolved", "invented note", 100, NAME)
        store.conn.commit()
        return {}
    monkeypatch.setattr(pipeline, "reread_waiting", mid_cycle)
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a: None, force_detect=True)
    store = Store(db)
    try:
        basis = [r[0] for r in store.conn.execute("SELECT state_basis FROM findings WHERE finding_id=?", (fids[0],))]
        assert any(f"by {NAME} on" in (b or "") for b in basis), basis      # the change was taken in by this cycle
        files = log_tables(store.conn)
    finally:
        store.close()
    assert b"Marked Paid by" in files["item_decisions"]
    assert NAME.encode() not in files["item_decisions"], "the decision log keeps the name"


# ------------------------------------------------------------------------------ a person who only attaches notes (p-4)

NAME = "Quillonde"          # invented: one word, not a word of the code's own


def test_a_person_who_only_attaches_notes_is_learned_by_the_scrubber(site):
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    r = c.post("/api/appeals/build", data={"finding_id": fid, "use_ai": "1"},
               files={"file": ("visit-note.txt", OWN_NOTE.encode(), "text/plain")},
               headers=dict(XHR, **{"X-RemitWatch-Person": quote(NAME)}))
    assert r.status_code == 200 and not r.json().get("note_hold"), r.text[:300]
    conn = sqlite3.connect(site.db)
    try:
        kept = {v for (v,) in conn.execute("SELECT uploaded_by FROM uploaded_notes")}
        assert NAME in kept                         # the person's own name is kept with the note
        rl = runlog.Scrubber()
        rl.learn(conn)
    finally:
        conn.close()
    out = rl.text(f"ERROR the note {NAME} attached could not be read again")
    assert NAME not in out, out


# -------------------------------------------------------------------------------------------------- a possessive (p-6)

@pytest.mark.parametrize("name", ["Grace", "Zorvath", "Zoë", "Anne-Marie", "Le"])
def test_a_learned_name_with_a_possessive_is_masked(name):
    rl = runlog.Scrubber()
    c = sqlite3.connect(":memory:")
    c.executescript("CREATE TABLE finding_events (actor TEXT); CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);")
    c.execute("INSERT INTO finding_events VALUES (?)", (name,))
    rl.learn(c)
    out = rl.text(f"ERROR the note {name}'s upload held could not be read")
    assert not re.search(rf"(?<![^\W\d_]){re.escape(name)}(?![^\W\d_])", out), out
    assert out.startswith("ERROR the note") and out.endswith("could not be read")


# ----------------------------------------------------------------------------------------------- one-word names (held)

@pytest.mark.parametrize("name", ["Mark", "Pat", "An", "Grace", "Will", "Price", "Bill", "Le", "Ng", "Wu", "Zoë", "Anne-Marie"])
def test_one_word_name_full_server_cycle(name, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    runlog.SCRUB.people_exact.discard(name)
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    feed = tmp_path / "feed"
    denial_files(feed)
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a: None)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", "")
    c = TestClient(api.app)
    fids = [r[0] for r in sqlite3.connect(db).execute("SELECT finding_id FROM findings WHERE status='open' ORDER BY finding_id")]
    h = {"X-Requested-With": "remitwatch", "X-RemitWatch-Person": quote(name)}
    for fid, st in zip(fids, ("resolved", "dismissed", "in_progress")):
        body = {"status": st, "notes": "invented note", **({"recovered_cents": 100} if st == "resolved" else {})}
        assert c.post(f"/api/findings/{fid}/status", json=body, headers=h).status_code == 200
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a: None, force_detect=True)
    conn = sqlite3.connect(db)
    try:
        files = log_tables(conn)
    finally:
        conn.close()
    assert b"Marked Paid by" in files["item_decisions"]
    res = diagnose.build_bundle(db_path=db, days=2, known=PLANTED)
    files.update({f"bundle:{n}": b for n, b in diagnose.unpack(res["bytes"]).items()})
    files.update(all_log_bytes(runlog.logs_dir_for(db)))
    rx = re.compile(rb"by " + re.escape(name.encode()) + rb"(?![^\W\d_])")
    assert not sorted(k for k, b in files.items() if rx.search(b))
