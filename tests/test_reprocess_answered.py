"""
A reprocessing request of unknown date that the payer's reprocessing answered is no follow-up once its windows closed.

The judge's reads of 11 Dec 2026: Medicare paid a service on two claims of one visit, then received both again and
reprocessed them, taking both payments back and denying the service for documentation (B12, N199). The only work on file
was EMA's claim action "Adjustment Request", already on the first A/R (its own date unknown), with a follow-up date set in
EMA months before the redetermination window closed. A year later the item said to call Medicare: "EMA's claim action
still shows the work". The request had been answered (the reprocessing is on file), its follow-up date came and went with
the window open, and no appeal was ever recorded: lost to the deadline, for the owner, with the supplement's share of the
payment Medicare took back flagged as money that may be owed back.

Now states.reprocess_answered reads it so (rule reprocess_answered_expired): the action asks to reprocess or adjust, its
date is unknown, the item's own answer is the payer's answer of a claim it received again after an earlier answer of the
service, the action's own follow-up date passed before the last window closed, and nothing came or went since. A follow-up
date after every window closed, an answer that was no reprocessing, and an appeal keep the follow-up. Invented data only
(the builders of tests/test_states.py), on the file store and the compact image, and the drawer on the server and on the
dashboard's copy.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, charge, item, later, ledger, ln, load, new_store, pay, remit  # noqa: F401
from tests.test_story import dashboard_copy

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"
SUPPLEMENT = "BLUE CROSS TEST"
CODE = "11043"
VISIT = D(2025, 1, 13)


def dd(n: int) -> str:
    return (VISIT + dt.timedelta(days=n)).isoformat()


TODAY = dd(456)


def _world(s, ledger, tmp_path, *, follow: D = D(2025, 6, 20), action: str = "Adjustment Request", reprocessed: bool = True,
           posted_after: tuple = ()) -> None:
    """Medicare paid on day 44 (received day 30) and the supplement its share on day 59; Medicare received the claim again
    on day 98 and answered on day 102: the payment reversed, the service denied (CO-B12, N199). The A/R (day 452) carries
    the claim action and its follow-up date."""
    svc = VISIT.isoformat()
    if reprocessed:
        remit(s, trace=F.check_no(1), paid_on=dd(44), payer=MEDICARE,
              claims=[{"pcn": F.claim_id(1), "cfi": "MB", "received": dd(30), "pccn": "ICN-A",
                       "lines": [ln(CODE, 820, 540, [("CO", "45", 145), ("PR", "2", 135)], svc=svc, lcn="1")]}])
        remit(s, trace=F.check_no(3), paid_on=dd(59), payer=SUPPLEMENT,
              claims=[{"pcn": F.claim_id(1), "cfi": "12", "status": "2", "received": dd(46), "pccn": "SUP-A",
                       "lines": [ln(CODE, 820, 135, [("OA", "23", 685)], svc=svc, lcn="1")]}])
    # Medicare's answer of day 102: with reprocessed, the reversal of its payment and the claim received again on day 98;
    # without, its first answer of a claim received on day 98
    claims = ([{"pcn": F.claim_id(1), "cfi": "MB", "received": dd(30), "pccn": "ICN-A", "status": "22",
                "lines": [ln(CODE, -820, -540, [("CO", "45", -145), ("PR", "2", -135)], svc=svc, lcn="1")]}] if reprocessed else [])
    claims.append({"pcn": F.claim_id(1), "cfi": "MB", "received": dd(98), "pccn": "ICN-B",
                   "lines": [ln(CODE, 820, 0, [("CO", "B12", 820)], svc=svc, lcn="1", rmk=["N199"])]})
    tk = remit(s, trace=F.check_no(2), paid_on=dd(102), payer=MEDICARE, claims=claims)
    ck, ans = f"{tk}-{len(claims) - 1}", dd(102)
    item(s, signal="DENIED_MEDICAL_NECESSITY", category="denial", carc="B12", rarc="N199", actionable="appeal", procedure_code=CODE,
         billed_code=CODE, charge_cents=82000, expected_cents=67500, shortfall_cents=67500, payment_date=ans, service_date=svc,
         payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", appeal_deadline=dd(227),
         deadline_basis="Medicare redetermination: 120 days from the initial determination",
         line_key=f"{ck}-0", claim_key=ck, transaction_key=tk)
    mc = P["medicare"]
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=VISIT, cpt=CODE, current=820, denial=820, status="Denied",
                   action=action, follow=follow, aging=D(2026, 4, 10), primary=mc, note="Test note: fixture claim reviewed")]
    # `posted_after`: what EMA posted on the line after Medicare's answer, as (day, dollars) or (day, dollars, payer): a
    # takeback of its payment is negative, a payment positive (each on a check no 835 of this bill carries), under the EMA
    # payer name `mc` unless another is given
    after = [pay(F.link_no(1), F.check_no(10 + i), p_[1], cpt=CODE, svc=VISIT, posted=p_[0], payer=(p_[2] if len(p_) > 2 else mc))
             for i, p_ in enumerate(posted_after)]
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt=CODE, amount=820, svc=VISIT, status="Denied", primary=mc, payer=mc), *after,
                               later(posted=D(2026, 4, 10))], ar_rows=ar)


def _state(s) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=TODAY)


def test_an_answered_reprocessing_request_whose_follow_up_passed_in_time_is_lost_to_the_deadline(store, ledger, tmp_path):
    _world(store, ledger, tmp_path)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("expired", "reprocess_answered_expired"), (x["rule"], x["state_basis"])
    assert x["closed_on"] == dd(227) and "lost to the deadline" in x["state_basis"], (x["closed_on"], x["state_basis"])
    assert "Jun 20, 2025" in x["state_basis"] and "received the claim again" in x["state_basis"], x["state_basis"]
    assert len(x["state_basis"]) <= 300
    assert x["owed_back"] == {"payer": "Anthem / BCBS", "cents": 13500, "date": dd(59)}, x.get("owed_back")
    kinds = [r["kind"] for r in x["evidence"]]
    assert "answer" in kinds and "follow_up" in kinds and "owed_back" in kinds, kinds


def test_a_takeback_posted_in_ema_after_the_answer_is_no_new_answer(store, ledger, tmp_path):
    """Medicare's recoupment of the payment it took back, posted on the line weeks after its answer (a negative posting on
    the check that offset it), is no answer of the claim: the request was still answered by the reprocessing. The posting is
    under the payer name EMA gives the denying contractor itself, so the states read it as that payer's posting (the
    review of 11 Dec 2026, L1: under another of its names the rule had never read it, and the test showed nothing)."""
    from remitwatch import states as S
    _world(store, ledger, tmp_path, posted_after=((D(2025, 5, 30), -540, MEDICARE),))
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    fx = S.facts_of(store.conn, [f], today=TODAY)["F1"]
    assert [a["paid"] for a in S._payer_answers_after(fx, dd(102))] == [-54000], "the takeback is read as the payer's own posting"
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("expired", "reprocess_answered_expired"), (x["rule"], x["state_basis"])


def test_money_posted_after_the_answer_keeps_the_follow_up(store, ledger, tmp_path):
    """A payment EMA posted on the line after the answer is money that came since: the usual rules read it, never lost."""
    _world(store, ledger, tmp_path, posted_after=((D(2025, 5, 30), 540),))
    x = _state(store)
    assert x["rule"] != "reprocess_answered_expired", (x["rule"], x["state_basis"])


@pytest.mark.parametrize("case", ["follow_up_after_the_window", "no_reprocessing", "an_appeal"])
def test_a_late_follow_up_date_an_answer_that_was_no_reprocessing_or_an_appeal_keep_the_follow_up(store, ledger, tmp_path, case):
    kw = {"follow_up_after_the_window": dict(follow=D(2025, 9, 15)), "no_reprocessing": dict(reprocessed=False),
          "an_appeal": dict(action="Initial Appeal Electronic")}[case]
    _world(store, ledger, tmp_path, **kw)
    x = _state(store)
    assert x["rule"] != "reprocess_answered_expired", (case, x["rule"], x["state_basis"])
    assert x["work_state"] == "work_now", (case, x["rule"], x["state_basis"])


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_the_drawer_says_lost_to_the_deadline_and_flags_the_supplements_payment(tmp_path, host):
    from remitwatch import ema_ledger as el
    s = new_store(str(tmp_path / "store.sqlite"))
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        _world(s, lg, tmp_path)
        if host == "server":
            out = story.explain(s.conn, "F1", ledger=lg, today=TODAY)
        else:
            st = _state(s)
            s.conn.execute("UPDATE findings SET work_state=?, follow_up_on=?, state_basis=?, state_rule=?, appeal_block=?, closes_on=? "
                           "WHERE finding_id='F1'", (st["work_state"], st["follow_up_on"], st["state_basis"], st["rule"],
                                                     st["appeal_block"], states.saved_last_day(st)))
            s.conn.commit()
            mem = dashboard_copy(s, tmp_path)
            try:
                out = story.explain(mem.conn, "F1", today=TODAY)
            finally:
                mem.close()
    finally:
        lg.close()
        s.close()
    n = out["next_step"]
    assert out["state"]["work_state"] == "expired", out["state"]
    assert n["action"].startswith("Nothing can be recovered") and "lost to the deadline" in n["action"], n["action"]
    assert any("may be owed back" in x and "$135.00" in x for x in n["steps"]), n["steps"]
