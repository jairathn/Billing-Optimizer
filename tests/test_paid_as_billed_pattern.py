"""
A modifier denial the payer pays as billed when asked again (the judge read of 11 Dec 2026). A plan denied visits billed
with modifier 57 on a surgery day with CO-16 and N822 (a modifier missing), and later paid most of them as billed: on the
original claim, the modifier unchanged, no corrected claim. RemitWatch read each new denial of the same kind as a billing
error and told the biller to add or correct the modifier on a corrected claim, when the modifier was right and the payer's
own record showed what works: a request to reprocess the line as billed.

Now detection reads the payer's own record for the denial: its other lines of the same code family and modifiers that it
denied with the same reason and remark, and then paid as billed on a later answer (the modifiers unchanged, not a
replacement claim), against those it paid only once corrected. Where at least three were paid as billed and more than
were corrected, the item is a dispute (actionable 'appeal', evidence 'paid_as_billed'): its next step asks the payer to
reprocess the line as billed with the visit note, names the payer's record, and says not to send a corrected claim
changing the modifier; its kind of work is "Appeal with the visit note". A payer that paid the earlier ones only on
corrected claims, or with another modifier, another payer's record, or fewer than three: the corrected claim, as before.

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
PLAN = {"payer": "UHC MEDICARE SOLUTIONS TEST", "payer_id": "UHCMS"}
OTHER = {"payer": "AETNA MEDICARE TEST PLAN", "payer_id": "AETMT"}
VISIT = "CB0000901C017"
DOS = "20260302"
TODAY = "2026-05-01"          # inside the plan's corrected-claim limit (May 31, 2026) and its 12 months to dispute


def _rates(w: World, payer: dict = PLAN) -> None:
    w.remit(usual("99215", "260.00", "150.00", 100, dos="20260202") + usual("17311", "650.00", "500.00", 200, dos="20260202")
            + usual("14040", "900.00", "700.00", 300, dos="20260202"), "20260216", **payer)


def _surgery_claim(pcn: str, n: int, dos: str, visit: str, ctl: str) -> str:
    """A Mohs stage and a flap (90-day global) paid, and the visit line given."""
    lines = (sv("17311", "650.00", "500.00", 1, "CAS*CO*45*150.00~", dos, allowed="500.00")
             + sv("14040", "900.00", "350.00", 1, "CAS*CO*45*200.00~CAS*CO*59*350.00~", dos, allowed="350.00", mods="51") + visit)
    return clm(pcn, "1", "1810.00", "850.00", lines, who=who(n), payer_ctl=ctl, dos=dos)


def _denied_visit(dos: str, mods: str = "57") -> str:
    return sv("99215", "260.00", "0.00", 1, "CAS*CO*16*260.00~LQ*HE*N822~", dos, mods=mods)


def _earlier(w: World, *, n: int = 3, payer: dict = PLAN, paid_mods: str = "57", corrected: bool = False) -> None:
    """n other patients' surgery days with the visit billed 99215-57, denied CO-16 N822 on Jan 12, then the visit paid on
    Feb 20: on the original claim with the modifier as billed, unless `paid_mods` changes it or `corrected` makes the
    paying answer a replacement claim (CLP09 7)."""
    first, again = [], []
    for i in range(n):
        pcn, dos = f"CB00009{10 + i:02d}C017", f"202512{10 + i:02d}"
        first.append(_surgery_claim(pcn, 910 + i, dos, _denied_visit(dos), f"UP{910 + i}A"))
        paid = clm(pcn, "1", "260.00", "150.00", sv("99215", "260.00", "150.00", 1, "CAS*CO*45*110.00~", dos, allowed="150.00",
                                                    mods=paid_mods), who=who(910 + i), payer_ctl=f"UP{910 + i}B", dos=dos)
        again.append(paid.replace("*11~", "*11*7~", 1) if corrected else paid)
    w.remit(first, "20260112", **payer)
    w.remit(again, "20260220", **payer)


def _item_world(w: World, **earlier) -> None:
    _rates(w)
    if earlier.pop("none", False) is False:
        _earlier(w, **earlier)
    w.remit([_surgery_claim(VISIT, 900, DOS, _denied_visit(DOS), "UH900A")], "20260406", **PLAN)


def _item(w: World) -> dict:
    got = w.rows("signal='DENIED_MISSING_MODIFIER' AND patient_control_number=?", VISIT)
    assert len(got) == 1, [(r["signal"], r["procedure_code"]) for r in w.rows("patient_control_number=?", VISIT)]
    return got[0]


def _kind(f: dict) -> str:
    return insights.work_type(f["signal"], f["actionable"], f["carc"], f["state_rule"], f["late_kind"])


@pytest.mark.parametrize("kind", KINDS)
def test_a_denial_the_payer_paid_as_billed_before_is_asked_to_be_reprocessed_as_billed(tmp_path, kind):
    """The judge's shape: the plan paid three earlier denials of the same visit with modifier 57 as billed. The new denial
    is a dispute asking for the line as billed, naming the payer's record; never a corrected claim changing the modifier.
    Its amount and its item stay."""
    w = World(tmp_path, kind)
    _item_world(w)
    w.run(today=TODAY)
    f = _item(w)
    ev = json.loads(f["evidence"])
    assert f["actionable"] == "appeal", (f["actionable"], ev.get("paid_as_billed"))
    pab = ev["paid_as_billed"]
    assert (pab["n"], pab["corrected"], pab["last"], pab["modifiers"]) == (3, 0, "2026-02-20", ["57"]), pab
    assert (f["work_state"], f["state_rule"]) == ("work_now", "open"), f["state_basis"]
    assert f["appeal_deadline"] >= "2027-04-06", f["appeal_deadline"]
    assert _kind(f) == "note"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    words = " ".join([nxt["action"]] + list(nxt["steps"]))
    assert nxt["route"] == "appeal", nxt["route"]
    assert nxt["action"].startswith("Ask UHC Medicare Advantage to reprocess 99215-57 as billed, with the visit note: it paid as billed "
                                    "3 other lines of 99215 with modifier 57"), nxt["action"]
    assert "Feb 20, 2026" in nxt["action"] and "CO-16 with N822" in nxt["action"], nxt["action"]
    assert "Do not send a corrected claim changing the modifier" in words, words
    assert "frequency 7" not in words and "Add or correct the modifier" not in words, words
    assert "build_packet" in nxt["buttons"] and nxt["expected_cents"] == f["shortfall_cents"] == 15000
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["corrected", "other_modifier", "other_payer", "two", "none"])
def test_without_the_payers_own_record_the_denial_is_still_a_corrected_claim(tmp_path, kind, case):
    """The rule's real cases stay: a payer that paid the earlier ones only on replacement claims, or with modifier 25 in
    place of 57, another payer's record, two earlier ones, or none: the corrected claim with the modifier, as before.
    Since the hand read of 24 Dec 2026 the step says which modifier. The day holds a Mohs stage (no follow-up days) and a
    flap (90 days): 57 is right for the flap, and the visit needs 25 beside it for the Mohs. "Add or correct the modifier"
    left a biller to put 25 in place of 57."""
    w = World(tmp_path, kind)
    if case == "other_payer":
        _rates(w, OTHER)
        _earlier(w, payer=OTHER)
        _item_world(w, none=True)
    else:
        _item_world(w, **{"corrected": {"corrected": True}, "other_modifier": {"paid_mods": "25"}, "two": {"n": 2},
                          "none": {"none": True}}[case])
    w.run(today=TODAY)
    f = _item(w)
    assert f["actionable"] == "correct_and_resubmit" and "paid_as_billed" not in json.loads(f["evidence"]), case
    assert _kind(f) == "fix"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    assert nxt["route"] == "corrected" and nxt["action"].startswith(
        "Add modifier 25 beside 57 on 99215, and keep 57: it is right for the 90-day 14040 of that day. Add 25 for the same-day 17311"), nxt["action"]
    assert "resubmit as a corrected claim, frequency 7" in nxt["action"], nxt["action"]
    w.store.close()


def test_the_dashboards_copy_gives_the_same_reprocess_as_billed_step(tmp_path):
    """The serverless dashboard's copy keeps the item's evidence: its next step is the same request as billed."""
    from tests.test_story import dashboard_copy
    w = World(tmp_path, "file")
    _item_world(w)
    w.run(today=TODAY)
    f = _item(w)
    server = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    copy = dashboard_copy(w.store, tmp_path)
    there = story.next_step(copy.conn, f["finding_id"], today=TODAY)
    assert (there["route"], there["action"]) == (server["route"], server["action"]), there["action"]
    assert there["action"].startswith("Ask UHC Medicare Advantage to reprocess 99215-57 as billed"), there["action"]
    copy.close()
    w.store.close()


def test_the_packet_and_the_export_ask_for_the_line_as_billed(tmp_path):
    """The appeal packet is a dispute of the answer as billed that names the payer's own record, with no correction
    instructions; the export's step says the same."""
    from remitwatch import appeals
    w = World(tmp_path, "file")
    _item_world(w)
    w.run(today=TODAY)
    f = _item(w)
    p = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})
    assert p["corrected_claim_instructions"] is None, p["corrected_claim_instructions"]
    assert "Claim payment dispute: 99215-57 denied (16" in p["letter"], p["letter"][:400]
    assert "The plan has paid as billed 3 other lines of CPT 99215 with modifier 57" in p["letter"], p["letter"]
    assert "most recently on 2026-02-20" in p["letter"] and "reprocess CPT 99215-57 as billed" in p["letter"]
    assert appeals.next_step(f) == appeals.AS_BILLED_NEXT
    w.store.close()


def test_the_kind_follows_the_dispute_and_each_kind_lists_what_it_counts():
    import itertools
    import sqlite3

    from remitwatch import states
    assert insights.work_type("DENIED_MISSING_MODIFIER", "appeal", "16", "open", None) == "note"
    assert insights.work_type("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16", "open", None) == "fix"
    # past its window to dispute and open only under a later corrected-claim limit: the corrected claim's kind
    assert insights.work_type("DENIED_MISSING_MODIFIER", "appeal", "16", "open_late", "corrected") == "fix"
    assert insights.work_type("DENIED_MISSING_MODIFIER", "appeal", "16", "follow_up_due", None) == "follow"
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE findings (id INTEGER PRIMARY KEY, signal TEXT, actionable TEXT, carc TEXT, state_rule TEXT, late_kind TEXT)")
    sigs = [("DENIED_MISSING_MODIFIER", "appeal", "16"), ("DENIED_MISSING_MODIFIER", "correct_and_resubmit", "16"),
            ("DENIED_CODING", "appeal", "4"), ("EM_BUNDLED_MOD24", "appeal", "97"), ("NOT_A_KNOWN_SIGNAL", "appeal", None),
            ("CLAIM_DENIED_UNPAID", "correct_and_resubmit", "16"), (None, None, None)]
    rows = []
    for i, ((sig, act, carc), rule, late) in enumerate(itertools.product(
            sigs, [None, "open", "open_late"] + sorted(states.WORK_AGAIN), [None, "corrected", "appeal"])):
        c.execute("INSERT INTO findings VALUES (?,?,?,?,?,?)", (i, sig, act, carc, rule, late))
        rows.append((i, insights.work_type(sig, act, carc, rule, late)))
    for cols in ({r[1] for r in c.execute("PRAGMA table_info(findings)")}, None):
        seen: dict[int, list[str]] = {}
        for t in insights.WORK_TYPES:
            cond, params = insights.kind_sql(t["key"], cols)
            got = {r[0] for r in c.execute(f"SELECT id FROM findings WHERE {cond}", params)}
            want = {i for i, k in rows if k == t["key"]} if cols else {
                i for i, ((sig, act, carc), _r, _l) in enumerate(itertools.product(
                    sigs, [None, "open", "open_late"] + sorted(states.WORK_AGAIN), [None, "corrected", "appeal"]))
                if insights.work_type(sig, act, carc) == t["key"]}
            assert got == want, (t["key"], cols is None)
            for i in got:
                seen.setdefault(i, []).append(t["key"])
        assert all(len(v) == 1 for v in seen.values()) and len(seen) == len(rows)


@pytest.mark.parametrize("kind", KINDS)
def test_past_its_window_to_dispute_inside_a_later_corrected_claim_limit_it_is_corrected_only_if_the_modifier_was_wrong(tmp_path, kind):
    """A plan whose corrected-claim limit runs past its window to dispute (120 days from the remittance to appeal, a year
    from the date of service to correct): past the window to dispute, the request as billed can no longer go, and a
    corrected claim changes only the claim, so it goes only if the note shows the modifier was wrong; else let it go."""
    plan = {"payer": "ANTHEM MEDICARE ADVANTAGE TEST", "payer_id": "ANTMA"}
    w = World(tmp_path, kind)
    _rates(w, plan)
    _earlier(w, payer=plan)
    w.remit([_surgery_claim(VISIT, 900, DOS, _denied_visit(DOS), "AN900A")], "20260406", **plan)
    late = "2026-09-15"           # past Aug 4, 2026 (120 days), inside Mar 2, 2027 (a year from the date of service)
    w.run(today=late)
    f = _item(w)
    assert f["actionable"] == "appeal" and json.loads(f["evidence"])["paid_as_billed"]["n"] == 3
    assert (f["state_rule"], f["late_kind"]) == ("open_late", "corrected"), f["state_basis"]
    assert _kind(f) == "fix"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=late)
    assert nxt["route"] == "corrected", nxt["route"]
    assert "its window to dispute has closed, and a corrected claim can change only the claim" in nxt["action"], nxt["action"]
    assert "If the note shows the modifier on 99215 was wrong, correct it" in nxt["action"] and "if it was right, let it go" in nxt["action"]
    w.store.close()


def _minor_claim(pcn: str, n: int, dos: str, visit: str, ctl: str) -> str:
    """A Mohs stage (a 0-day global period) and an intermediate repair (10 days) paid, and the visit line given: no
    procedure of the day has a 90-day global period."""
    lines = (sv("17313", "700.00", "520.00", 1, "CAS*CO*45*180.00~", dos, allowed="520.00")
             + sv("12034", "500.00", "175.00", 1, "CAS*CO*45*150.00~CAS*CO*59*175.00~", dos, allowed="175.00", mods="51") + visit)
    return clm(pcn, "1", "1460.00", "695.00", lines, who=who(n), payer_ctl=ctl, dos=dos)


@pytest.mark.parametrize("kind", KINDS)
def test_a_57_beside_only_minor_procedures_never_borrows_the_payers_record_of_major_surgery_days(tmp_path, kind):
    """The plan paid its earlier visits with 57 as billed on major surgery days (a flap, 90 days). A visit billed with 57 on
    a day whose procedures all have a 0- or 10-day global period is no such visit: 57 (the decision for a major surgery)
    does not apply there, 25 does. It is the corrected claim changing 57 to 25, naming the day's procedures, never a
    request to reprocess 57 as billed, and no bulk appeal takes it."""
    w = World(tmp_path, kind)
    _rates(w)
    _earlier(w)
    w.remit([_minor_claim(VISIT, 900, DOS, _denied_visit(DOS), "UH900A")], "20260406", **PLAN)
    w.run(today=TODAY)
    f = _item(w)
    ev = json.loads(f["evidence"])
    assert f["actionable"] == "correct_and_resubmit" and "paid_as_billed" not in ev, (f["actionable"], ev.get("paid_as_billed"))
    assert ev.get("same_day_codes") == ["12034", "17313"], ev
    assert _kind(f) == "fix"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    words = " ".join([nxt["action"]] + list(nxt["steps"]))
    assert nxt["route"] == "corrected" and nxt["action"].startswith("Change modifier 57 to 25 on 99215 when the note shows a separate "
                                                                   "evaluation: the same-day procedures (12034, 17313)"), nxt["action"]
    assert "as billed" not in words, words
    # past the plan's corrected-claim limit (May 31, 2026), inside its window to dispute: the dispute asks for 25 in
    # place of 57, never for 57 as billed
    w.run(run_id="r2", today="2026-07-15")
    f = _item(w)
    assert (f["state_rule"], f["late_kind"]) == ("open_late", "appeal"), f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today="2026-07-15")
    assert "ask UHC Medicare Advantage to reprocess 99215 with modifier 25 in place of 57: the same-day procedures (12034, "\
        "17313)" in nxt["action"], nxt["action"]
    assert "as billed" not in " ".join([nxt["action"]] + list(nxt["steps"])), nxt["steps"]
    w.store.close()


MEDICARE = {"payer": "KY MEDICARE", "payer_id": "MCRKY"}


def _minor_world(w: World, payer: dict) -> None:
    _rates(w, payer)
    w.remit([_minor_claim(VISIT, 900, DOS, _denied_visit(DOS), "UH900A")], "20260406", **payer)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer", [PLAN, MEDICARE], ids=["plan", "medicare"])
def test_inside_the_limit_the_packet_and_the_what_to_do_change_57_to_25_on_a_minor_day(tmp_path, kind, payer):
    """Inside the corrected-claim limit, a visit billed with 57 on a day whose procedures all have a 0- or 10-day global
    period is corrected to 25. The packet's correction instructions and the item box's and the Worklist's "What to do"
    (appeals.next_step) say so, as the step does: never "add the missing or correct modifier the remark names", which leaves
    a biller adding a modifier beside 57. Medicare Part B takes the change as a reopening, and its step names it too."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    _minor_world(w, payer)
    w.run(today=TODAY)
    f = _item(w)
    assert (f["actionable"], f["work_state"], f["state_rule"]) == ("correct_and_resubmit", "work_now", "open"), f["state_basis"]
    medicare = payer is MEDICARE
    want = appeals.MEDICARE_MINOR_57_NEXT if medicare else appeals.MINOR_57_NEXT
    assert appeals.next_step(f) == want, appeals.next_step(f)
    assert "modifier 57 to 25 on the visit" in want and "no separate evaluation" in want, want
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    if medicare:
        assert nxt["action"] == want, nxt["action"]
    else:
        assert nxt["action"].startswith("Change modifier 57 to 25 on 99215 when the note shows a separate evaluation"), nxt["action"]
    p = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})
    fix = p["corrected_claim_instructions"]
    said = ("Change modifier 57 to 25 on 99215" if medicare else "Replace modifier 57 with modifier 25 on 99215") + \
        ": the same-day procedures (12034, 17313) have a 0- or 10-day global period"
    assert fix.startswith(said), fix
    assert "missing or correct" not in fix and "Add or correct" not in fix, fix
    assert ("reopening" in fix) is medicare and ("frequency code 7" in fix) is not medicare, fix
    w.store.close()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_each_hosts_packet_box_and_export_change_57_to_25_on_a_minor_day(host, tmp_path, monkeypatch):
    """Through the site, on the server's store and on the serverless dashboard's copy: the packet's correction instructions,
    the item box's "What to do" and the Worklist export's say 25 in place of 57, the last two in the words of the item's own page
    (since 29 Dec 2026, where they had said the change in words of their own)."""
    import csv
    import io

    from tests.test_dispute_after_corrected_limit import _send_site
    w = World(tmp_path, "file" if host == "server" else "compact")
    _minor_world(w, PLAN)
    w.run(today=TODAY)
    fid = _item(w)["finding_id"]
    c = _send_site(w, host, tmp_path, monkeypatch, TODAY)
    p = c.get(f"/api/appeal/{fid}").json()
    assert p["corrected_claim_instructions"].startswith("Replace modifier 57 with modifier 25 on 99215"), p["corrected_claim_instructions"]
    page = c.get(f"/api/findings/{fid}?story=1").json()
    step = page["explain"]["next_step"]["action"]
    assert step.startswith("Change modifier 57 to 25 on 99215 when the note shows a separate evaluation"), step
    assert page["finding"]["next_step"] == step, page["finding"]["next_step"]
    table = list(csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)))
    (row,) = [r for r in table if r["Code"] == "99215"]
    assert row["What to do"] == step, row["What to do"]
