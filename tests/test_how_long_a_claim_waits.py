"""How long a claim waits for its payer's answer before it is called late (1 Jan 2027).

RemitWatch learns each payer's time from its own answers: the day by which it has answered 95 of 100 claims. Where few claims went to a payer, a
handful that somebody had to chase for months decide that day, and so do claims that went to another payer first. One plan that answers nearly
every claim within a month read 160 days, and two states' programs 210 and 276, one of which takes no claim 180 days after the visit: a claim
nobody answered was listed after its last day. A time over 90 days is not the payer's, and the usual one is waited for.

The second part: a claim listed because it never reached its payer stays listed when that payer's time is read longer later, as one listed
as never answered does.

Every payer, patient, claim and amount here is invented."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec, selfcheck as sc, story  # noqa: E402
from remitwatch.detect import ANSWER_DAYS_META, Detector, _fid, OPEN_837_ID  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_837_sends import _remits, answer, clm837, send  # noqa: E402
from tests.test_detect_unanswered_more import _name, _world, activity, chases, run  # noqa: E402
from tests.test_ema_wiring import charge, load, pay, remit  # noqa: E402
from tests.test_never_answered_says_where_it_is import _kept, _paid_codes, _slower, _who  # noqa: E402

KINDS = ["file", "compact"]
D = dt.date
BCBS = "Anthem / BCBS"
BLUE = ("BLUE CROSS TEST", "BCT01")


def _bills(s, days: list[int], svc: dt.date = D(2026, 1, 5)) -> None:
    """One bill of Blue Cross's for each of `days`: a visit of January 5, first answered that many days later."""
    for i, n in enumerate(days):
        remit(s, trace=f"W{i:03d}", paid_on=(svc + dt.timedelta(days=n)).isoformat(),
              claims=[{"pcn": F.claim_id(300 + i), "lines": [(svc.isoformat(), "99213", 100, 50)]}])


def _newest(s, on: dt.date, n: int = 6) -> None:
    """Blue Cross's remittances reach `on`: n bills of visits 15 days before, each 99213 at $150 paid in full at $70."""
    for i in range(n):
        remit(s, trace=f"N{i:03d}", paid_on=on.isoformat(), claims=[{"pcn": F.claim_id(400 + i), "lines": [((on - dt.timedelta(days=15)).isoformat(), "99213", 150, 70)]}])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("slow,believed", [(60, 60), (90, 90), (91, 45), (160, 45)])
def test_a_time_over_ninety_days_is_not_the_payers(tmp_path, kind, monkeypatch, slow, believed):
    """Blue Cross answered 22 of 25 bills within 20 days of the visit, and three only after `slow` days."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _bills(s, [20] * 22 + [slow] * 3)
    got = ec.turnaround(s.conn)[BCBS]
    assert (got["svc_p95"], got["n"]) == (believed, 25)
    assert ec.turnaround_days(s.conn, BCBS) == believed
    assert ec.sent_due(ec._turnaround(s.conn)["groups"], BCBS, "2026-04-01", "2026-04-03") == (
        D(2026, 4, 1) + dt.timedelta(days=believed)).isoformat()
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("slow,believed", [(90, 90), (91, 45)])
def test_the_time_from_the_charge_is_read_the_same_way(tmp_path, kind, monkeypatch, slow, believed):
    """In EMA's postings: 25 claims charged on January 7, 22 of them paid on January 27 and three `slow` days after the charge."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    svc, on = D(2026, 1, 5), D(2026, 1, 7)
    rows = []
    for i in range(25):
        lk, who = F.link_no(300 + i), _name(i)
        rows += [charge(lk, cpt="99213", amount=100, patient=who, svc=svc, posted=on),
                 pay(lk, f"PAPER-{i}", 100, cpt="99213", patient=who, svc=svc, posted=on + dt.timedelta(days=slow if i < 3 else 20))]
    load(s, lg, tmp_path, rows)
    got = ec.turnaround(s.conn, ledger=lg)[BCBS]
    assert (got["charge_p95"], got["n_charge"]) == (believed, 25)
    assert ec.g8_due(ec._turnaround(s.conn)["groups"], BCBS, "2026-04-01") == (believed, (D(2026, 4, 1) + dt.timedelta(days=believed)).isoformat())
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("slow,believed", [(60, 60), (90, 90), (95, None)])
def test_the_time_after_a_send_is_read_the_same_way(tmp_path, kind, monkeypatch, slow, believed):
    """The claim files: 25 bills sent on January 7, 22 answered two weeks later and three `slow` days after the send. What a bill sent again
    waits for: this payer's own time, or, where it is not one, every payer's."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    ids, line = [f"CB0000R{i:02d}C017" for i in range(1, 26)], [("99214", "223.65", "20260105")]
    send(s, tmp_path, [clm837(c, line) for c in ids], "20260107")
    _remits(s, tmp_path, [answer(c, dos="20260105") for c in ids[3:]], "20260121")
    _remits(s, tmp_path, [answer(c, dos="20260105") for c in ids[:3]], (D(2026, 1, 7) + dt.timedelta(days=slow)).strftime("%Y%m%d"))
    Detector(s, run_id="r1", today="2026-11-10")._answer_days_837("2026-11-10")
    got = json.loads(s.conn.execute("SELECT value FROM meta WHERE key=?", (ANSWER_DAYS_META,)).fetchone()[0])
    own = next((v["p95"] for k, v in got["groups"].items() if k.startswith("Anthem")), None)
    assert own == believed and got["all"]["n"] == 25, got
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_nobody_answered_is_listed_long_before_its_last_day(tmp_path, kind, monkeypatch):
    """Claim 581 of April 30 went to Blue Cross on May 1, and nothing has come back by July 8. Three of the 25 claims Blue Cross had answered
    before took it 160 days. It is on the list, due since June 14 (45 days after the visit), and the weekly check waits for it as long."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _bills(s, [20] * 22 + [160] * 3, svc=D(2025, 9, 5))
    send(s, tmp_path, [clm837(F.claim_id(581), [("99213", "150.00", "20260430")], who=_who(581), member="MB00000581", payer=BLUE)], "20260501")
    _newest(s, D(2026, 7, 8))
    load(s, lg, tmp_path, [charge(F.link_no(581), cpt="99213", amount=150, patient=_name(581), svc=D(2026, 4, 30), posted=D(2026, 5, 1))]
         + activity(D(2026, 7, 9), 641, lag=10))
    run(s, lg, today="2026-07-10")
    f = chases(s).get(F.claim_id(581))
    assert f is not None and (f["work_state"], json.loads(f["evidence"])["answer_due"]) == ("work_now", "2026-06-14"), f and f["state_basis"]
    sc.self_audit(s.conn, today="2026-07-10", force=True)
    assert [x["category"] for x in sc.audit_lists(s.conn, "listed", limit=20) if x["finding_id"] == f["finding_id"]] == ["unanswered_in_filing_limit"]
    s.conn.execute("DELETE FROM findings")
    s.conn.commit()
    sc.self_audit(s.conn, today="2026-07-10", force=True)
    assert [x["category"] for x in sc.audit_lists(s.conn, "gap", limit=20)] == ["unanswered_in_filing_limit"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("slow,says", [
    (20, "Anthem / BCBS answers 95% of claims within 30 days after they are sent"),
    (160, "insurers usually answer claims within 44 days after they are sent")])
def test_a_page_says_a_payers_own_time_only_where_it_is_known(tmp_path, kind, monkeypatch, slow, says):
    """"Blue Cross answers 95% of claims within 45 days" stood on pages where nobody had measured it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _bills(s, [20] * 22 + [slow] * 3, svc=D(2025, 9, 5))
    send(s, tmp_path, [clm837(F.claim_id(581), [("99213", "150.00", "20260430")], who=_who(581), member="MB00000581", payer=BLUE)], "20260501")
    _newest(s, D(2026, 7, 8))
    load(s, lg, tmp_path, [charge(F.link_no(581), cpt="99213", amount=150, patient=_name(581), svc=D(2026, 4, 30), posted=D(2026, 5, 1))]
         + activity(D(2026, 7, 9), 641, lag=10))
    run(s, lg, today="2026-07-10")
    f = chases(s)[F.claim_id(581)]
    s.conn.row_factory = None
    said = story.explain(s.conn, f["finding_id"], today="2026-07-10")["verdict"]["sentence"]
    assert f"no answer from any payer in 68 days; {says} " in said, said
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("slow,says", [
    (20, "Anthem / BCBS answers 95% of claims within 30 days after they are sent"),
    (50, "insurers usually answer claims within 30 days after they are sent")])
def test_a_claim_sent_late_is_told_by_the_payers_time_after_a_send(tmp_path, kind, monkeypatch, slow, says):
    """Claim 581 of April 1 went to Blue Cross only on June 1: its answer was due 30 days later. By the claim files Blue Cross answers 95% of
    claims within 30 days after they are sent, or within 50: then the sentence does not say 30 of it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    ids, line = [f"CB0000R{i:02d}C017" for i in range(1, 26)], [("99214", "223.65", "20260105")]
    send(s, tmp_path, [clm837(c, line, payer=BLUE) for c in ids], "20260107")
    for some, n in ((ids[3:], 14), (ids[:3], slow)):
        _remits(s, tmp_path, [answer(c, dos="20260105") for c in some], (D(2026, 1, 7) + dt.timedelta(days=n)).strftime("%Y%m%d"),
                payer=BLUE[0], payer_id=BLUE[1])
    send(s, tmp_path, [clm837(F.claim_id(581), [("99213", "150.00", "20260401")], who=_who(581), member="MB00000581", payer=BLUE)], "20260601")
    _newest(s, D(2026, 7, 8))
    load(s, lg, tmp_path, [charge(F.link_no(581), cpt="99213", amount=150, patient=_name(581), svc=D(2026, 4, 1), posted=D(2026, 6, 1))]
         + activity(D(2026, 7, 9), 641, lag=10))
    run(s, lg, today="2026-07-10")
    assert story.S.own_answer_days(s.conn, BCBS) == max(30, slow)
    f = chases(s)[F.claim_id(581)]
    assert json.loads(f["evidence"])["answer_due"] == "2026-07-01"
    s.conn.row_factory = None
    said = story.explain(s.conn, f["finding_id"], today="2026-07-10")["verdict"]["sentence"]
    assert f"; {says} " in said, said
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_time_is_known_by_what_it_was_measured_from(tmp_path, kind, monkeypatch):
    """The remittances measure Blue Cross from the visit on 25 bills. In EMA's postings it has one claim: its time from the charge is nobody's."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _bills(s, [20] * 25)
    load(s, lg, tmp_path, activity(D(2026, 7, 9), 641, lag=10))
    got = ec.turnaround(s.conn, ledger=lg)[BCBS]
    assert got["n"] == 25 and got["n_charge"] < ec.MIN_GROUP
    assert (ec.time_known(s.conn, BCBS), ec.time_known(s.conn, BCBS, "charge_p95"), ec.time_known(s.conn, "Nobody")) == (True, False, False)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_only_modmed_shows_is_told_by_the_time_from_its_charge(tmp_path, kind, monkeypatch):
    """EMA charged claim 581 on May 1, and no claim file holds it: it waits by Blue Cross's time from the charge, which nobody could measure (one
    claim). The remittances measure 30 days from the visit. The page named Blue Cross beside the usual 45 days."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _bills(s, [20] * 25, svc=D(2025, 9, 5))
    _newest(s, D(2026, 7, 8))
    load(s, lg, tmp_path, [charge(F.link_no(581), cpt="99213", amount=150, patient=_name(581), svc=D(2026, 4, 30), posted=D(2026, 5, 1))]
         + activity(D(2026, 7, 9), 641, lag=10))
    run(s, lg, today="2026-07-10")
    f = next(r for r in chases(s).values() if r["ema_link"] == F.link_no(581))
    assert json.loads(f["evidence"])["turnaround_days"] == 45 and ec.time_known(s.conn, BCBS)
    s.conn.row_factory = None
    said = story.explain(s.conn, f["finding_id"], today="2026-07-10")["verdict"]["sentence"]
    assert "; insurers usually answer claims within 45 days " in said, said
    lg.close()
    s.close()


def test_the_words_of_a_time_nobody_measured():
    assert ec.turnaround_text(BCBS, 33) == "Anthem / BCBS answers 95% of claims within 33 days"
    assert ec.turnaround_text(BCBS, 45, known=False) == "insurers usually answer claims within 45 days"
    assert ec.turnaround_text("Self-funded plan TPAs", 45, known=False) == "insurers usually answer claims within 45 days"


# ------------------------------------------------------------------- a claim that never reached its payer, and a payer that has grown slower
@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_that_never_reached_its_payer_stays_listed_when_the_payer_has_grown_slower(tmp_path, kind, monkeypatch):
    """Claim 586 went to Blue Cross on May 1, and EMA called it Rejected on May 4: listed in July. By August Blue Cross is read to take 120
    days, and no newer report shows the claim. It stayed on the list only because the self-check put it back on every run."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    svc = D(2026, 4, 30)
    send(s, tmp_path, [clm837(F.claim_id(586), [("99213", "150.00", "20260430")], who=_who(586), member="MB00000586", payer=BLUE)], "20260501")
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=6, pay_date="20260708")
    load(s, lg, tmp_path, [charge(F.link_no(586), cpt="99213", amount=150, patient=_name(586), svc=svc, posted=D(2026, 5, 1), status="Rejected")]
         + activity(D(2026, 7, 9), 641, lag=10))
    _slower(monkeypatch, 30)
    run(s, lg, today="2026-07-10")
    was = chases(s)[F.claim_id(586)]
    assert (was["finding_id"], was["signal"], was["work_state"], json.loads(was["evidence"])["answer_due"]) == (
        _fid(OPEN_837_ID, F.claim_id(586)), "REJECTED_PRE_PAYER", "work_now", "2026-05-31"), was["state_basis"]
    _paid_codes(s, tmp_path, [("99213", "150.00", "70.00")], n=3, start=40, pay_date="20260808")
    _slower(monkeypatch, 120)
    run(s, lg, today="2026-08-10")
    f = chases(s)[F.claim_id(586)]
    assert (f["finding_id"], f["work_state"], json.loads(f["evidence"])["answer_due"]) == (was["finding_id"], "work_now", "2026-05-31"), f["state_basis"]
    assert _kept(s) == 0
    lg.close()
    s.close()
