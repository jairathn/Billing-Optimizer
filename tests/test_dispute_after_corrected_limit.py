"""
A denial worked by a corrected claim whose payer's window to dispute its answer outlasts its corrected-claim limit (the judge
read of 11 Dec 2026). Some plans take a corrected claim only within a short limit (a year, or a few months, from the date
of service) and a dispute of their answer for longer (a year or more from the remittance). Detection kept that dispute
window as the payer's last day (legal_deadline), and the states read it as more time for the corrected claim: past the
corrected-claim limit, a visit denied for a missing modifier (CO-16 with N822) said "the safe date passed ..., but the
payer's own limit is ...: send it now. Add or correct the modifier ...; resubmit as a corrected claim", a claim the payer
no longer takes.

Now detection records that the last day is the dispute window (evidence legal_route, process 'appeal'), the states read it
as a later window of its own route (states.legal_route, windows), and past the corrected-claim limit the item is open only
under it (open_late, late window 'appeal'): its next step is a dispute of the payer's answer with the visit note, never a
corrected claim, its kind of work is "Appeal with the visit note", and it expires on the same day as before. Inside the
corrected-claim limit nothing changes.

Every claim, patient, payer and amount here is invented (tests/review3/r3helpers, tests/test_expected_amounts). Each test
runs detection on the server's store file and on the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import insights, story
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, usual, who

KINDS = ["file", "compact"]
# a Medicare Advantage plan that takes a corrected claim within 90 days of the date of service and a dispute within 12
# months of its remittance
PLAN = {"payer": "UHC MEDICARE SOLUTIONS TEST", "payer_id": "UHCMS"}
VISIT = "CB0000901C017"
DOS = "20260302"
EARLY = "2026-05-01"          # inside the corrected-claim limit (May 31, 2026)
LATE = "2026-07-15"           # past it, inside the 12 months to dispute (Apr 6, 2027)


def _surgery_day(w: World, *, line: str | None = None) -> None:
    """The plan's usual rates; then one claim: a Mohs stage and a flap (90-day global) paid, and the visit of the same day
    billed with modifier 57, denied CO-16 with N822 (a modifier missing), answered Apr 6."""
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202") + usual("17311", "650.00", "500.00", 200, dos="20260202")
            + usual("14040", "900.00", "700.00", 300, dos="20260202"), "20260216", **PLAN)
    visit = line or sv("99215", "260.00", "0.00", 1, "CAS*CO*16*260.00~LQ*HE*N822~", DOS, mods="57")
    lines = (sv("17311", "650.00", "500.00", 1, "CAS*CO*45*150.00~", DOS, allowed="500.00")
             + sv("14040", "900.00", "350.00", 1, "CAS*CO*45*200.00~CAS*CO*59*350.00~", DOS, allowed="350.00", mods="51") + visit)
    w.remit([clm(VISIT, "1", "1810.00", "850.00", lines, who=who(900), payer_ctl="UH900A", dos=DOS)], "20260406", **PLAN)


def _item(w: World, signal: str = "DENIED_MISSING_MODIFIER") -> dict:
    got = w.rows("signal=? AND patient_control_number=?", signal, VISIT)
    assert len(got) == 1, [(r["signal"], r["procedure_code"]) for r in w.rows("patient_control_number=?", VISIT)]
    return got[0]


def _kind(f: dict) -> str:
    return insights.work_type(f["signal"], f["actionable"], f["carc"], f["state_rule"], f["late_kind"])


@pytest.mark.parametrize("kind", KINDS)
def test_past_the_corrected_claim_limit_a_modifier_denial_is_disputed_never_corrected(tmp_path, kind):
    """The judge's shape: a visit denied for a missing modifier, past the plan's corrected-claim limit and inside its window
    to dispute the answer. The step says not to send a corrected claim, names the dispute window, and asks for a dispute
    with the visit note; its kind of work is the appeal with the visit note, its Due column says Dispute by. Its last day
    and its amount stay."""
    w = World(tmp_path, kind)
    _surgery_day(w)
    w.run(today=LATE)
    f = _item(w)
    assert (f["actionable"], f["appeal_deadline"], f["legal_deadline"]) == ("correct_and_resubmit", "2026-05-31", "2027-04-06")
    route = json.loads(f["evidence"])["legal_route"]
    assert (route["process"], route["date"], route["own_limit"]) == ("appeal", "2027-04-06", None), route
    assert (f["work_state"], f["state_rule"], f["late_until"], f["late_kind"]) == ("work_now", "open_late", "2027-04-06", "appeal"), \
        f["state_basis"]
    assert f["closes_on"] == "2027-04-06"
    assert _kind(f) == "note"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    words = " ".join([nxt["action"]] + list(nxt["steps"]))
    assert nxt["route"] == "appeal", nxt["route"]
    # the plan's corrected-claim limit is the guide's example of an agreement's limit, not confirmed for this practice: the step
    # says so, and what to do if the agreement allows a corrected claim later
    assert nxt["action"].startswith("Do not send a corrected claim: UHC Medicare Advantage's limit for one passed on May 31, 2026 (an "
                                    "estimate, not confirmed for this practice: if the participation agreement allows a corrected claim "
                                    "later, send one instead). Its window to dispute the answer is open until Apr 6, 2027"), nxt["action"]
    assert "Dispute it with UHC Medicare Advantage" in nxt["action"] and "99215-57" in nxt["action"], nxt["action"]
    assert "frequency 7" not in words and "send it now" not in words and "safe date passed" not in words, words
    assert "build_packet" in nxt["buttons"], nxt["buttons"]
    assert any("the visit note of Mar 2, 2026" in n for n in nxt["needs"]), nxt["needs"]
    assert nxt["deadline"] == "2027-04-06" and nxt["expected_cents"] == f["shortfall_cents"] == 15000
    # the day after the dispute window, nothing is open any more
    w.run(run_id="r2", today="2027-04-07")
    assert _item(w)["work_state"] == "expired"
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_inside_the_corrected_claim_limit_the_same_denial_is_still_a_corrected_claim(tmp_path, kind):
    """The rule's real case: before the corrected-claim limit the step is the corrected claim with the modifier, as before;
    the dispute window stays the item's last day."""
    w = World(tmp_path, kind)
    _surgery_day(w)
    w.run(today=EARLY)
    f = _item(w)
    assert (f["work_state"], f["state_rule"], f["late_until"]) == ("work_now", "open", None), f["state_basis"]
    assert f["closes_on"] == "2027-04-06"
    assert _kind(f) == "fix"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=EARLY)
    assert nxt["route"] == "corrected" and nxt["action"].startswith("Add or correct the modifier on 99215"), nxt["action"]
    assert "frequency 7" in nxt["action"] and "Dispute" not in nxt["action"], nxt["action"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_payer_whose_corrected_claim_limit_outlasts_its_dispute_window_keeps_its_corrected_claim(tmp_path, kind):
    """A plan whose corrected-claim year runs past its window to dispute (a Medicaid plan: a year from the date of service,
    90 days from the remittance to appeal) has no later dispute window: past nothing but its own dates, the denial is a
    corrected claim, as before."""
    w = World(tmp_path, kind)
    plan = {"payer": "ANTHEM KENTUCKY MEDICAID TEST", "payer_id": "AKMTS"}
    w.remit([x.replace("*0.00*12*", "*0.00*MC*") for x in usual("99215", "260.00", "150.00", 100, dos="20260202")], "20260216", **plan)
    visit = sv("99215", "260.00", "0.00", 1, "CAS*CO*16*260.00~LQ*HE*N822~", DOS, mods="57")
    w.remit([clm(VISIT, "1", "260.00", "0.00", visit, who=who(900), payer_ctl="AK900A", dos=DOS).replace("*0.00*12*", "*0.00*MC*")],
            "20260406", **plan)
    w.run(today=LATE)
    f = _item(w)
    assert "legal_route" not in json.loads(f["evidence"]), f["evidence"]
    assert f["late_kind"] != "appeal", f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    assert nxt["route"] == "corrected" and "Dispute" not in nxt["action"], (nxt["route"], nxt["action"])
    w.store.close()


def test_the_dashboards_copy_gives_the_same_dispute_step(tmp_path):
    """The serverless dashboard's copy keeps the item's evidence and its stored state: its next step is the same dispute,
    never the corrected claim."""
    from tests.test_story import dashboard_copy
    w = World(tmp_path, "file")
    _surgery_day(w)
    w.run(today=LATE)
    f = _item(w)
    server = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    copy = dashboard_copy(w.store, tmp_path)
    there = story.next_step(copy.conn, f["finding_id"], today=LATE)
    assert (there["route"], there["action"]) == (server["route"], server["action"]), there["action"]
    assert there["action"].startswith("Do not send a corrected claim"), there["action"]
    copy.close()
    w.store.close()


SIGNALS = [("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16"), ("EM_BUNDLED_NO_MODIFIER", "correct_and_resubmit", "97"),
           ("DENIED_CODING", "correct_and_resubmit", "4"), ("CLAIM_DENIED_UNPAID", "correct_and_resubmit", "16"),
           ("EMA_DENIED", "correct_and_resubmit", "16"), ("REJECTED_PRE_PAYER", "correct_and_resubmit", None),
           ("NOT_SENT", "correct_and_resubmit", None), ("EM_BUNDLED_MOD24", "appeal", "97"), ("PROCEDURE_BUNDLED", "appeal", "97"),
           ("DENIED_NONCOVERED", "review", "96"), ("DENIED_AUTH", "appeal", "197")]


def test_a_late_dispute_of_a_corrected_claims_denial_is_the_note_and_nothing_else_moves():
    assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", "open_late", "appeal") == "note"
    assert insights.work_type("CLAIM_DENIED_UNPAID", "correct_and_resubmit", "16", "open_late", "appeal") == "note"
    assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", "open", None) == "fix"
    assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", "open_late", "corrected") == "fix"
    assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", "open_late", "reopening") == "fix"
    # a denial only EMA saw (its EOB first), a claim that never reached a payer, an appeal's own kinds, a follow-up's own
    assert insights.work_type("EMA_DENIED", "correct_and_resubmit", "16", "open_late", "appeal") == "fix"
    assert insights.work_type("REJECTED_PRE_PAYER", "correct_and_resubmit", None, "open_late", "appeal") == "fix"
    assert insights.work_type("PROCEDURE_BUNDLED", "appeal", "97", "open_late", "appeal") == "rule"
    assert insights.work_type("DENIED_NONCOVERED", "review", "96", "open_late", "appeal") == "check"
    assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", "follow_up_due", "appeal") == "follow"


def test_each_kind_lists_exactly_the_items_it_counts_with_a_late_dispute():
    """For every kind of work, the rows insights.kind_sql selects are the rows insights.work_type names that kind, whatever
    the state rule and the later window's kind, so a count and the list it opens agree; every row is of exactly one kind."""
    import itertools
    import sqlite3

    from remitwatch import states
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE findings (id INTEGER PRIMARY KEY, signal TEXT, actionable TEXT, carc TEXT, state_rule TEXT, late_kind TEXT)")
    rows = []
    rules = [None, "open", "open_late", "decided_no_appeal"] + sorted(states.WORK_AGAIN)
    for i, ((sig, act, carc), rule, late) in enumerate(itertools.product(SIGNALS, rules, [None, "corrected", "appeal", "reopening"])):
        c.execute("INSERT INTO findings VALUES (?,?,?,?,?,?)", (i, sig, act, carc, rule, late))
        rows.append((i, insights.work_type(sig, act, carc, rule, late)))
    cols = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
    seen: dict[int, list[str]] = {}
    for t in insights.WORK_TYPES:
        cond, params = insights.kind_sql(t["key"], cols)
        got = {r[0] for r in c.execute(f"SELECT id FROM findings WHERE {cond}", params)}
        assert got == {i for i, k in rows if k == t["key"]}, t["key"]
        for i in got:
            seen.setdefault(i, []).append(t["key"])
    assert all(len(v) == 1 for v in seen.values()) and len(seen) == len(rows)


def _dispute_world(conn) -> None:
    """Two modifier denials at one plan: one inside its corrected-claim limit, one past it and open only under the plan's
    window to dispute the answer."""
    from tests.test_selfcheck import add_item
    add_item(conn, "F-mod-fix", signal="DENIED_MISSING_MODIFIER", category="denial", actionable="correct_and_resubmit", carc="16",
             state_rule="open", shortfall_cents=4400, patient_control_number="ZZ00T0031C001", procedure_code="99214")
    add_item(conn, "F-mod-late", signal="DENIED_MISSING_MODIFIER", category="denial", actionable="correct_and_resubmit", carc="16",
             state_rule="open_late", late_kind="appeal", late_until="2027-04-06", closes_on="2027-04-06", shortfall_cents=6600,
             patient_control_number="ZZ00T0032C001", procedure_code="99214", appeal_deadline="2026-05-31", legal_deadline="2027-04-06")


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_lists_counts_and_export_put_a_late_dispute_under_the_note(host, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from remitwatch import api, cloud
    from tests.test_selfcheck import Kind
    from tests.test_work_again import _pin_day
    if host == "server":
        k = Kind("file", tmp_path)
        _dispute_world(k.conn)
        path = str(tmp_path / "s.sqlite")
        k.store.close()
        monkeypatch.setattr(api, "DB_PATH", path)
    else:
        from remitwatch.state import LocalState
        k = Kind("compact", tmp_path)
        _dispute_world(k.conn)
        root = tmp_path / "state"
        cloud.save_serving(LocalState(str(root)), k.conn)
        k.store.close()
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    _pin_day(monkeypatch)
    monkeypatch.setattr(api, "SHOW_PHI", False)
    client = TestClient(api.app)
    ids = lambda kind: sorted(r["finding_id"] for r in client.get(f"/api/findings?kind={kind}&limit=50").json()["items"])  # noqa: E731
    assert ids("fix") == ["F-mod-fix"] and ids("note") == ["F-mod-late"]
    counts = {x["key"]: (x["n"], x["cents"]) for x in client.get("/api/worklist/counts").json()["kinds"] if x["n"]}
    assert counts == {"fix": (1, 4400), "note": (1, 6600)}, counts
    import csv
    import io
    table = list(csv.DictReader(io.StringIO(client.get("/api/findings.csv?view=worklist").text)))
    labels = {t["key"]: t["label"] for t in insights.WORK_TYPES}
    assert sorted((r["Kind of work"], r["Amount ($)"]) for r in table) == sorted([(labels["fix"], "44.00"), (labels["note"], "66.00")])
    # what to do, in the export's words: the dispute for the one past its limit, the corrected claim for the other
    todo = {r["Amount ($)"]: r["What to do"] for r in table}
    assert todo["66.00"].startswith("Do not send a corrected claim") and "corrected claim" in todo["44.00"], todo


@pytest.mark.parametrize("today, disputed", [(LATE, True), (EARLY, False)])
def test_the_packet_is_a_dispute_as_billed_past_the_limit_and_the_correction_inside_it(tmp_path, today, disputed):
    """The appeal packet the step builds: past the corrected-claim limit it is a dispute of the answer, asking for the line
    as billed, with no correction instructions (the payer no longer takes a corrected claim); inside the limit the packet
    still carries the correction instead of an appeal, as before."""
    from remitwatch import appeals
    w = World(tmp_path, "file")
    _surgery_day(w)
    w.run(today=today)
    f = _item(w)
    p = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})
    if disputed:
        assert p["corrected_claim_instructions"] is None, p["corrected_claim_instructions"]
        assert "Claim payment dispute: 99215-57 denied (16" in p["letter"], p["letter"][:400]
        assert "We ask that the line be reprocessed as billed and paid." in p["letter"]
        assert "reprocess CPT 99215-57 as billed" in p["letter"]
    else:
        assert "corrected claim (frequency code 7)" in (p["corrected_claim_instructions"] or ""), p["corrected_claim_instructions"]
    w.store.close()


def _send_site(w: World, host: str, tmp_path, monkeypatch, today: str):
    """The API on the analysed store as each host serves it (the server's store file; the serverless host's dashboard copy of
    the compact store), on `today` where the practice is, with the practice's details filled in and a fax line set up."""
    import datetime as dt

    from fastapi.testclient import TestClient

    from remitwatch import api, appeals, cloud, fax, runtime
    from tests.fake_fax import FakeLine
    w.store.conn.commit()
    if host == "server":
        monkeypatch.setattr(api, "DB_PATH", str(tmp_path / "s.sqlite"))
    else:
        from remitwatch.state import LocalState
        root = tmp_path / "state"
        cloud.save_serving(LocalState(str(root)), w.store.conn)
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    w.store.close()
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(today + "T17:00:00+00:00"))
    monkeypatch.setattr(api, "SHOW_PHI", False)
    for k, v in {"name": "Test Dermatology", "address": "1 Main St, Anytown KY", "tin": "61-0000000", "npi": "1999999999",
                 "phone": "(270) 555-0100", "fax": "(270) 555-0101", "email": "billing@example.org"}.items():
        monkeypatch.setitem(appeals.PRACTICE, k, v)
    line = FakeLine()
    monkeypatch.setattr(fax, "provider", lambda env=None: line)
    monkeypatch.setattr(fax, "configured", lambda env=None: True)
    return TestClient(api.app)


def _send(c, fid: str) -> dict:
    # the remittances here are months older than the day pinned: a person's "still unpaid in EMA" lets the send go on
    return c.post("/api/appeals/send", json={"finding_id": fid, "stale_ok": True}, headers={"X-Requested-With": "remitwatch"}).json()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_fax_from_the_panel_takes_the_dispute_past_the_corrected_claim_limit(host, tmp_path, monkeypatch):
    """The step past the corrected-claim limit is a dispute with its packet and the payer's fax: "Send to payer" works it as
    one (the kind of work the item's later window names), never holding it as a corrected claim to send from EMA. Here it
    stops only at the payer's fax number, which nobody has saved yet."""
    w = World(tmp_path, "file" if host == "server" else "compact")
    _surgery_day(w)
    w.run(today=LATE)
    fid = _item(w)["finding_id"]
    r = _send(_send_site(w, host, tmp_path, monkeypatch, LATE), fid)
    assert (r["status"], r["kind"], r["code"]) == ("held", "note", "no_number"), r


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_fax_from_the_panel_holds_an_appeal_past_its_window_as_a_corrected_claim(host, tmp_path, monkeypatch):
    """The other way round: an appeal's denial past its window to appeal, open only under its payer's corrected-claim limit,
    takes a corrected claim from EMA. No appeal is faxed for it, whatever the payer's later limit."""
    from tests.test_corrected_claim_limit_late import LATE as LATE_FIX
    from tests.test_corrected_claim_limit_late import _item as _visit_item
    from tests.test_corrected_claim_limit_late import _postop_visit
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit(w)
    w.run(today=LATE_FIX)
    f = _visit_item(w)
    assert (f["state_rule"], f["late_kind"]) == ("open_late", "corrected"), f["state_basis"]
    r = _send(_send_site(w, host, tmp_path, monkeypatch, LATE_FIX), f["finding_id"])
    assert (r["status"], r["kind"], r["code"]) == ("held", "fix", "not_appealable"), r
    assert r["reason"] == "This one is corrected in EMA and sent again as a claim, not appealed.", r


def _minor_day(w: World) -> None:
    """The plan's usual rates; then one claim: a Mohs stage (a 0-day global period) paid, and the visit of the same day billed
    with modifier 57, denied CO-97 as bundled into it, answered Apr 6."""
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202") + usual("17311", "650.00", "500.00", 200, dos="20260202"),
            "20260216", **PLAN)
    lines = (sv("17311", "650.00", "500.00", 1, "CAS*CO*45*150.00~", DOS, allowed="500.00")
             + sv("99215", "260.00", "0.00", 1, "CAS*CO*97*260.00~", DOS, mods="57"))
    w.remit([clm(VISIT, "1", "910.00", "500.00", lines, who=who(900), payer_ctl="UH900A", dos=DOS)], "20260406", **PLAN)


@pytest.mark.parametrize("kind", KINDS)
def test_past_the_limit_a_57_on_a_minor_surgery_day_is_disputed_with_25_never_as_billed(tmp_path, kind):
    """A visit billed with 57 beside only a 0-day procedure, denied as bundled: 57 (the decision for a major surgery) does not
    apply to that day, 25 does. Past the plan's corrected-claim limit the dispute asks for the visit with 25 in place of 57,
    where the note shows a separate evaluation; never for the visit as billed, with the 57 the rules know is wrong."""
    w = World(tmp_path, kind)
    _minor_day(w)
    w.run(today=LATE)
    f = _item(w, "EM_BUNDLED_MOD57_MINOR")
    assert (f["state_rule"], f["late_kind"]) == ("open_late", "appeal"), f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    words = " ".join([nxt["action"]] + list(nxt["steps"]))
    assert nxt["route"] == "appeal" and nxt["action"].startswith("Do not send a corrected claim"), nxt["action"]
    assert "Dispute it with UHC Medicare Advantage: ask UHC Medicare Advantage to reprocess 99215 with modifier 25 in place of 57" \
        in nxt["action"], nxt["action"]
    assert "as billed" not in words, words
    from remitwatch import appeals
    g = dict(f, evidence=json.loads(f["evidence"]))
    # the plan's corrected-claim limit is not confirmed for this practice: the export's words say so too
    assert appeals.next_step(g) == appeals.LATE_25_NEXT + " " + appeals.UNCONFIRMED_LIMIT_NEXT, appeals.next_step(g)
    p = appeals.build_packet({"finding": g, "remit": {}, "claim": {}, "lines": []})
    assert "billed correctly" not in p["letter"] and "reprocess CPT 99215 with modifier 25 in place of 57" in p["letter"], p["letter"]
    w.store.close()


@pytest.mark.parametrize("confirmed", [True, False])
def test_the_late_dispute_says_whether_the_corrected_claim_limit_is_confirmed(confirmed):
    """A corrected-claim limit the payer's own manual sets is said flatly; one RemitWatch only estimates (a guide's example of
    an agreement's limit) is said as not confirmed, with what to do if the agreement allows a corrected claim later. The
    export's words say the same."""
    from remitwatch import appeals
    route = {"process": "appeal", "date": "2027-04-06", "own_limit": None, "basis": "Testcare: a dispute within 12 months of the EOB"}
    limit = "Testcare: a corrected claim within 90 days of the date of service" + ("" if confirmed else
                                                                                  " (not confirmed against the payer's current manual)")
    f = {"signal": "DENIED_MISSING_MODIFIER", "actionable": "correct_and_resubmit", "payer_group": "Testcare Health", "payer_kind": "commercial",
         "carc": "16", "state_rule": "open_late", "late_kind": "appeal", "legal_deadline": "2027-04-06", "evidence": {"legal_route": route},
         "deadline_basis": limit + ". After that, a dispute of the payer's answer stays open until 2027-04-06: Testcare: a dispute within "
                                   "12 months of the EOB (not confirmed against the payer's current manual)"}
    st = {"late_window": {"process": "appeal", "date": "2027-04-06", "basis": route["basis"], "what": "the payer's dispute window"},
          "deadline": "2026-05-31", "legal_deadline": None}
    words = story._late_words(st, f)
    if confirmed:
        assert words.startswith("Do not send a corrected claim: Testcare Health's limit for one passed on May 31, 2026. Its window"), words
        assert "not confirmed" not in words and appeals.next_step(f) == appeals.LATE_DISPUTE_NEXT, words
    else:
        assert words.startswith("Do not send a corrected claim: Testcare Health's limit for one passed on May 31, 2026 (an estimate, not "
                                "confirmed for this practice: if the participation agreement allows a corrected claim later"), words
        assert appeals.next_step(f) == appeals.LATE_DISPUTE_NEXT + " " + appeals.UNCONFIRMED_LIMIT_NEXT, appeals.next_step(f)
