"""
A claim nobody answered is work once EMA's own report runs past the day its answer was due, however old that report is today, and whether
or not the payer sends remittances (29 Dec 2026).

The same report was read two ways. A second payer's share or a claim sent again was work where EMA's report ran to the day its answer was
due (remitwatch/silence.py). A first claim was not: "No source can show the payer's answer" stood on 57 claims ($10,768) of payers that
send no remittance, although EMA's Production report of Nov 20 showed nothing posted on them up to 418 days after the answer was due, only
because that report was 38 days old. Two more of payers whose remittances had stopped ($410 billed) were on no list at all, and a third
stayed on Work now only because the self-check put it back. A claim due after the report ends still cannot be checked, and one the report
does not hold is still counted with its dollars.

Every row is invented (tests/ema_fixtures.py and the builders of the files named below), on the server's file store and on the compact
in-memory image.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import ema_checks as ec, insights, story
from tests import ema_fixtures as F, test_detect_line_left_out as left_out
from tests.test_837_sends import _remits, clm837, send
from tests.test_detect_unanswered_more import BCP, TC, _name, _unseen_claim, _world, activity, chases, run, unseen
from tests.test_ema_wiring import adj, charge, load, pay, remit
from tests.test_features import claim, svc
from tests.test_never_answered_says_where_it_is import _paid_codes, _who
from tests.test_workable import ema

D = dt.date
KINDS = ["file", "compact"]
TODAY = "2026-06-10"
TESTCARE = ("TESTCARE HEALTH", "THP01")


def _visit(n: int, *more: dict, payer: str = TC, posted: dt.date = D(2026, 3, 4), svc: dt.date = D(2026, 3, 2)) -> list[dict]:
    """EMA claim n: a 99214 of Mar 2 at $223.65, charged Mar 4 to Testcare Health, and what EMA posted on it (`more`)."""
    return [charge(F.link_no(n), cpt="99214", amount=223.65, patient=_name(n), svc=svc, posted=posted, status="Payment Pending",
                   payer=payer, primary=payer), *more]


def _paid(n: int, day: dt.date) -> list[dict]:
    """Testcare's $90.00 for it, posted on `day` from a check no remittance came with."""
    who = dict(cpt="99214", patient=_name(n), svc=D(2026, 3, 2), posted=day, payer=TC, primary=TC)
    return [pay(F.link_no(n), f"PAPER-{n}", 90, **who), adj(F.link_no(n), "CO-45", 133.65, contractual=True, **who)]


def _file(s, tmp_path, *ns: int, payer: tuple = TESTCARE) -> None:
    """The claim file that sent these claims to Testcare Health on Mar 5: an answer is due by Apr 4 or a little later."""
    send(s, tmp_path, [clm837(F.claim_id(n), [("99214", "223.65", "20260302")], payer=payer, who=_who(n)) for n in ns], "20260305")


def _feed(s, tmp_path, testcare: str | None = None) -> None:
    """Blue Cross's remittances run to Jun 4. Testcare's stop on `testcare` (CCYYMMDD), or it never sent one."""
    _paid_codes(s, tmp_path, [("99214", "223.65", "90.00")], pay_date="20260227", start=500)
    _paid_codes(s, tmp_path, [("99214", "223.65", "90.00")], pay_date="20260604")
    if testcare:
        _remits(s, tmp_path, [claim(900 + i, svc("99214", "223.65", "90.00", "90.00", "CAS*CO*45*133.65~")) for i in range(6)], testcare,
                payer=TESTCARE[0], payer_id=TESTCARE[1])


def _report(s, lg, tmp_path, end: dt.date, *visits: list, named: tuple = ()) -> None:
    """EMA's Production report of these visits, its postings running to `end`, and an A/R of that day that gives the claims `named` their
    claim ids."""
    load(s, lg, tmp_path, [r for v in visits for r in v] + activity(end, 631, lag=10),
         [F.ar_row(claim=F.claim_id(n), link=F.link_no(n), status="Payment Pending", current=223.65, aging=end, svc=D(2026, 3, 2),
                   patient=_name(n), cpt="99214", primary=TC) for n in named] or None)


def _why(s, n: int) -> set:
    return {(v, w) for v, w in s.conn.execute("SELECT verdict, why FROM claim_verdicts WHERE claim = ?", (F.claim_id(n),))}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("end,state", [(D(2026, 5, 20), ("work_now", "open")),        # past the day, and three weeks old
                                       (D(2026, 4, 16), ("work_now", "open")),        # it ends on the day
                                       (D(2026, 4, 15), ("cant_check", "cant_check_no_source"))])     # it ends one day short
def test_a_claim_of_a_payer_with_no_remittances_is_work_by_an_old_report_that_passed_the_day(tmp_path, kind, monkeypatch, end, state):
    s, lg = _world(tmp_path, kind, monkeypatch)
    _report(s, lg, tmp_path, end, _visit(573))
    _feed(s, tmp_path)
    _file(s, tmp_path, 573)
    run(s, lg)
    f = chases(s)[F.claim_id(573)]
    ev = json.loads(f["evidence"])
    assert ev["answer_due"] == "2026-04-16" and ec.freshness(s.conn, TODAY)["production_fresh"] is False, ev["answer_due"]
    assert (f["signal"], f["work_state"], f["state_rule"]) == ("NO_ANSWER", *state), (f["work_state"], f["state_rule"], f["state_basis"])
    page = story.explain(s.conn, f["finding_id"], today=TODAY)
    said = json.dumps(page["next_step"]) + page["verdict"]["sentence"]
    assert ("No source can show" in said) is (state[0] == "cant_check"), said
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_where_a_payers_remittances_stop_emas_report_says_which_claims_it_answered(tmp_path, kind, monkeypatch):
    """Testcare's remittances stop on Mar 10, before the answers to three claims of Mar 5 were due. EMA's report of May 20 shows the first
    still open with nothing posted (listed), the second paid on Apr 10 from a paper check (answered), and nothing of the third: what
    Testcare did with that one no source shows, so it is counted with its dollars, under Testcare's name, as before."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _report(s, lg, tmp_path, D(2026, 5, 20), _visit(573), _visit(574, *_paid(574, D(2026, 4, 10))))
    _feed(s, tmp_path, "20260310")
    _file(s, tmp_path, 573, 574, 575)
    run(s, lg)
    got = chases(s)
    assert set(got) == {F.claim_id(573)}, sorted(got)
    f = got[F.claim_id(573)]
    ev = json.loads(f["evidence"])
    assert (f["signal"], f["work_state"], f["state_rule"], f["ema_link"]) == ("NO_ANSWER", "work_now", "open", F.link_no(573)), f["state_basis"]
    assert ev["payer_last_remittance"] == "2026-03-10" and ev["answers_through"] == "2026-05-20", ev
    assert _why(s, 574) == {("answered_in_ema", "answered_in_ema")}
    assert _why(s, 575) == {("unseen", "payer_remittances_stop")}
    assert {k: (v["n"], v["cents"]) for k, v in unseen(s)["by_reason"].items()} == {"payer_remittances_stop": (1, 22365)}, unseen(s)
    behind = json.loads(s.conn.execute("SELECT value FROM meta WHERE key='feed:payers_behind'").fetchone()[0])
    assert [(p["payer"], p["since"], p["claims"], p["billed_cents"]) for p in behind] == [("Testcare Health", "2026-03-10", 1, 22365)], behind
    stopped = next(h for h in insights.data_health(s.conn, "2026-06-04", TODAY) if h.get("key") == "payer_stopped")
    assert (stopped["n"], stopped["cents"]) == (1, 22365)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_the_weekly_exports_list_is_read_the_same_way(tmp_path, kind, monkeypatch):
    """The same three claims, known from EMA's weekly exports and no claim file. Before, all three were only counted."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _report(s, lg, tmp_path, D(2026, 5, 20), _visit(573), _visit(574, *_paid(574, D(2026, 4, 10))), named=(573, 574))
    _feed(s, tmp_path, "20260310")
    for n in (573, 574, 575):
        ema(s.conn, F.claim_id(n), service_date="2026-03-02", bill_created="2026-03-05", payer=TC, payer_id="THP01")
    s.conn.commit()
    run(s, lg)
    got = chases(s)
    assert set(got) == {F.claim_id(573)}, sorted(got)
    f = got[F.claim_id(573)]
    assert (f["signal"], f["work_state"], f["state_rule"]) == ("NO_ANSWER", "work_now", "open"), f["state_basis"]
    assert json.loads(f["evidence"])["answers_through"] == "2026-05-20"
    assert _why(s, 574) == {("answered_in_ema", "answered_in_ema")} and _why(s, 575) == {("unseen", "payer_remittances_stop")}
    assert {k: (v["n"], v["cents"]) for k, v in unseen(s)["by_reason"].items()} == {"payer_remittances_stop": (1, 22365)}, unseen(s)
    behind = json.loads(s.conn.execute("SELECT value FROM meta WHERE key='feed:payers_behind'").fetchone()[0])
    assert [(p["since"], p["claims"], p["billed_cents"]) for p in behind] == [("2026-03-10", 1, 22365)], behind
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("end,held,listed", [("2026-06-05", True, True), ("2026-05-20", True, False), ("2026-06-05", False, False)])
def test_a_line_the_payer_left_out_is_listed_where_emas_report_shows_it_open(tmp_path, kind, monkeypatch, end, held, listed):
    """Blue Cross answered the visit's 99214 on Mar 28 and left the 17110 out. Its remittances stop on May 10, before May 27, when that line
    comes due (60 days). EMA's report to Jun 5 shows the line open with nothing posted: work. One that ends on May 20 cannot tell, nor can
    one that holds another patient's visit of the day and not this claim."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    if held:
        left_out._visit(s, lg, tmp_path, "ema", 469, reach=end)
    else:
        load(s, lg, tmp_path, _visit(574, payer=BCP) + activity(D.fromisoformat(end), 631, lag=10))
    left_out._visit(s, lg, tmp_path, "837", 469, reach="2026-05-10")
    left_out._answer(s, 469, [left_out.PAID])
    remit(s, trace=F.check_no(991), paid_on="2026-06-05", payer="TESTCARE HEALTH",
          claims=[{"pcn": F.claim_id(991), "last": "REACHES", "first": "SAM", "member": "MEMBER000991", "status": "1",
                   "lines": [("2026-05-20", "99212", 100, 70, [("CO", "45", 30)])]}])
    det = left_out.run(s, lg)
    got = [(f["work_state"], json.loads(f["evidence"])["codes"]) for f in left_out._chased(s, 469)]
    assert got == ([("work_now", ["17110"])] if listed else []), got
    assert [(p["since"], p["claims"], p["billed_cents"]) for p in det.payers_behind] == ([] if listed else [("2026-05-10", 1, 13000)])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("end,listed", [(D(2026, 4, 16), True), (D(2026, 4, 15), False)])
def test_a_report_that_ends_before_the_day_says_nothing_of_a_payer_whose_remittances_stop(tmp_path, kind, monkeypatch, end, listed):
    """To the day: the answer was due on Apr 16. EMA's report has to run to that day."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _report(s, lg, tmp_path, end, _visit(573))
    _feed(s, tmp_path, "20260310")
    _file(s, tmp_path, 573)
    run(s, lg)
    assert (sorted(chases(s)), _why(s, 573)) == (([F.claim_id(573)], {("listed", "listed")}) if listed else
                                                 ([], {("unseen", "payer_remittances_stop")})), (sorted(chases(s)), _why(s, 573))
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_only_emas_report_knows_is_listed_by_an_old_report_too(tmp_path, kind, monkeypatch):
    """No claim file sent these two: EMA's own report charges them, and no payer answered. The answer to the first was due weeks before the
    report of May 20 ends: listed. The second was charged on Apr 24 and its answer due on Jun 8, after that report: only a newer one can
    tell, so it is counted with its dollars."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _report(s, lg, tmp_path, D(2026, 5, 20), _visit(573, payer=BCP), _visit(576, payer=BCP, svc=D(2026, 4, 22), posted=D(2026, 4, 24)),
            activity(D(2026, 5, 5), 632))
    _feed(s, tmp_path)
    run(s, lg)
    first, second = f"link:{F.link_no(573)}", f"link:{F.link_no(576)}"
    got = chases(s)
    assert set(got) == {first}, sorted(got)
    assert (got[first]["signal"], got[first]["work_state"], got[first]["state_rule"]) == ("NO_ANSWER", "work_now", "open"), got[first]["state_basis"]
    assert _unseen_claim(s, first) is None and _unseen_claim(s, second)[2] == "production_stale", unseen(s)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_last_day_no_source_confirms_is_never_called_the_payers_own(tmp_path, kind, monkeypatch):
    """The VA never answered this claim. Its limit for a first claim (180 days, 38 U.S.C. 1703D(b)) ended on Aug 29. How long its network
    looks at a claim again is on no source on file: 90 days is the day shown (Nov 27), 12 months the last day used. On Dec 10 the page
    said "VA Community Care's own limit is Aug 29, 2027" as if the VA had set it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _report(s, lg, tmp_path, D(2026, 5, 20), _visit(573, payer=F.PAYERS["va"]))
    _feed(s, tmp_path)
    _file(s, tmp_path, 573, payer=("OPTUM VA CCN TEST", "VACCN"))
    run(s, lg, today="2026-12-10")
    f = chases(s)[F.claim_id(573)]
    assert (f["payer_group"], f["work_state"], f["appeal_deadline"], f["legal_deadline"]) == ("VA Community Care", "work_now", "2026-11-27",
                                                                                             "2027-08-29"), f["state_basis"]
    page = story.explain(s.conn, f["finding_id"], today="2026-12-10")
    said = page["next_step"]["action"]
    assert said.startswith("The safe date passed on Nov 27, 2026, but VA Community Care may still take it until Aug 29, 2027 (262 days left), a "
                           "day no source confirms: act now. "), said
    assert "own limit" not in json.dumps(page), [c for c in page["next_step"]["clocks"] if "own limit" in str(c)]
    assert (page["state"]["last_window"]["what"], page["state"]["last_window"]["date"]) == ("the last day the payer may still take it", "2027-08-29")
    lg.close()
    s.close()


@pytest.mark.parametrize("deadline,route,basis,words", [
    ("2026-08-08", "appeal", "90 days (confirmed)", " The safe date to appeal passed on Aug 8, 2026; the payer's own limit is Sep 12, 2026, so it can still be sent."),
    ("2026-08-08", "appeal", "90 days, not confirmed", " The safe date to appeal passed on Aug 8, 2026; the payer may still take it until "
                                                       "Sep 12, 2026, a day no source confirms, so it can still be sent."),
    ("2026-08-08", "corrected", "90 days, not confirmed", " The safe date passed on Aug 8, 2026; the payer may still take it until "
                                                          "Sep 12, 2026, a day no source confirms, so it can still be sent."),
    ("2026-08-08", "call", "90 days, not confirmed", " The safe date passed on Aug 8, 2026; the payer may still take it until Sep 12, 2026, a day no source confirms."),
    ("2026-08-08", "call", None, " The safe date passed on Aug 8, 2026; the payer's own limit is Sep 12, 2026."),
    ("2026-08-20", "call", "90 days, not confirmed", " The payer's window closes on Aug 20, 2026.")])
def test_the_why_line_says_the_same_of_that_day(deadline, route, basis, words):
    assert story._window(deadline, "2026-08-20", "2026-09-12", route, basis=basis) == words


@pytest.mark.parametrize("ends,day", [(["2026-05-20"], "2026-05-20"), (["2026-04-01", "2026-05-20"], "2026-05-20"), ([], None)])
def test_how_far_emas_production_runs_for_a_claims_visits(ends, day):
    """The newest report that covers a visit counts; a claim of two visits is known only as far as the older of the two reports."""
    boxes = [{"svc_lo": "2026-01-05", "svc_hi": "2026-04-30", "posted_lo": "2026-01-05", "posted_hi": e, "as_of": e} for e in ends]
    assert ec.ran_to(boxes, ["2026-03-02"]) == day
    assert ec.ran_to(boxes, []) is None and ec.ran_to(boxes, [None]) is None
    assert ec.ran_to(boxes, ["2026-03-02", "2025-12-01"]) is None         # one visit no report covers
    older = {"svc_lo": "2025-01-01", "svc_hi": "2025-12-31", "posted_lo": "2025-01-01", "posted_hi": "2026-02-01", "as_of": "2026-02-01"}
    assert ec.ran_to(boxes + [older], ["2026-03-02", "2025-12-01"]) == ("2026-02-01" if ends else None)
