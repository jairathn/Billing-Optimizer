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
The list fix for the states (list/states) fixed the same judge's reads in its own way, with Humana Medicare Advantage's
denials (a corrected claim within a year of the service, a claim dispute within 18 months of the answer) and
UnitedHealthcare's (a corrected-claim limit that stands in for the participation agreement's own). The merge of the two
keeps every test of both: the states read detection's record of the route (states.legal_route) first, and work the same
day out from the payer's rules (states.dispute_after_correction) for an item analysed before detection kept it. Past the
limit the step is the dispute of story's words ("Do not send a corrected claim: ... Dispute it with ..."); a visit with 57
beside a 90-day procedure argues the decision to operate, or 25 for a separate problem; a person's Started keeps the
dispute and its day; and where the limit on file only stands in for the agreement's, the step says so and asks first to
check the agreement (frequency 7 only there). Those tests are at the end of this file, on tests/test_features' claim and
svc and tests/test_remitwatch's remit (tests/test_payer_windows._run), with their own names (HUMANA_DOS, HUMANA_VISIT,
_humana_item) beside this file's.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import insights, story
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, usual, who
from tests.test_features import claim, clean_visits, svc
from tests.test_payer_windows import _run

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
    # 57 is right beside the 90-day flap; what the visit lacks is 25 for the Mohs stage of the day (the read of 24 Dec 2026)
    assert "Dispute it with UHC Medicare Advantage" in nxt["action"] and "99215 with modifier 25 added beside 57" in nxt["action"], nxt["action"]
    assert "frequency 7" not in nxt["action"] and "send it now" not in words and "safe date passed" not in words, words
    # the plan's limit stands in for its participation agreement's own (codes.CORRECTED_RULES 'agreement'): the only corrected
    # claim the step names is the one its first step sends if the agreement's own limit has not passed (list/states' review
    # L2, kept by the merge with list/story)
    assert nxt["steps"][0].startswith("First check the corrected-claim limit in UHC Medicare Advantage's participation agreement"), \
        nxt["steps"]
    assert not any("frequency 7" in s for s in nxt["steps"][1:]), nxt["steps"]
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
    assert nxt["route"] == "corrected" and nxt["action"].startswith("Add modifier 25 beside 57 on 99215, and keep 57"), nxt["action"]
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
def test_the_packet_is_a_dispute_past_the_limit_and_the_correction_inside_it(tmp_path, today, disputed):
    """The appeal packet the step builds: past the corrected-claim limit it is a dispute of the answer, asking for the change
    the corrected claim would have made (25 beside 57, for the day's Mohs stage), with no correction instructions (the payer
    no longer takes a corrected claim); inside the limit the packet still carries the correction instead of an appeal, as
    before."""
    from remitwatch import appeals
    w = World(tmp_path, "file")
    _surgery_day(w)
    w.run(today=today)
    f = _item(w)
    p = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})
    if disputed:
        assert p["corrected_claim_instructions"] is None, p["corrected_claim_instructions"]
        assert "Claim payment dispute: 99215-57 denied (16" in p["letter"], p["letter"][:400]
        assert "We ask that CPT 99215 be reprocessed with modifier 25 added beside 57 and paid." in p["letter"]
        assert "14040" in p["letter"] and "17311" in p["letter"] and "as billed" not in p["letter"], p["letter"]
    else:
        assert "corrected claim (frequency code 7" in (p["corrected_claim_instructions"] or ""), p["corrected_claim_instructions"]
        assert "Add modifier 25 beside 57 on 99215" in p["corrected_claim_instructions"]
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


def _page_line(c, fid: str) -> str:
    """What the item's own page says to do, as every list gives it: its first line, and when not to do it (story.list_line)."""
    page = c.get(f"/api/findings/{fid}?story=1").json()
    return story.list_line(page["finding"], page["explain"]["next_step"])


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


# ------------------------------------------------------- a line the item's own facts say went out wrong, past the limit
def _no_modifier_day(w: World) -> None:
    """The plan's usual rates; then one claim: a Mohs stage (a 0-day global period) paid, and the visit of the same day
    billed with no modifier, denied CO-97 as bundled into it, answered Apr 6."""
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202") + usual("17311", "650.00", "500.00", 200, dos="20260202"),
            "20260216", **PLAN)
    lines = (sv("17311", "650.00", "500.00", 1, "CAS*CO*45*150.00~", DOS, allowed="500.00")
             + sv("99215", "260.00", "0.00", 1, "CAS*CO*97*260.00~", DOS))
    w.remit([clm(VISIT, "1", "910.00", "500.00", lines, who=who(900), payer_ctl="UH900A", dos=DOS)], "20260406", **PLAN)


def _postop_visit_day(w: World, payer: dict = PLAN) -> None:
    """The payer's usual rates; an incision and drainage (a 10-day global period) on Mar 1, paid; then the same patient's visit
    on Mar 4, alone on its claim with no modifier and no procedure that day, denied CO-97 with M144, answered Apr 6: a post-op
    visit (stakes.postop_of)."""
    w.remit(usual("99214", "200.00", "120.00", 100, dos="20260202") + usual("10060", "150.00", "95.00", 200, dos="20260202"),
            "20260216", **payer)
    drain = sv("10060", "150.00", "95.00", 1, "CAS*CO*45*55.00~", "20260301", allowed="95.00")
    w.remit([clm("CB0000902C017", "1", "150.00", "95.00", drain, who=who(900), payer_ctl="UH902A", dos="20260301")], "20260320", **payer)
    visit = sv("99214", "200.00", "0.00", 1, "CAS*CO*97*200.00~LQ*HE*M144~", "20260304")
    w.remit([clm(VISIT, "1", "200.00", "0.00", visit, who=who(900), payer_ctl="UH900A", dos="20260304")], "20260406", **payer)


def _info_day(remark: str):
    def build(w: World) -> None:
        """The plan's usual rate; then one claim: a visit denied CO-16 with `remark`, answered Apr 6."""
        w.remit(usual("99214", "200.00", "120.00", 100, dos="20260202"), "20260216", **PLAN)
        visit = sv("99214", "200.00", "0.00", 1, f"CAS*CO*16*200.00~LQ*HE*{remark}~", DOS)
        w.remit([clm(VISIT, "1", "200.00", "0.00", visit, who=who(900), payer_ctl="UH900A", dos=DOS)], "20260406", **PLAN)
    return build


NAMED = {
    # case: (build, signal, the dispute the step asks for, what the letter asks for, the "What to do" constant's name)
    "no_modifier": (_no_modifier_day, "EM_BUNDLED_NO_MODIFIER", "ask UHC Medicare Advantage to reprocess 99215 with modifier 25 added",
                    "We ask that CPT 99215 be reprocessed with modifier 25 and paid.", "LATE_ADD_25_NEXT"),
    "postop": (_postop_visit_day, "EM_BUNDLED_NO_MODIFIER", "only if the note shows a problem unrelated to the 10060 of Mar 1, 2026, "
               "whose 10-day global period 99214 falls in, ask UHC Medicare Advantage to reprocess 99214 with modifier 24 added",
               "We ask that CPT 99214 be reprocessed with modifier 24 and paid.", "LATE_24_NEXT"),
    "diagnosis": (_info_day("M76"), "DENIED_MISSING_INFO", "ask UHC Medicare Advantage to reprocess 99214 with the diagnosis of the "
                  "condition treated listed first", "We ask that CPT 99214 be reprocessed with that diagnosis listed first and paid.",
                  "diagnosis"),
    # the admitting diagnosis: the corrected claim's step lists the treated condition's diagnosis first for it, as for M76
    "diagnosis_admitting": (_info_day("MA65"), "DENIED_MISSING_INFO", "ask UHC Medicare Advantage to reprocess 99214 with the diagnosis "
                            "of the condition treated listed first", "We ask that CPT 99214 be reprocessed with that diagnosis listed first "
                            "and paid.", "diagnosis"),
    "referrer": (_info_day("N286"), "DENIED_MISSING_INFO", "ask UHC Medicare Advantage to reprocess 99214 with the referring or ordering "
                 "provider's name and NPI", "We ask that CPT 99214 be reprocessed with that provider and paid.", "referrer"),
    "taxonomy": (_info_day("N255"), "DENIED_MISSING_INFO", "ask UHC Medicare Advantage to reprocess 99214 with the billing provider's "
                 "taxonomy as enrolled with UHC Medicare Advantage", "We ask that CPT 99214 be reprocessed with that taxonomy and paid.",
                 "taxonomy"),
}


def _todo(name: str) -> str:
    from remitwatch import appeals
    return appeals.LATE_SUPPLY_NEXT[name] if name in appeals.LATE_SUPPLY_NEXT else getattr(appeals, name)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", sorted(NAMED))
def test_past_the_limit_a_line_its_own_facts_say_went_out_wrong_is_disputed_with_the_change_never_as_billed(tmp_path, kind, case):
    """Past the plan's corrected-claim limit, a line whose rule says how it went out wrong is disputed with that change, never
    as billed, which is what the plan denied: a visit billed with no modifier beside a same-day procedure (the rule's own
    title: no modifier 25) asks for 25; a post-op visit asks for 24, only for an unrelated problem; a missing-information
    remark asks for what it names (the diagnosis, the referring provider, the billing provider's taxonomy). The step, the
    packet the fax sends and the export's "What to do" say the same; the amount stays the item's."""
    from remitwatch import appeals
    build, signal, asks, letter_asks, todo = NAMED[case]
    w = World(tmp_path, kind)
    build(w)
    w.run(today=LATE)
    f = _item(w, signal)
    assert (f["work_state"], f["state_rule"], f["late_kind"]) == ("work_now", "open_late", "appeal"), f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    words = " ".join([nxt["action"]] + list(nxt["steps"]) + list(nxt["needs"]))
    assert nxt["route"] == "appeal" and nxt["action"].startswith("Do not send a corrected claim"), nxt["action"]
    assert f"Dispute it with UHC Medicare Advantage: {asks}" in nxt["action"], nxt["action"]
    assert "as billed" not in words and "billed correctly" not in words, words
    assert nxt["expected_cents"] == f["shortfall_cents"] and f["shortfall_cents"] > 0, (nxt["expected_cents"], f["shortfall_cents"])
    g = dict(f, evidence=json.loads(f["evidence"]))
    for row in (g, f):                  # parsed, or as the store row keeps it (the export)
        assert appeals.next_step(row) == _todo(todo) + " " + appeals.UNCONFIRMED_LIMIT_NEXT, appeals.next_step(row)
    p = appeals.build_packet({"finding": g, "remit": {}, "claim": {}, "lines": []})
    assert p["corrected_claim_instructions"] is None, p["corrected_claim_instructions"]
    assert "billed correctly" not in p["letter"] and "as billed" not in p["letter"] and letter_asks in p["letter"], p["letter"]
    assert ": ." not in p["letter"], p["letter"]          # the remark the letter quotes says what it means
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_inside_the_limit_a_visit_with_no_modifier_is_still_the_corrected_claim_adding_25(tmp_path, kind):
    """The real case the dispute leaves alone: inside the corrected-claim limit the visit is the corrected claim adding 25, as
    before, and its packet carries the correction."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    _no_modifier_day(w)
    w.run(today=EARLY)
    f = _item(w, "EM_BUNDLED_NO_MODIFIER")
    assert f["state_rule"] == "open", f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=EARLY)
    assert nxt["route"] == "corrected" and nxt["action"].startswith("Add modifier 25 to 99215"), nxt["action"]
    assert appeals.next_step(f) is None
    p = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})
    assert "Append modifier 25 to 99215" in (p["corrected_claim_instructions"] or ""), p["corrected_claim_instructions"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_past_the_limit_a_records_remark_is_still_disputed_as_billed_with_the_records(tmp_path, kind):
    """The other real case left alone: a remark asking for records says nothing went out wrong on the claim. Past the limit
    it is disputed as billed, with the records the remark asks for, as before."""
    w = World(tmp_path, kind)
    _info_day("N29")(w)
    w.run(today=LATE)
    f = _item(w, "DENIED_MISSING_INFO")
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    assert "Dispute it with UHC Medicare Advantage: where the note supports 99214 as billed" in nxt["action"], nxt["action"]
    w.store.close()


def test_the_dispute_reads_the_remarks_the_corrected_claim_reads():
    """The missing-information remarks the dispute supplies are exactly the ones the corrected claim's step reads the same way:
    a remark the corrected claim answers by listing the diagnosis, the referring provider or the taxonomy (MA65, the admitting
    diagnosis, among them) is disputed with that change past the limit, never as billed (review of 13 Dec 2026)."""
    from remitwatch import appeals
    for what, read in (("diagnosis", story._DIAGNOSIS_RARCS), ("referrer", story._REFERRER_RARCS), ("taxonomy", {"N255"})):
        for remark in sorted(read):
            f = {"signal": "DENIED_MISSING_INFO", "carc": "16", "rarc": remark}
            assert appeals.named_change(f) == {"supply": what, "remark": remark}, (what, remark)
    sets = dict(appeals.SUPPLY_RARCS)
    assert (sets["diagnosis"], sets["referrer"], sets["taxonomy"]) == (story._DIAGNOSIS_RARCS, story._REFERRER_RARCS, {"N255"})


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_each_hosts_letter_and_export_ask_for_the_25_past_the_limit(host, tmp_path, monkeypatch):
    """Through the site, on the server's store and on the serverless dashboard's copy: the packet of the visit billed with no
    modifier asks for 25 and never says the claim was billed correctly, and the Worklist export's "What to do" says the same."""
    import csv
    import io

    from remitwatch import appeals
    w = World(tmp_path, "file" if host == "server" else "compact")
    _no_modifier_day(w)
    w.run(today=LATE)
    fid = _item(w, "EM_BUNDLED_NO_MODIFIER")["finding_id"]
    c = _send_site(w, host, tmp_path, monkeypatch, LATE)
    p = c.get(f"/api/appeal/{fid}").json()
    assert "billed correctly" not in p["letter"] and "We ask that CPT 99215 be reprocessed with modifier 25 and paid." in p["letter"], p["letter"]
    table = list(csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)))
    (row,) = [r for r in table if r["Code"] == "99215"]
    said = row["What to do"]
    assert said == _page_line(c, fid) and said.startswith("Do not send a corrected claim") and "not confirmed for this practice" in said, said
    assert "reprocess 99215 with modifier 25 added" in said and said.endswith("let it go."), said


MEDICARE = {"payer": "KY MEDICARE", "payer_id": "MCRKY"}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer", [PLAN, MEDICARE], ids=["plan", "medicare"])
def test_inside_the_limit_a_post_op_visits_packet_and_what_to_do_say_24_never_25(tmp_path, kind, payer):
    """Inside the corrected-claim limit, the step of a post-op visit (no procedure that day, inside the same clinician's
    earlier surgery's global period) adds 24, and only for a problem unrelated to that surgery (guard JLM, K9). The packet's
    correction instructions and the item box's and the Worklist's "What to do" say the same, never "append modifier 25 ...
    from the same-day procedure": there is no procedure that day. Medicare Part B takes the change as a reopening, and its
    step names it too."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    _postop_visit_day(w, payer)
    w.run(today=EARLY)
    f = _item(w, "EM_BUNDLED_NO_MODIFIER")
    assert (f["actionable"], f["work_state"], f["state_rule"]) == ("correct_and_resubmit", "work_now", "open"), f["state_basis"]
    medicare = payer is MEDICARE
    said = appeals.next_step(f)
    if medicare:
        # the surgery by its code and day, as the step has it (surgery_days)
        assert "a problem unrelated to the 10060 of Mar 1, 2026" in said and "a reopening to add 24 to 99214" in said and "25" not in said, said
    else:
        assert said == appeals.POSTOP_24_NEXT, said
        assert "modifier 24" in said and "unrelated to the earlier surgery" in said and "25" not in said, said
    nxt = story.next_step(w.store.conn, f["finding_id"], today=EARLY)
    if medicare:
        # the same request as the box's, with the surgery it is about by its code and day (surgery_days)
        assert "shows a problem unrelated to the 10060 of Mar 1, 2026, whose 10-day follow-up period this day falls in, ask " in nxt["action"], nxt["action"]
        assert "for a reopening to add 24 to 99214" in nxt["action"] and "takes no corrected claims" in nxt["action"], nxt["action"]
        assert "25" not in nxt["action"], nxt["action"]
    else:
        assert "with modifier 24 and the note only if the note shows a problem unrelated to that surgery" in nxt["action"], nxt["action"]
    p = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})
    fix = p["corrected_claim_instructions"]
    assert fix.startswith("Add modifier 24 to 99214, only if the note shows a problem unrelated to the 10060 of 2026-03-01, whose "
                          "10-day global period the visit falls in"), fix
    assert "25" not in fix.split(" (frequency code")[0] and "same-day procedure" not in fix, fix
    assert ("reopening" in fix) is medicare and ("frequency code 7" in fix) is not medicare, fix
    w.store.close()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_each_hosts_packet_box_and_export_of_a_post_op_visit_say_24_inside_the_limit(host, tmp_path, monkeypatch):
    """Through the site, on the server's store and on the serverless dashboard's copy: inside the corrected-claim limit, the
    post-op visit's packet, item box and Worklist export say 24, as its step does."""
    import csv
    import io

    from remitwatch import appeals
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit_day(w)
    w.run(today=EARLY)
    fid = _item(w, "EM_BUNDLED_NO_MODIFIER")["finding_id"]
    c = _send_site(w, host, tmp_path, monkeypatch, EARLY)
    assert c.get(f"/api/appeal/{fid}").json()["corrected_claim_instructions"].startswith("Add modifier 24 to 99214, only if the note")
    table = list(csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)))
    (row,) = [r for r in table if r["Code"] == "99214"]
    said = row["What to do"]
    assert said == c.get(f"/api/findings/{fid}").json()["finding"]["next_step"] == _page_line(c, fid), said
    assert "with modifier 24 and the note only if the note shows a problem unrelated to that surgery" in said and "25" not in said, said
    assert said.endswith("if it does not, let it go."), said


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_each_hosts_export_of_a_post_op_visit_past_the_limit_says_24_as_the_item_box_does(host, tmp_path, monkeypatch):
    """The Worklist export's rows carry no evidence, and the earlier surgery a post-op visit falls after is in it: the export
    reads it, as the item box does, so a post-op visit past the corrected-claim limit says 24 in both, never the 25 of a
    visit beside a same-day procedure."""
    import csv
    import io

    from remitwatch import appeals
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit_day(w)
    w.run(today=LATE)
    fid = _item(w, "EM_BUNDLED_NO_MODIFIER")["finding_id"]
    c = _send_site(w, host, tmp_path, monkeypatch, LATE)
    table = list(csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)))
    (row,) = [r for r in table if r["Code"] == "99214"]
    said = row["What to do"]
    assert said == c.get(f"/api/findings/{fid}").json()["finding"]["next_step"] == _page_line(c, fid), said
    assert said.startswith("Do not send a corrected claim") and "not confirmed for this practice" in said, said
    assert "only if the note shows a problem unrelated to the" in said and "with modifier 24 added" in said and "modifier 25" not in said, said
    assert said.endswith("let it go."), said


# ------------------------------------------------- Humana Medicare Advantage and UnitedHealthcare (list/states' own tests)
# a visit with modifier 57 denied for a missing or wrong modifier (CO-16 N822), beside a flap (90 days) and a Mohs stage of
# the same day that the payer paid: 57 is right for the flap, and the visit lacks 25 for the Mohs stage, so a corrected
# claim is its first route (with the flap alone nothing is missing, and it is disputed as billed: tests/test_followup.py)
HUMANA_DOS = "20250312"
PAY = "20250402"
HUMANA_VISIT = svc("99215", "305.00", "0.00", None, "CAS*CO*16*305.00~", dos=HUMANA_DOS, mods="57") + "LQ*HE*N822~"
REPAIR = svc("14040", "840.00", "575.00", None, "CAS*CO*45*265.00~", dos=HUMANA_DOS)
MOHS = svc("17311", "640.00", "420.00", None, "CAS*CO*45*220.00~", dos=HUMANA_DOS)
CLAIM = claim(300, HUMANA_VISIT + REPAIR + MOHS, cfi="16", plan="", dos=HUMANA_DOS)
BOOK = clean_visits(1, 25, "99215", "312.40", "131.45", cfi="16", plan="", dos=HUMANA_DOS)
INSIDE = "2026-02-20"           # inside Humana's corrected-claim year (Mar 12, 2026)
PAST = "2026-05-20"             # past it, inside the 18-month dispute (Oct 2, 2026)
CLOSED = "2026-10-20"           # past every window


def _humana_item(tmp_path, compact: bool, today: str) -> tuple:
    got = _run(tmp_path, compact, BOOK + [CLAIM], PAY, "HUMANA", "61101", today=today)
    store = got.pop("_store")
    return store, got["DENIED_MISSING_MODIFIER"]


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_past_the_corrected_claim_limit_the_denial_is_disputed(tmp_path, compact):
    from remitwatch import story
    store, f = _humana_item(tmp_path, compact, PAST)
    try:
        assert f["payer_group"] == "Humana Medicare Advantage" and f["actionable"] == "correct_and_resubmit"
        assert (f["appeal_deadline"], f["legal_deadline"]) == ("2026-03-12", "2026-10-02"), (f["appeal_deadline"], f["legal_deadline"])
        # the run stores the dispute as the window the item is open under: the Work row's Due column says "Dispute by Oct 2"
        assert (f["work_state"], f["state_rule"], f["late_until"], f["late_kind"]) == ("work_now", "open_late", "2026-10-02", "appeal"), \
            (f["work_state"], f["state_rule"], f["late_until"], f["late_kind"], f["state_basis"])
        assert f["closes_on"] == "2026-10-02"
        assert "Mar 12, 2026" in f["state_basis"] and "dispute window" in f["state_basis"], f["state_basis"]
        nxt = story.next_step(store.conn, f["finding_id"], today=PAST)
        assert nxt["route"] == "appeal", nxt["route"]
        words = nxt["action"]
        assert "Dispute it with Humana Medicare Advantage" in words, words
        assert "frequency 7" not in words and "send it now" not in words, words
        assert "Mar 12, 2026" in words and "Oct 2, 2026" in words, words
        # the dispute asks for the fix a corrected claim would have made: modifier 57 for the decision to operate, else 25
        assert "57" in words and "25" in words, words
        assert nxt["deadline"] == "2026-10-02", (nxt["deadline"], nxt["basis"])
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_inside_the_corrected_claim_limit_it_stays_a_corrected_claim(tmp_path, compact):
    from remitwatch import story
    store, f = _humana_item(tmp_path, compact, INSIDE)
    try:
        assert (f["work_state"], f["state_rule"], f["late_until"], f["late_kind"]) == ("work_now", "open", None, None)
        nxt = story.next_step(store.conn, f["finding_id"], today=INSIDE)
        assert nxt["route"] == "corrected" and "frequency 7" in nxt["action"], (nxt["route"], nxt["action"])
        assert nxt["deadline"] == "2026-03-12"
        # its window names the corrected claim's own day, never the dispute's as if a corrected claim could go until then
        assert "own limit" not in nxt["action"], nxt["action"]
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_past_every_window_it_expires_on_the_disputes_last_day(tmp_path, compact):
    store, f = _humana_item(tmp_path, compact, CLOSED)
    try:
        assert f["work_state"] == "expired" and f["closes_on"] == "2026-10-02", (f["work_state"], f["closes_on"], f["state_basis"])
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_g2211_missing_its_diagnosis_is_disputed_with_the_same_fix(tmp_path, compact):
    """G2211 denied CO-16 MA63 (its first diagnosis missing) beside a visit the payer paid, at a payer that pays G2211:
    past the corrected claim's year the dispute asks the payer to reprocess it with the diagnosis listed first."""
    from remitwatch import story
    other = "20250303"
    book = [claim(1 + i, svc("99204", "250.00", "141.10", "141.10", "CAS*CO*45*108.90~", dos=other)
                  + svc("G2211", "18.00", "14.40", "14.40", "CAS*CO*45*3.60~", dos=other), cfi="16", plan="", dos=other) for i in range(25)]
    denied = (svc("99204", "250.00", "112.88", "141.10", "CAS*CO*45*108.90~CAS*PR*2*28.22~", dos=HUMANA_DOS)
              + svc("G2211", "18.00", "0.00", None, "CAS*CO*16*18.00~", dos=HUMANA_DOS) + "LQ*HE*MA63~")
    got = _run(tmp_path, compact, book + [claim(300, denied, cfi="16", plan="", dos=HUMANA_DOS)], PAY, "HUMANA", "61101", today=PAST)
    store = got.pop("_store")
    try:
        f = got["DENIED_MISSING_INFO"]
        assert f["procedure_code"] == "G2211" and (f["state_rule"], f["late_kind"]) == ("open_late", "appeal"), (f["state_rule"], f["late_kind"])
        nxt = story.next_step(store.conn, f["finding_id"], today=PAST)
        assert nxt["route"] == "appeal" and "Dispute it with Humana Medicare Advantage" in nxt["action"], nxt["action"]
        assert "reprocess G2211 with the diagnosis of the condition treated listed first" in nxt["action"], nxt["action"]
        assert "frequency 7" not in nxt["action"] and "as billed" not in nxt["action"], nxt["action"]
    finally:
        store.close()


def test_the_dispute_after_the_corrected_claim_is_read_only_where_detection_kept_it():
    """The payer's dispute window kept beside a corrected claim's limit (detect._dated) is the dispute's, never the
    corrected claim's own last day; traditional Medicare (MA130 has no appeal rights), a payer that takes no appeal of an
    ordinary denial (Kentucky Medicaid), an appeal item and a later day that is not the dispute's keep theirs."""
    from remitwatch import states
    f = {"finding_id": "F1", "signal": "DENIED_MISSING_MODIFIER", "category": "denial", "actionable": "correct_and_resubmit",
         "payer_group": "Humana Medicare Advantage", "payer_kind": "medicare_advantage", "payment_date": "2025-04-02",
         "service_date": "2025-03-12", "carc": "16", "rarc": "N822", "appeal_deadline": "2026-03-12", "legal_deadline": "2026-10-02"}
    assert states.dispute_after_correction(f) == "2026-10-02"
    wins = states.windows(f)
    assert not any(w["own"] and w["date"] == "2026-10-02" for w in wins), wins
    assert any(w["process"] == "appeal" and w["date"] == "2026-10-02" for w in wins), wins
    assert states.dispute_after_correction(dict(f, actionable="appeal")) is None
    assert states.dispute_after_correction(dict(f, legal_deadline="2026-09-30")) is None
    assert states.dispute_after_correction(dict(f, legal_deadline=None)) is None
    med = dict(f, payer_group="Medicare KY (CGS J15)", payer_kind="medicare", rarc="MA130", legal_deadline="2026-03-16")
    assert states.dispute_after_correction(med) is None
    ky = dict(f, payer_group="Medicaid KY", payer_kind="medicaid", legal_deadline="2026-10-02")
    assert states.dispute_after_correction(ky) is None
    # where detection kept the route of that day (states.legal_route), its record answers, and the windows read it once
    route = {"process": "appeal", "date": "2026-10-02", "own_limit": None, "basis": "Humana: a claim dispute within 18 months"}
    kept = dict(f, evidence={"legal_route": route})
    assert states.legal_route(kept) == route and states.dispute_after_correction(kept) == "2026-10-02"
    wins = states.windows(kept)
    assert [w["date"] for w in wins if w["process"] == "appeal" and not w["own"]].count("2026-10-02") == 1, wins
    assert not any(w["own"] and w["date"] == "2026-10-02" for w in wins), wins
    # an appeal's item whose record keeps a corrected-claim limit has no dispute behind a corrected claim
    fix_route = dict(route, process="corrected")
    assert states.dispute_after_correction(dict(f, actionable="appeal", evidence={"legal_route": fix_route})) is None


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_dispute_a_person_started_is_dated_by_the_dispute_window(tmp_path, compact):
    """A person pressed Started on it past the corrected claim's limit: its rule is the person's, its step is still the
    dispute, and the date it shows is the dispute's last day, never the corrected claim's limit that passed."""
    from remitwatch import actions, story
    store, f = _humana_item(tmp_path, compact, PAST)
    try:
        assert actions.apply_status(store.conn, f["finding_id"], "in_progress", actor="Biller One", at=PAST + "T15:00:00+00:00")
        store.conn.commit()
        out = story.explain(store.conn, f["finding_id"], today=PAST)
        n = out["next_step"]
        assert out["state"]["rule"] == "person_started", out["state"]["rule"]
        assert n["route"] == "appeal" and "Dispute it with Humana Medicare Advantage" in n["action"], (n["route"], n["action"])
        assert n["deadline"] == "2026-10-02", (n["deadline"], n["basis"])
    finally:
        store.close()


# UnitedHealthcare: a corrected claim within the participation agreement's filing limit, which is not on file (the date on
# file is the guide's own example, 90 days from the service); a reconsideration within 12 months of the remittance
UHC_PAST = "2025-08-01"         # past the 90 days (Jun 10, 2025), inside the 12 months (Apr 2, 2026)


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_corrected_claim_limit_that_stands_in_for_the_agreements_is_checked_before_the_dispute(tmp_path, compact):
    """The review of 11 Dec 2026 (L2): past a corrected-claim limit the rules do not confirm (the agreement's own number
    is not on file), the step never says a corrected claim sent now would be denied as late. It asks to check the
    agreement's limit first: still open, the corrected claim goes with the fix; passed, the dispute goes."""
    from remitwatch import story
    book = clean_visits(1, 25, "99215", "312.40", "131.45", cfi="CI", dos=HUMANA_DOS)
    got = _run(tmp_path, compact, book + [claim(300, HUMANA_VISIT + REPAIR + MOHS, cfi="CI", dos=HUMANA_DOS)], PAY, "UNITEDHEALTHCARE", "87726", today=UHC_PAST)
    store = got.pop("_store")
    try:
        f = got["DENIED_MISSING_MODIFIER"]
        assert (f["payer_group"], f["state_rule"], f["late_kind"]) == ("UnitedHealthcare", "open_late", "appeal"), \
            (f["payer_group"], f["state_rule"], f["late_kind"], f["state_basis"])
        nxt = story.next_step(store.conn, f["finding_id"], today=UHC_PAST)
        words = " ".join([nxt["action"]] + list(nxt["steps"]))
        assert nxt["route"] == "appeal" and "Dispute it with UnitedHealthcare" in nxt["action"], (nxt["route"], nxt["action"])
        assert "would be denied as late" not in words, words
        assert "not the participation agreement's own" in nxt["action"], nxt["action"]
        assert nxt["steps"][0].startswith("First check the corrected-claim limit in UnitedHealthcare's participation agreement"), nxt["steps"]
        assert "frequency 7" in nxt["steps"][0], nxt["steps"][0]
    finally:
        store.close()
