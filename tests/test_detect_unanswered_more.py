"""
Claims no payer answered that detection's never-answered checks left on no list (the money-gaps catalog, never answered:
NA7, NA9, NA4), each on the server's file store and on the compact in-memory image the serverless site builds.

  NA7  A claim whose newest EMA status is Rejected, or one that never left EMA, is listed by the rejected check (C3f) and
       the not-sent check (C3b) only while that status is at most 14 days old. Production's check (G8) skipped those
       classes at any age, so once the status was older the claim was on no list. It is now listed as never answered, with
       what EMA last called it and when, dated by the first-filing limit (it never reached the payer, as far as EMA shows).

  NA9  A claim EMA's postings answer on some lines and leave another with nothing at all. Production's check skipped any
       claim with one answered line, and the one answered rule (detect._answered_rule) read any answer on the claim's own
       EMA claim as answering all of it, for Production's, the 837s' and the weekly exports' claims alike: the line left
       open was on no list, and a person's work on the item was dropped with it. The claim now stays listed as never
       answered for the lines left open (ema_checks.answered_in_part), under the same id, saying what was answered and
       when. A claim no list held waits 60 days after the payer's newest answer (the wait of the check for a line left
       unpaid, E2; NEW-5: it ran from the first answer, and the words named that old one). The
       guards: a line written down to $0, given a reason, a $0 row under the check that paid the visit, paid later, paid
       in part by the patient, or a code payers fold into the visit; and a claim with a line paid above its charge.

  NA4  Production's check (G8) lists no claim due after a Production report more than 14 days old, and nothing for a payer group
       with no EMA posting in the 30 days before Production's date. It skipped those claims and counted them nowhere. Each is
       now counted unseen (production_stale, payer_quiet) with its dollars, never listed; a claim listed before stays
       listed. Whether 'unseen, shown in dollars' counts as held for the 95% figure is the owner's question.

Every patient, claim, EMA claim number, check, date and amount here is invented (tests/ema_fixtures.py, the builders of
tests/test_ema_wiring.py and tests/test_837_sends.py).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec, ema_ledger as el, ema_reports as er  # noqa: E402
from remitwatch.detect import UNSEEN_KEY, Detector, _fid  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.limits import confirm_filing  # noqa: E402
from tests.test_ema_wiring import adj, charge, load, pay, remit  # noqa: E402

KINDS = ["file", "compact"]
D = dt.date
BCP = F.PAYERS["bcbs"]              # Blue Cross as EMA names it (payer group Anthem / BCBS)
BCBS = "Anthem / BCBS"
TODAY = "2026-06-10"


def _world(tmp_path, kind, monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", ("ab" * 32,))
    s.conn.commit()
    return s, el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))


def _name(n: int) -> str:
    """An invented patient for claim n (each claim its own patient)."""
    return f"Naworld, Pat{chr(65 + n % 26)}{chr(65 + n // 26 % 26)}"


def activity(day: dt.date, base: int, payer: str = BCP, lag: int = 30) -> list[dict]:
    """Another patient's visit (EMA claim `base`) charged `lag` days before `day` and paid by `payer` on `day`: the payer's
    answers in EMA reach that day, and Production's file runs from that charge to it."""
    lk = F.link_no(base)
    svc = day - dt.timedelta(days=lag)
    return [charge(lk, cpt="99212", amount=100, patient=_name(base), svc=svc, posted=svc, payer=payer, primary=payer),
            pay(lk, f"PAPER-{base}", 70, cpt="99212", patient=_name(base), svc=svc, posted=day, payer=payer, primary=payer),
            adj(lk, "CO-45", 30, cpt="99212", patient=_name(base), svc=svc, posted=day, contractual=True, payer=payer, primary=payer)]


def run(s, lg, today: str = TODAY) -> Detector:
    det = Detector(s, run_id=f"r{today}", today=today)
    det.run()
    assert det.ema_errors == [], det.ema_errors
    return det


def chases(s) -> dict:
    """The open chases (never answered, rejected, not sent), by claim id, else by EMA claim number."""
    s.conn.row_factory = None
    cols = [r[1] for r in s.conn.execute("PRAGMA table_info(findings)")]
    rows = [dict(zip(cols, r)) for r in s.conn.execute(
        "SELECT * FROM findings WHERE signal IN ('NO_ANSWER','REJECTED_PRE_PAYER','NOT_SENT') AND COALESCE(stale,0)=0")]
    return {(r["patient_control_number"] or f"link:{r['ema_link']}"): r for r in rows}


def unseen(s) -> dict:
    row = s.conn.execute("SELECT value FROM meta WHERE key=?", (UNSEEN_KEY,)).fetchone()
    return json.loads(row[0]) if row else {}


# ---------------------------------------------------------------------------------------- NA7: an old Rejected status
def _rejected_world(s, lg, tmp_path, *, n: int, svc: dt.date, status: str = "Rejected", ar_status: str | None = None,
                    ar_day: dt.date = D(2026, 6, 1), seen: dt.date = D(2026, 4, 20)):
    """EMA claim n: a 99213 of `svc` at $150 to Blue Cross, charged two days later with the status `status`, in a Production
    file whose postings end on `seen` (April 20). June's Production (May 15 to June 5) holds only other claims, so the
    claim's newest status is the one of `seen`: 51 days old on June 10. With `ar_status`, an A/R of `ar_day` lists the claim
    with that status."""
    lk = F.link_no(n)
    april = [charge(lk, cpt="99213", amount=150, patient=_name(n), svc=svc, posted=svc + dt.timedelta(days=2), status=status)]
    april += activity(seen, n + 50)
    load(s, lg, tmp_path, april)
    ar = ([F.ar_row(claim=F.claim_id(n), link=lk, status=ar_status, current=150, aging=ar_day, svc=svc, patient=_name(n))]
          if ar_status else None)
    load(s, lg, tmp_path, activity(D(2026, 6, 5), n + 60, lag=10) + activity(D(2026, 5, 20), n + 70, lag=5), ar)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status,word", [("Rejected", "Rejected"), ("Batched for Printing", "Batched for Printing")])
def test_NA7_an_old_rejected_or_unsent_status_is_listed_as_never_answered(tmp_path, kind, monkeypatch, status, word):
    """EMA claim 312: Blue Cross's 99213 of April 6 ($150), charged April 8, which EMA called Rejected (or left in its print
    batch) in April's Production. No report since shows the claim, no 835 answers it and nothing is posted on it. On June
    10 the status is 51 days old: the rejected and not-sent checks list a status only while it is 14 days old or less, and
    Production's check skipped those classes at any age, so the claim was on no list. It is listed as never answered, with
    what EMA last called it and when, and dated by the first-filing limit: as far as EMA shows it never reached the payer,
    so the payer's appeal window does not run past that limit. The drawer's step says to fix it, or to release it from the
    batch, and to send it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rejected_world(s, lg, tmp_path, n=312, svc=D(2026, 4, 6), status=status)
    run(s, lg)
    got = chases(s)
    key = f"link:{F.link_no(312)}"
    assert key in got, f"no list holds EMA claim 312 (an old {status} status): {sorted(got)}"
    f = got[key]
    assert f["signal"] == "NO_ANSWER" and f["work_state"] == "work_now", (f["signal"], f["work_state"], f["state_rule"])
    assert f["finding_id"] == _fid("EMA_OPEN_CLAIM", key)
    ev = json.loads(f["evidence"])
    assert ev["ema_status"] == word and ev["status_as_of"] == "2026-04-20" and ev["never_reached"] is True, ev
    file_by, _limit = ec._filing(BCBS, "commercial", "2026-04-06", BCP)
    assert f["appeal_deadline"] == file_by, (f["appeal_deadline"], file_by)
    assert f"EMA last called this claim {word} on 2026-04-20" in (f["hint"] or ""), f["hint"]
    assert f["expected_cents"] is None or f["expected_cents"] <= 15000
    from remitwatch import story
    s.conn.row_factory = None
    nxt = story.explain(s.conn, f["finding_id"], today=TODAY)["next_step"]
    # (the hand read of 24 Dec 2026: the payer never got it, so nobody asks whether it is on file: remitwatch/unanswered.py)
    # (what to do ends in 20 words at a colon, whoever the payer is: tests/test_headlines.py)
    does = (f"Release it from EMA's print batch and send it to {BCBS} as a first claim: " if word == "Batched for Printing" else
            f"Open the clearinghouse's rejection of this claim in EMA, fix what it names, and send it again: it was rejected before it reached {BCBS}")
    assert nxt["action"].startswith(does), nxt["action"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status,signal", [("Rejected", "REJECTED_PRE_PAYER"), ("Batched for Printing", "NOT_SENT")])
def test_NA7_control_a_fresh_status_stays_with_its_own_check_and_is_listed_once(tmp_path, kind, monkeypatch, status, signal):
    """Control: the same claim, and an A/R of June 1 that still calls it Rejected (or in the print batch). The status is 9
    days old: the rejected check (or the not-sent check) lists it, once, and Production's check leaves it to that check."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rejected_world(s, lg, tmp_path, n=313, svc=D(2026, 4, 6), status=status, ar_status=status)
    run(s, lg)
    mine = [r for r in chases(s).values() if r["ema_link"] == F.link_no(313) or r["patient_control_number"] == F.claim_id(313)]
    assert [(r["signal"], r["work_state"]) for r in mine] == [(signal, "work_now")], [(r["signal"], r["work_state"]) for r in mine]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA7_an_old_rejected_status_past_the_filing_limit_is_listed_as_expired(tmp_path, kind, monkeypatch):
    """EMA claim 314: Blue Cross's 99213 of March 2, which EMA called Rejected on April 20 (charged March 4). Its first-filing
    limit (90 days, confirmed here: tests/limits.py) passed before June 10. It never reached the payer as far as EMA shows, so nothing runs past that limit: the item
    is on record, dated by the limit and past it (lost to the deadline, on the scoreboard), never on Work now and never on no
    list at all."""
    confirm_filing(monkeypatch, "Anthem / BCBS")
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rejected_world(s, lg, tmp_path, n=314, svc=D(2026, 3, 2))
    run(s, lg)
    file_by, _limit = ec._filing(BCBS, "commercial", "2026-03-02", BCP)
    assert file_by < TODAY, file_by
    f = chases(s).get(f"link:{F.link_no(314)}")
    assert f is not None and f["signal"] == "NO_ANSWER", sorted(chases(s))
    assert f["appeal_deadline"] == file_by and f["work_state"] == "expired", (f["appeal_deadline"], f["work_state"], f["state_rule"])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA7_an_old_rejected_claim_sent_again_and_paid_is_on_no_list(tmp_path, kind, monkeypatch):
    """Guard: claim 315 was called Rejected on April 20, sent again, and Blue Cross paid it: EMA posted the payment on May 28.
    The claim is answered: no item."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = F.link_no(315)
    svc = D(2026, 4, 6)
    _rejected_world(s, lg, tmp_path, n=315, svc=svc)
    load(s, lg, tmp_path, [pay(lk, "PAPER-315", 80, patient=_name(315), svc=svc, posted=D(2026, 5, 28)),
                           adj(lk, "CO-45", 70, patient=_name(315), svc=svc, posted=D(2026, 5, 28), contractual=True)]
         + activity(D(2026, 6, 6), 380))
    run(s, lg)
    assert not [r for r in chases(s).values() if r["ema_link"] == lk], sorted(chases(s))
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA7_the_rejected_item_becomes_the_never_answered_item_and_keeps_the_persons_work(tmp_path, kind, monkeypatch):
    """EMA claim 316, called Rejected on April 20. On April 25 the rejected check lists it (the status is 5 days old) and a
    biller marks it Started. On June 10 the status is 51 days old: Production's check lists it under the same id (the work
    follows the claim between the checks), the person's Started stays, and the step names what EMA last called it."""
    from remitwatch import actions
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = F.link_no(316)
    svc = D(2026, 4, 6)
    load(s, lg, tmp_path, [charge(lk, cpt="99213", amount=150, patient=_name(316), svc=svc, posted=D(2026, 4, 8), status="Rejected")]
         + activity(D(2026, 4, 20), 366))
    run(s, lg, "2026-04-25")
    first = chases(s).get(f"link:{lk}")
    assert first is not None and first["signal"] == "REJECTED_PRE_PAYER", sorted(chases(s))
    assert actions.apply_status(s.conn, first["finding_id"], "in_progress", "Reading the rejection", actor="Biller One")
    s.conn.commit()
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 376) + activity(D(2026, 5, 20), 386))
    run(s, lg)
    now = chases(s).get(f"link:{lk}")
    assert now is not None and now["finding_id"] == first["finding_id"], sorted(chases(s))
    assert now["signal"] == "NO_ANSWER" and now["status"] == "in_progress", (now["signal"], now["status"])
    assert json.loads(now["evidence"])["ema_status"] == "Rejected"
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA7_an_old_rejected_status_never_waits_for_the_payers_usual_answer_time(tmp_path, kind, monkeypatch):
    """EMA claim 317: Blue Cross's 99213 of May 6, charged May 8 and called Rejected in the Production of May 10. On June 10
    that status is 31 days old, so the rejected check no longer lists it, while a claim the payer has waits 45 days from
    its charge (June 22) before Production's check calls it unanswered. A claim that never reached the payer has no answer
    to wait for: it is listed now, never left on no list until June 22."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rejected_world(s, lg, tmp_path, n=317, svc=D(2026, 5, 6), seen=D(2026, 5, 10))
    run(s, lg)
    f = chases(s).get(f"link:{F.link_no(317)}")
    assert f is not None and (f["signal"], f["work_state"]) == ("NO_ANSWER", "work_now"), sorted(chases(s))
    ev = json.loads(f["evidence"])
    assert ev["status_as_of"] == "2026-05-10" and ev["answer_due"] == "2026-05-25", ev
    lg.close()
    s.close()


# ---------------------------------------------------------------------------------------- NA9: a claim answered in part
SVC9 = D(2026, 3, 2)


def _partial_world(s, lg, tmp_path, *, n: int, paid: float | None = 80, co45: float = 70, other: str = "17000",
                   other_amount: float = 120, extra=(), end: dt.date = D(2026, 6, 5), on: dt.date = D(2026, 4, 1),
                   status: str = "Resolved/Paid"):
    """EMA claim n: Blue Cross's visit of March 2, a 99213 at $150 and `other` at $other_amount, charged March 4. On `on`
    (April 1) EMA posted Blue Cross's paper check: `paid` on the 99213 (none when None) and its CO-45 write-down (`co45`,
    none when 0). `extra` adds postings (made by the test). Nothing else is posted on the claim, and every row of it shows
    the claim's status `status` (by default Resolved/Paid: EMA closed the claim once the check was posted). Production's
    postings run to `end`."""
    lk = F.link_no(n)
    rows = [charge(lk, cpt="99213", amount=150, patient=_name(n), svc=SVC9, posted=D(2026, 3, 4), status=status),
            charge(lk, cpt=other, amount=other_amount, patient=_name(n), svc=SVC9, posted=D(2026, 3, 4), status=status)]
    if paid is not None:
        rows.append(pay(lk, f"PAPER-{n}", paid, cpt="99213", patient=_name(n), svc=SVC9, posted=on, status=status))
    if co45:
        rows.append(adj(lk, "CO-45", co45, cpt="99213", patient=_name(n), svc=SVC9, posted=on, contractual=True, status=status))
    rows += list(extra)
    rows += activity(end, n + 50) + activity(end - dt.timedelta(days=16), n + 60)
    load(s, lg, tmp_path, rows)
    return lk


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_a_claim_paid_on_one_line_lists_the_line_left_unanswered(tmp_path, kind, monkeypatch):
    """EMA claim 320: Blue Cross's visit of March 2, a 99213 ($150) and a 17000 ($120), charged March 4. On April 1 EMA
    posted a paper check: $80 and the CO-45 write-down on the 99213, and closed the claim (Resolved/Paid). Nothing at all
    is posted on the 17000, and no 835 is on file for the claim. Production's check skipped any claim with one answered
    line, EMA's answer on its own claim retired it, and the check for a line left unpaid after the payer answered (E2)
    reads only lines EMA still shows pending or denied, so the 17000's $120 was on no list. It is listed as never answered
    for the 17000 alone (the item keeps the claim's id), and the hint and the drawer's step say what was answered and when,
    and to read that answer first."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=320)
    run(s, lg)
    key = f"link:{lk}"
    got = chases(s)
    assert key in got, f"no list holds the 17000 of EMA claim 320 (its 99213 paid, the 17000 never answered): {sorted(got)}"
    f = got[key]
    assert f["signal"] == "NO_ANSWER" and f["work_state"] == "work_now", (f["signal"], f["work_state"], f["state_rule"])
    assert f["finding_id"] == _fid("EMA_OPEN_CLAIM", key)
    ev = json.loads(f["evidence"])
    assert ev["codes"] == ["17000"] and [ln[0] for ln in ev["lines"]] == ["17000"], ev
    assert ev["answered_in_part"]["codes"] == ["99213"] and ev["answered_in_part"]["on"] == "2026-04-01", ev
    assert f["procedure_code"] == "17000" and f["charge_cents"] == 12000, (f["procedure_code"], f["charge_cents"])
    assert f["expected_cents"] is None or f["expected_cents"] <= 12000
    assert f"{BCBS} answered 99213 on 2026-04-01" in (f["hint"] or ""), f["hint"]
    from remitwatch import story
    s.conn.row_factory = None
    nxt = story.explain(s.conn, f["finding_id"], today=TODAY)["next_step"]
    assert nxt["action"].startswith(f"{BCBS} answered 99213 on Apr 1, 2026"), nxt["action"]
    assert any("EOB" in x for x in nxt["steps"]), nxt["steps"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_b_the_persons_work_stays_on_the_claim_once_one_line_is_paid(tmp_path, kind, monkeypatch):
    """EMA claim 321, the same visit, Payment Pending. On May 10 nothing is posted on it: Production's check lists it as never
    answered and a biller marks it Started. On May 20 EMA posts Blue Cross's check for the 99213 only. On June 10 that
    answer is 21 days old (a claim no list held would wait 60 days for EMA to post the rest), but this one was listed: the
    item stays, under the same id, with the person's Started, for the 17000 alone (before, it was retired as answered and
    its open line left every list)."""
    from remitwatch import actions
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=321, paid=None, co45=0, end=D(2026, 5, 5), status="Payment Pending")
    run(s, lg, "2026-05-10")
    first = chases(s).get(f"link:{lk}")
    assert first is not None and first["signal"] == "NO_ANSWER", sorted(chases(s))
    assert sorted(json.loads(first["evidence"])["codes"]) == ["17000", "99213"]
    assert actions.apply_status(s.conn, first["finding_id"], "in_progress", "Calling the payer", actor="Biller One")
    s.conn.commit()
    on = D(2026, 5, 20)
    load(s, lg, tmp_path, [pay(lk, "PAPER-321", 80, cpt="99213", patient=_name(321), svc=SVC9, posted=on, status="Payment Pending"),
                           adj(lk, "CO-45", 70, cpt="99213", patient=_name(321), svc=SVC9, posted=on, contractual=True,
                               status="Payment Pending")]
         + activity(D(2026, 6, 5), 381, lag=10) + activity(D(2026, 5, 22), 391, lag=5))
    run(s, lg)
    now = chases(s).get(f"link:{lk}")
    assert now is not None and now["finding_id"] == first["finding_id"], sorted(chases(s))
    assert (now["signal"], now["status"], now["work_state"]) == ("NO_ANSWER", "in_progress", "work_now"), (
        now["signal"], now["status"], now["work_state"])
    assert json.loads(now["evidence"])["codes"] == ["17000"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_d_one_line_denied_in_ema_the_other_never_answered(tmp_path, kind, monkeypatch):
    """EMA claim 322: Blue Cross denied the 99213 (EMA posted $0 under the check, CO-197, and wrote the $150 off); nothing is
    posted on the 17000. The denial is the 99213's own work; the 17000 is listed as never answered, alone."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = F.link_no(322)
    on = D(2026, 4, 1)
    _partial_world(s, lg, tmp_path, n=322, paid=0, co45=0,
                   extra=[adj(lk, "CO-197", 150, cpt="99213", patient=_name(322), svc=SVC9, posted=on)])
    run(s, lg)
    f = chases(s).get(f"link:{lk}")
    assert f is not None and f["signal"] == "NO_ANSWER", sorted(chases(s))
    assert json.loads(f["evidence"])["codes"] == ["17000"], f["evidence"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["written_down", "co97_own_row", "co97_under_the_check", "bare_zero_under_the_check", "paid_later",
                                  "patient_paid"])
def test_NA9_guard_the_other_line_answered_or_settled_is_no_item(tmp_path, kind, monkeypatch, case):
    """Guards, EMA claim 323 with its 99213 paid on April 1: the 17000 is not left unanswered when its balance was written
    down to $0 (a CO-45 of $120), when the payer's CO-97 is posted on it (a row of its own, or a $0 row under the check),
    when a $0 row is posted on it under the check that paid the 99213 (the payer answered the claim on that check and paid
    nothing on the line), when a later check paid it, or when the patient paid $20 of it (a payment EMA joins to the line:
    the payer's answer may have put it on the patient): no never-answered item."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = F.link_no(323)
    on, kw = D(2026, 4, 1), {"cpt": "17000", "patient": _name(323), "svc": SVC9}
    extra = {"written_down": [adj(lk, "CO-45", 120, posted=on, contractual=True, **kw)],
             "co97_own_row": [adj(lk, "CO-97", 0, posted=on, **kw)],
             "co97_under_the_check": [pay(lk, "PAPER-323", 0, posted=on, reason="CO-97", **kw)],
             "bare_zero_under_the_check": [pay(lk, "PAPER-323", 0, posted=on, **kw)],
             "paid_later": [pay(lk, "PAPER-923", 60, posted=D(2026, 5, 1), **kw),
                            adj(lk, "CO-45", 60, posted=D(2026, 5, 1), contractual=True, **kw)],
             "patient_paid": [F.production_row(link=None, pat_paid=20, payer="Patient", posted=D(2026, 3, 4), **kw)]}[case]
    _partial_world(s, lg, tmp_path, n=323, extra=extra)
    # Production's check itself makes nothing of it (the one answered rule after it would also take the line as answered)
    assert not [p for p in ec.unanswered_claims(s.conn, today=TODAY) if p.get("ema_link") == lk]
    run(s, lg)
    assert not [r for r in chases(s).values() if r["ema_link"] == lk], {k: (r["signal"], r["evidence"]) for k, r in chases(s).items()}
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paid", [280, 250])
def test_NA9_guard_a_whole_payment_posted_on_one_line_lists_no_line_as_never_answered(tmp_path, kind, monkeypatch, paid):
    """Guard (NA9a of the catalog): EMA posted Blue Cross's whole check on the 99213 ($280: the claim is $10 in credit; or
    $250: the 99213 is $100 over its charge while the 17000 shows $120 open). The payment most likely covers the 17000 too:
    no line is listed as never answered (a credit is the credit check's work)."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=324, paid=paid, co45=0)
    run(s, lg)
    assert not [r for r in chases(s).values() if r["ema_link"] == lk], sorted(chases(s))
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_guard_a_line_billed_to_the_patient_alone_is_never_the_payers_to_answer(tmp_path, kind, monkeypatch):
    """Guard: the visit's 17110 ($120) is one EMA charged to the patient alone (insurance charges $0: a cosmetic service),
    still unpaid. Blue Cross paid the 99213 and never saw the 17110: it was listed as "no answer from Blue Cross for the
    rest", a call about a service no claim to the payer names. Billed to insurance, the same line is listed."""
    for n, ins, listed in ((362, 0, False), (363, 120, True)):
        s, lg = _world(tmp_path / str(n), kind, monkeypatch)
        lk = F.link_no(n)
        rows = [charge(lk, cpt="99213", amount=150, patient=_name(n), svc=SVC9, posted=D(2026, 3, 4), status="Resolved/Paid"),
                charge(lk, cpt="17110", amount=120, patient=_name(n), svc=SVC9, posted=D(2026, 3, 4), status="Resolved/Paid", ins_charges=ins),
                pay(lk, f"PAPER-{n}", 80, cpt="99213", patient=_name(n), svc=SVC9, posted=D(2026, 4, 1), status="Resolved/Paid"),
                adj(lk, "CO-45", 70, cpt="99213", patient=_name(n), svc=SVC9, posted=D(2026, 4, 1), contractual=True, status="Resolved/Paid")]
        load(s, lg, tmp_path / str(n), rows + activity(D(2026, 6, 5), n + 50) + activity(D(2026, 5, 20), n + 60))
        run(s, lg)
        got = [f for f in chases(s).values() if f["ema_link"] == lk]
        assert [f["procedure_code"] for f in got] == (["17110"] if listed else []), (n, [(f["signal"], f["title"]) for f in got])
        lg.close()
        s.close()


def _never_pays_17000(s, decision: str | None) -> str:
    """25 of Blue Cross's own denials of a 17000 (CO-50, $0) on file, each another patient's: it pays the code on none of
    them. `decision`: what the owner chose for that payer and code on the policy page, or None. Returns the pattern's key."""
    from remitwatch import rarely_paid as rp
    for i in range(25):
        remit(s, trace=F.check_no(700 + i), paid_on="2026-01-20",
              claims=[{"pcn": F.claim_id(700 + i), "last": "POLWORLD", "first": "PAT" + chr(65 + i), "member": f"MEMBER9{i:05d}",
                       "lines": [("2026-01-05", "17000", 120, 0, [("CO", "50", 120)])]}])
    key = rp.pattern_key(BCBS, "17000", "2026-03-02")
    if decision:
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (ec.POLICY_KEY, json.dumps(
            {key: {"decision": decision, "by": "Owner One", "at": "2026-05-01T00:00:00+00:00"}})))
        s.conn.commit()
    return key


def _policy_pattern(s, key: str) -> dict:
    return json.loads(s.conn.execute("SELECT value FROM meta WHERE key = 'ema:payer_policy'").fetchone()[0])["patterns"][key]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["Resolved/Paid", "Payment Pending"])
def test_NA9_guard_a_code_the_owner_accepted_as_the_payers_policy_is_no_item(tmp_path, kind, monkeypatch, status):
    """Guard: Blue Cross pays no 17000 (25 denials on file), and the owner accepted that on the policy page. The denials are
    set aside, and so is a 17000 it left unpaid on a claim EMA still shows open (E2). The never-answered item for the same
    line (EMA claims 364 and 365: the 99213 paid, nothing posted on the 17000) stood on Work now all the same: money the
    owner had decided on. It is on no list, and the owner's table counts the line with its dollars, once. While nobody has
    decided, the line is listed, as the denials are."""
    for n, decision in ((364, "accept"), (365, None)):
        s, lg = _world(tmp_path / str(n), kind, monkeypatch)
        key = _never_pays_17000(s, decision)
        lk = _partial_world(s, lg, tmp_path / str(n), n=n, status=status)
        run(s, lg)
        listed = [(f["signal"], f["procedure_code"]) for f in _items(s, lk).values() if f["work_state"] == "work_now" and not f["stale"]]
        assert listed == ([] if decision else [("NO_ANSWER" if status == "Resolved/Paid" else "EMA_DENIED", "17000")]), (n, listed)
        got = _policy_pattern(s, key)
        if decision:
            # the 25 denials (no rate on file to size them) and this line, once: 45% of its $120, as E2 sizes a line left unpaid
            assert (got["n"], got["decision"], got["cents"]) == (26, "accept", 5400), got
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_guard_a_code_the_owner_accepted_takes_only_its_own_line_off_the_claims_item(tmp_path, kind, monkeypatch):
    """EMA claim 368: Blue Cross paid the 99213 and left the 17000 ($120, a code the owner accepted as its policy) and the
    17110 ($130) with nothing. The claim stays listed for the 17110 alone, at the 17110's own charge."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    key = _never_pays_17000(s, "accept")
    lk = _partial_world(s, lg, tmp_path, n=368, extra=[charge(F.link_no(368), cpt="17110", amount=130, patient=_name(368), svc=SVC9,
                                                              posted=D(2026, 3, 4), status="Resolved/Paid")])
    run(s, lg)
    f = _items(s, lk)["NO_ANSWER"]
    assert (_codes(f), f["charge_cents"], f["work_state"]) == (["17110"], 13000, "work_now"), (f["title"], f["charge_cents"])
    assert "17000" not in f["title"] and "17000" not in f["hint"], (f["title"], f["hint"])
    assert (_policy_pattern(s, key)["n"], _policy_pattern(s, key)["cents"]) == (26, 5400)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_guard_an_item_listed_before_the_owner_accepted_the_policy_leaves_by_that_decision(tmp_path, kind, monkeypatch):
    """EMA claims 366 and 367, the same visit: on June 10 the 17000 Blue Cross left open is listed. The owner then accepts, on
    the policy page, that Blue Cross pays no 17000. The next run takes the item off the lists by a route the self-check
    knows (never "nothing explains why"). A biller had marked claim 367's item Started: it stays listed with their work."""
    from remitwatch import actions, selfcheck as sc
    for n, worked in ((366, False), (367, True)):
        s, lg = _world(tmp_path / str(n), kind, monkeypatch)
        key = _never_pays_17000(s, None)
        lk = _partial_world(s, lg, tmp_path / str(n), n=n)
        run(s, lg)
        first = _items(s, lk)["NO_ANSWER"]
        assert first["work_state"] == "work_now", first["state_rule"]
        if worked:
            assert actions.apply_status(s.conn, first["finding_id"], "in_progress", "Calling the payer", actor="Biller One", at=DECIDED_AT)
        assert ec.set_policy(s.conn, key, "accept", "Owner One")
        s.conn.commit()
        run(s, lg, "2026-06-11")
        now = _items(s, lk).get("NO_ANSWER")
        van = next(c for c in sc.meta_get(s.conn, sc.K_LAST)["checks"] if c["id"] == "vanished")
        assert van["n"] == 0, van
        if worked:
            assert (now["status"], now["work_state"], now["stale"]) == ("in_progress", "work_now", 0), now
        else:
            assert now is None or now["stale"], (now["work_state"], now["state_rule"])
            assert van["info"]["routes"].get("retired:payer_policy_open_lines") == 1, van["info"]
        lg.close()
        s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_guard_an_add_on_code_payers_fold_into_the_visit_is_no_item(tmp_path, kind, monkeypatch):
    """Guard: the visit's G2211 ($40) has nothing posted on it while the 99213 was paid: payers fold it into the visit or
    leave it off by policy, so it is not listed as never answered."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=325, other="G2211", other_amount=40)
    run(s, lg)
    assert not [r for r in chases(s).values() if r["ema_link"] == lk], sorted(chases(s))
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_a_claim_answered_in_part_weeks_ago_and_on_no_list_waits_for_the_rest_of_the_answer(tmp_path, kind, monkeypatch):
    """EMA claim 326: the same visit, its 99213 paid on May 20, the 17000 with nothing posted, the claim never listed. On June
    10 the answer is 21 days old: EMA may still post the rest of it (the wait the check for lines left unpaid, E2, keeps),
    so nothing is listed yet, and the claim is counted as waiting, never retired as answered."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=326, on=D(2026, 5, 20))
    det = run(s, lg)
    assert not [r for r in chases(s).values() if r["ema_link"] == lk], sorted(chases(s))
    assert det.ema_counts.get("unanswered_claims_in_part_waits") == 1, dict(det.ema_counts)
    assert not det.ema_counts.get("unanswered_claims_answered_in_ema"), dict(det.ema_counts)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_control_a_line_the_left_unpaid_check_lists_is_listed_once(tmp_path, kind, monkeypatch):
    """Control: EMA claim 327, the same visit still Payment Pending in EMA, its 99213 paid on April 1. The check for a line
    left unpaid after the payer answered (E2, EMA_DENIED) lists the 17000; the never-answered item for it waits under that
    item (listed once), never a second item on Work now."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=327, status="Payment Pending")
    run(s, lg)
    rows = [dict(zip(("signal", "work_state", "state_rule", "procedure_code"), r)) for r in s.conn.execute(
        "SELECT signal, work_state, state_rule, procedure_code FROM findings WHERE ema_link = ? AND COALESCE(stale,0)=0", (lk,))]
    now = [r for r in rows if r["work_state"] == "work_now"]
    assert [(r["signal"], r["procedure_code"]) for r in now] == [("EMA_DENIED", "17000")], rows
    assert [(r["signal"], r["state_rule"]) for r in rows if r["signal"] == "NO_ANSWER"] == [("NO_ANSWER", "listed_under")], rows
    lg.close()
    s.close()


def _send_91_two_lines(tmp_path, kind, monkeypatch, *, late: bool):
    """Claim 91 (only the 837s know it): Sample Bravo's visit of March 2, a 99214 at $200 and a 17000 at $120, sent to Blue
    Cross on March 20. EMA's claim 92 of the visit (the same day, codes and charges) was charged March 3; Blue Cross's paper
    check paid the 99214 ($110 and CO-45 $90) on March 25 and EMA closed the claim; nothing is posted on the 17000. Blue
    Cross's remittances for other patients reach May 1. late: a charge of another visit, posted May 25, carries Production
    to that day."""
    from tests.test_837_sends import send
    from tests.test_ema_wiring import denial_world
    from tests.test_fx_837 import clm837
    from tests.test_rv_a_content_bridge_patient import BC, _bc_volume
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk, paid_on, st = F.link_no(92), D(2026, 3, 25), "Resolved/Paid"
    rows = [charge(lk, cpt="99214", amount=200, patient=1, posted=D(2026, 3, 3), status=st),
            charge(lk, cpt="17000", amount=120, patient=1, posted=D(2026, 3, 3), status=st),
            pay(lk, "PAPER-92", 110, cpt="99214", patient=1, posted=paid_on, status=st),
            adj(lk, "CO-45", 90, cpt="99214", patient=1, posted=paid_on, contractual=True, status=st)]
    if late:
        rows.append(charge(F.link_no(98), cpt="99212", amount=90, patient=3, svc=D(2026, 5, 20), posted=D(2026, 5, 25),
                           status="Payment Pending"))
    denial_world(s, lg, tmp_path, rows)
    _bc_volume(s)
    send(s, tmp_path, [clm837(F.claim_id(91), [("99214", "200.00", "20260302"), ("17000", "120.00", "20260302")], payer=BC,
                              member="MEMBER000091", subscriber=("SAMPLE", "BRAVO", "19610714"))], "20260320")
    return s, lg


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_c_an_837_claim_answered_in_ema_on_one_line_keeps_the_line_left_unanswered(tmp_path, kind, monkeypatch):
    """Claim 91 (837 pass): EMA's postings answered it on its 99214 only (March 25). The one answered rule read any answer
    on the claim's own EMA claim as answering all of it, so the claim was retired (837_answered_in_ema) and its 17000 ($120)
    was on no list. On May 27 that answer is 63 days old: the claim is listed as never answered for the 17000 alone, its
    item saying what Blue Cross answered and when. Listed once: Production's check leaves EMA claim 92 to it."""
    s, lg = _send_91_two_lines(tmp_path, kind, monkeypatch, late=True)
    det = Detector(s, run_id="r1", today="2026-05-27")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    got = [r for r in chases(s).values() if r["patient_control_number"] == F.claim_id(91) or r["ema_link"] == F.link_no(92)]
    assert [(r["signal"], r["patient_control_number"]) for r in got] == [("NO_ANSWER", F.claim_id(91))], (
        [(r["signal"], r["patient_control_number"], r["evidence"]) for r in got], dict(det.ema_counts))
    ev = json.loads(got[0]["evidence"])
    assert ev["codes"] == ["17000"] and ev["answered_in_part"]["codes"] == ["99214"], ev
    assert ev["answered_in_part"]["on"] == "2026-03-25", ev
    assert "answered 99214 on 2026-03-25" in (got[0]["hint"] or ""), got[0]["hint"]
    assert not det.ema_counts.get("837_answered_in_ema"), dict(det.ema_counts)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_c_emas_status_beside_a_part_answer_never_says_that_nothing_is_posted_on_the_claim(tmp_path, kind, monkeypatch):
    """Claim 91 again: EMA calls its claim 92 Resolved/Paid, and Blue Cross's payment is posted on the 99214. The item said
    in one hint that Blue Cross answered the 99214 and, two sentences on, that "no payment, $0 answer or payer's reason is
    posted on it". Nothing is posted for the 17000 alone, and the hint names it."""
    s, lg = _send_91_two_lines(tmp_path, kind, monkeypatch, late=True)
    run(s, lg, today="2026-05-27")
    hint = chases(s)[F.claim_id(91)]["hint"] or ""
    assert "calls the claim Resolved/Paid" in hint, hint
    assert "posted on it" not in hint and "payer's reason is posted for 17000: check the payer's portal" in hint, hint
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_c_a_code_the_owner_accepted_as_the_payers_policy_is_no_item_in_the_837_pass(tmp_path, kind, monkeypatch):
    """Claim 91 again, and the owner accepted that Blue Cross pays no 17000: the 837 pass lists nothing for the line, and
    the owner's table counts it once (both the 837 pass and Production's check meet it)."""
    s, lg = _send_91_two_lines(tmp_path, kind, monkeypatch, late=True)
    key = _never_pays_17000(s, "accept")
    det = Detector(s, run_id="r1", today="2026-05-27")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    got = [r for r in chases(s).values() if r["patient_control_number"] == F.claim_id(91) or r["ema_link"] == F.link_no(92)]
    assert got == [], [(r["signal"], r["title"]) for r in got]
    assert (_policy_pattern(s, key)["n"], _policy_pattern(s, key)["cents"]) == (26, 5400)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_c_an_837_claim_answered_in_part_weeks_ago_waits_and_is_never_retired_as_answered(tmp_path, kind, monkeypatch):
    """Claim 91 on May 3: the answer on its 99214 is 39 days old, under the 60 days EMA may take to post the rest of it.
    Nothing is listed yet, and the claim is counted as waiting, not as answered."""
    s, lg = _send_91_two_lines(tmp_path, kind, monkeypatch, late=False)
    det = Detector(s, run_id="r1", today="2026-05-03")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    assert not [r for r in chases(s).values() if r["patient_control_number"] == F.claim_id(91)], sorted(chases(s))
    assert det.ema_counts.get("837_in_part_waits") == 1 and not det.ema_counts.get("837_answered_in_ema"), dict(det.ema_counts)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_c_a_claim_answered_in_part_is_no_sign_of_a_lost_batch_or_of_a_wrong_payer_id(tmp_path, kind, monkeypatch):
    """Claim 91 again: Blue Cross answered its 99214, so the claim reached Blue Cross. Its item, for the 17000, said to send
    the claim under another payer id (Sample Bravo's claim 90 of February 23 went unanswered under this one and was paid
    under the other), and the Data tab counted the claim among those of its send week no payer answered, the sign of a lost
    batch. Neither is so. Claim 93 of the same patient and send, which nothing answers, keeps both."""
    from remitwatch import insights
    from tests.test_837_sends import send
    from tests.test_fx_837 import clm837
    from tests.test_rv_a_content_bridge_patient import BC
    s, lg = _send_91_two_lines(tmp_path, kind, monkeypatch, late=True)
    me = {"member": "MEMBER000091", "subscriber": ("SAMPLE", "BRAVO", "19610714")}
    send(s, tmp_path, [clm837(F.claim_id(90), [("99213", "150.00", "20260223")], payer=BC, **me)], "20260225")
    send(s, tmp_path, [clm837(F.claim_id(93), [("99213", "150.00", "20260309")], payer=BC, **me)], "20260320")
    send(s, tmp_path, [clm837(F.claim_id(90, 2), [("99213", "150.00", "20260223")], payer=(BC[0], "BCT02"), **me)], "20260410")
    remit(s, trace=F.check_no(90), paid_on="2026-05-01", payer=BC[0],
          claims=[{"pcn": F.claim_id(90, 2), "last": "SAMPLE", "first": "BRAVO", "member": "MEMBER000091", "status": "1",
                   "lines": [("2026-02-23", "99213", 150, 80, [("CO", "45", 70)])]}])
    run(s, lg, today="2026-05-27")
    ev = {n: json.loads(chases(s)[F.claim_id(n)]["evidence"]) for n in (91, 93)}
    assert (ev[91]["codes"], ev[91]["answered_in_part"]["codes"]) == (["17000"], ["99214"]), ev[91]
    assert (ev[93].get("payer_id_twin") or {}).get("use") == "BCT02", ev[93]
    assert "payer_id_twin" not in ev[91], ev[91]["payer_id_twin"]
    weeks = {w["week"]: (w["unanswered"], w["sent"]) for w in insights.unanswered_weeks(s.conn)["weeks"]}
    assert weeks["2026-03-16"] == (1, 2), weeks
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_c_a_weekly_exports_claim_answered_in_ema_on_one_line_keeps_the_line_left_unanswered(tmp_path, kind, monkeypatch):
    """Claim 93, listed by EMA's weekly exports (submitted March 5): Sample Bravo's visit of March 2, a 99214 at $200 and a
    17000 at $120. The A/R pairs it with EMA claim 93, where Blue Cross's paper check paid the 99214 on March 25 and EMA
    closed the claim; nothing is posted on the 17000. The exports' path read that answer as answering all of the claim. On
    May 27 (the answer 63 days old) the claim is listed as never answered for the 17000 alone, saying what was answered."""
    from remitwatch.detect import Detector as Det
    from tests.test_ema_wiring import denial_world
    from tests.test_rv_a_content_bridge_patient import _bc_volume
    from tests.test_workable import ema
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk, on, st, who = F.link_no(93), D(2026, 3, 25), "Resolved/Paid", F.PATIENTS[1][0]
    rows = [charge(lk, cpt="99214", amount=200, patient=who, posted=D(2026, 3, 3), status=st),
            charge(lk, cpt="17000", amount=120, patient=who, posted=D(2026, 3, 3), status=st),
            pay(lk, "PAPER-93", 110, cpt="99214", patient=who, posted=on, status=st),
            adj(lk, "CO-45", 90, cpt="99214", patient=who, posted=on, contractual=True, status=st),
            charge(F.link_no(98), cpt="99212", amount=90, patient=3, svc=D(2026, 5, 20), posted=D(2026, 5, 25), status="Payment Pending")]
    ar = [F.ar_row(claim=F.claim_id(93), link=lk, status="Payment Pending", current=120, svc=D(2026, 3, 2), patient=who, cpt="17000",
                   aging=D(2026, 5, 20))]
    denial_world(s, lg, tmp_path, rows, ar_rows=ar)
    _bc_volume(s)
    bc = dict(payer=F.PAYERS["bcbs"], payer_id="BCT01", patient_id="EMA093", service_date="2026-03-02")
    ema(s.conn, F.claim_id(93), cpt="99214", bill_created="2026-03-03", charges_cents=20000, **bc)
    ema(s.conn, F.claim_id(93), cpt="17000", bill_created="2026-03-03", charges_cents=12000, **bc)
    ema(s.conn, F.claim_id(93), family="claim_status", claim_status="Submitted", claim_submission_date="2026-03-05", **bc)
    s.conn.commit()
    det = Det(s, run_id="r1", today="2026-05-27")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    got = [r for r in chases(s).values() if r["patient_control_number"] == F.claim_id(93) or r["ema_link"] == lk]
    assert [(r["signal"], r["patient_control_number"]) for r in got] == [("NO_ANSWER", F.claim_id(93))], (
        [(r["signal"], r["patient_control_number"]) for r in got], dict(det.ema_counts))
    ev = json.loads(got[0]["evidence"])
    assert ev["codes"] == ["17000"] and ev["answered_in_part"]["codes"] == ["99214"], ev
    assert "answered 99214 on 2026-03-25" in (got[0]["hint"] or ""), got[0]["hint"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NEW5_the_wait_and_the_words_follow_the_payers_newest_answer(tmp_path, kind, monkeypatch):
    """EMA claim 348: Blue Cross answered the 99213 with $0 and CO-16 (information missing) on March 20 and paid it on May 25.
    Nothing is posted on the 17000. On June 10 the payer's newest answer is 16 days old, so EMA may still post the rest of
    it: nothing is listed yet, and the claim is counted as waiting (before, the wait ran from the March answer: the 17000
    was listed that day and sent the biller to the old EOB). On July 28, 64 days after the May answer, the 17000 is listed,
    and the hint and the drawer's step name the answer of May 25 and its check."""
    from remitwatch import story
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = F.link_no(348)
    old = pay(lk, "PAPER-1348", 0, posted=D(2026, 3, 20), reason="CO-16", cpt="99213", patient=_name(348), svc=SVC9)
    _partial_world(s, lg, tmp_path, n=348, on=D(2026, 5, 25), extra=[old])
    det = run(s, lg)
    assert not [r for r in chases(s).values() if r["ema_link"] == lk], {k: r["hint"] for k, r in chases(s).items()}
    assert det.ema_counts.get("unanswered_claims_in_part_waits") == 1, dict(det.ema_counts)
    load(s, lg, tmp_path, activity(D(2026, 7, 24), 408, lag=10) + activity(D(2026, 6, 20), 418, lag=5))
    run(s, lg, "2026-07-28")
    f = chases(s).get(f"link:{lk}")
    assert f is not None and f["work_state"] == "work_now", sorted(chases(s))
    ev = json.loads(f["evidence"])
    assert (ev["codes"], ev["answered_in_part"]["on"], ev["answered_in_part"]["check_tail"]) == (["17000"], "2026-05-25", "R348"), ev
    assert f"{BCBS} answered 99213 on 2026-05-25 (check ending R348)" in f["hint"], f["hint"]
    s.conn.row_factory = None
    nxt = story.explain(s.conn, f["finding_id"], today="2026-07-28")["next_step"]
    assert nxt["action"].startswith(f"{BCBS} answered 99213 on May 25, 2026"), nxt["action"]
    assert "Mar 20, 2026" not in json.dumps(nxt) and "check ending R348" in json.dumps(nxt), nxt
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("first,second", [("bcbs", "commercial"), ("commercial", "bcbs")])
def test_NEW5_control_a_second_payers_later_payment_is_not_the_first_payers_answer(tmp_path, kind, monkeypatch, first, second):
    """Control, EMA claim 349: the first payer paid the 99213 on April 1 (and wrote $50 off) and left $20 to the patient's
    second payer, which paid it on May 25 under a CO-45 of its own. The 17000 is the first payer's to answer: its answer is
    70 days old on June 10, so the 17000 is listed, and its words name the answer of April 1 and its check, never the second
    payer's (EMA's summary keeps both payers' CO-45 on the line as one reason, whichever payer's name sorts last)."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk, one, two = F.link_no(349), F.PAYERS[first], F.PAYERS[second]
    kw = {"patient": _name(349), "svc": SVC9, "primary": one, "secondary": two}
    a, b = D(2026, 4, 1), D(2026, 5, 25)
    rows = [charge(lk, cpt="99213", amount=150, posted=D(2026, 3, 4), payer=one, **kw),
            charge(lk, cpt="17000", amount=120, posted=D(2026, 3, 4), payer=one, **kw),
            pay(lk, "PAPER-349", 80, posted=a, payer=one, **kw), adj(lk, "CO-45", 49, posted=a, contractual=True, payer=one, **kw),
            pay(lk, "PAPER-2349", 20, posted=b, payer=two, **kw), adj(lk, "CO-45", 1, posted=b, contractual=True, payer=two, **kw)]
    load(s, lg, tmp_path, rows + activity(D(2026, 6, 5), 399, payer=one) + activity(D(2026, 5, 20), 409, payer=one))
    assert s.conn.execute("SELECT balance FROM ema_lines WHERE link=? AND cpt='99213'", (lk,)).fetchone()[0] == 0
    run(s, lg)
    f = chases(s).get(f"link:{lk}")
    assert f is not None and f["work_state"] == "work_now", sorted(chases(s))
    ip = json.loads(f["evidence"])["answered_in_part"]
    assert (ip["on"], ip["check_tail"]) == ("2026-04-01", "R349"), ip
    assert "answered 99213 on 2026-04-01 (check ending R349)" in f["hint"], f["hint"]
    lg.close()
    s.close()


WHOLE = "with no write-down or patient share beside it"


@pytest.mark.parametrize("kind", KINDS)
def test_NEW4_a_payment_posted_with_no_write_down_may_cover_the_other_line_and_the_item_says_so(tmp_path, kind, monkeypatch):
    """EMA claim 350: EMA posted $130 of Blue Cross's paper check on the 99213 ($150) with no write-down and no patient
    share beside it, and left $20 of it open; nothing is posted on the 17000. A payer's payment comes with its write-down,
    so the $130 may be the whole check posted on one line, with the 17000's payment in it. The $120 is still open in EMA,
    so the item stays on the list (dropping it would hide money nobody can show was paid), and its hint and the drawer's
    first step say the check may have paid the 17000 too."""
    from remitwatch import story
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=350, paid=130, co45=0)
    run(s, lg)
    f = chases(s).get(f"link:{lk}")
    assert f is not None and f["work_state"] == "work_now", sorted(chases(s))
    assert json.loads(f["evidence"])["codes"] == ["17000"], f["evidence"]
    said = f"EMA shows the payment on 99213 {WHOLE}: the check may have paid 17000 too"
    assert said in f["hint"], f["hint"]
    s.conn.row_factory = None
    nxt = story.explain(s.conn, f["finding_id"], today=TODAY)["next_step"]
    assert said in json.dumps(nxt["steps"][0]), nxt["steps"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["written_down", "written_down_by_ema_kind", "patient_share", "paid_in_full"])
def test_NEW4_control_a_payment_posted_as_the_payer_split_it_says_nothing_of_the_kind(tmp_path, kind, monkeypatch, case):
    """Controls, EMA claim 351: the payment stands beside its write-down (CO-45, or an adjustment EMA files under a kind of
    its own, with no payer reason), or beside the patient's share (PR-2), or pays the 99213's whole charge: EMA's posting
    shows what the check paid that line for, so the 17000's item says nothing of the check covering it."""
    from remitwatch import story
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = F.link_no(351)
    row = {"cpt": "99213", "patient": _name(351), "svc": SVC9, "posted": D(2026, 4, 1)}
    share, kind_ = adj(lk, "PR-2", 0, **row), adj(lk, "Insurance write-off", 15, contractual=True, **row)
    kw = {"written_down": dict(paid=100, co45=20), "patient_share": dict(paid=130, co45=0, extra=[share]),
          "written_down_by_ema_kind": dict(paid=100, co45=0, extra=[kind_]),
          "paid_in_full": dict(paid=150, co45=0)}[case]
    _partial_world(s, lg, tmp_path, n=351, **kw)
    run(s, lg)
    f = chases(s).get(f"link:{lk}")
    assert f is not None and json.loads(f["evidence"])["codes"] == ["17000"], sorted(chases(s))
    s.conn.row_factory = None
    nxt = story.explain(s.conn, f["finding_id"], today=TODAY)["next_step"]
    assert WHOLE not in f["hint"] and WHOLE not in json.dumps(nxt), (f["hint"], nxt)
    lg.close()
    s.close()


# ------------------------------------------------------------------------------------- NA4: what Production's check skips
TC = F.PAYERS["commercial"]         # Testcare Health, a payer group of its own


def _quiet_world(s, lg, tmp_path, *, n: int, last_tc: dt.date = D(2026, 3, 15), end: dt.date = D(2026, 6, 5)):
    """EMA claim n: Testcare Health's 99213 of February 2 ($150), charged February 4, never answered. Testcare paid other
    patients' claims on January 15, February 15 and `last_tc` (March 15) and nothing since; Blue Cross's postings carry
    Production to `end` (June 5)."""
    lk = F.link_no(n)
    rows = [charge(lk, cpt="99213", amount=150, patient=_name(n), svc=D(2026, 2, 2), posted=D(2026, 2, 4), payer=TC, primary=TC,
                   status="Payment Pending")]
    for i, day in enumerate((D(2026, 1, 15), D(2026, 2, 15), last_tc)):
        rows += activity(day, n + 50 + i, payer=TC, lag=20)
    rows += activity(end, n + 60) + activity(end - dt.timedelta(days=16), n + 61)
    load(s, lg, tmp_path, rows)
    return lk


def _unseen_claim(s, key: str):
    return next((c for c in unseen(s).get("claims") or [] if c and c[0] == key), None)


@pytest.mark.parametrize("kind", KINDS)
def test_NA4_a_quiet_payers_claim_is_counted_unseen_with_its_dollars(tmp_path, kind, monkeypatch):
    """EMA claim 330: Testcare Health answered other claims every month to March 15, then nothing; its claim of February 2
    was never answered. Production is fresh (Blue Cross posts to June 5), but Testcare has posted nothing in the 30 days
    before it, so Production's check cannot tell an unanswered claim from answers EMA has not posted: it does not list the
    claim (the payer's postings may have stopped, and listing would fill Work now with claims that only need the feed
    fixed). Before, it skipped the claim and counted it nowhere. It is now counted unseen (payer_quiet) with its dollars,
    which the Data tab shows."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _quiet_world(s, lg, tmp_path, n=330)
    det = run(s, lg)
    key = f"link:{lk}"
    assert key not in chases(s), chases(s)[key]
    u = unseen(s)
    assert (u.get("by_reason") or {}).get("payer_quiet", {}).get("n") == 1, u.get("by_reason")
    assert u["by_reason"]["payer_quiet"]["cents"] == 15000, u["by_reason"]
    row = _unseen_claim(s, key)
    assert row is not None and row[2] == "payer_quiet", u.get("claims")
    assert det.ema_counts.get("unanswered_claims_unseen_payer_quiet") == 1, dict(det.ema_counts)
    assert [p["key_parts"] for p in ec.unanswered_claims(s.conn, today=TODAY) if p["key_parts"] == (key,)] == []
    from remitwatch import insights
    s.conn.row_factory = None
    words = {r["reason"]: r["words"] for r in insights.unseen_summary(s.conn)["reasons"]}
    assert words.get("payer_quiet") and words["payer_quiet"] != "payer_quiet", words
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("posted, charged, listed", [
    ((), D(2026, 2, 4), True),                                              # it never posted a thing: this is its only claim
    ((D(2025, 9, 15), D(2025, 12, 15), D(2026, 3, 15)), D(2026, 2, 4), True),       # ... a check every three months
    ((D(2025, 9, 15), D(2025, 12, 15), D(2026, 3, 15)), D(2026, 3, 9), False),      # ... and this claim has waited 88 days: not yet
    ((D(2026, 2, 20), D(2026, 3, 5)), D(2026, 2, 4), True),                 # two checks a fortnight apart make no habit
    ((D(2025, 2, 15), D(2025, 3, 15), D(2025, 4, 15)), D(2026, 2, 4), True),        # every month, but over a year ago
    ((D(2026, 1, 15), D(2026, 2, 15), D(2026, 3, 15)), D(2026, 2, 4), False)])      # one that posts every month and stopped: the feed, perhaps
def test_a_payer_that_seldom_posts_is_no_reason_to_leave_its_claim_on_no_list(tmp_path, kind, monkeypatch, posted, charged, listed):
    """EMA claim 334: a plan with a handful of patients posts nothing for months, so "nothing in the last 30 days" says nothing of its postings. Its
    claim was never answered and would have stood on no list for ever (2 Jan 2027: $293.16, 150 days). It is listed once it has waited 90 days."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = F.link_no(334)
    rows = [charge(lk, cpt="99213", amount=150, patient=_name(334), svc=charged - dt.timedelta(days=2), posted=charged, payer=TC, primary=TC,
                   status="Payment Pending")]
    for i, day in enumerate(posted):
        rows += activity(day, 384 + i, payer=TC, lag=20)
    load(s, lg, tmp_path, rows + activity(D(2026, 6, 5), 394) + activity(D(2026, 5, 20), 395))
    run(s, lg)
    f, left = chases(s).get(f"link:{lk}"), _unseen_claim(s, f"link:{lk}")
    if listed:
        assert f is not None and (f["signal"], f["work_state"]) == ("NO_ANSWER", "work_now") and left is None, (sorted(chases(s)), left)
    else:
        assert f is None and left is not None and left[2] == "payer_quiet", (f and f["state_basis"], left)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA4_control_the_same_claim_when_the_payer_posted_within_30_days_is_listed(tmp_path, kind, monkeypatch):
    """Control: Testcare's last posting is May 20, 16 days before Production's June 5: the claim is listed as never
    answered, and not counted unseen."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _quiet_world(s, lg, tmp_path, n=331, last_tc=D(2026, 5, 20))
    run(s, lg)
    f = chases(s).get(f"link:{lk}")
    assert f is not None and f["signal"] == "NO_ANSWER", sorted(chases(s))
    assert _unseen_claim(s, f"link:{lk}") is None
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA4_c_production_older_than_14_days_counts_its_never_answered_claims_unseen(tmp_path, kind, monkeypatch):
    """EMA claim 332: Blue Cross's 99213 of April 22, charged April 24, never answered, its answer due by June 8. The newest
    Production ends May 20 and today is June 10 (21 days later): EMA may have posted the answer since, so the check lists nothing of
    it, and the claim is counted unseen (production_stale) with its dollars. (A claim due before May 20 is work: the old report shows
    that nothing came: tests/test_an_old_report_still_proves_what_it_covers.py.)"""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = F.link_no(332)
    load(s, lg, tmp_path, [charge(lk, cpt="99213", amount=150, patient=_name(332), svc=D(2026, 4, 22), posted=D(2026, 4, 24),
                                  status="Payment Pending")] + activity(D(2026, 5, 20), 382) + activity(D(2026, 5, 5), 383))
    run(s, lg)
    assert f"link:{lk}" not in chases(s)
    # Production's check gives the claim, marked unseen, only to a caller that asks (the detection run)
    assert ec.unanswered_claims(s.conn, today=TODAY) == []
    assert [(p["key_parts"], p.get("unseen")) for p in ec.unanswered_claims(s.conn, today=TODAY, unseen=True)] == [
        ((f"link:{lk}",), "production_stale")]
    u = unseen(s)
    assert (u.get("by_reason") or {}).get("production_stale", {}).get("cents") == 15000, u.get("by_reason")
    row = _unseen_claim(s, f"link:{lk}")
    assert row is not None and row[2] == "production_stale", u.get("claims")
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA4_a_claim_listed_before_its_payer_went_quiet_stays_listed_and_is_not_counted_unseen(tmp_path, kind, monkeypatch):
    """EMA claim 333: on March 28 Testcare's claim of February 2 is listed as never answered (Testcare posted on March 15).
    By June 10 Testcare has posted nothing for weeks: the item stays listed, as it was (work is never taken off the list in
    silence), and the claim is not counted unseen as well."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _quiet_world(s, lg, tmp_path, n=333, end=D(2026, 3, 25))
    run(s, lg, "2026-03-28")
    first = chases(s).get(f"link:{lk}")
    assert first is not None and first["signal"] == "NO_ANSWER", sorted(chases(s))
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 393, lag=10) + activity(D(2026, 5, 20), 394, lag=5))
    run(s, lg)
    now = chases(s).get(f"link:{lk}")
    assert now is not None and now["finding_id"] == first["finding_id"] and now["work_state"] == "work_now", sorted(chases(s))
    assert _unseen_claim(s, f"link:{lk}") is None, unseen(s).get("claims")
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["Rejected", "Batched for Printing"])
def test_NEW2_an_old_rejected_or_unsent_claim_is_listed_whatever_its_payers_postings(tmp_path, kind, monkeypatch, status):
    """EMA claim 340: Testcare Health's 99213 of April 6 ($150). EMA last called it Rejected (or in its print batch) in the
    Production of April 20, and Testcare has posted nothing since March 15. The claim never reached Testcare as far as EMA
    shows, so whether Testcare's postings stopped says nothing about it: it is listed as never answered with what EMA last
    called it. It was counted unseen instead ('the payer has posted nothing in EMA in the 30 days before the newest
    Production report'), which lists nothing and tells the biller to fix the feed."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk, svc = F.link_no(340), D(2026, 4, 6)
    rows = [charge(lk, cpt="99213", amount=150, patient=_name(340), svc=svc, posted=svc + dt.timedelta(days=2), payer=TC, primary=TC,
                   status=status)]
    for i, day in enumerate((D(2026, 1, 15), D(2026, 2, 15), D(2026, 3, 15))):
        rows += activity(day, 440 + i, payer=TC, lag=20)
    load(s, lg, tmp_path, rows + activity(D(2026, 4, 20), 445))
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 446, lag=10) + activity(D(2026, 5, 20), 447, lag=5))
    run(s, lg)
    f = chases(s).get(f"link:{lk}")
    assert f is not None, ("the claim is on no list", unseen(s).get("by_reason"))
    ev = json.loads(f["evidence"])
    assert (f["signal"], f["work_state"], ev["ema_status"], ev["status_as_of"]) == ("NO_ANSWER", "work_now", status, "2026-04-20"), (
        f["signal"], f["work_state"], ev.get("ema_status"), ev.get("status_as_of"))
    assert _unseen_claim(s, f"link:{lk}") is None, unseen(s).get("claims")
    # any caller gets it, the detection run or not
    assert [p.get("unseen") for p in ec.unanswered_claims(s.conn, today=TODAY) if p["key_parts"] == (f"link:{lk}",)] == [None]
    lg.close()
    s.close()


def _twice_billed(s, lg, tmp_path, *, older: int, newer: int, first_payer: str = TC, more=(), end: dt.date = D(2026, 6, 5)) -> None:
    """One patient's 99213 of February 2 ($150) on two of EMA's claims: `older`, charged February 4 to `first_payer`, and
    `newer`, charged February 20 to Testcare Health, which has posted nothing since March 15. No payer answered either. `more`
    adds a line to the older claim. Blue Cross's postings carry Production to `end` (June 5)."""
    rows = [charge(F.link_no(older), cpt="99213", amount=150, patient=_name(older), svc=D(2026, 2, 2), posted=D(2026, 2, 4),
                   payer=first_payer, primary=first_payer, status="Payment Pending"),
            charge(F.link_no(newer), cpt="99213", amount=150, patient=_name(older), svc=D(2026, 2, 2), posted=D(2026, 2, 20),
                   payer=TC, primary=TC, status="Payment Pending"), *more]
    for i, day in enumerate((D(2026, 1, 15), D(2026, 2, 15), D(2026, 3, 15))):
        rows += activity(day, 450 + i, payer=TC, lag=20)
    load(s, lg, tmp_path, rows + activity(end, 455) + activity(end - dt.timedelta(days=16), 456))


@pytest.mark.parametrize("kind", KINDS)
def test_NEW3_one_service_on_two_claims_of_a_quiet_payer_is_counted_once(tmp_path, kind, monkeypatch):
    """EMA claims 342 and 343: the same visit, billed again. Listed, it is one item (the newer charge carries it). Its payer
    quiet, it was counted twice among the claims the site cannot check: 2 claims, $300 for a $150 visit. It is counted
    once, on the newer claim. The older claim's 17000 ($120), which the newer one does not bill, is counted on its own."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    more = [charge(F.link_no(342), cpt="17000", amount=120, patient=_name(342), svc=D(2026, 2, 2), posted=D(2026, 2, 4), payer=TC,
                   primary=TC, status="Payment Pending")]
    _twice_billed(s, lg, tmp_path, older=342, newer=343, more=more)
    run(s, lg)
    assert not {f"link:{F.link_no(342)}", f"link:{F.link_no(343)}"} & set(chases(s))
    got = (unseen(s).get("by_reason") or {}).get("payer_quiet")
    assert got == {"n": 2, "cents": 27000}, f"$150 visit and $120 procedure counted as {got}"
    cents = {c[0]: c[1] for c in unseen(s)["claims"] if c[0] in (f"link:{F.link_no(342)}", f"link:{F.link_no(343)}")}
    assert len(cents) == 2, unseen(s)["claims"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NEW3_control_an_unseen_claim_never_takes_a_listed_one_off_the_list(tmp_path, kind, monkeypatch):
    """EMA claims 344 and 345: the visit went to Blue Cross first (charged February 4), then to Testcare, which is quiet. The
    newer claim cannot be judged, so the older one, Blue Cross's, stays listed as never answered. The visit is on a list
    there: it is not counted unseen as well."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _twice_billed(s, lg, tmp_path, older=344, newer=345, first_payer=BCP)
    run(s, lg)
    f = chases(s).get(f"link:{F.link_no(344)}")
    assert f is not None and (f["signal"], f["work_state"]) == ("NO_ANSWER", "work_now"), sorted(chases(s))
    assert not (unseen(s).get("by_reason") or {}).get("payer_quiet"), unseen(s).get("by_reason")
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NEW3_control_a_claim_listed_before_its_payer_went_quiet_still_carries_the_visits_older_claim(tmp_path, kind, monkeypatch):
    """EMA claims 346 (Blue Cross, charged February 4) and 347 (Testcare, charged February 20), one visit. On April 10 the
    newer claim carries the visit, and a biller Started it. By June 10 Testcare has gone quiet: the claim stays listed as it
    was, with the biller's work, and still carries the visit; the older claim does not take its place."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _twice_billed(s, lg, tmp_path, older=346, newer=347, first_payer=BCP, end=D(2026, 4, 8))
    run(s, lg, "2026-04-10")
    old, new = (f"link:{F.link_no(n)}" for n in (346, 347))
    assert (new in chases(s), old in chases(s)) == (True, False), sorted(chases(s))
    _decide(s, chases(s)[new]["finding_id"], "in_progress", "Called Testcare", at="2026-04-10T20:00:00+00:00")
    load(s, lg, tmp_path, activity(D(2026, 6, 5), 457, lag=10) + activity(D(2026, 5, 20), 458, lag=5))
    run(s, lg)
    got = chases(s)
    assert (new in got, old in got) == (True, False), sorted(got)
    assert (got[new]["status"], got[new]["work_state"], got[new]["notes"]) == ("in_progress", "work_now", "Called Testcare")
    lg.close()
    s.close()


# ------------------------------------------------ NEW-1 (the review of 17 Dec 2026): a person's decision carries the line
DECIDED_AT = "2026-06-10T20:00:00+00:00"        # a person's decision, after the run of June 10


def _items(s, link: int) -> dict:
    """The items of an EMA claim, by signal (its denial item, its never-answered item), stale ones too."""
    s.conn.row_factory = None
    cols = [r[1] for r in s.conn.execute("PRAGMA table_info(findings)")]
    return {r["signal"]: r for r in (dict(zip(cols, x)) for x in s.conn.execute("SELECT * FROM findings WHERE ema_link = ?", (link,)))}


def _decide(s, fid: str, status: str, note: str = "Not worth pursuing", at: str = DECIDED_AT, who: str = "Biller One") -> None:
    from remitwatch import actions
    assert actions.apply_status(s.conn, fid, status, note, actor=who, at=at)
    s.conn.commit()


def _codes(f: dict) -> list:
    return json.loads(f["evidence"])["codes"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status,note,words", [("dismissed", "The payer will not pay this line", "let go there"),
                                               ("lost", "Past the payer's appeal", "marked lost there"),
                                               ("resolved", "Paid on a paper check", "marked paid or done there")])
def test_NEW1_a_line_a_person_decided_on_its_denial_item_is_no_new_work_as_never_answered(tmp_path, kind, monkeypatch, status,
                                                                                         note, words):
    """EMA claim 327 (Payment Pending): Blue Cross paid the 99213 on April 1 and left the 17000 ($120) with nothing. On June
    10 the 17000 is one item, the denial EMA shows (EMA_DENIED), and the never-answered item waits under it. A biller lets
    the denial item go, marks it lost, or marks it paid. The next run put the never-answered item for the same 17000 on Work
    now: money the person had just decided on. It now waits under the item the person decided, named, worth $0, and says what
    was decided there; the person's decision stays as it was."""
    from remitwatch import selfcheck, story
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=327, status="Payment Pending")
    run(s, lg)
    denial = _items(s, lk)["EMA_DENIED"]
    assert denial["work_state"] == "work_now" and _items(s, lk)["NO_ANSWER"]["state_rule"] == "listed_under"
    _decide(s, denial["finding_id"], status, note)
    run(s, lg, "2026-06-11")
    got = _items(s, lk)
    assert (got["EMA_DENIED"]["finding_id"], got["EMA_DENIED"]["status"]) == (denial["finding_id"], status), got["EMA_DENIED"]
    asked = [(f["signal"], f["procedure_code"], f["state_rule"]) for f in got.values() if f["work_state"] == "work_now" and not f["stale"]]
    assert asked == [], f"the 17000 a person decided ({status}) is back on Work now under another item: {asked}"
    f = got["NO_ANSWER"]
    assert (f["work_state"], f["state_rule"]) == ("waiting", "listed_under"), (f["work_state"], f["state_rule"], f["state_basis"])
    assert denial["finding_id"] in f["state_basis"] and words in f["state_basis"], f["state_basis"]
    assert selfcheck.expected_value(f, {})[0] == 0
    s.conn.row_factory = None
    nxt = story.explain(s.conn, f["finding_id"], today="2026-06-11")["next_step"]
    assert nxt["action"].startswith("Nothing to do on this item: listed under the denial EMA shows (") and words in nxt["action"], (
        nxt["action"])
    assert "Wait for" not in nxt["action"] and "read that answer" not in nxt["action"], nxt["action"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NEW1_b_the_decision_holds_once_ema_closes_the_claim_and_its_denial_item_is_no_longer_raised(tmp_path, kind, monkeypatch):
    """EMA claim 328: the biller lets the 17000's denial item go on June 10. A Production of June 20 calls the claim
    Resolved/Paid, so the check for a line left unpaid no longer raises that item (it stays on file with the decision). The
    17000 is still open in EMA with nothing posted: the person's decision on it holds, and it is no new work."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=328, status="Payment Pending")
    run(s, lg)
    fid = _items(s, lk)["EMA_DENIED"]["finding_id"]
    _decide(s, fid, "dismissed")
    kw = {"patient": _name(328), "svc": SVC9, "status": "Resolved/Paid"}
    load(s, lg, tmp_path, [charge(lk, cpt="99213", amount=150, posted=D(2026, 3, 4), **kw),
                           charge(lk, cpt="17000", amount=120, posted=D(2026, 3, 4), **kw),
                           pay(lk, "PAPER-328", 80, cpt="99213", posted=D(2026, 4, 1), **kw),
                           adj(lk, "CO-45", 70, cpt="99213", posted=D(2026, 4, 1), contractual=True, **kw)]
         + activity(D(2026, 6, 20), 428) + activity(D(2026, 6, 6), 429))
    run(s, lg, "2026-06-22")
    got = _items(s, lk)
    assert got["EMA_DENIED"]["stale"] == 1 and got["EMA_DENIED"]["status"] == "dismissed", (got["EMA_DENIED"]["stale"],
                                                                                            got["EMA_DENIED"]["status"])
    f = got["NO_ANSWER"]
    assert (f["work_state"], f["state_rule"]) == ("waiting", "listed_under"), (f["work_state"], f["state_rule"], f["state_basis"])
    assert fid in f["state_basis"], f["state_basis"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NEW1_c_a_decision_taken_back_puts_the_line_back_on_work_now_once(tmp_path, kind, monkeypatch):
    """The biller lets the 17000's denial item go, then sets it back to To do: the line is work again, on that one item."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=329, status="Payment Pending")
    run(s, lg)
    fid = _items(s, lk)["EMA_DENIED"]["finding_id"]
    _decide(s, fid, "dismissed")
    run(s, lg, "2026-06-11")
    _decide(s, fid, "open", "Back to To do", at="2026-06-11T20:00:00+00:00")
    run(s, lg, "2026-06-12")
    got = _items(s, lk)
    assert [(k, f["work_state"], f["state_rule"]) for k, f in sorted(got.items())] == [
        ("EMA_DENIED", "work_now", "open"), ("NO_ANSWER", "waiting", "listed_under")]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NEW1_d_a_persons_own_work_on_the_never_answered_item_is_never_overwritten(tmp_path, kind, monkeypatch):
    """EMA claim 330: the never-answered item was listed on May 10, before any answer, and a biller Started it. Blue Cross then
    paid the 99213 alone (May 20); on July 25 the 17000 is also a denial item (left unpaid 60 days). Another biller lets that
    one go. The first biller's Started item stays theirs, on Work now: an automatic rule never moves it."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _partial_world(s, lg, tmp_path, n=330, paid=None, co45=0, end=D(2026, 5, 5), status="Payment Pending")
    run(s, lg, "2026-05-10")
    chase = _items(s, lk)["NO_ANSWER"]["finding_id"]
    _decide(s, chase, "in_progress", "Calling the payer", at="2026-05-10T20:00:00+00:00")
    kw = {"cpt": "99213", "patient": _name(330), "svc": SVC9, "posted": D(2026, 5, 20), "status": "Payment Pending"}
    load(s, lg, tmp_path, [pay(lk, "PAPER-330", 80, **kw), adj(lk, "CO-45", 70, contractual=True, **kw)]
         + activity(D(2026, 7, 22), 430, lag=10) + activity(D(2026, 7, 8), 431, lag=5))
    run(s, lg, "2026-07-25")
    got = _items(s, lk)
    assert "EMA_DENIED" in got, sorted(got)
    _decide(s, got["EMA_DENIED"]["finding_id"], "dismissed", at="2026-07-25T20:00:00+00:00", who="Biller Two")
    run(s, lg, "2026-07-26")
    f = _items(s, lk)["NO_ANSWER"]
    assert (f["finding_id"], f["status"], f["work_state"], f["state_rule"]) == (chase, "in_progress", "work_now", "person_started"), (
        f["status"], f["work_state"], f["state_rule"])
    lg.close()
    s.close()


def _two_open_lines(s, lg, tmp_path, *, n: int, late: bool, ar: bool = False) -> int:
    """EMA claim n (Payment Pending): the 99213 paid on April 1; a 17000 ($120, charged March 4) and an 11102 ($200) with
    nothing posted. late: the 11102 was charged on April 10, after the payment, so the check for a line left unpaid lists the
    17000 alone. ar: an A/R of June 1 names the claim's claim id."""
    lk = F.link_no(n)
    if ar:
        load(s, lg, tmp_path, [],
             [F.ar_row(claim=F.claim_id(n), link=lk, status="Payment Pending", current=120, svc=SVC9, patient=_name(n), cpt="17000",
                       aging=D(2026, 6, 1))])
    return _partial_world(s, lg, tmp_path, n=n, status="Payment Pending",
                          extra=[charge(lk, cpt="11102", amount=200, patient=_name(n), svc=SVC9, status="Payment Pending",
                                        posted=D(2026, 4, 10) if late else D(2026, 3, 4))])


def _rates(s, prices: dict) -> None:
    """Blue Cross's remittances of May 1 for 25 other patients, one for each code of `prices` ({code: (charge, allowed)}): its
    usual rate for each."""
    from tests.test_ema_wiring import remit
    for i, (code, (amount, allowed)) in enumerate(sorted(prices.items())):
        for n in range(25):
            remit(s, trace=f"RT{i}{n:05d}", paid_on="2026-05-01", payer="BLUE CROSS TEST",
                  claims=[{"pcn": F.claim_id(3000 + 100 * i + n), "status": "1", "member": f"MR{i}{n:07d}", "last": "VOLUME",
                           "first": f"R{i}N{n}", "lines": [("2026-04-20", code, amount, allowed, [("CO", "45", amount - allowed)],
                                                            {"allowed_cents": allowed * 100})]}])


@pytest.mark.parametrize("kind", KINDS)
def test_NEW1_e_only_the_line_the_person_decided_leaves_the_claims_item(tmp_path, kind, monkeypatch):
    """EMA claim 334: the denial item lists the 17000 (left unpaid by the payment of April 1); the 11102, charged after that
    payment, is on the never-answered item. Each line is listed once: the never-answered item is for the 11102 alone, from
    the first run, worth Blue Cross's usual $100 for it, and the 17000's $60 is on its own item. The biller lets the 17000's
    item go: nobody decided the 11102, so it stays listed, alone, with its own code, charge, amount and words."""
    from remitwatch import story
    s, lg = _world(tmp_path, kind, monkeypatch)
    _rates(s, {"17000": (120, 60), "11102": (200, 100)})
    lk = _two_open_lines(s, lg, tmp_path, n=334, late=True)
    run(s, lg)
    for day in (TODAY, "2026-06-11"):
        if day != TODAY:
            _decide(s, _items(s, lk)["EMA_DENIED"]["finding_id"], "dismissed")
            run(s, lg, day)
        got = _items(s, lk)
        assert [x[0] for x in json.loads(got["EMA_DENIED"]["evidence"])["lines"]] == ["17000"]
        f = got["NO_ANSWER"]
        ev = json.loads(f["evidence"])
        assert (f["work_state"], f["state_rule"]) == ("work_now", "open"), (f["work_state"], f["state_rule"], f["state_basis"])
        assert ev["codes"] == ["11102"] and [x[0] for x in ev["lines"]] == ["11102"], (day, ev["codes"], ev["lines"])
        assert (f["procedure_code"], f["charge_cents"]) == ("11102", 20000), (f["procedure_code"], f["charge_cents"])
        assert (got["EMA_DENIED"]["shortfall_cents"], f["shortfall_cents"], f["expected_cents"]) == (6000, 10000, 10000), (
            got["EMA_DENIED"]["shortfall_cents"], f["shortfall_cents"], f["expected_cents"])
        assert (ev["lines"], len(ev["line_basis"]), ev["balance_cents"]) == ([["11102", "2026-03-02", 20000, 10000]], 1, 20000), ev
        assert ev["carried_lines"] == [["17000", "2026-03-02", got["EMA_DENIED"]["finding_id"]]], ev.get("carried_lines")
        assert f["title"].endswith(": 11102"), f["title"]
        assert "is posted in EMA for 11102: read that answer" in f["hint"], f["hint"]
        assert "17000, which this claim left open too, is on its own denial item" + (
            ": it is worked and counted there" if day == TODAY else ", let go there") in f["hint"], f["hint"]
        s.conn.row_factory = None
        got_ = story.explain(s.conn, f["finding_id"], today=day)
        nxt = got_["next_step"]
        assert "17000" not in nxt["action"] and "11102" in nxt["action"], nxt["action"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NEW1_f_two_lines_left_unpaid_on_one_claim_are_one_item(tmp_path, kind, monkeypatch):
    """EMA claim 335: the 17000 and the 11102 were both left unpaid by the payment of April 1. The denial item lists both, and
    the never-answered item for the same two lines waits under it: one piece of work, one item (it stood on Work now beside
    it, because an item of two lines was matched by its first code only). Let go, both lines stay decided."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _two_open_lines(s, lg, tmp_path, n=335, late=False)
    run(s, lg)
    got = _items(s, lk)
    assert sorted(x[0] for x in json.loads(got["EMA_DENIED"]["evidence"])["lines"]) == ["11102", "17000"]
    assert (got["EMA_DENIED"]["work_state"], got["NO_ANSWER"]["work_state"], got["NO_ANSWER"]["state_rule"]) == (
        "work_now", "waiting", "listed_under"), (got["NO_ANSWER"]["work_state"], got["NO_ANSWER"]["state_rule"])
    _decide(s, got["EMA_DENIED"]["finding_id"], "lost")
    run(s, lg, "2026-06-11")
    f = _items(s, lk)["NO_ANSWER"]
    assert (f["work_state"], f["state_rule"]) == ("waiting", "listed_under"), (f["work_state"], f["state_rule"])
    lg.close()
    s.close()


def test_NEW1_g_a_claim_sent_again_after_the_decision_is_a_new_matter():
    """The one-item rule itself (remitwatch.once.listed_once): a never-answered item for the line of a denial item a person
    let go on June 10 waits under it when its claim went out before that day, and is listed when the claim was sent again
    after it (June 20) and answered in part again; a denial item the run itself closed (auto_note), or one EMA's staff
    write-off made accepted, decides nothing here."""
    from remitwatch import once

    def rows(sent: str, **denial):
        d = {"finding_id": "d", "signal": "EMA_DENIED", "category": "denial", "ema_link": 9, "service_date": "2026-03-02",
             "procedure_code": "17000", "status": "dismissed", "auto_note": None, "status_changed_at": "2026-06-10T20:00:00+00:00",
             "shortfall_cents": 5400, "stale": 0, "evidence": json.dumps({"lines": [["17000", "2026-03-02", 12000, "Nothing paid"]]}),
             **denial}
        n = {"finding_id": "n", "signal": "NO_ANSWER", "category": "denial", "ema_link": 9, "service_date": "2026-03-02",
             "procedure_code": "17000", "status": "open", "shortfall_cents": 5400, "stale": 0, "charge_cents": 12000,
             "evidence": json.dumps({"codes": ["17000"], "lines": [["17000", "2026-03-02", 12000, 5400]], "sent": sent,
                                     "sent_837": {"day": sent}, "answered_in_part": {"codes": ["99213"], "on": "2026-04-01"}})}
        state = "accepted" if d["status"] in ("dismissed", "lost", "open") else "done"
        got = {"d": {"work_state": state, "rule": "x"}, "n": {"work_state": "work_now", "rule": "open"}}
        n_under = once.listed_once([d, n], got, today="2026-07-01")
        return n_under, got["n"]["work_state"]
    assert rows("2026-03-20") == (1, "waiting")
    assert rows("2026-06-20") == (0, "work_now")
    assert rows("2026-03-20", status="resolved", auto_note="Paid on a later remittance") == (0, "work_now")
    assert rows("2026-03-20", status="open") == (0, "work_now")


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_e_a_line_nobody_answered_stays_listed_beside_its_claims_denied_line_when_the_ar_names_the_claim(tmp_path, kind,
                                                                                                             monkeypatch):
    """EMA claim 336, its claim id known from the A/R: Blue Cross denied the 99213 (CO-197, written off in EMA) and nothing is
    posted on the 17000. A denial only EMA saw names the never-answered item it answers by the claim id, and the whole item
    was folded into it: the 17000 was on no list. The denial answers the 99213 alone, so the 17000 stays listed as never
    answered."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = F.link_no(336)
    load(s, lg, tmp_path, [],
         [F.ar_row(claim=F.claim_id(336), link=lk, status="Payment Pending", current=120, svc=SVC9, patient=_name(336), cpt="17000",
                   aging=D(2026, 6, 1))])
    _partial_world(s, lg, tmp_path, n=336, paid=0, co45=0,
                   extra=[adj(lk, "CO-197", 150, cpt="99213", patient=_name(336), svc=SVC9, posted=D(2026, 4, 1))])
    run(s, lg)
    got = _items(s, lk)
    assert [x[0] for x in json.loads(got["EMA_DENIED"]["evidence"])["lines"]] == ["99213"]
    assert "NO_ANSWER" in got, f"the 17000 of a claim whose 99213 EMA shows denied is on no list: {sorted(got)}"
    f = got["NO_ANSWER"]
    assert (_codes(f), f["work_state"], f["patient_control_number"]) == (["17000"], "work_now", F.claim_id(336)), f["state_basis"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_f_a_line_charged_later_stays_listed_beside_the_line_left_unpaid_when_the_ar_names_the_claim(tmp_path, kind,
                                                                                                         monkeypatch):
    """EMA claim 337, its claim id known from the A/R: the denial item lists the 17000 (left unpaid by the payment of April 1)
    and not the 11102, charged on April 10. The 11102 was folded away with the whole never-answered item: it stays listed."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _two_open_lines(s, lg, tmp_path, n=337, late=True, ar=True)
    run(s, lg)
    got = _items(s, lk)
    assert [x[0] for x in json.loads(got["EMA_DENIED"]["evidence"])["lines"]] == ["17000"]
    assert "NO_ANSWER" in got, f"the 11102 charged after the payment is on no list: {sorted(got)}"
    f = got["NO_ANSWER"]
    assert (_codes(f), f["work_state"], f["charge_cents"]) == (["11102"], "work_now", 20000), (f["work_state"], f["state_basis"])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_g_an_837_claims_line_nobody_answered_stays_listed_beside_its_denied_line(tmp_path, kind, monkeypatch):
    """The same for a claim the 837s name (claim 91, the 837 pass's own item): EMA's postings denied its 99214 (CO-197) on
    March 25 and nothing is posted on its 17000. The denial item lists the 99214, and the 837 claim's item stays for the
    17000."""
    from tests.test_837_sends import send
    from tests.test_ema_wiring import denial_world
    from tests.test_fx_837 import clm837
    from tests.test_rv_a_content_bridge_patient import BC, _bc_volume
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk, kw = F.link_no(92), {"patient": 1, "posted": D(2026, 3, 3), "status": "Payment Pending"}
    denial_world(s, lg, tmp_path, [charge(lk, cpt="99214", amount=200, **kw), charge(lk, cpt="17000", amount=120, **kw),
                                   adj(lk, "CO-197", 200, cpt="99214", patient=1, posted=D(2026, 3, 25), status="Payment Pending")],
                 ar_rows=[F.ar_row(claim=F.claim_id(91), link=lk, status="Payment Pending", current=120, svc=SVC9, patient=1,
                                   cpt="17000", aging=D(2026, 4, 25))])
    _bc_volume(s)
    send(s, tmp_path, [clm837(F.claim_id(91), [("99214", "200.00", "20260302"), ("17000", "120.00", "20260302")], payer=BC,
                              member="MEMBER000091", subscriber=("SAMPLE", "BRAVO", "19610714"))], "20260320")
    run(s, lg)
    got = _items(s, lk)
    assert [x[0] for x in json.loads(got["EMA_DENIED"]["evidence"])["lines"]] == ["99214"]
    assert "NO_ANSWER" in got, f"the 17000 of an 837 claim whose 99214 EMA shows denied is on no list: {sorted(got)}"
    f = got["NO_ANSWER"]
    assert (f["source"], _codes(f), f["work_state"], f["charge_cents"]) == ("837", ["17000"], "work_now", 12000), (
        f["source"], _codes(f), f["work_state"], f["state_basis"])
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_NA9_control_a_denial_item_that_holds_every_open_line_still_takes_the_claims_chase(tmp_path, kind, monkeypatch):
    """Control: EMA claim 338, its claim id known from the A/R, the 17000 and the 11102 both left unpaid by the payment of
    April 1: the denial item holds both, so it is the claim's one item, as before."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    lk = _two_open_lines(s, lg, tmp_path, n=338, late=False, ar=True)
    run(s, lg)
    got = {k: f for k, f in _items(s, lk).items() if not f["stale"] and f["work_state"] == "work_now"}
    assert sorted(got) == ["EMA_DENIED"], sorted(got)
    lg.close()
    s.close()
