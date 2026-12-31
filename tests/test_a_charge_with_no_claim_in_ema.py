"""
A claim went out, nothing came back, and EMA has no claim for its charge any more.

The page of such a claim sent the biller after the insurer it had gone to. But EMA's A/R holds the same service open for insurance with no
claim created, often under another insurer (somebody corrected the patient's coverage): the money waits for a claim, not for an answer. Eight
claims stood so on 31 Dec 2026, and four more were on no list, because no source could show an answer to them. The rule (unanswered.moved):

  1   Another insurer in EMA: check who covered the patient, then create the claim for that one, by its own last day and at its price.
  2   The same insurer: look the claim up there, then create it again and send it.
  3   Said only where the A/R was made after the claim went out, holds every service of it under one first payer with a balance and no
      claim, and no claim file has sent them since.
  4   It waits for no newer report: an answer is not what is missing.

Every name, claim id, payer, date and amount here is invented (tests/ema_fixtures.py, tests/test_gap_one_claim.py).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import appeals, codes, story, unanswered  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_837_sends import KINDS, clm837, send  # noqa: E402
from tests.test_ema_wiring import remit  # noqa: E402
from tests.test_gap_one_claim import _world  # noqa: E402
from tests.test_gap_unseen import _unseen, clm837_second  # noqa: E402

D = dt.date
TODAY = "2026-05-03"
BC = ("BLUE CROSS TEST", "BCT01")           # the insurer the claim went to, as the claim file names it
OLD = "Anthem / BCBS"                       # ... and as every page does
CLAIM, VISIT, SENT, AS_OF = F.claim_id(71), D(2026, 3, 5), "20260309", D(2026, 4, 25)
MEDICARE, OTHER, SAME = F.PAYERS["medicare"], F.PAYERS["commercial"], F.PAYERS["bcbs"]
PATH = ("88305", "64.00", "20260305")       # the service billed: code, charge, day


def held(payer: str = MEDICARE, code: str = "88305", **more) -> dict:
    """The patient's service in EMA's A/R of April 25: open for insurance under `payer` as the first payer, with no claim created."""
    return F.ar_row(**{**dict(claim=None, link=None, party="Insurance", coverage="Primary", current=64.0, cpt=code, svc=VISIT, patient="Sample, Pat",
                              status=None, aging=AS_OF, primary=payer), **more})


def told(tmp_path, kind, monkeypatch, ar: list, *, sends=None, today: str = TODAY, after=None) -> tuple:
    """The day's run over this A/R and these claim files [(claim, day)] (by default the 88305, sent to Blue Cross on March 9): the store, the
    never-answered item of the claim (None where it is on no list) and the claims counted as nobody can check."""
    s, lg = _world(tmp_path, kind, monkeypatch, [], ar)
    for claim, on in sends or [(clm837(CLAIM, [PATH], payer=BC), SENT)]:
        send(s, tmp_path, [claim], on)
    if after:
        after(s)
    det = Detector(s, run_id="r1", today=today)
    det.run()
    assert det.ema_errors == [], det.ema_errors
    lg.close()
    s.conn.row_factory = None
    cols = [r[1] for r in s.conn.execute("PRAGMA table_info(findings)")]
    rows = [dict(zip(cols, r)) for r in s.conn.execute("SELECT * FROM findings WHERE patient_control_number = ? AND COALESCE(stale, 0) = 0", (CLAIM,))]
    assert len(rows) < 2, [(r["signal"], r["title"]) for r in rows]
    return s, rows[0] if rows else None, [c[0] for c in _unseen(s).get("claims") or []]


def reaches(day: str = "2026-06-05", payer: str = BC[0]):
    """`payer` pays another patient on `day`: its remittances, and the files on hand, reach that day."""
    def on(s):
        remit(s, trace=F.check_no(990 + len(payer)), paid_on=day, payer=payer, claims=[
            {"pcn": F.claim_id(990), "last": "REACHES", "first": "PAT", "member": "MEMBER000990", "status": "1",
             "lines": [("2026-02-20", "99212", 100, 70, [("CO", "45", 30)])]}])
    return on


def page(s, f: dict, today: str = TODAY) -> dict:
    """The item's page; the list, its export and Ask say the same words."""
    s.conn.row_factory = None
    out = story.explain(s.conn, f["finding_id"], today=today)
    nxt = out["next_step"]
    said = unanswered.usual_limit(f, unanswered.says(f, f["appeal_deadline"], today))
    assert nxt["action"] == said, (nxt["action"], said)
    return out


# ------------------------------------------------------------------------------------------------ 1: under another insurer
@pytest.mark.parametrize("kind", KINDS)
def test_a_charge_ema_moved_to_another_insurer_is_billed_there(tmp_path, kind, monkeypatch):
    s, f, unseen = told(tmp_path, kind, monkeypatch, [held(note="Coverage changed, bill Medicare")])
    assert f and f["signal"] == "NO_ANSWER" and unseen == [], (f and f["signal"], unseen)
    assert f["title"].endswith(f", and EMA now lists it under {MEDICARE} with no claim: 88305"), f["title"]
    assert (f["work_state"], f["state_rule"]) == ("work_now", "open") and f["state_basis"].startswith(
        f"No claim in EMA for this charge, now under {MEDICARE}; act by "), f["state_basis"]
    assert f["appeal_deadline"] == f["closes_on"] == "2027-03-05" and f["legal_deadline"] is None and "42 CFR 424.44" in f["deadline_basis"], (
        f["appeal_deadline"], f["closes_on"], f["legal_deadline"], f["deadline_basis"])
    assert f"EMA's A/R of 2026-04-25 holds this charge open for insurance ($64.00) under {MEDICARE}, with no claim created" in f["hint"], f["hint"]
    assert f"Its size is not known: {MEDICARE} has paid too few lines on file to price 88305. It is listed all the same" in f["hint"], f["hint"]
    out = page(s, f)
    nxt = out["next_step"]
    assert nxt["action"] == (
        f"Check which plan covered the patient on Mar 5, 2026, then create the claim for {MEDICARE} in EMA: its A/R of Apr 25, 2026 lists this "
        f"charge under {MEDICARE} with no claim, and nothing came back from {OLD} on the claim sent Mar 9, 2026. It must reach {MEDICARE} by "
        "Mar 5, 2027, its first-filing limit."), nxt["action"]
    assert nxt["who"] == "Biller" and nxt["deadline"] == "2027-03-05", (nxt["who"], nxt["deadline"])
    steps = nxt["steps"]
    assert "Read the billing note on this charge in EMA: it can say why the claim was taken off." in steps, steps
    assert f"{MEDICARE} covered that day: create the claim in EMA (frequency 1) with the patient's member ID there, and send it." in steps, steps
    assert f"The first claim was right after all: put the charge back under {OLD} in EMA, and ask {OLD} about that claim." in steps, steps
    assert out["verdict"]["sentence"] == (f"No claim in EMA for this charge, now under {MEDICARE} (its A/R of Apr 25, 2026), and nothing came back "
                                          f"from {OLD} on the claim sent Mar 9, 2026."), out["verdict"]["sentence"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_insurer_whose_limit_nobody_confirmed_is_asked_for_it(tmp_path, kind, monkeypatch):
    """No rule on file says how long this insurer takes a first claim: the page says to ask, and the row keeps the day it had."""
    s, f, _unseen = told(tmp_path, kind, monkeypatch, [held(OTHER)])
    assert f["title"].endswith(f", and EMA now lists it under {OTHER} with no claim: 88305") and f["appeal_deadline"] == "2026-06-03", (
        f["title"], f["appeal_deadline"])
    nxt = page(s, f)["next_step"]
    assert nxt["action"].endswith(f"{codes.whose(OTHER)} own limit for a first claim is not on file here: ask for it with the coverage."), nxt["action"]
    assert not [x for x in nxt["steps"] if "billing note" in x], nxt["steps"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_it_is_worth_what_the_insurer_ema_names_pays(tmp_path, kind, monkeypatch):
    """Blue Cross pays an 88305 at $40, Testcare Health at $31: the claim to create goes to Testcare Health. An insurer with no price on file
    leaves the amount as it was."""
    def rates(s):
        for i, (name, usd) in enumerate([(BC[0], 40), ("TESTCARE HEALTH", 31)]):
            for n in range(25):
                remit(s, trace=f"RT{i}{n:05d}", paid_on="2026-03-20", payer=name, claims=[
                    {"pcn": F.claim_id(3000 + 100 * i + n), "last": "VOLUME", "first": f"R{i}N{n}", "member": f"MR{i}{n:07d}", "status": "1",
                     "lines": [("2026-03-02", "88305", 64, usd, [("CO", "45", 64 - usd)], {"allowed_cents": usd * 100})]}])
    for payer, cents in [(OTHER, 3100), (MEDICARE, 4000)]:
        d = tmp_path / str(cents)
        d.mkdir()
        s, f, _unseen = told(d, kind, monkeypatch, [held(payer)], after=rates)
        assert (f["expected_cents"], f["shortfall_cents"]) == (cents, cents), (payer, f["expected_cents"], f["shortfall_cents"], f["hint"])
        assert page(s, f)["next_step"]["expected_cents"] == cents
        s.close()


# ------------------------------------------------------------------------------------------------ 2: under the same insurer
@pytest.mark.parametrize("kind", KINDS)
def test_a_charge_with_no_claim_under_the_same_insurer_gets_its_claim_again(tmp_path, kind, monkeypatch):
    s, f, unseen = told(tmp_path, kind, monkeypatch, [held(SAME)])
    assert f["title"].endswith(", and EMA has no claim for it now: 88305") and unseen == [], (f["title"], unseen)
    assert f["state_basis"].startswith("No claim in EMA for this charge; act by "), f["state_basis"]
    out = page(s, f)
    nxt = out["next_step"]
    assert nxt["action"].startswith(
        f"Look this claim up on {codes.whose(OLD)} portal, then create it again in EMA and send it: EMA's A/R of Apr 25, 2026 holds the charge with "
        f"no claim, and nothing came back from {OLD} on the claim sent Mar 9, 2026. It must reach the payer by Jun 3, 2026, its first-filing limit."
    ), nxt["action"]
    assert "Not on file there: create the claim in EMA (frequency 1) and send it." in nxt["steps"], nxt["steps"]
    assert out["verdict"]["sentence"].startswith("No claim in EMA for this charge (its A/R of Apr 25, 2026), and nothing came back"), out["verdict"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("in_ema, another", [("Mutual of Omaha", False), ("Testgap Medicare Supplement", True), (OTHER, True)])
def test_two_companies_of_one_group_are_two_insurers(tmp_path, kind, monkeypatch, in_ema, another):
    """A group that stands for many companies (the supplements, the administrators) is read by the company's own name. (This claim file gives
    the supplement no place on the claim.)"""
    s, f, _unseen = told(tmp_path, kind, monkeypatch, [held(in_ema)], sends=[(clm837(CLAIM, [PATH], payer=("MUTUAL OF OMAHA", "71412")).replace(
        "SBR*P*", "SBR*U*"), SENT)], after=reaches("2026-05-01"))
    ev = json.loads(f["evidence"])
    assert ev["ema_moved"]["other"] is another and (in_ema in f["title"]) is another, (ev["ema_moved"], f["title"])
    # (a supplement alone gets Medicare's answer first; a charge that is another insurer's now goes there, whole)
    assert page(s, f)["next_step"]["action"].startswith("Check which plan covered" if another else "Find Medicare's answer first") and (
        bool(ev.get("medicare_first")) is not another), (page(s, f)["next_step"]["action"], ev.get("medicare_first"))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_names_of_one_insurer_are_no_other_insurer(tmp_path, kind, monkeypatch):
    """The claim file calls it "ANTHEM", EMA "Blue Cross Test Plan": one insurer."""
    s, f, _unseen = told(tmp_path, kind, monkeypatch, [held(SAME)], sends=[(clm837(CLAIM, [PATH], payer=("ANTHEM", "ANTHM")), SENT)])
    assert json.loads(f["evidence"])["ema_moved"]["other"] is False and f["title"].endswith(", and EMA has no claim for it now: 88305"), f["title"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_part_on_the_patients_side_changes_nothing(tmp_path, kind, monkeypatch):
    """The patient's copay of the same service stands on the A/R as the patient's own balance: the insurer's part still waits for a claim."""
    s, f, _unseen = told(tmp_path, kind, monkeypatch, [held(), held(party="Patient", coverage="Self-Pay", current=10.0)])
    assert json.loads(f["evidence"])["ema_moved"]["cents"] == 6400, f["title"]
    s.close()


@pytest.mark.parametrize("a, b, one", [("MEDI-SHARE", "Medi Share", True), ("Tall Elm", "TALL ELM ADMINISTRATORS", True), ("TALL ELM ADMINISTRATORS", "Tall Elm", True),
                                       ("Tall Elm", "Short Elm", False), ("", "Tall Elm", False), (None, None, False), ("Tall Elm", "--", False)])
def test_two_spellings_of_one_name(a, b, one):
    assert unanswered._one_name(a, b) is one


# ------------------------------------------------------------------------------------------------ 3: where it is not said
OTHER_CLAIM = F.claim_id(72)
LATE = dict(today="2026-06-10", after=reaches())
SILENT = {
    "older than the claim": dict(ar=[held()], sends=[(clm837(CLAIM, [PATH], payer=BC), "20260426")], **LATE),
    "of the claim's own day": dict(ar=[held()], sends=[(clm837(CLAIM, [PATH], payer=BC), "20260425")], **LATE),
    "one of its two services": dict(ar=[held()], sends=[(clm837(CLAIM, [PATH, ("11102", "90.00", "20260305")], payer=BC), SENT)]),
    "its services under two insurers": dict(ar=[held(), held(OTHER, "11102")],
                                            sends=[(clm837(CLAIM, [PATH, ("11102", "90.00", "20260305")], payer=BC), SENT)]),
    "a claim in EMA": dict(ar=[held(claim=OTHER_CLAIM, link=None, status="Payment Pending")]),
    "a claim in EMA without its id": dict(ar=[held(link=F.link_no(72), status="Payment Pending")]),
    "a claim in EMA beside it": dict(ar=[held(), held(claim=OTHER_CLAIM, link=F.link_no(72), status="Payment Pending")]),
    "the second coverage": dict(ar=[held(coverage="Secondary", primary=SAME, secondary=MEDICARE)]),
    "the patient's balance": dict(ar=[held(party="Patient", coverage="Self-Pay")]),
    "nothing left open": dict(ar=[held(current=0.0)]),
    "a credit": dict(ar=[held(current=-64.0, btype="Credit")]),
    "no insurer named": dict(ar=[held("None")]),
    "another patient": dict(ar=[held(patient="Sample, Kim")]),
    "another day": dict(ar=[held(svc=D(2026, 3, 6))]),
    "another service": dict(ar=[held(code="88304")]),
    "sent again since": dict(ar=[held()], sends=[(clm837(CLAIM, [PATH], payer=BC), SENT),
                                                 (clm837(OTHER_CLAIM, [PATH], payer=("MEDICARE TEST", "MCRKY")), "20260428")]),
    "a second payer's claim": dict(ar=[held()], sends=[(clm837_second(CLAIM, [PATH], BC, "MEMBER000071", left="12.00"), SENT)]),
}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("what", sorted(SILENT))
def test_nothing_is_said_where_ema_does_not_show_the_whole_charge_waiting_for_a_claim(tmp_path, kind, monkeypatch, what):
    s, f, unseen = told(tmp_path, kind, monkeypatch, **SILENT[what])
    ev = json.loads(f["evidence"]) if f else {}
    assert not ev.get("ema_moved") and "no claim" not in str(f and f["title"]), (what, f and f["title"], ev.get("ema_moved"))
    assert f or unseen == [CLAIM], (what, unseen)          # (the claim itself is never lost: listed, or counted as nobody can check)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_both_services_under_one_insurer_are_one_claim_to_create(tmp_path, kind, monkeypatch):
    s, f, _unseen = told(tmp_path, kind, monkeypatch, [held(), held(code="11102", current=90.0)],
                         sends=[(clm837(CLAIM, [PATH, ("11102", "90.00", "20260305")], payer=BC), SENT)])
    got = json.loads(f["evidence"])["ema_moved"]
    assert (got["cents"], got["as_of"], got["other"], got["note"]) == (15400, "2026-04-25", True, False), got
    assert f["title"].endswith(f"now lists it under {MEDICARE} with no claim: 11102, 88305"), f["title"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_service_the_insurers_answer_left_out_keeps_its_own_words(tmp_path, kind, monkeypatch):
    """Blue Cross answered the claim on its 99214 and does not name the 17110, which EMA's A/R holds with no claim created: the insurer had the
    claim and answered it, so the page asks it for the service it left out (tests/test_detect_line_left_out.py)."""
    from tests import test_detect_line_left_out as L
    s, lg = L._world(tmp_path, kind, monkeypatch)
    L._rates(s, {"17110": (130, 100)})
    L._visit(s, lg, tmp_path, "837", 401)
    L.load(s, lg, tmp_path, [], [held(code="17110", svc=L.SVD, patient=L._name(401), current=130.0, aging=D(2026, 6, 1))])
    L._answer(s, 401, [L.PAID])
    L.run(s, lg)
    f = L._chased(s, 401)[0]
    ev = json.loads(f["evidence"])
    assert ev["answered_in_part"] and not ev.get("ema_moved") and "no claim" not in f["title"], (f["title"], ev.get("ema_moved"))
    assert "does not name 17110" in f["hint"], f["hint"]
    lg.close()
    s.close()


# ------------------------------------------------------------------------------------------------ the last day
def row(payer: str, group: str, kind: str, svc: str, other: bool = True) -> dict:
    return {"signal": "NO_ANSWER", "category": "denial", "payer_group": OLD, "payer_kind": "commercial", "payer_name": BC[0], "service_date": svc,
            "evidence": {"sent": "2026-03-09", "ema_moved": {"payer": payer, "group": group, "kind": kind, "other": other, "as_of": "2026-04-25",
                                                             "cents": 6400, "note": False}}}


def test_the_new_insurers_own_limit_is_the_last_day():
    """Humana Medicare Advantage takes a first claim for a year (its manual), Original Medicare too (the rule of the program): ahead, that day
    is the claim's. Past, a plan may take it with proof that it first went out in time; Medicare takes none, and the page says so."""
    humana = ("HUMANA MEDICARE ADVANTAGE", "Humana Medicare Advantage", "medicare_advantage")
    ahead = unanswered.says(row(*humana, "2026-03-05"), "2026-06-03", "2026-05-03")
    assert ahead.endswith("It must reach Humana Medicare Advantage by Mar 5, 2027, its first-filing limit."), ahead
    past = unanswered.says(row(*humana, "2025-03-05"), "2026-06-03", "2026-05-03")
    assert "Humana Medicare Advantage's first-filing limit passed on Mar 5, 2026: send it with proof that it first went out on time, to " + OLD in past, past
    gone = unanswered.says(row(MEDICARE, "Medicare (other)", "medicare", "2025-03-05"), "2026-06-03", "2026-05-03")
    assert gone.endswith(f"{MEDICARE} takes no first claim after a year, and that ended on Mar 5, 2026: let it go unless {OLD} covered that day."), gone
    # the day itself is still in time
    assert "must reach" in unanswered.says(row(*humana, "2026-03-05"), "2026-06-03", "2027-03-05")
    assert "passed on" in unanswered.says(row(*humana, "2026-03-05"), "2026-06-03", "2027-03-06")
    assert unanswered.moved_day(row(*humana, "2026-03-05", other=False)) is None
    assert unanswered.moved_day(dict(row(*humana, "2026-03-05"), signal="NOT_SENT")) is None


@pytest.mark.parametrize("kind", KINDS)
def test_a_limit_already_past_never_closes_a_claim_the_first_insurer_still_takes(tmp_path, kind, monkeypatch):
    """The visit is of March 5, 2025: Medicare's year is over. Blue Cross, which got the claim in time, still takes proof of it: the row keeps
    that day, and stays on the list."""
    visit = D(2025, 3, 5)
    s, f, _unseen = told(tmp_path, kind, monkeypatch, [held(svc=visit)], sends=[(clm837(CLAIM, [("88305", "64.00", "20250305")], payer=BC), "20250310")])
    assert f and f["work_state"] == "work_now", (f and (f["work_state"], f["state_rule"], f["state_basis"]))
    assert f["appeal_deadline"] != "2026-03-05" and "let it go unless" in page(s, f)["next_step"]["action"], f["appeal_deadline"]
    s.close()


# ------------------------------------------------------------------------------------------------ 4: no newer report is waited for
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("svc, ar, state", [
    ("20260305", [held(aging=D(2026, 4, 28))], "work_now"),
    ("20260410", [held(svc=D(2026, 4, 10), aging=D(2026, 4, 28), claim=CLAIM, link=F.link_no(71), status="Payment Pending", primary=SAME)], "cant_check")])
def test_a_charge_with_no_claim_waits_for_no_newer_report(tmp_path, kind, monkeypatch, svc, ar, state):
    """The claim went out on April 20 and its answer was due by May 20; EMA's reports end on May 1. Where EMA holds the claim, the answer may
    have come since: it waits for a newer report. Where EMA holds the charge with no claim, there is a claim to create whatever came."""
    s, f, _unseen = told(tmp_path, kind, monkeypatch, ar, sends=[(clm837(CLAIM, [("88305", "64.00", svc)], payer=BC), "20260420")], **LATE)
    assert f and f["work_state"] == state, (f and (f["work_state"], f["state_rule"], f["state_basis"]))
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("ar, listed", [([held(svc=D(2026, 4, 10), aging=D(2026, 4, 28))], True), ([], False)])
def test_an_insurer_gone_quiet_hides_no_charge_without_a_claim(tmp_path, kind, monkeypatch, ar, listed):
    """The insurer's remittances stop in March and EMA's reports before the answer was due: nothing can show one, and the claim is counted with
    its dollars, by the insurer's name. Where EMA holds the charge with no claim, it is on the list."""
    from remitwatch.detect import PAYERS_BEHIND_META
    quiet = ("TESTCARE HEALTH", "TCH01")
    def on(s):
        reaches("2026-03-12", quiet[0])(s)
        reaches()(s)
    s, f, unseen = told(tmp_path, kind, monkeypatch, ar, sends=[(clm837(CLAIM, [("88305", "64.00", "20260410")], payer=quiet), "20260420")],
                        today="2026-06-10", after=on)
    behind = json.loads((s.conn.execute("SELECT value FROM meta WHERE key = ?", (PAYERS_BEHIND_META,)).fetchone() or ["[]"])[0])
    assert (f is not None, unseen, [(b["payer"], b["claims"], b["billed_cents"]) for b in behind]) == (
        (True, [], []) if listed else (False, [CLAIM], [(OTHER, 1, 6400)])), (f and f["title"], unseen, behind)
    assert not listed or (f["work_state"], MEDICARE in f["title"]) == ("work_now", True), (f["work_state"], f["title"])
    s.close()


def test_every_list_names_what_to_do_in_the_pages_words():
    """The Worklist's column, its export and Ask take the step from appeals.next_step."""
    f = row(MEDICARE, "Medicare (other)", "medicare", "2026-03-05")
    assert appeals.next_step(dict(f, appeal_deadline="2027-03-05")).startswith("Check which plan covered the patient on Mar 5, 2026, then create the claim")
