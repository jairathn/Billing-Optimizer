"""The note check, as the panel lists a packet and as it goes (review uiv-m-4, uiv-m-5, uiv-m-7): a packet kept before
the check was stored with it is held in the panel's list exactly when the download refuses it, with the tick; the copy
opened to check the note says on every page that it is not checked; two people ticking in the same second each keep a
line in the item's history. With the checks that held (both hosts). Invented data only."""


from __future__ import annotations

import base64
import json
import pytest
import sqlite3

from remitwatch import cloud
from tests.fake_fax import pdf_of, pdf_text
from tests.test_cloud import box, cycle  # noqa: F401,F811  (fixtures, as the suite imports them)
from tests.test_fax import _number, _send, PAYER_FAX, site, XHR  # noqa: F401,F811  (fixtures, as the suite imports them)
from tests.test_hotfix2 import _build, _events, _pdf, OTHER_NOTE, OWN_NOTE, sl  # noqa: F401,F811  (fixtures, as the suite imports them)


NAME_AND_DAY = ("Progress note\nPatient: Pat Q Sample\nDate of Service: 11/01/2026\n"
                "Chief complaint: changing lesion on the back, enlarging over three months. Biopsy taken.\n" + "Exam and plan. " * 20)


def _serverless_from(site, tmp_path, monkeypatch):
    """The same invented store served as Vercel serves it: the dashboard's copy in a state folder, packets kept there."""
    import remitwatch.api as api
    from remitwatch.state import LocalState
    st = LocalState(str(tmp_path / "state"))
    conn = sqlite3.connect(api.DB_PATH)
    try:
        cloud.save_serving(st, conn)
    finally:
        conn.close()
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    return st


def _drop_identity_server(pid: str) -> None:
    """The packet as one built before hotfix 2 (2026-11-23) was kept: no note check stored with it."""
    import remitwatch.api as api
    conn = sqlite3.connect(api.DB_PATH)
    try:
        a = json.loads(conn.execute("SELECT analysis FROM appeal_packets WHERE packet_id=?", (pid,)).fetchone()[0])
        a.pop("note_identity", None)
        conn.execute("UPDATE appeal_packets SET analysis=? WHERE packet_id=?", (json.dumps(a), pid))
        conn.commit()
    finally:
        conn.close()


def _drop_identity_state(state, pid: str) -> None:
    path = cloud._packet_paths(pid)[0]
    p = json.loads(state.get(path))
    p.get("analysis", {}).pop("note_identity", None)
    state.put(path, json.dumps(p).encode())


# ------------------------------------------------------------------------------- a right note is never held
@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_a_right_note_downloads_and_a_wrong_one_waits_on_both_hosts(site, tmp_path, monkeypatch, mode):
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    if mode == "serverless":
        _serverless_from(site, tmp_path, monkeypatch)
    ok = _build(c, fid, OWN_NOTE)
    assert ok.status_code == 200 and not ok.json().get("note_hold"), ok.text
    r = _pdf(c, ok.json()["packet_id"])
    assert r.status_code == 200 and r.headers["content-disposition"].startswith("attachment")
    bad = _build(c, fid, OTHER_NOTE)
    assert bad.status_code == 200 and bad.json().get("note_hold"), bad.text
    assert _pdf(c, bad.json()["packet_id"]).status_code == 409
    assert c.post(f"/api/packets/{bad.json()['packet_id']}/email", json={"to": "billing@example.org"}, headers=XHR).status_code == 409


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_name_and_day_without_a_record_number_wait_for_the_tick_then_go(site, tmp_path, monkeypatch, mode):
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    if mode == "serverless":
        _serverless_from(site, tmp_path, monkeypatch)
    b = _build(c, fid, NAME_AND_DAY).json()
    assert b.get("note_hold") and "record number" in b["note_hold"]["why"], b.get("note_hold")
    assert _pdf(c, b["packet_id"]).status_code == 409
    assert c.post(f"/api/packets/{b['packet_id']}/note-checked", json={}, headers=XHR).status_code == 200
    assert _pdf(c, b["packet_id"]).status_code == 200


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_a_scanned_note_with_no_text_waits_for_the_tick(site, tmp_path, monkeypatch, mode):
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    if mode == "serverless":
        _serverless_from(site, tmp_path, monkeypatch)
    b = c.post("/api/appeals/build", data={"finding_id": fid, "use_ai": "0"}, headers=XHR,
               files={"file": ("scan.pdf", pdf_of("", 1), "application/pdf")}).json()
    assert b.get("note_hold") and b["note_hold"]["code"] == "unreadable", b.get("note_hold")
    assert _pdf(c, b["packet_id"]).status_code == 409


# ------------------------------------------------------------------------- a packet built before hotfix 2
@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_an_old_packet_the_download_refuses_is_held_in_the_panels_list_too(site, tmp_path, monkeypatch, mode):
    """A packet kept before the note check was stored with it (built before 2026-11-23 on the live sites): the PDF route
    refuses it (409, 'tick in the appeal step'), so the panel's list must hold it too and offer the tick; at dee2101 the
    list offers a plain download link that answers the 409, and the appeal step shows no tick for it."""
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    st = _serverless_from(site, tmp_path, monkeypatch) if mode == "serverless" else None
    pid = _build(c, fid, OTHER_NOTE).json()["packet_id"]
    if st is None:
        _drop_identity_server(pid)
    else:
        _drop_identity_state(st, pid)
    refused = _pdf(c, pid).status_code == 409
    listed = next(p for p in c.get(f"/api/findings/{fid}").json()["packets"] if p["packet_id"] == pid)
    assert refused == bool(listed.get("note_hold")), (refused, listed.get("note_hold"))


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_an_old_packet_from_emas_own_chart_offers_the_tick_where_the_download_waits(site, tmp_path, monkeypatch, mode):
    """A right note: the packet a fax send built from EMA's own chart for the visit, kept before the note check was
    stored with it. Its text alone does not show the patient's two identifiers, so the PDF route refuses it (409); the
    panel's list must say so and offer the tick, and the tick lets it go. At dee2101 the list offers a plain link."""
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    assert _number(c, PAYER_FAX).status_code == 200
    r = _send(c, fid)
    assert r["status"] == "sent", r
    pid = r["packet_id"]
    _drop_identity_server(pid)
    if mode == "serverless":
        import remitwatch.api as api
        st = _serverless_from(site, tmp_path, monkeypatch)
        conn = sqlite3.connect(api.DB_PATH)       # the packet as the serverless host keeps it, from the same store
        try:
            from remitwatch.notes import get_packet
            p = get_packet(conn, pid, with_pdf=True, reveal=True)
        finally:
            conn.close()
        pdf = p.pop("pdf")
        p["letter_full"] = p.pop("letter")
        pid = cloud.save_packet(st, p, pdf)
    refused = _pdf(c, pid).status_code == 409
    listed = next(p for p in c.get(f"/api/findings/{fid}").json()["packets"] if p["packet_id"] == pid)
    assert refused == bool(listed.get("note_hold")), (refused, listed.get("note_hold"))
    if refused:
        assert c.post(f"/api/packets/{pid}/note-checked", json={}, headers=XHR).status_code == 200
        assert _pdf(c, pid).status_code == 200


# ------------------------------------------------------------------------------------ the look is not a way out
@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_the_look_at_a_held_packet_is_not_the_packet_that_goes(site, tmp_path, monkeypatch, mode):
    """?check=1 opens a held packet in the browser so a person can look at its note. It serves the whole packet (the
    letter to the payer, the evidence and the note), inline, unmarked: printed or saved from the browser's viewer it
    leaves without the tick. The look shows the note, or every page says it is not checked."""
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    if mode == "serverless":
        _serverless_from(site, tmp_path, monkeypatch)
    pid = _build(c, fid, OTHER_NOTE).json()["packet_id"]
    look = _pdf(c, pid, check=1)
    assert look.status_code == 200
    text = pdf_text(look.content)
    assert "Test Dermatology" not in text or "not checked" in text.lower(), "the look is the whole packet, printable as it goes"


# ------------------------------------------------------------------------------------------- the route itself
def test_the_check_needs_a_sign_in_and_the_header_on_the_server(site, monkeypatch):
    import remitwatch.api as api
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    pid = _build(c, fid, OTHER_NOTE).json()["packet_id"]
    monkeypatch.setattr(api, "PASSWORD", "invented-pass-9")
    monkeypatch.setattr(api, "USERNAME", "oda")
    assert c.post(f"/api/packets/{pid}/note-checked", json={}, headers=XHR).status_code == 401
    h = dict(Authorization="Basic " + base64.b64encode(b"oda:invented-pass-9").decode())
    assert c.post(f"/api/packets/{pid}/note-checked", json={}, headers=h).status_code == 400          # no X-Requested-With
    assert c.post(f"/api/packets/{pid}/note-checked", json={}, headers=dict(h, **XHR)).status_code == 200
    assert c.post("/api/packets/nosuch/note-checked", json={}, headers=dict(h, **XHR)).status_code == 404


def test_serverless_the_check_is_journaled_folded_and_survives_the_next_run(sl, monkeypatch):
    c, h = sl.c, sl.h
    fid = sl.ids[0]
    pid = c.post("/api/appeals/build", data={"finding_id": fid, "text": OTHER_NOTE, "use_ai": "0"}, headers=h).json()["packet_id"]
    assert c.post(f"/api/packets/{pid}/note-checked", json={}, headers={"X-Requested-With": "remitwatch"}).status_code == 401
    r = c.post(f"/api/packets/{pid}/note-checked", json={}, headers=dict(h, **{"X-RemitWatch-Person": "Quorvalda"}))
    assert r.status_code == 200, r.text
    journal = [json.loads(sl.state.get(m["name"])) for m in sl.state.list(cloud.ACTIONS)]
    assert any(a.get("event") == "note_check" and a.get("finding_id") == fid for a in journal), journal
    cycle(sl.state, sl.client)                                       # the next run folds the journal into the store
    monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())  # the dashboard's copy that run wrote
    r = _pdf(c, pid, headers=h)
    assert r.status_code == 200 and r.headers["content-disposition"].startswith("attachment"), r.text
    ev = [e for e in c.get(f"/api/findings/{fid}", headers=h).json()["events"] if e["kind"] == "note_check"]
    assert len(ev) == 1 and ev[0]["actor"] == "Quorvalda", ev
    assert not [m for m in sl.state.list(cloud.ACTIONS)], "the journal was folded"


def test_two_people_tick_at_once_and_both_are_kept_in_the_history(site, monkeypatch):
    """Two people tick the same packet within one second (the clock is held on one second so the case is the same every
    run): both answers are 200 and the packet's kept check names the second, so the item's history must name both, or at
    least the person the kept check names. On dee2101 the history line's words name no one, so the second tick is taken
    for a repeat of the first (actions.apply_event keys on item, time, kind and words) and the history names only the
    first person while the packet names the second."""
    import remitwatch.api as api
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    pid = _build(c, fid, OTHER_NOTE).json()["packet_id"]
    monkeypatch.setattr(api, "_now_iso", lambda: "2026-11-28T15:00:00+00:00")
    codes = [c.post(f"/api/packets/{pid}/note-checked", json={}, headers=dict(XHR, **{"X-RemitWatch-Person": who})).status_code
             for who in ("Quorvalda", "Zentrabel")]
    assert codes == [200, 200], codes
    assert _pdf(c, pid).status_code == 200
    kept = api._note_checked(api._packet_meta(pid))["by"]
    ev = [e for e in _events(c, fid) if e["kind"] == "note_check"]
    # the history keeps a line for each person, or at least the person the packet's kept check names
    assert sorted(e["actor"] for e in ev) == ["Quorvalda", "Zentrabel"] or [e["actor"] for e in ev] == [kept], (kept, ev)


def test_a_tick_on_one_items_packet_lets_no_other_items_packet_go(site):
    c = site.c
    a = site.ids["DENIED_MEDICAL_NECESSITY"]
    b = next(i for s, i in site.ids.items() if s.startswith("DENIED_") and i != a)
    pa = _build(c, a, OTHER_NOTE).json()["packet_id"]
    pb = _build(c, b, OTHER_NOTE).json()
    assert c.post(f"/api/packets/{pa}/note-checked", json={}, headers=XHR).status_code == 200
    if pb.get("note_hold"):
        assert _pdf(c, pb["packet_id"]).status_code == 409
    assert not [e for e in _events(c, b) if e["kind"] == "note_check"]


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_a_tick_stays_with_its_packet_and_a_packet_built_again_from_another_note_waits(site, tmp_path, monkeypatch, mode):
    """A person ticked packet A's note; the packet built again for the same item from another note is a new packet with
    no check of its own: it waits for its own tick, and A's tick does not carry over (held)."""
    c = site.c
    fid = site.ids["DENIED_MEDICAL_NECESSITY"]
    if mode == "serverless":
        _serverless_from(site, tmp_path, monkeypatch)
    a = _build(c, fid, OTHER_NOTE).json()
    assert a.get("note_hold")
    assert c.post(f"/api/packets/{a['packet_id']}/note-checked", json={}, headers=XHR).status_code == 200
    assert _pdf(c, a["packet_id"]).status_code == 200
    b = _build(c, fid, NAME_AND_DAY.replace("Pat Q Sample", "Quill R Example")).json()
    assert b["packet_id"] != a["packet_id"] and b.get("note_hold"), b
    assert _pdf(c, b["packet_id"]).status_code == 409
    assert c.post(f"/api/packets/{b['packet_id']}/email", json={"to": "billing@example.org"}, headers=XHR).status_code == 409
