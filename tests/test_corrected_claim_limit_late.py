"""
An appeal's denial whose payer takes a corrected claim later than an appeal (the judge read of 11 Dec 2026). Some plans
take an appeal within a few months of the remittance and a corrected claim within a year of the date of service. Detection
keeps that later day as the payer's last day (legal_deadline), and the states read it as more time for the appeal: past
the appeal window, a visit denied as post-op care (an office visit billed with modifier 24, CO-97) said "the safe date
passed ..., but the payer's own limit is ...: send it now. Appeal to ..." with an appeal packet. Past the appeal window
only a corrected claim can go, and only for what a claim can change (here the diagnosis pointed to the visit).

Now detection records that the last day is the corrected-claim limit (evidence legal_route, with the appeal's own last
day), the states read it as a later window of its own route (states.legal_route, windows), and past the appeal's own last
day the item is open only under it (open_late, late window 'corrected'): its next step is a corrected claim with what it
changes, never an appeal, and it expires on the same day as before. Inside the appeal window, and up to the appeal's own
last day, nothing changes.

Every claim, patient, payer and amount here is invented (tests/review3/r3helpers, tests/test_expected_amounts). Each test
runs detection on the server's store file and on the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import story
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, usual, who

KINDS = ["file", "compact"]
# a Medicaid plan: 90 days from the remittance to appeal (125 its own last day), a corrected claim within 365 days of the
# date of service
PLAN = {"payer": "ANTHEM KENTUCKY MEDICAID TEST", "payer_id": "AKMTS"}
HUMANA = {"payer": "HUMANA CARE PLAN", "payer_id": "HUMNA"}
VISIT = "CB0000801C017"
LATE = "2026-12-31"           # past the appeal's own last day (Sep 12, 2026), inside the corrected-claim year (Apr 1, 2027)


def _mc(text: str) -> str:
    """A claim filed as Medicaid (CLP06 MC)."""
    return text.replace("*0.00*12*", "*0.00*MC*")


def _postop_visit(w: World, *, code_line: str | None = None, payer: dict = PLAN) -> None:
    """The plan's usual rates; an excision with a layered repair (10-day global) on Mar 25, paid; then the visit of Apr 1
    billed 99214-24, denied CO-97 with N525 (inside the global period of another service), answered May 10."""
    cfi = "MC" if payer is PLAN else "12"
    w.remit(usual("99214", "210.00", "88.00", 100, payer_cfi=cfi) + usual("11644", "520.00", "260.00", 200, payer_cfi=cfi)
            + usual("13132", "610.00", "300.00", 300, payer_cfi=cfi) + usual("11305", "160.00", "70.00", 400, payer_cfi=cfi), "20260310",
            **payer)
    wrap = _mc if payer is PLAN else (lambda t: t)
    surg = (sv("11644", "520.00", "260.00", 1, "CAS*CO*45*260.00~", "20260325", allowed="260.00")
            + sv("13132", "610.00", "150.00", 1, "CAS*CO*45*310.00~CAS*CO*59*150.00~", "20260325", allowed="150.00", mods="51"))
    w.remit([wrap(clm("CB0000800C017", "1", "1130.00", "410.00", surg, who=who(800), payer_ctl="KM800A", dos="20260325"))], "20260401",
            **payer)
    line = code_line or sv("99214", "210.00", "0.00", 1, "CAS*CO*97*210.00~LQ*HE*N525~", "20260401", mods="24")
    w.remit([wrap(clm(VISIT, "1", "210.00", "0.00", line, who=who(800), payer_ctl="KM801A", dos="20260401"))], "20260510", **payer)


def _item(w: World, signal: str = "EM_BUNDLED_MOD24") -> dict:
    got = w.rows("signal=? AND patient_control_number=?", signal, VISIT)
    assert len(got) == 1, [(r["signal"], r["procedure_code"]) for r in w.rows("patient_control_number=?", VISIT)]
    return got[0]


@pytest.mark.parametrize("kind", KINDS)
def test_a_post_op_visit_past_the_appeal_window_is_worked_by_a_corrected_claim_never_an_appeal(tmp_path, kind):
    """The judge's shape: a visit billed with modifier 24 denied as inside another service's global period, past the plan's
    window to appeal and inside its year for a corrected claim. The step says not to appeal, names the corrected-claim
    limit, and asks for a corrected claim only where the note shows an unrelated problem whose diagnosis the claim did not
    point to the visit; a wound check or suture removal is let go. No appeal packet. Its last day and its amount stay."""
    w = World(tmp_path, kind)
    _postop_visit(w)
    w.run(today=LATE)
    f = _item(w)
    assert (f["appeal_deadline"], f["legal_deadline"]) == ("2026-08-08", "2027-04-01")
    route = json.loads(f["evidence"])["legal_route"]
    assert (route["process"], route["date"], route["own_limit"]) == ("corrected", "2027-04-01", "2026-09-12"), route
    assert (f["work_state"], f["state_rule"], f["late_until"], f["late_kind"]) == ("work_now", "open_late", "2027-04-01", "corrected"), \
        f["state_basis"]
    assert f["closes_on"] == "2027-04-01"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    words = " ".join([nxt["action"]] + list(nxt["steps"]))
    assert nxt["route"] == "corrected", nxt["route"]
    assert nxt["action"].startswith("Do not appeal: Anthem / BCBS Medicaid's window to appeal closed on Sep 12, 2026. A corrected "
                                    "claim can still go until Apr 1, 2027"), nxt["action"]
    assert "point that problem's own diagnosis to 99214-24" in nxt["action"] and "frequency 7" in nxt["action"], nxt["action"]
    assert "wound check or suture removal, let it go" in nxt["action"], nxt["action"]
    assert "Appeal to" not in words and "send it now" not in words, words
    assert "build_packet" not in nxt["buttons"] and not nxt["appeal_ok"], nxt["buttons"]
    assert nxt["deadline"] == "2027-04-01" and nxt["expected_cents"] == f["shortfall_cents"] == 8800
    # the day after the corrected-claim limit, nothing is open any more
    w.run(run_id="r2", today="2027-04-02")
    assert _item(w)["work_state"] == "expired"
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_inside_the_appeal_window_and_its_own_last_day_the_same_visit_is_still_appealed(tmp_path, kind):
    """The rule's real cases: before the 90 days end the step is the appeal with the visit note, as before; past them and
    inside the plan's own 125 days it is still the appeal, sent now ("the safe date passed"). The corrected-claim year stays
    the item's last day."""
    w = World(tmp_path, kind)
    _postop_visit(w)
    w.run(today="2026-07-01")
    f = _item(w)
    assert (f["work_state"], f["state_rule"], f["late_until"]) == ("work_now", "open", None), f["state_basis"]
    assert f["closes_on"] == "2027-04-01"
    nxt = story.next_step(w.store.conn, f["finding_id"], today="2026-07-01")
    assert nxt["route"] == "appeal" and nxt["action"].startswith("Have a coder read the visit note of Apr 1, 2026 first"), nxt["action"]
    assert "appeal to Anthem / BCBS Medicaid for modifier 24" in nxt["action"], nxt["action"]
    assert "build_packet" in nxt["buttons"]
    w.run(run_id="r2", today="2026-08-20")
    f = _item(w)
    assert (f["state_rule"], f["late_until"]) == ("open", None), f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today="2026-08-20")
    assert nxt["route"] == "appeal" and nxt["action"].startswith("The safe date passed on Aug 8, 2026, but Anthem / BCBS Medicaid's own "
                                                                 "limit is Sep 12, 2026"), nxt["action"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_bundled_procedure_past_the_appeal_window_names_the_modifier_a_corrected_claim_changes(tmp_path, kind):
    """The same rule for a procedure denied as bundled (CO-97) with modifier 59 at the same plan: past its window to appeal,
    a corrected claim with XS in place of 59 where the note shows a separate lesion, else let it go; never an appeal."""
    w = World(tmp_path, kind)
    line = (sv("11644", "520.00", "260.00", 1, "CAS*CO*45*260.00~", "20260401", allowed="260.00")
            + sv("11305", "160.00", "0.00", 1, "CAS*CO*97*160.00~", "20260401", mods="59"))
    _postop_visit(w, code_line=line)
    w.run(today=LATE)
    f = _item(w, "PROCEDURE_BUNDLED")
    assert (f["state_rule"], f["late_kind"]) == ("open_late", "corrected"), f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    assert nxt["route"] == "corrected" and nxt["action"].startswith("Do not appeal:"), nxt["action"]
    assert "change modifier 59 on it to XS" in nxt["action"] and "same lesion or site, let it go" in nxt["action"], nxt["action"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_payer_whose_appeal_window_outlasts_its_corrected_claim_year_keeps_its_own_limit(tmp_path, kind):
    """Humana Medicare Advantage takes a dispute within 18 months, longer than its corrected-claim year: its last day is the
    appeal's own, no corrected-claim limit is read as a later window, and the item is appealed as before."""
    w = World(tmp_path, kind)
    _postop_visit(w, payer=HUMANA)
    w.run(today=LATE)
    f = _item(w)
    assert "legal_route" not in json.loads(f["evidence"]), f["evidence"]
    assert (f["state_rule"], f["late_until"]) == ("open", None), f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    assert nxt["route"] == "appeal", (nxt["route"], nxt["action"])
    w.store.close()


def test_the_dashboards_copy_gives_the_same_corrected_claim_step(tmp_path):
    """The serverless dashboard's copy keeps the item's evidence and its stored state: its next step is the same corrected
    claim, never the appeal."""
    from tests.test_story import dashboard_copy
    w = World(tmp_path, "file")
    _postop_visit(w)
    w.run(today=LATE)
    f = _item(w)
    server = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    copy = dashboard_copy(w.store, tmp_path)
    there = story.next_step(copy.conn, f["finding_id"], today=LATE)
    assert (there["route"], there["action"]) == (server["route"], server["action"]), there["action"]
    # the copy's own step, not only its agreement with the server's: the corrected claim, never the appeal
    assert there["route"] == "corrected" and there["action"].startswith("Do not appeal: Anthem / BCBS Medicaid's window to appeal "
                                                                        "closed on Sep 12, 2026"), there["action"]
    assert "point that problem's own diagnosis to 99214-24" in there["action"], there["action"]
    copy.close()
    w.store.close()


def test_every_appeal_denial_a_corrected_claim_can_fix_names_what_the_claim_changes():
    """Each denial detection dates by a corrected-claim limit beside its appeal window (detect.CORRECTABLE_APPEAL_SIGNALS)
    has its own corrected-claim words: what the claim changes, never the generic "as the reason codes say", never an
    appeal. An authorization denial finds the authorization first (states.route_of), so it has none here."""
    from remitwatch.detect import CORRECTABLE_APPEAL_SIGNALS
    fx = {"item": {}, "r835": {"rows": [], "day_rows": []}}
    for sig in sorted(CORRECTABLE_APPEAL_SIGNALS - {"DENIED_AUTH"}):
        code = "17003" if sig in ("DENIED_MISSING_PRIMARY", "ADDON_BUNDLED") else "99214" if sig.startswith("EM_") else "11305"
        f = {"signal": sig, "procedure_code": code, "modifiers": "59", "service_date": "2026-04-01", "payer_group": "Testcare Health"}
        fx["item"] = f
        words = story._corrected_change(f, fx)
        assert "as the reason and remark codes say" not in words, (sig, words)
        assert "frequency 7" in words and "appeal" not in words.lower(), (sig, words)


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_worklist_export_says_the_corrected_claim_and_its_last_day(host, tmp_path, monkeypatch):
    """The Worklist's export, as the drawer: past the window to appeal its "What to do" is the corrected claim, never the
    signal's appeal, and its "File by" is the corrected-claim limit the Due column shows, never the target date that passed."""
    import csv
    import io

    from remitwatch import insights
    from tests.test_dispute_after_corrected_limit import _page_line, _send_site
    w = World(tmp_path, "file" if host == "server" else "compact")
    _postop_visit(w)
    w.run(today=LATE)
    f = _item(w)
    assert (f["state_rule"], f["late_kind"], f["closes_on"]) == ("open_late", "corrected", "2027-04-01"), f["state_basis"]
    c = _send_site(w, host, tmp_path, monkeypatch, LATE)
    table = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)) if r["Claim ID"] == VISIT]
    labels = {t["key"]: t["label"] for t in insights.WORK_TYPES}
    said = _page_line(c, f["finding_id"])
    assert [(r["File by"], r["Kind of work"], r["What to do"]) for r in table] == [("2027-04-01", labels["fix"], said)], table
    assert said.startswith("Do not appeal: ") and "A corrected claim can still go until Apr 1, 2027" in said and "let it go" in said, said


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_worklist_export_dates_a_late_dispute_by_its_dispute_window(host, tmp_path, monkeypatch):
    """The other way round, in the export: a corrected claim's denial past the plan's corrected-claim limit is filed by the
    plan's window to dispute, the day its Due column shows, and its "What to do" is the dispute."""
    import csv
    import io

    from tests.test_dispute_after_corrected_limit import LATE as LATE_DISPUTE
    from tests.test_dispute_after_corrected_limit import VISIT as DISPUTED
    from tests.test_dispute_after_corrected_limit import _item as _disputed
    from tests.test_dispute_after_corrected_limit import _page_line, _send_site, _surgery_day
    w = World(tmp_path, "file" if host == "server" else "compact")
    _surgery_day(w)
    w.run(today=LATE_DISPUTE)
    fid = _disputed(w)["finding_id"]
    c = _send_site(w, host, tmp_path, monkeypatch, LATE_DISPUTE)
    table = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)) if r["Claim ID"] == DISPUTED]
    # (57 is right for that day's 90-day surgery and 25 is what the visit lacks for the Mohs beside it; the plan's corrected-claim
    # limit is not confirmed for this practice, and the words say so)
    (r,) = table
    said = r["What to do"]
    assert r["File by"] == "2027-04-06" and said == _page_line(c, fid) and said.startswith("Do not send a corrected claim: "), r
    assert "Its window to dispute the answer is open until Apr 6, 2027" in said and "Dispute it with UHC Medicare Advantage" in said, said
    assert "with modifier 25 added beside 57" in said and "not confirmed for this practice" in said, said
    assert said.endswith("or UHC Medicare Advantage takes no change past its corrected-claim limit, let it go."), said


@pytest.mark.parametrize("kind", KINDS)
def test_a_procedure_inside_an_earlier_surgerys_global_period_past_the_appeal_window_is_corrected_with_79(tmp_path, kind):
    """A shave removal billed with no modifier a week after an excision with a layered repair (10-day global periods), denied
    CO-97 with N525 (not covered within the global period of another service). Inside the window to appeal the step argues
    modifier 79; past it, the corrected claim adds 79, never XS or 59, which would be denied again."""
    w = World(tmp_path, kind)
    line = (sv("11644", "520.00", "260.00", 1, "CAS*CO*45*260.00~", "20260401", allowed="260.00")
            + sv("11305", "160.00", "0.00", 1, "CAS*CO*97*160.00~LQ*HE*N525~", "20260401"))
    _postop_visit(w, code_line=line)
    w.run(today="2026-07-01")
    f = _item(w, "PROCEDURE_BUNDLED")
    inside = story.next_step(w.store.conn, f["finding_id"], today="2026-07-01")
    # (the change goes first, the appeal only where it is refused: the read of the list of 24 Dec 2026)
    assert inside["route"] == "appeal" and "a corrected claim that adds modifier 79 to 11305, and appeal only if it is refused" in inside["action"], \
        inside["action"]
    assert "the 13132 of Mar 25, 2026" in inside["action"], inside["action"]
    w.run(run_id="r2", today=LATE)
    f = _item(w, "PROCEDURE_BUNDLED")
    assert (f["state_rule"], f["late_kind"]) == ("open_late", "corrected"), f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    assert nxt["route"] == "corrected" and nxt["action"].startswith("Do not appeal:"), nxt["action"]
    assert ("CO-97 with N525 puts 11305 inside another surgery's global period. If the note shows 11305 was unrelated to that "
            "surgery, add modifier 79 to it (not 59 or XS)") in nxt["action"], nxt["action"]
    assert "XS (or 59)" not in nxt["action"] and "part of that surgery's own care, let it go" in nxt["action"], nxt["action"]
    if kind == "file":
        from tests.test_story import dashboard_copy
        copy = dashboard_copy(w.store, tmp_path)
        there = story.next_step(copy.conn, f["finding_id"], today=LATE)
        assert there["action"] == nxt["action"], there["action"]
        copy.close()
    w.store.close()


# what a procedure inside an earlier surgery's global period that was not unrelated to it takes instead of 79
STAGED = "staged or planned at"
WIDER = "more extensive than it (a wider re-excision for margins)"
RETURN = "78 for a return to the operating or procedure room for a complication of"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("mods", ["", "59", "79"], ids=["none", "59", "79"])
@pytest.mark.parametrize("today", ["2026-06-01", LATE], ids=["appeal", "corrected"])
def test_a_procedure_inside_an_earlier_surgerys_global_period_names_58_and_78_beside_79(tmp_path, kind, mods, today):
    """A wider re-excision of the same site for margins a week after the excision (a 10-day global period), denied CO-97
    with N525. It was not unrelated to that surgery, so 79 does not fit, yet it is paid outside the surgery's package:
    staged or planned at that surgery, or more extensive than it, it takes 58; a return to the operating or procedure room
    for a complication of it takes 78, where the payer pays that. The step names both beside 79, inside the window to
    appeal and past it (the corrected claim), whatever modifier the line carries, and the item box says the same; only the
    surgery's own care is let go. A line billed with 79 is never told to add 79: it can take 58 in its place."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    line = sv("11644", "520.00", "0.00", 1, "CAS*CO*97*520.00~LQ*HE*N525~", "20260401", mods=mods)
    _postop_visit(w, code_line=line)
    w.run(today=today)
    f = _item(w, "PROCEDURE_BUNDLED")
    nxt = story.next_step(w.store.conn, f["finding_id"], today=today)
    words = " ".join([nxt["action"]] + list(nxt["steps"]) + list(nxt["needs"]))
    assert nxt["route"] == ("corrected" if today == LATE else "appeal"), (nxt["route"], nxt["action"])
    assert STAGED in words and WIDER in words and RETURN in words, words
    assert "part of that surgery's own care, let it go" in words, words
    if mods == "79":
        assert "58 in place of 79" in words and "add modifier 79" not in words and "the right modifier is 79" not in words, words
    else:
        assert "79" in words and ("add modifier 58" in words or "58 instead" in words or "replace 59 on it with 58" in words), words
    box = appeals.next_step(f)
    if today != LATE:           # past the window to appeal, the box defers to the item's own step (appeals.LATE_FIX_NEXT)
        assert "58" in box and STAGED in box and RETURN in box, box
    w.store.close()


@pytest.mark.parametrize("sig, rarc, mods, ev, want", [
    ("PROCEDURE_BUNDLED", "M144", "", {"global_of": {"code": "11644", "date": "2026-03-25", "global_days": 10}},
     "CO-97 with M144 puts 11305 inside another surgery's global period. If the note shows 11305 was unrelated to that surgery, add "
     "modifier 79 to it (not 59 or XS)"),
    ("PROCEDURE_BUNDLED", "M144", "", {}, "If the note shows 11305 was done on a separate lesion or site, add modifier XS (or 59) to it"),
    ("PROCEDURE_BUNDLED", "N525", "59", {}, "If the note shows 11305 was unrelated to that surgery, replace 59 on it with 79"),
    # a line billed with 79: never told to add it, and 58 may take its place (review 2 of 12 Dec 2026)
    ("PROCEDURE_BUNDLED", "N525", "79", {}, "11305 already carries modifier 79, so a corrected claim can change only that modifier or the "
                                            "diagnosis pointed to it. If the note shows 11305 was staged or planned at the earlier surgery "
                                            "whose global period it fell in, or more extensive than it (a wider re-excision for margins), "
                                            "put 58 in place of 79"),
    # a line billed with 58 or 78 says how it relates to that surgery: never told to add 79 or 58 (review 3 of 13 Dec 2026)
    ("PROCEDURE_BUNDLED", "N525", "58", {}, "11305 already carries modifier 58, so a corrected claim can change only that modifier or the "
                                            "diagnosis pointed to it. If the note shows 11305 was unrelated to that surgery, put 79 in "
                                            "place of 58"),
    ("PROCEDURE_BUNDLED", "N525", "78", {}, "11305 already carries modifier 78, so a corrected claim can change only that modifier or the "
                                            "diagnosis pointed to it. If the note shows 11305 was unrelated to that surgery, put 79 in "
                                            "place of 78"),
    ("PROCEDURE_BUNDLED", "", "59", {}, "change modifier 59 on it to XS (a separate structure)"),
    ("ADDON_BUNDLED", "N525", "", {}, "(modifier 79 on both, where the note shows they were unrelated to the earlier surgery whose "
                                      "global period this date falls in; not 59 or XS)"),
    ("ADDON_BUNDLED", "N525", "58", {}, "(modifier 58 on both, as billed, where the note shows they were staged or planned at the earlier "
                                        "surgery whose global period this date falls in, or more extensive than it; 79 in its place only "
                                        "where the note shows they were unrelated to that surgery)"),
    ("ADDON_BUNDLED", "", "", {}, "(a modifier such as XS for a separate lesion)"),
])
def test_the_corrected_claim_names_79_only_inside_another_surgerys_global_period(sig, rarc, mods, ev, want):
    """What a corrected claim of a bundled procedure changes: 79 where the payer's words put it inside another surgery's
    global period (N525; M144 only with an earlier surgery on file), else the separate lesion's XS, as before."""
    code = "17003" if sig == "ADDON_BUNDLED" else "11305"
    f = {"signal": sig, "procedure_code": code, "carc": "97", "rarc": rarc, "modifiers": mods, "service_date": "2026-04-01",
         "payer_group": "Testcare Health", "evidence": ev}
    words = story._corrected_change(f, {"item": f, "r835": {"rows": [], "day_rows": []}})
    assert want.replace("11305", code) in words, words


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("code, mods, charge", [("11644", "58", "520.00"), ("13132", "78", "610.00")], ids=["re-excision-58", "return-78"])
@pytest.mark.parametrize("today", ["2026-06-01", LATE], ids=["appeal", "corrected"])
def test_a_procedure_billed_58_or_78_inside_an_earlier_surgerys_global_period_is_worked_as_billed(tmp_path, kind, code, mods, charge,
                                                                                                    today):
    """A wider re-excision of the excision's site a week later, billed 11644-58, or a return to the procedure room to repair
    its wound again, billed 13132-78, denied CO-97 with N525 inside the excision's 10-day global period (review 3 of 13 Dec
    2026). Inside the window to appeal the step appeals the line as billed with the operative note, and the letter asks for it
    as billed. Past that window the corrected claim can change only the line's modifier or its diagnosis: 79 in place of 58 or
    78 only where the note shows the line was unrelated to that surgery, and as billed a corrected claim changes nothing.
    Never told to add 79 or 58, never that it was unrelated, never that 79 was left off the claim."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    line = sv(code, charge, "0.00", 1, f"CAS*CO*97*{charge}~LQ*HE*N525~", "20260401", mods=mods)
    _postop_visit(w, code_line=line)
    w.run(today=today)
    f = _item(w, "PROCEDURE_BUNDLED")
    nxt = story.next_step(w.store.conn, f["finding_id"], today=today)
    words = " ".join([nxt["action"]] + list(nxt["steps"]) + list(nxt["needs"]))
    for wrong in ("add modifier 79", "add modifier 58", "the right modifier is 79", "change the letter's 79", "left off the claim"):
        assert wrong not in words, (wrong, words)
    assert nxt["expected_cents"] == f["shortfall_cents"], (nxt["expected_cents"], f["shortfall_cents"])
    if today == LATE:
        assert (f["state_rule"], f["late_kind"]) == ("open_late", "corrected"), f["state_basis"]
        assert nxt["route"] == "corrected" and nxt["action"].startswith("Do not appeal:"), nxt["action"]
        assert (f"{code} already carries modifier {mods}, so a corrected claim can change only that modifier or the diagnosis pointed "
                f"to it. If the note shows {code} was unrelated to that surgery, put 79 in place of {mods}") in nxt["action"], nxt["action"]
        assert "frequency 7" in nxt["action"] and "a corrected claim changes nothing: let it go" in nxt["action"], nxt["action"]
    else:
        assert nxt["route"] == "appeal", nxt["route"]
        assert f"{code} was billed with modifier {mods}, yet CO-97 with N525 puts it inside another surgery's global period" in nxt["action"], \
            nxt["action"]
        letter = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})["letter"]
        assert f"We ask that CPT {code}-{mods} be reprocessed as billed and paid." in letter, letter
        assert "unrelated" not in letter and "modifier 79" not in letter, letter
    if kind == "file":
        from tests.test_story import dashboard_copy
        copy = dashboard_copy(w.store, tmp_path)
        there = story.next_step(copy.conn, f["finding_id"], today=today)
        assert there["action"] == nxt["action"], there["action"]
        copy.close()
    w.store.close()
