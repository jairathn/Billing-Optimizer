"""
The steps that let a claim sent again wait for its answer, one fact at a time (30 Dec 2026).

tests/test_a_rejected_claim_sent_again_in_ema.py loads EMA's reports and reads the list a run makes of them. Here the run's own steps
(detect._out_in_ema, _pending_on_the_ar, _as_sent_again, _another_insurer) are called on one item, and each row changes one thing: what the
payer said since, which file reaches the day its answer was due, whether a check still lists the claim, what its first send proves.
Every condition of theirs was taken out in turn (30 Dec 2026), and those no other test noticed are the rows here.

Every patient, claim, day and amount is invented (tests/ema_fixtures.py and the builders of the file above).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import detect, states  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_a_rejected_claim_sent_again_in_ema import (  # noqa: E402,F401
    CID, FAR, J1, J8, J15, J22, LK, N, NEAR, OTHER, _B, _claim_file, _export, _is, _remits_to, w)
from tests.test_detect_unanswered_more import D, _name, activity  # noqa: E402
from tests.test_ema_wiring import charge, load, remit  # noqa: E402

WENT = {"on": J15, "after": J8, "was": "Rejected", "now": "Payment Pending", "source": "ar"}
TPAS = "Self-funded plan TPAs"


def _detector(w, today: str = "2026-06-23") -> detect.Detector:  # noqa: F811
    det = detect.Detector(w.s, run_id="r9", today=today)
    det.run()
    return det


def _out(det, f: dict, evidence: dict | None = None, listed: bool = True, **went) -> dict | None:
    """What the run says of the claim that EMA called rejected until June 8 and showed out on June 15; `listed`: a check of this run lists it."""
    fid = f["finding_id"]
    if listed:
        det.findings[fid] = f
    else:
        det.findings.pop(fid, None)
    return det._out_in_ema({fid: (f, evidence or {}, None)}, {fid: dict(WENT, **went)}).get(fid)


@pytest.mark.parametrize("on,waits", [("2026-06-05", True), (J8, False), ("2026-06-10", False), (J22, False)])
@pytest.mark.parametrize("where", ["a remittance", "a remittance of the bill's next claim", "a remittance replaced since", "a payment in EMA", "a refusal in EMA"])
def test_whatever_the_payer_said_since_ends_the_wait(w, where, on, waits):  # noqa: F811
    f = w.of(FAR).listed("Rejected")
    det, c, svc = _detector(w), w.s.conn, w.svc.isoformat()
    if where.startswith("a remittance"):
        remit(w.s, trace="T0610", paid_on=on, payer=w.payer, claims=[
            {"pcn": F.claim_id(N, 2 if "next" in where else 1), "lines": [(svc, "99213", 150, 0, [("CO", "16", 150)])]}])
        if "replaced" in where:
            c.execute("UPDATE transactions SET superseded = 1 WHERE trace_number = 'T0610'")
            waits = True
    elif where == "a payment in EMA":
        c.execute("INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, ins_paid) VALUES (?,?,?,?,?,?,?)", (LK, svc, "99213", "88124", on, w.payer, 9000))
    else:
        c.execute("INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, last_posted) VALUES (?,?,?,?,?,?)", (LK, svc, "99213", "CO", "16", on))
    got = _out(det, f)
    assert bool(got) is waits, got


@pytest.mark.parametrize("group,name,own_group,own_name,another", [
    (TPAS, "RIVERBEND BENEFIT ADMINISTRATORS", TPAS, "TESTCARE BENEFIT ADMINISTRATORS", True),
    (TPAS, "TESTCARE BENEFIT ADMINISTRATORS", TPAS, "TESTCARE BENEFIT ADMINISTRATORS", False),
    (TPAS, "Testcare Benefit Administrators", TPAS, "TESTCARE BENEFIT ADMINISTRATORS", False),
    (TPAS, None, TPAS, "TESTCARE BENEFIT ADMINISTRATORS", False),               # (nothing says that it is another company)
    ("Medicare Supplement carriers", "ROCK VALLEY MEDICARE SUPPLEMENT", "Medicare Supplement carriers", "TESTGAP MEDICARE SUPPLEMENT", True),
    ("Anthem / BCBS", "Blue Cross Test Plan", "Anthem / BCBS", "BLUE CROSS TEST", False),       # (one company under two of its names)
    ("Humana (commercial)", "HUMANA TEST", "Anthem / BCBS", "BLUE CROSS TEST", True)])
def test_which_insurer_is_another_one(group, name, own_group, own_name, another):
    f = {"payer_group": own_group, "payer_kind": "commercial", "payer_name": own_name, "evidence": "{}"}
    assert detect._another_insurer(group, name, f) is another


@pytest.mark.parametrize("listed,evidence,entered,to,due", [
    (True, {}, None, None, "2026-07-15"),                                       # 30 days after the first report that shows it out
    (True, {"answer_due": "2026-08-20"}, None, None, "2026-07-15"),             # (a check lists it: this send's clock is the one)
    (False, {}, None, None, "2026-07-15"),
    (False, {"answer_due": "2026-08-20"}, None, None, "2026-08-20"),            # no check lists it before the day it was to be answered by
    (False, {}, "2026-06-12", None, "2026-07-27"),                              # nor before 45 days from the day its charge was entered
    (False, {"answer_due": "2026-08-20"}, None, OTHER, "2026-07-15")],          # (a new claim to another insurer has that one's clock)
    ids=["listed", "listed_due_later", "kept", "kept_until_it_was_due", "kept_until_a_check_would_list_it", "kept_for_another_insurer"])
def test_when_the_answer_is_due(w, listed, evidence, entered, to, due):  # noqa: F811
    f = w.of(FAR).listed("Rejected")
    det = _detector(w)
    w.s.conn.execute("UPDATE ema_lines SET first_charge_posted = ? WHERE link = ?", (entered or "2026-04-08", LK))
    got = _out(det, f, evidence, listed, **({"group": to, "kind": "other", "payer": to} if to else {}))
    assert (got["due"], got["waits"]) == (due, True), got


def _reaches(w, where: str, on: dt.date) -> None:  # noqa: F811
    """A file that runs to the day: the payer's own remittances, or a Production report that covers the visit, in which only another payer
    answered that day."""
    if where == "remittances":
        remit(w.s, trace=f"T{on:%m%d}", paid_on=on.isoformat(), payer=w.payer, claims=[
            {"pcn": F.claim_id(811), "last": "OTHER", "first": "PAT", "lines": [("2026-06-20", "99213", 150, 90, [("CO", "45", 60)])]}])
        w.s.conn.commit()
    else:
        _B[0] += 1
        mine = charge(LK, cpt="99213", amount=150, patient=_name(N), svc=w.svc, posted=w.svc + dt.timedelta(days=2), status="Payment Pending",
                      primary=w.payer, payer=w.payer)
        load(w.s, w.lg, w.tmp, [mine, *activity(on, _B[0], payer=OTHER, lag=6)], None)


@pytest.mark.parametrize("files,waits", [
    ((), True), ((("remittances", D(2026, 7, 20)),), False), ((("production", D(2026, 7, 20)),), False),
    ((("remittances", D(2026, 7, 10)), ("production", D(2026, 7, 10))), True)],
    ids=["nothing reaches it", "the payer's remittances do", "EMA's report does", "both stop before it"])
def test_the_wait_ends_once_a_file_reaches_the_day_the_answer_was_due(w, files, waits):  # noqa: F811
    """Due on July 15 and read on July 21: a day no file on hand reaches says nothing yet."""
    f = w.of(FAR).listed("Rejected")
    for where, on in files:
        _reaches(w, where, on)
    got = _out(_detector(w, "2026-07-21"), f)
    assert (got["due"], got["waits"], got.get("feed_behind")) == ("2026-07-15", waits, True if waits else None), got


@pytest.mark.parametrize("listed,on_the_ar,stays", [(True, False, True), (False, False, False), (False, True, True)])
def test_a_claim_no_check_lists_leaves_with_its_wait_unless_the_ar_still_holds_it(w, monkeypatch, listed, on_the_ar, stays):  # noqa: F811
    f = w.of(FAR).listed("Rejected")
    _reaches(w, "remittances", D(2026, 7, 20))
    det = _detector(w, "2026-07-21")
    monkeypatch.setattr(det, "_pending_on_the_ar", lambda pcn, link: on_the_ar)
    got = _out(det, f, listed=listed)
    assert bool(got) is stays and (not got or got["waits"] is False), got


@pytest.mark.parametrize("change,asked,holds", [
    ({}, (CID, LK), True), ({}, (None, LK), True), ({}, (CID, None), True), ({}, (F.claim_id(N + 1), LK), False), ({}, (None, LK + 1), False),
    ({"status_class": "denied"}, (CID, LK), False), ({"status_class": "answered"}, (CID, LK), False), ({"party": "Patient"}, (CID, LK), False),
    ({"balance_cents": 0}, (CID, LK), False), ({"balance_cents": None}, (CID, LK), False), ({"balance_cents": -500}, (CID, LK), False)])
def test_which_line_of_the_ar_holds_a_claim(w, change, asked, holds):  # noqa: F811
    """Money the payer owes, on a claim it has not answered."""
    w.of(FAR).production(None, D(2026, 6, 14), ar=w.ar("Payment Pending", D(2026, 6, 15)))
    det = _detector(w)
    for col, v in change.items():
        w.s.conn.execute(f"UPDATE ema_ar SET {col} = ?", (v,))
    assert det._pending_on_the_ar(*asked) is holds


# ------------------------------------------------------------------------------------------- a send with a day of its own (_as_sent_again)
def _sent(w, det, f: dict, ev: dict, *, on: str = "2026-06-12", claim: str = CID, to: str | None = None, kept: bool = True) -> tuple[dict, dict]:  # noqa: F811
    """The item once its claim file shows it sent again on `on` (to: another insurer), and what its evidence keeps of that send."""
    g = {"on": on, "due": "2026-08-30", "claim": claim, "same_claim": claim == CID, "by": "837", "payer": to or f["payer_group"]}
    cd = {"grp": to or f["payer_group"], "kind": "other" if to else f["payer_kind"], "ema_payer": to or f["payer_name"], "basis": detect.SENT_837,
          "k": {"payer_ids": {}}}
    out = dict(f)
    det._as_sent_again(out, ev, cd, g, kept)
    return out, json.loads(out["evidence"])["resent"]


@pytest.mark.parametrize("signal,evidence,unreached", [
    ("REJECTED_PRE_PAYER", {}, True), ("NOT_SENT", {}, True), ("NO_ANSWER", {}, None), ("NO_ANSWER", {"never_reached": True}, True),
    ("NO_ANSWER", {"resent": {"claim": CID, "unreached": True}}, True), ("NO_ANSWER", {"resent": {"claim": CID}}, None),
    ("NO_ANSWER", {"resent": {"claim": F.claim_id(N, 3), "unreached": True}}, None)])
def test_a_send_that_never_reached_its_payer_is_remembered(w, signal, evidence, unreached):  # noqa: F811
    """Once the item waits it is one like any other never answered: only its own evidence still says that the send before never arrived."""
    f = dict(w.of(FAR).listed("Rejected"), signal=signal)
    _f, sent = _sent(w, _detector(w), f, evidence)
    assert sent.get("unreached") is unreached, sent


@pytest.mark.parametrize("signal,as_of,known", [
    ("REJECTED_PRE_PAYER", J8, True), ("REJECTED_PRE_PAYER", "2026-06-12", True), ("REJECTED_PRE_PAYER", J15, False), ("NO_ANSWER", J8, False)])
def test_what_ema_called_the_claim_before_that_send(w, signal, as_of, known):  # noqa: F811
    """A status of a later day is no word on the claim as it was before; a claim its payer had is not told by its status."""
    f = dict(w.of(FAR).listed("Rejected"), signal=signal)
    _f, sent = _sent(w, _detector(w), f, {"ema_status": "Rejected", "status_as_of": as_of})
    assert (sent.get("was"), sent.get("after")) == (("Rejected", as_of) if known else (None, None)), sent


@pytest.mark.parametrize("signal,to", [("REJECTED_PRE_PAYER", None), ("REJECTED_PRE_PAYER", OTHER), ("NO_ANSWER", None), ("NO_ANSWER", OTHER)])
def test_the_item_is_the_insurers_that_has_the_claim(w, signal, to):  # noqa: F811
    f = dict(w.of(FAR).listed("Rejected"), signal=signal)
    got, _g = _sent(w, _detector(w), f, {}, to=to)
    assert (got["payer_group"], got["payer_name"]) == ((to, to) if to else (f["payer_group"], f["payer_name"])), got["payer_group"]
    assert (got["signal"], got["title"].split(", ")[1]) == ("NO_ANSWER", f"no answer from {to or f['payer_group']} yet: 99213"), got["title"]


@pytest.mark.parametrize("evidence,to,proved", [
    ({"sent": "2026-04-09"}, None, True), ({}, None, False), ({"sent": "2026-04-09", "never_reached": True}, None, False),
    ({"sent": "2026-04-09", "resent": {"claim": CID, "unreached": True}}, None, False), ({"sent": "2026-04-09"}, OTHER, False)],
    ids=["its first send was in time", "no first send on file", "the first send never arrived", "nor the one before that", "another insurer got it now"])
def test_what_the_first_send_proves_of_one_after_the_limit(w, evidence, to, proved):  # noqa: F811
    """The plan takes a claim of April 6 until July 5, and this one went out again on July 10. The first send of April 9 shows that the visit was
    billed in time, to the insurer that got it."""
    f = dict(w.of(NEAR).listed("Rejected"), signal="NO_ANSWER")
    got, _g = _sent(w, _detector(w), f, evidence, on="2026-07-10", to=to)
    assert ("on time" in got["deadline_basis"]) is proved, got["deadline_basis"]
    # (a plan whose limit nobody knows is given a year from the visit)
    assert got["appeal_deadline"] == ("2027-04-06" if to else "2026-07-05") if not proved else got["appeal_deadline"] > "2027-01-01", got["appeal_deadline"]


# -------------------------------------------------------------------------------- a send EMA's reports show with no day of its own (_as_out_in_ema)
def _seen_out(det, f: dict, ev: dict, *, after: str, on: str, was: str | None = "Rejected", kept: bool = True, seen: dict | None = None, **went) -> dict:
    """The item once EMA's report of `on` shows the claim out that the one of `after` still called `was` (seen: what an earlier run kept of it)."""
    fid, out = f["finding_id"], dict(f)
    (det.findings.pop(fid, None) if kept else det.findings.__setitem__(fid, f))
    g = det._out_in_ema({fid: (f, ev, seen)}, {fid: dict(WENT, on=on, after=after, was=was, **went)})[fid]
    det._as_out_in_ema(out, dict(ev), g, kept)
    return out


BETWEEN = "went out between"


@pytest.mark.parametrize("signal,kept", [("REJECTED_PRE_PAYER", False), ("NO_ANSWER", False), ("NO_ANSWER", True)])
@pytest.mark.parametrize("after,on,said", [
    ("2026-06-29", "2026-07-03", "Sent on time (2026-07-03)"),                      # the plan takes it until July 5: out before that day
    ("2026-06-29", "2026-07-13", f"It {BETWEEN} 2026-06-30 and 2026-07-13"),        # before it or after it: nobody here knows
    ("2026-07-04", "2026-07-13", f"It {BETWEEN} 2026-07-05 and 2026-07-13"),
    ("2026-07-05", "2026-07-13", "If the payer has no record of the claim, it must reach the payer by this date")])     # after it for certain
def test_a_claim_that_went_out_between_two_reports_may_have_been_in_time(w, signal, kept, after, on, said):  # noqa: F811
    """EMA gives no day for a claim that goes out: its reports show it rejected on one day and out on a later one, days or weeks apart. Where the
    plan's filing limit lies between them the claim may have been in time, and nothing says that it was lost. The send of April 9 never reached
    the plan, so it proves nothing."""
    f = dict(w.of(NEAR).listed("Rejected"), signal=signal)
    got = _seen_out(_detector(w, "2026-07-14"), f, {"sent": "2026-04-09"}, after=after, on=on, kept=kept)
    assert got["deadline_basis"].startswith(said), got["deadline_basis"]
    late = said.startswith("If the payer")
    assert (got["appeal_deadline"] == "2026-07-05") is late and late or got["appeal_deadline"] > "2027-01-01", got["appeal_deadline"]
    assert (json.loads(got["evidence"]).get("file_by") == "2026-07-05") is not late, got["evidence"]


@pytest.mark.parametrize("kept,now", [({"now": "Payment Pending"}, "Payment Pending"), ({}, "Insurance Reprocessing")])
def test_the_status_said_is_that_of_the_report_whose_day_is_kept(w, kept, now):  # noqa: F811
    """An earlier run saw the claim out on June 10, on a Production report whose day moves with every new one. The wait keeps that day, and the
    words beside it are that report's own: the newest one calls the claim something else (an earlier run that kept no word leaves the newest)."""
    f, first = w.of(FAR).listed("Rejected"), dict({"ema": "production", "after": J8, "on": "2026-06-10"}, **kept)
    got = json.loads(_seen_out(_detector(w), f, {}, after=J8, on=J15, seen=first, now="Insurance Reprocessing")["evidence"])["resent"]
    assert (got["on"], got["ema"], got["now"]) == ("2026-06-10", "production", now)


def test_medicares_year_is_firm_whatever_the_reports_show(w):  # noqa: F811
    """Medicare takes no proof for a claim it got after its year: that day stays."""
    f = w.of(FAR).listed("Rejected")
    got = _seen_out(_detector(w, "2027-04-13"), f, {}, after="2027-04-01", on="2027-04-12")
    assert got["appeal_deadline"] == "2027-04-06" and BETWEEN not in got["deadline_basis"], (got["appeal_deadline"], got["deadline_basis"])


NEW = F.claim_id(N, 2)


@pytest.mark.parametrize("signal,evidence,seen,to,proved", [
    ("NO_ANSWER", {}, None, None, True), ("NO_ANSWER", {}, {"claim": NEW}, None, True), ("NO_ANSWER", {}, None, OTHER, False),
    ("REJECTED_PRE_PAYER", {}, None, None, False), ("NO_ANSWER", {"never_reached": True}, None, None, False),
    ("NO_ANSWER", {}, {"claim": NEW, "unreached": True}, None, False), ("NO_ANSWER", {}, {"claim": F.claim_id(N, 3), "unreached": True}, None, True)],
    ids=["the plan had the first claim", "and an earlier run saw that", "another insurer has the new one", "EMA called the first one rejected",
         "and still did later", "an earlier run saw that it was", "that was said of another number"])
def test_a_new_claim_keeps_the_proof_of_a_first_send_its_payer_got(w, signal, evidence, seen, to, proved):  # noqa: F811
    """A claim of April 9 the plan never answered, billed anew after July 5 under a new number; no check of the run lists the older claim any
    more. The new number is first on the A/R of July 13, and the A/R of July 6 did not have it."""
    f = dict(w.of(NEAR).listed("Rejected"), signal=signal)
    got = _seen_out(_detector(w, "2026-07-14"), f, {"sent": "2026-04-09", **evidence}, after="2026-07-13", on="2026-07-13", before="2026-07-06", was=None,
                    claim=NEW, seen=seen, **({"group": to, "kind": "other", "payer": to} if to else {}))
    assert got["deadline_basis"].startswith("First sent on time (2026-04-09") is proved, got["deadline_basis"]
    assert BETWEEN not in got["deadline_basis"], got["deadline_basis"]


@pytest.mark.parametrize("kept", [False, True])
def test_the_new_claims_insurer_is_the_one_asked_whether_the_run_lists_the_item_or_not(w, kept):  # noqa: F811
    """The plan had the first claim; the second went to another insurer. The item is that insurer's now, by its own filing limit."""
    f = dict(w.of(NEAR).listed("Rejected"), signal="NO_ANSWER")
    got = _seen_out(_detector(w), f, {"sent": "2026-04-09"}, after=J15, on=J15, before=J8, was=None, claim=NEW, older="Payment Pending", kept=kept,
                    group=OTHER, kind="other", payer=OTHER)
    assert (got["payer_group"], got["payer_kind"], got["payer_name"], got["appeal_deadline"]) == (OTHER, "other", OTHER, "2027-10-03")
    assert "by 2026-07-05 where you can, and by 2027-04-06 at the latest" in got["deadline_basis"], got["deadline_basis"]


@pytest.mark.parametrize("was", ["Rejected", "Batched for Printing", "Payment Pending"])
def test_a_new_number_lies_between_the_two_ars_around_it(w, was):  # noqa: F811
    """The A/R of June 29 does not have the new number, that of July 13 does; the plan's limit was July 5. A first claim the plan had since April
    was in time whenever the second one went; one that never reached the plan says nothing."""
    w.of(NEAR).listed(was)
    w.next("ar", was, D(2026, 6, 29))
    w.production(None, D(2026, 7, 12), ar=w.ar("Payment Pending", D(2026, 7, 13), claim=NEW))
    _remits_to(w, D(2026, 7, 12))
    w.run("2026-07-14")
    f = w.mine()
    _is(f, "NO_ANSWER", "waiting", "claim_sent_again", "2026-08-12")
    assert f["deadline_basis"].startswith("Charged on time (2026-04-08)" if was == "Payment Pending" else f"It {BETWEEN} 2026-06-30 and 2026-07-13"), f["deadline_basis"]


@pytest.mark.parametrize("how", ["ar", "production", "export"])
def test_such_a_claim_is_waited_for_then_asked_about_and_never_closed_as_lost(w, how):  # noqa: F811
    """Rejected on June 29, out on July 13, the plan's limit on July 5 between them; nothing came. Whichever report listed it, the item waits a
    month, then asks for one look, with the send's own proof."""
    w.of(NEAR)
    if how == "export":
        _export(w, "Rejected", D(2026, 6, 29), D(2026, 4, 9))
        w.production(None, D(2026, 6, 28))
    else:
        w.listed("Rejected")
        w.next(how, "Rejected", D(2026, 6, 29))
    _remits_to(w, D(2026, 6, 28))
    w.run("2026-06-30")
    _is(w.mine(), "REJECTED_PRE_PAYER", "work_now", "open", None)
    w.next("production" if how == "production" else "ar", "Payment Pending", D(2026, 7, 13))
    _remits_to(w, D(2026, 7, 12))
    w.run("2026-07-14")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-08-12")
    for on in (D(2026, 8, 13), D(2026, 9, 13)):
        w.next("production" if how == "production" else "ar", "Payment Pending", on)
        _remits_to(w, on)
        today = (on + dt.timedelta(days=1)).isoformat()
        w.run(today)
        f = w.mine()
        _is(f, "NO_ANSWER", "work_now", "open", None)
        assert f["deadline_basis"].startswith(f"It {BETWEEN} 2026-06-30 and 2026-07-13"), f["deadline_basis"]
        step = w.page(f["finding_id"], today)["next_step"]["action"]
        assert "its first-filing limit passed on Jul 5, 2026" in step and "with proof it was first sent on time" in step, step


@pytest.mark.parametrize("how", ["ar", "production", "claim file"])
def test_a_claim_still_rejected_after_its_limit_is_waited_for_and_then_ends_again(w, how, monkeypatch):  # noqa: F811
    """EMA still called it Rejected on July 7, two days after the plan's limit, so no send had reached the plan in time. It goes out all the same:
    the item waits for what the plan says of it, and with no word by then it is closed as before, never asked for with a proof nobody has."""
    every_limit_confirmed(monkeypatch)
    report = "production" if how == "production" else "ar"
    w.of(NEAR).listed("Rejected")
    w.next(report, "Rejected", D(2026, 7, 7))
    _remits_to(w, D(2026, 7, 6))
    w.run("2026-07-08")
    assert (w.mine()["work_state"], w.mine()["closes_on"]) == ("expired", "2026-07-05")
    if how == "claim file":
        _claim_file(w, D(2026, 7, 10))
    w.next(report, "Payment Pending", D(2026, 7, 13))
    _remits_to(w, D(2026, 7, 12))
    w.run("2026-07-14")
    _is(w.mine(), "NO_ANSWER", "waiting", "claim_sent_again", "2026-08-09" if how == "claim file" else "2026-08-12")
    for on in (D(2026, 8, 13), D(2026, 9, 13)):
        w.next(report, "Payment Pending", on)
        _remits_to(w, on)
        w.run((on + dt.timedelta(days=1)).isoformat())
        f = w.mine()
        _is(f, "NO_ANSWER", "expired", "expired", None)
        assert f["closes_on"] == "2026-07-05" and "proof" not in f["deadline_basis"], f["deadline_basis"]


def test_a_plan_whose_limit_nobody_knows_is_not_said_to_have_one(w):  # noqa: F811
    f = w.of((OTHER, D(2026, 4, 6))).listed("Rejected")
    got = _seen_out(_detector(w, "2026-07-14"), f, {}, after="2026-06-29", on="2026-07-13")
    assert "on time for certain if that was by 2026-07-05 (This payer's limit is not known" in got["deadline_basis"], got["deadline_basis"]


def test_a_second_insurers_answer_in_between_leaves_no_rejection_on_the_item(w):  # noqa: F811
    """Rejected in the export of June 5, pending on the A/R of June 15, and the second insurer refused its own claim for the visit on June 12:
    what the item says of the claim is EMA's newest word."""
    w.of(NEAR)
    _export(w, "Rejected", D(2026, 6, 5), D(2026, 4, 9))
    w.production(None, D(2026, 6, 14), ar=w.ar("Payment Pending", D(2026, 6, 15)))
    remit(w.s, trace="T0612", paid_on="2026-06-12", payer=OTHER, claims=[
        {"pcn": F.claim_id(N, 2), "status": "2", "lines": [(w.svc.isoformat(), "99213", 150, 0, [("OA", "22", 150)])]}])
    _remits_to(w, D(2026, 6, 14))
    w.run("2026-06-23")
    f = w.mine()
    assert (f["signal"], f["ema_status"]) == ("NO_ANSWER", "Payment Pending") and "Rejected" not in f["title"], (f["signal"], f["title"])


@pytest.mark.parametrize("sent,row,text", [
    ({"by": "837"}, "the claim files show it sent to Testcare Health on Jun 12, 2026", "Sent again on Jun 12, 2026"),
    ({"by": "ema"}, "EMA shows it sent to Testcare Health on Jun 12, 2026", "Sent again on Jun 12, 2026"),
    ({"by": "bill"}, "EMA shows it billed to Testcare Health on Jun 12, 2026", "Sent again on Jun 12, 2026"),
    ({"by": "after"}, "EMA shows it sent to Testcare Health again after Jun 11, 2026", "Sent again after Jun 11, 2026"),
    ({"by": "837", "same_claim": False, "claim": "NEW"}, "the claim files show it sent to Testcare Health on Jun 12, 2026 as claim NEW",
     "Sent again on Jun 12, 2026 as claim NEW"),
    ({"by": "837", "was": "Rejected", "after": J1}, "the claim files show it sent to Testcare Health on Jun 12, 2026",
     "Sent again on Jun 12, 2026, after EMA called it Rejected (Jun 1, 2026)"),
    *(({"ema": src, "was": "Rejected", "now": "Payment Pending"},) + (f"EMA's claim status went from Rejected to Payment Pending, first on the {name} of Jun 12, 2026",) * 2
      for src, name in (("ar", "A/R"), ("production", "Production report"), ("export", "claim status export"))),
    ({"ema": "ar", "same_claim": False, "claim": "NEW"}, *("EMA has a new claim for this visit (NEW), first on the A/R of Jun 12, 2026",) * 2)])
@pytest.mark.parametrize("behind", [False, True])
def test_how_each_kind_of_send_is_said(sent, row, text, behind):
    f = {"signal": "NO_ANSWER", "payer_group": OTHER, "evidence": {"resent": {"on": "2026-06-12", "due": "2026-07-12", "payer": OTHER, "claim": CID,
                                                                             "same_claim": True, **sent, **({"feed_behind": True} if behind else {})}}}
    got = states.sent_again(f)
    tail = (f"had until Jul 12, 2026 to answer, and {'the files on hand' if 'ema' in sent else 'its remittances on file'} stop before that day" if behind
            else "has until Jul 12, 2026 to answer")
    assert (got["row"], got["text"]) == (row, f"{text}: {OTHER} {tail}"), got
