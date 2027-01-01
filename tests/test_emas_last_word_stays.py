"""EMA's last word on a claim stands until a newer one: a claim the reports called Rejected, or never sent, stays listed with that reason
when the reports grow older than 14 days (25 Dec 2026). Production's never-answered check takes most of them over then, but not one whose
payer had answered an earlier send, nor a second payer's claim, whose first payer had paid: those were on no check's list, and stayed only
because the self-check put them back, with "nothing explains why" and a new line in their history on every run. Invented claims only."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, selfcheck, silence, story  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_audit_unanswered_more import usual_835  # noqa: E402
from tests.test_detect_unanswered_more import BCP, D, KINDS, TC, _name, _world, activity, chases, run  # noqa: E402
from tests.test_ema_wiring import adj, charge, load, pay, remit  # noqa: E402

APRIL = "2026-04-25"                    # the reports are five days old: the claim is listed on them
JUNE = "2026-06-10"                     # they are 51 days old, and every report since holds only other claims
SVC, PAID, SAID = D(2026, 3, 24), D(2026, 4, 3), D(2026, 4, 20)


def _later(s, lg, tmp_path, n: int) -> None:
    """June's Production (May 15 to June 5): other patients' visits only."""
    load(s, lg, tmp_path, activity(D(2026, 6, 5), n + 60, lag=10) + activity(D(2026, 5, 20), n + 70, lag=5))


def rejected_after_an_answer(s, lg, tmp_path, n: int, status: str = "Rejected") -> None:
    """EMA claim n to Blue Cross: 96574 ($350.00) and a drug ($400.00) of March 24. On April 3 it paid $200.00 on the first and nothing on
    the drug. The practice sent the claim again for the drug, and the A/R of April 20 calls it Rejected, $400.00 open."""
    lk, who = F.link_no(n), _name(n)
    load(s, lg, tmp_path, [
        charge(lk, cpt="96574", amount=350, patient=who, svc=SVC, posted=D(2026, 3, 25), status=status),
        charge(lk, cpt="J7345", amount=400, patient=who, svc=SVC, posted=D(2026, 3, 25), status=status),
        pay(lk, f"PAPER-{n}", 200, cpt="96574", patient=who, svc=SVC, posted=PAID, payer=BCP),
        adj(lk, "CO-45", 150, cpt="96574", patient=who, svc=SVC, posted=PAID, contractual=True, payer=BCP),
        pay(lk, f"PAPER-{n}", 0, cpt="J7345", patient=who, svc=SVC, posted=PAID, payer=BCP),
    ] + activity(SAID, n + 50), [F.ar_row(claim=F.claim_id(n), link=lk, status=status, current=400, aging=SAID, svc=SVC, patient=who, cpt="J7345")])


def second_payers_claim(s, lg, tmp_path, n: int, status: str = "Batched for Printing") -> None:
    """EMA claim n: 17000 ($200.00) of March 24, Blue Cross first. It paid $80.00 on April 3 and left $20.00 to Testcare Health, the second
    payer. The A/R of April 20 has the claim to Testcare as Batched for Printing."""
    lk, who = F.link_no(n), _name(n)
    load(s, lg, tmp_path, [
        charge(lk, cpt="17000", amount=200, patient=who, svc=SVC, posted=D(2026, 3, 25), status=status, secondary=TC),
        pay(lk, f"PAPER-{n}", 80, cpt="17000", patient=who, svc=SVC, posted=PAID, payer=BCP, secondary=TC),
        adj(lk, "CO-45", 100, cpt="17000", patient=who, svc=SVC, posted=PAID, contractual=True, payer=BCP, secondary=TC),
    ] + activity(SAID, n + 50), [F.ar_row(claim=F.claim_id(n), link=lk, status=status, current=20, aging=SAID, svc=SVC, patient=who, cpt="17000",
                                          coverage="Secondary", secondary=TC)])


def kept_lines(s) -> int:
    return s.conn.execute("SELECT COUNT(*) FROM finding_events WHERE kind = 'kept_by_selfcheck'").fetchone()[0]


CASES = [(rejected_after_an_answer, "Rejected", "REJECTED_PRE_PAYER", "fix it and send it"), (second_payers_claim, "Batched for Printing", "NOT_SENT", "release it from the batch")]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("made,word,signal,step", CASES)
def test_a_listed_claim_stays_with_what_ema_last_called_it(tmp_path, kind, monkeypatch, made, word, signal, step):
    s, lg = _world(tmp_path, kind, monkeypatch)
    n = 701
    made(s, lg, tmp_path, n)
    run(s, lg, APRIL)
    first = chases(s).get(F.claim_id(n))
    assert first is not None and (first["signal"], first["work_state"]) == (signal, "work_now"), sorted(chases(s))
    _later(s, lg, tmp_path, n)
    for day in (JUNE, "2026-06-11"):
        run(s, lg, day)
        now = chases(s).get(F.claim_id(n))
        assert now is not None and now["finding_id"] == first["finding_id"], (day, sorted(chases(s)))
        assert (now["signal"], now["status"], now["work_state"]) == (signal, "open", "work_now")
        assert now["hint"].startswith(f"EMA last called this claim {word} on 2026-04-20, and no report since shows it sent again or answered"), now["hint"]
        assert step in now["hint"]
        assert (now["expected_cents"], now["shortfall_cents"], now["appeal_deadline"]) == (
            first["expected_cents"], first["shortfall_cents"], first["appeal_deadline"])
        assert json.loads(now["evidence"])["status_as_of"] == "2026-04-20"
        assert kept_lines(s) == 0
    lg.close()
    s.close()


def work_now(s, n: int) -> list:
    """What Work now asks for on the claim's bill: [(signal, dollars in cents)]."""
    return sorted(tuple(r) for r in s.conn.execute(
        """SELECT signal, shortfall_cents FROM findings WHERE COALESCE(stale, 0) = 0 AND work_state = 'work_now'
           AND (ema_link = ? OR patient_control_number LIKE ?)""", (F.link_no(n), F.claim_id(n)[:9] + "%")))


@pytest.mark.parametrize("kind", KINDS)
def test_a_share_whose_claim_never_left_ema_is_asked_for_once(tmp_path, kind, monkeypatch):
    """The claim to the second payer stuck in the print batch, and the bill to that payer, ask for the same $20.00: the claim carries it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    n, lk, who, svc, paid = 701, F.link_no(701), _name(701), D(2026, 1, 24), D(2026, 2, 3)
    load(s, lg, tmp_path, [
        charge(lk, cpt="17000", amount=200, patient=who, svc=svc, posted=D(2026, 1, 25), status="Batched for Printing", secondary=TC),
        pay(lk, f"PAPER-{n}", 80, cpt="17000", patient=who, svc=svc, posted=paid, payer=BCP, secondary=TC),
        adj(lk, "CO-45", 100, cpt="17000", patient=who, svc=svc, posted=paid, contractual=True, payer=BCP, secondary=TC),
    ] + activity(SAID, n + 50), [F.ar_row(claim=F.claim_id(n), link=lk, status="Batched for Printing", current=20, aging=SAID, svc=svc, patient=who,
                                          cpt="17000", coverage="Secondary", secondary=TC)])
    run(s, lg, APRIL)
    assert work_now(s, n) == [("NOT_SENT", 2000)]
    _later(s, lg, tmp_path, n)
    run(s, lg, JUNE)
    assert work_now(s, n) == [("NOT_SENT", 2000)]
    under = s.conn.execute("SELECT work_state, state_basis FROM findings WHERE signal = 'SECONDARY_NOT_BILLED' AND ema_link = ?", (lk,)).fetchone()
    assert tuple(under)[0] == "waiting" and "never sent" in tuple(under)[1], tuple(under)
    lg.close()
    s.close()


# ---- what makes such a claim leave the list, or change -------------------------------------------------------------------------------
N = 701


def listed(tmp_path, kind, monkeypatch, made=rejected_after_an_answer, **kw):
    """The world where claim N was put on the list in April and only other claims came since."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    made(s, lg, tmp_path, N, **kw)
    run(s, lg, APRIL)
    assert chases(s)[F.claim_id(N)]["work_state"] == "work_now"
    _later(s, lg, tmp_path, N)
    return s, lg


def item(s) -> dict | None:
    """The one item on record about claim N's own chase (never answered, never sent, rejected), whatever its state."""
    cur = s.conn.execute("""SELECT * FROM findings WHERE COALESCE(stale, 0) = 0 AND signal IN ('NO_ANSWER', 'NOT_SENT', 'REJECTED_PRE_PAYER')
                            AND status IN ('open', 'in_progress', 'appealed') AND patient_control_number = ?""", (F.claim_id(N),))
    rows = [dict(zip([c[0] for c in cur.description], r)) for r in cur.fetchall()]
    assert len(rows) <= 1, [(r["signal"], r["work_state"]) for r in rows]
    return rows[0] if rows else None


def lines_of(f: dict) -> list:
    return [ln[0] for ln in json.loads(f["evidence"])["lines"]]


def two_shares(s, lg, tmp_path, n: int, status: str = "Batched for Printing") -> None:
    """second_payers_claim with two services: Blue Cross left $20.00 of 17000 and $8.00 of 11102 to Testcare Health."""
    lk, who, rows, ar = F.link_no(n), _name(n), [], []
    for cpt, charged, paid, left in (("17000", 200, 80, 20), ("11102", 100, 32, 8)):
        rows += [charge(lk, cpt=cpt, amount=charged, patient=who, svc=SVC, posted=D(2026, 3, 25), status=status, secondary=TC),
                 pay(lk, f"PAPER-{n}", paid, cpt=cpt, patient=who, svc=SVC, posted=PAID, payer=BCP, secondary=TC),
                 adj(lk, "CO-45", charged - paid - left, cpt=cpt, patient=who, svc=SVC, posted=PAID, contractual=True, payer=BCP, secondary=TC)]
        ar.append(F.ar_row(claim=F.claim_id(n), link=lk, status=status, current=left, aging=SAID, svc=SVC, patient=who, cpt=cpt,
                           coverage="Secondary", secondary=TC))
    load(s, lg, tmp_path, rows + activity(SAID, n + 50), ar)


def answered(s, *codes, on="2026-05-12", trace="990701") -> None:
    """Testcare Health, the second payer, answers these services of claim N with $0.00 on a remittance."""
    last, first = (x.strip().upper() for x in _name(N).split(","))
    remit(s, trace=trace, paid_on=on, payer=TC, claims=[{"pcn": F.claim_id(N), "last": last, "first": first, "status": "2", "lines": [
        ("2026-03-24", c, {"17000": 200, "11102": 100}[c], 0, [("CO", "197", {"17000": 200, "11102": 100}[c])]) for c in codes]}])


def only_the_drug(s, lg, tmp_path, n: int, status: str = "Rejected", drug: int = 0) -> None:
    """EMA claim n to Blue Cross for a drug ($400.00) of March 24. On April 3 the payer paid `drug` dollars of it, with its reason on
    record, and EMA's report of April 20 has the claim under `status` with the rest open."""
    lk, who = F.link_no(n), _name(n)
    load(s, lg, tmp_path, [
        charge(lk, cpt="J7345", amount=400, patient=who, svc=SVC, posted=D(2026, 3, 25), status=status),
        pay(lk, f"PAPER-{n}", drug, cpt="J7345", patient=who, svc=SVC, posted=PAID, payer=BCP),
        adj(lk, "CO-16", 0, cpt="J7345", patient=who, svc=SVC, posted=PAID, payer=BCP),
    ] + activity(SAID, n + 50), [F.ar_row(claim=F.claim_id(n), link=lk, status=status, current=400 - drug, aging=SAID, svc=SVC, patient=who, cpt="J7345")])


def sent_again(s, tmp_path, on: str) -> None:
    last, first = (x.strip().upper() for x in _name(N).split(","))
    send(s, tmp_path, [clm837(F.claim_id(N), [("J7345", "400", "20260324")], payer=("ANTHEM", "ANTHM"), who=(last, first))], on)


def still_open(s, lg, tmp_path, on: D, *codes: tuple) -> None:
    """EMA's Production of `on` holds claim N's services ((code, charge)...) as Payment Pending, with nothing posted since April 3: a report
    that would show the answer to a later send, and shows none (remitwatch.silence)."""
    lk, who = F.link_no(N), _name(N)
    load(s, lg, tmp_path, [charge(lk, cpt=c, amount=chg, patient=who, svc=SVC, posted=D(2026, 3, 25), status="Payment Pending") for c, chg in codes]
         + activity(on, N + 90, lag=5))


def remittances(s, *days: str) -> None:
    """The payer's remittances on other claims, so that its silence on this one can be read: its usual time to answer, then these days."""
    usual_835(s, "J7345", 200, 400, base=880)
    for i, day in enumerate(days):
        remit(s, trace=F.check_no(977 + i), paid_on=day, claims=[{"pcn": F.claim_id(977 + i), "lines": [("2026-05-01", "99213", 150, 80, [("CO", "45", 70)])]}])


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_never_on_the_list_is_not_put_there_by_an_old_word(tmp_path, kind, monkeypatch):
    s, lg = _world(tmp_path, kind, monkeypatch)
    rejected_after_an_answer(s, lg, tmp_path, N)
    _later(s, lg, tmp_path, N)
    run(s, lg, JUNE)
    assert item(s) is None
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_services_its_payer_answered_since_leave_the_claim(tmp_path, kind, monkeypatch):
    s, lg = listed(tmp_path, kind, monkeypatch, two_shares)
    answered(s, "11102", on="2026-04-10", trace="990700")       # (an answer from before EMA's word is no news of this claim)
    last, first = (x.strip().upper() for x in _name(N).split(","))
    remit(s, trace="990703", paid_on="2026-05-10", payer="BLUE CROSS TEST", claims=[{"pcn": F.claim_id(N), "last": last, "first": first, "status": "1",
          "lines": [("2026-03-24", "11102", 100, 32, [("CO", "45", 60), ("PR", "2", 8)])]}])       # (nor is what the first payer says again)
    run(s, lg, JUNE)
    assert (sorted(lines_of(item(s))), item(s)["shortfall_cents"]) == (["11102", "17000"], 2800)
    answered(s, "11102")
    run(s, lg, JUNE)
    assert (lines_of(item(s)), item(s)["shortfall_cents"], item(s)["work_state"]) == (["17000"], 2000, "work_now")
    answered(s, "17000", on="2026-05-20", trace="990702")
    det = run(s, lg, JUNE)
    assert item(s) is None and det.ema_counts["last_word_answered_since"] == 1
    assert "last_word_answered_since" in det.retired.values() and kept_lines(s) == 0
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_ema_posts_an_answer_to_since_leaves(tmp_path, kind, monkeypatch):
    s, lg = listed(tmp_path, kind, monkeypatch, second_payers_claim)
    load(s, lg, tmp_path, [pay(F.link_no(N), "PAPER-799", 20, cpt="17000", patient=_name(N), svc=SVC, posted=D(2026, 5, 14), payer=TC, secondary=TC,
                               status="Batched for Printing")])
    det = run(s, lg, JUNE)
    assert item(s) is None and "answered_in_ema" in det.retired.values() and kept_lines(s) == 0
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_sent_again_waits_for_its_answer_and_is_asked_about_when_none_comes(tmp_path, kind, monkeypatch):
    """The $0.00 EMA posted on the drug before it called the claim Rejected answers no later send. The payer takes the claim until June 22:
    two weeks before that day (a week after the send at the least) one look tells whether it has the new one."""
    s, lg = listed(tmp_path, kind, monkeypatch)
    remittances(s, "2026-06-05")
    sent_again(s, tmp_path, "20260601")
    run(s, lg, "2026-06-07")
    f = item(s)
    assert (f["work_state"], f["state_rule"], f["follow_up_on"], f["hint"]) == ("waiting", "claim_sent_again", "2026-06-08", None), (
        f["work_state"], f["state_rule"], f["follow_up_on"], f["hint"])
    run(s, lg, JUNE)
    f = item(s)
    assert (f["work_state"], f["state_rule"], f["hint"]) == ("work_now", "follow_up_due", None), (f["work_state"], f["state_rule"], f["hint"])
    assert "after Jun 22, 2026 no new claim can go" in f["state_basis"], f["state_basis"]
    remit(s, trace=F.check_no(990), paid_on="2026-07-15", claims=[{"pcn": F.claim_id(990), "lines": [("2026-06-01", "99213", 150, 80, [("CO", "45", 70)])]}])
    run(s, lg, "2026-07-20")
    f = item(s)         # EMA's newest word on this visit is of April 20: the answer may be posted there by now
    assert (f["signal"], f["work_state"], f["state_rule"]) == ("NO_ANSWER", "cant_check", silence.RULE), (f["work_state"], f["state_basis"])
    still_open(s, lg, tmp_path, D(2026, 7, 18), ("96574", 350), ("J7345", 400))
    run(s, lg, "2026-07-20")
    f = item(s)
    assert (f["signal"], f["work_state"], json.loads(f["evidence"])["sent"]) == ("NO_ANSWER", "work_now", "2026-06-01")
    assert "Rejected" not in f["state_basis"] and kept_lines(s) == 0
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_sent_again_the_day_after_emas_word_and_never_answered_is_asked_about(tmp_path, kind, monkeypatch):
    s, lg = listed(tmp_path, kind, monkeypatch)
    remittances(s, "2026-06-05")
    sent_again(s, tmp_path, "20260421")
    run(s, lg, JUNE)
    f = item(s)
    assert (f["signal"], f["work_state"], json.loads(f["evidence"])["sent"]) == ("NO_ANSWER", "work_now", "2026-04-21")
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("sent", ["20260410", "20260420"], ids=["before", "the_same_day"])
def test_a_send_from_before_emas_word_changes_nothing(tmp_path, kind, monkeypatch, sent):
    """EMA's word may be about a send of its own day: that claim stays the one EMA calls rejected."""
    s, lg = listed(tmp_path, kind, monkeypatch)
    remittances(s, "2026-06-05")
    sent_again(s, tmp_path, sent)
    run(s, lg, JUNE)
    f = item(s)
    assert (f["signal"], f["work_state"]) == ("REJECTED_PRE_PAYER", "work_now") and "no report since shows it sent again" in f["hint"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_words_never_deny_a_send_the_claim_files_show(tmp_path, kind, monkeypatch):
    """A payer with no remittance on file: nothing tells how long it takes to answer, so the claim is asked about, from its new send."""
    s, lg = listed(tmp_path, kind, monkeypatch)
    before = item(s)["finding_id"]
    sent_again(s, tmp_path, "20260601")
    run(s, lg, JUNE)
    f = item(s)
    assert (f["finding_id"], f["signal"], f["work_state"]) == (before, "NO_ANSWER", "work_now")
    assert f["title"].startswith("Sent again on 2026-06-01, no answer from") and "J7345" in f["title"], f["title"]
    assert "called this claim Rejected on 2026-04-20. The claim files show it sent again on 2026-06-01" in f["hint"], f["hint"]
    assert f["deadline_basis"].startswith("Sent on time (2026-06-01). If the payer has no record of it, send it again by 2026-06-22"), f["deadline_basis"]
    said = story.explain(s.conn, f["finding_id"], today=JUNE)
    step = (said.get("explain") or said)["next_step"]
    assert "rejection" not in step["action"] and "portal or call" in step["action"], step["action"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("sent,state,words", [("20260601", "work_now", "Sent on time (2026-06-01)."),
                                              ("20260630", "expired", "If the payer has no record of the claim, it must reach the payer by this date")])
def test_a_claim_sent_again_on_time_can_still_be_asked_about_after_the_filing_limit(tmp_path, kind, monkeypatch, sent, state, words):
    """The payer paid $50.00 of the drug, and EMA calls the claim Rejected with $350.00 open. The first-filing limit of the visit of March
    24 is June 22. Sent on June 1, the claim is still asked about in August, with the proof it went out in time; sent on June 30, it went
    out too late."""
    every_limit_confirmed(monkeypatch)
    s, lg = listed(tmp_path, kind, monkeypatch, only_the_drug, drug=50)
    sent_again(s, tmp_path, sent)
    remittances(s, "2026-08-05")
    still_open(s, lg, tmp_path, D(2026, 8, 6), ("J7345", 400))
    run(s, lg, "2026-08-08")
    f = item(s)
    assert (f["signal"], f["work_state"]) == ("NO_ANSWER", state) and f["deadline_basis"].startswith(words), (f["work_state"], f["deadline_basis"])
    assert json.loads(f["evidence"]).get("file_by") == ("2026-06-22" if state == "work_now" else None)
    if state == "work_now":
        said = story.explain(s.conn, f["finding_id"], today="2026-08-08")
        step = (said.get("explain") or said)["next_step"]["action"]
        assert "proof it was first sent on time" in step, step
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("word,drug,due", [("Rejected", 0, True), ("Rejected", 50, False), ("Denied", 0, False), ("Payment Pending", 0, False)])
def test_only_a_refusal_from_before_emas_rejection_answers_no_later_send(tmp_path, kind, monkeypatch, word, drug, due):
    """Never on the list before. The payer refused the drug, or paid $50.00 of it, on April 3; EMA's report of April 20 shows the claim under
    this word; it was sent once more on June 1, and no answer came. A payment is the visit's payment whenever it was made, and a refusal of
    a claim EMA does not call rejected has an item of its own: only the refusal before EMA's rejection says nothing of the new send."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    only_the_drug(s, lg, tmp_path, N, word, drug)
    _later(s, lg, tmp_path, N)
    remittances(s, "2026-07-15")
    sent_again(s, tmp_path, "20260601")
    run(s, lg, "2026-07-20")
    f = item(s)
    assert (f is not None) == due, f and (f["signal"], f["title"])
    if due:
        assert (f["signal"], f["state_rule"], json.loads(f["evidence"])["sent"]) == ("NO_ANSWER", silence.RULE, "2026-06-01"), f["state_basis"]
        still_open(s, lg, tmp_path, D(2026, 7, 18), ("J7345", 400))
        run(s, lg, "2026-07-20")
        f = item(s)
        assert (f["signal"], f["work_state"], json.loads(f["evidence"])["sent"]) == ("NO_ANSWER", "work_now", "2026-06-01"), f["state_basis"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_gone_from_a_newer_report_of_its_year_leaves_with_that_reason(tmp_path, kind, monkeypatch):
    """Production still calls it Rejected as of April; the A/R report of June 7 on the visits of 2026 no longer holds it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk, who = F.link_no(N), _name(N)
    load(s, lg, tmp_path, [
        charge(lk, cpt="96574", amount=350, patient=who, svc=SVC, posted=D(2026, 3, 25), status="Rejected"),
        charge(lk, cpt="J7345", amount=400, patient=who, svc=SVC, posted=D(2026, 3, 25), status="Rejected"),
        pay(lk, f"PAPER-{N}", 200, cpt="96574", patient=who, svc=SVC, posted=PAID, payer=BCP, status="Rejected"),
        adj(lk, "CO-45", 150, cpt="96574", patient=who, svc=SVC, posted=PAID, contractual=True, payer=BCP, status="Rejected"),
        pay(lk, f"PAPER-{N}", 0, cpt="J7345", patient=who, svc=SVC, posted=PAID, payer=BCP, status="Rejected"),
    ] + activity(SAID, N + 50), [F.ar_row(claim=F.claim_id(N), link=lk, status="Rejected", current=400, aging=SAID, svc=SVC, patient=who, cpt="J7345")])
    run(s, lg, APRIL)
    assert item(s)["work_state"] == "work_now"
    _later(s, lg, tmp_path, N)
    other = dict(link=F.link_no(999), status="Rejected", current=10, patient=_name(999), cpt="99213")
    load(s, lg, tmp_path, activity(D(2026, 6, 7), 890), [F.ar_row(claim=F.claim_id(999), aging=D(2026, 6, 7), svc=D(2025, 11, 3), **other)])
    run(s, lg, JUNE)
    assert item(s)["work_state"] == "work_now"                  # (a report on the visits of 2025 says nothing of a visit of 2026)
    load(s, lg, tmp_path, activity(D(2026, 6, 8), 895), [F.ar_row(claim=F.claim_id(998), aging=D(2026, 6, 8), svc=D(2026, 5, 4), **other)])
    det = run(s, lg, JUNE)
    assert item(s) is None and det.ema_counts["left_emas_ar"] == 1 and "left_emas_ar" in det.retired.values() and kept_lines(s) == 0
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_is_gone_only_from_a_newer_report_of_each_of_its_years(tmp_path, kind, monkeypatch):
    """What counts as leaving EMA's A/R, for a claim of December 31 and January 1 that Production called Rejected on April 20."""
    from remitwatch import ema_checks as ec
    s, lg = _world(tmp_path, kind, monkeypatch)
    other = dict(status="Rejected", current=10, patient=_name(999), cpt="99213")

    def report(n: int, on, svc) -> None:
        load(s, lg, tmp_path, activity(on, n), [F.ar_row(claim=F.claim_id(n), link=F.link_no(n), aging=on, svc=svc, **other)])
    claim = {"sources": {"production"}, "lines": {("99213", "2025-12-31"): 1, ("99213", "2026-01-01"): 1}}
    gone = lambda **kw: ec._left_ar(s.conn, dict(claim, **kw), "2026-04-20")        # noqa: E731
    assert gone() is None                                                           # (no A/R report on file)
    report(990, D(2026, 6, 7), D(2025, 11, 3))
    assert gone() is None                                                           # (none of 2026)
    report(991, D(2026, 4, 20), D(2026, 4, 3))
    assert gone() is None                                                           # (that one is as old as EMA's word)
    report(992, D(2026, 6, 8), D(2026, 5, 4))
    assert gone() == "2026-06-07"
    assert gone(sources={"production", "ar"}) is None                               # (a report of today still holds it)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_another_rule_took_off_is_not_put_back_by_an_old_word(tmp_path, kind, monkeypatch):
    """The weekly exports' pass finds the visit paid under another bill, and lets the item go by that name."""
    from remitwatch.detect import Detector
    s, lg = listed(tmp_path, kind, monkeypatch)
    real, fid = Detector.run_ema_report_claims, item(s)["finding_id"]
    monkeypatch.setattr(Detector, "run_ema_report_claims", lambda self, *a, **k: (self._retire(fid, "export_paid_under_another_bill"),
                                                                                  real(self, *a, **k))[1])
    det = run(s, lg, JUNE)
    assert item(s) is None and det.retired[fid] == "export_paid_under_another_bill" and kept_lines(s) == 0
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_self_checks_note_goes_from_a_claim_nobody_answered_that_was_sent_again(tmp_path, kind, monkeypatch):
    """The claim is on the list as never answered since its send of May, with the self-check's note of an earlier release. Sent once more in
    June, it waits, and the note is gone: the run itself says why it is there."""
    s, lg = listed(tmp_path, kind, monkeypatch)
    remittances(s, "2026-06-05")
    sent_again(s, tmp_path, "20260421")
    run(s, lg, JUNE)
    fid = item(s)["finding_id"]
    assert item(s)["signal"] == "NO_ANSWER"
    s.conn.execute("UPDATE findings SET hint = ? WHERE finding_id = ?", (selfcheck.KEPT_HINT, fid))
    s.conn.commit()
    sent_again(s, tmp_path, "20260609")
    run(s, lg, "2026-06-11")
    f = item(s)
    assert (f["finding_id"], f["work_state"]) == (fid, "waiting") and selfcheck.KEPT_LEAD not in (f["hint"] or ""), (f["work_state"], f["hint"])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_persons_work_on_such_a_claim_stays(tmp_path, kind, monkeypatch):
    s, lg = listed(tmp_path, kind, monkeypatch)
    actions.apply_status(s.conn, item(s)["finding_id"], "in_progress", "asked the clearinghouse", actor="Biller One", at="2026-04-26T15:00:00+00:00")
    s.conn.commit()
    run(s, lg, JUNE)
    f = item(s)
    assert (f["status"], f["notes"], f["signal"]) == ("in_progress", "asked the clearinghouse", "REJECTED_PRE_PAYER"), (f["status"], f["notes"])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_self_checks_note_goes_once_the_run_lists_the_item_for_a_reason(tmp_path, kind, monkeypatch):
    """What an earlier release had put back with "nothing explains why": the claim that waits for its new send's answer, too."""
    s, lg = listed(tmp_path, kind, monkeypatch)
    for day, again in ((JUNE, False), ("2026-06-11", True)):
        s.conn.execute("UPDATE findings SET hint = ? WHERE finding_id = ?", (selfcheck.KEPT_HINT, item(s)["finding_id"]))
        s.conn.commit()
        if again:
            remittances(s, "2026-06-05")
            sent_again(s, tmp_path, "20260609")
        run(s, lg, day)
        f = item(s)
        assert selfcheck.KEPT_LEAD not in (f["hint"] or ""), (day, f["work_state"], f["hint"])
        assert f["work_state"] == ("waiting" if again else "work_now")
    lg.close()
    s.close()
