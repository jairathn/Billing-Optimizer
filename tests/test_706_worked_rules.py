"""
#706: two causes that kept repeating on the billers' Work now (the judge's reads of 5 Dec 2026), now rules:

  (a) A denial whose answer says another payer is the one to bill (CO-109, the coordination-of-benefits 22, the other
      reasons of states.OTHER_PAYER_CARCS) answered by a new claim for the same service to another payer as primary,
      which EMA's A/R, pulled on or after the denial's payment date, shows Payment Pending: the denial's work is on file.
      The item waits on that payer (new_claim_pending_in_ema), the day of the A/R that first showed the new claim is a
      work day, and the follow-up day is that payer's usual answer time. It comes back to Work now when the new claim is
      denied, when it leaves the A/R unpaid, or when its follow-up day passes.
  (b) A takeback whose line's A/R row, pulled after the takeback, carries a billing note read as a call or portal check
      dated after the takeback, the line Payment Pending: the takeback's work is on file, and the item waits on the
      payer (takeback_call_pending), then is a follow-up with it.

Each rule has its controls, and neither moves any other item: an ordinary denial with no new claim, one billed again
to the same payer, and one whose reason names no other payer keep their states. Every patient, claim, payer and amount
is invented (the builders of tests/test_states.py and tests/ema_fixtures.py). Each test runs on the server's file store
and on the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt
import re

import pytest

from remitwatch import codes, states
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import (P, SVC, _env, adj, charge, item, later, ledger, line_key, ln, load, pay,  # noqa: F401
                               remit)

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"
MBASIS = codes.APPEAL_DEFAULTS["medicare"][1]
TCARE = P["commercial"]         # EMA's name of the payer the new claim went to (payer group Testcare Health)
NEW_RULES = ("new_claim_pending_in_ema", "new_claim_denied_in_ema", "takeback_call_pending")
# the state an ordinary Blue Cross CO-197 denial nobody worked has on day 50 (main 0acc5ab, the base of #706)
BASE_ORDINARY = ("work_now", "open", "Not paid and nobody has worked it; EMA shows it open; act by Dec 31, 2027")


def d(n: int) -> str:
    """The day n days after the date of service (Mar 2, 2026)."""
    return (SVC + dt.timedelta(days=n)).isoformat()


def dd(n: int) -> dt.date:
    return SVC + dt.timedelta(days=n)


def st(s, today: str, fid: str = "F1") -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def after(day: str, n: int = 1) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def other_row(aging: dt.date) -> dict:
    """Another patient's line, so an A/R without the item's line is still a whole A/R."""
    return F.ar_row(claim=F.claim_id(7), link=F.link_no(7), svc=SVC, cpt="99212", aging=aging, patient=3)


# ===================================================================================== (a) a new claim to another payer
def denial(s, *, reason: tuple = ("CO", "109"), payer: str = MEDICARE, group: str = MCARE, kind: str = "medicare",
           signal: str = "DENIED_NONCOVERED", paid_on: int = 26, deadline: str | None = None) -> str:
    """The payer's $0 answer of 99213 (claim C001) on day `paid_on` with one reason, and the item the detection run
    raises for it (Medicare KY's CO-109 by default: another payer is the one to bill)."""
    tk = remit(s, trace=F.check_no(1), paid_on=d(paid_on), payer=payer, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB" if kind == "medicare" else "12", "received": d(5),
         "lines": [ln("99213", 150, 0, [(reason[0], reason[1], 150)], lcn="1")]}])
    item(s, signal=signal, category="denial", severity="medium", actionable="review", carc=reason[1], rarc=None,
         procedure_code="99213", billed_code="99213", charge_cents=15000, expected_cents=9000, shortfall_cents=9000,
         payer_name=payer, payer_group=group, payer_kind=kind, payment_date=d(paid_on),
         appeal_deadline=deadline or d(paid_on + 120), deadline_basis=MBASIS if kind == "medicare" else "the payer's window",
         ema_link=F.link_no(1), line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk,
         title="99213: denied, another payer named")
    return tk


def new_claim(*, sub: int = 2, aging: dt.date = dd(45), status: str = "Payment Pending", primary: str = TCARE,
              coverage: str = "Primary", secondary: str = "None", balance: float = 150.0, cpt: str = "99213",
              note: str | None = None, follow: dt.date | None = None) -> dict:
    """The A/R line of the service on a new claim of the bill (submission `sub`), EMA's payer `primary` on `coverage`."""
    return F.ar_row(claim=F.claim_id(1, sub=sub), link=F.link_no(1), svc=SVC, cpt=cpt, coverage=coverage, status=status,
                    current=balance, aging=aging, primary=primary, secondary=secondary, note=note, follow=follow)


def ema(s, ledger, tmp_path, *ars: list, first: dt.date = dd(30), primary: str = P["medicare"]) -> None:
    """EMA's side: the line (its charge, the denying payer on file) and a first A/R of day 30 that does not list it, so
    the A/Rs given after it (each a list of rows, oldest first) date what they first show."""
    load(s, ledger, tmp_path, [charge(F.link_no(1), primary=primary), later(posted=first)], ar_rows=[other_row(first)])
    for rows in ars:
        aging = max(r["Aging Date"] for r in rows)
        load(s, ledger, tmp_path, [later(posted=aging)], ar_rows=list(rows) + [other_row(aging)])


def newer(s, ledger, tmp_path, day: str, *rows: dict) -> None:
    """EMA's Production and A/R of `day`, still with these rows. "Nothing came by the follow-up day" is a fact only on reports that run
    to that day (29 Dec 2026, remitwatch.silence): until they are loaded nobody can tell, and the item is on nobody's list."""
    assert st(s, day)["work_state"] != "work_now" and st(s, after(day))["rule"] == "cant_check_files_end", st(s, after(day))["state_basis"]
    aging = dt.date.fromisoformat(day)
    load(s, ledger, tmp_path, [later(posted=aging)], ar_rows=list(rows) + [other_row(aging)])


def wait_on(s, group: str = "Testcare Health") -> int:
    return states.response_days(s.conn, group, "resubmitted")


@pytest.mark.parametrize("reason", [("CO", "109"), ("CO", "22"), ("PR", "22")])
def test_a_a_new_claim_to_another_payer_pending_in_emas_ar_waits_on_that_payer(store, ledger, tmp_path, reason):
    """The judge's four items ($426.10): Medicare denied the service as another payer's (CO-109, or 22: coordination of
    benefits) on day 26; EMA's A/R of day 45 lists the service on a new claim (C002) to Testcare Health as the primary
    payer, Payment Pending. The denial's work is on file: the item waits on Testcare Health from that A/R for its usual
    answer time (a claim's week added), its words name the payer and the A/R, and the A/R's day is a work day. Base: work
    now, as a denial nobody worked."""
    denial(store, reason=reason)
    ema(store, ledger, tmp_path, [new_claim()])
    follow = after(d(45), wait_on(store))
    x = st(store, d(50))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", follow), (x["rule"], x["state_basis"])
    assert x["route"] == "wait" and x["appeal_block"] == "waiting", (x["route"], x["appeal_block"])
    assert "Testcare Health" in x["state_basis"] and states.day(d(45)) in x["state_basis"], x["state_basis"]
    assert "Payment Pending" in x["state_basis"], x["state_basis"]
    assert x["work"]["payer_group"] == "Testcare Health" and x["work"]["date"] == d(45), x["work"]
    assert [r["kind"] for r in x["evidence"]][:1] == ["new_claim_pending"] and x["evidence"][0]["source"] == "ar", x["evidence"]
    # the A/R that first showed the new claim is a work day, on the run's figure and on the one 'Put it back' reads
    assert d(45) in x["work_days"], x["work_days"]
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    assert d(45) in states.work_days_on_file(store.conn, f, today=d(50))
    # the story waits on the payer the new claim went to, never on the payer that denied it
    from remitwatch import story
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today=d(50))
    plain(out)
    assert "Testcare Health" in out["next_step"]["action"], out["next_step"]["action"]


RAILROAD, INDIANA = "RAILROAD MEDICARE TEST", "INDIANA MEDICARE TEST"


@pytest.mark.parametrize("why", ["another payer's claim", "returned"])
@pytest.mark.parametrize("to, group", [(RAILROAD, "Railroad Medicare"), (INDIANA, "Medicare IN (WPS J8)")])
def test_a_a_new_claim_to_another_medicare_contractor_waits_on_that_one(store, ledger, tmp_path, to, group, why):
    """Medicare KY said that the claim was not its own, and the practice made the new one to the contractor whose it is. RemitWatch read all of
    Medicare as one payer, so its page went on saying that no claim to it was on file and asked for the same claim again (29 Dec 2026)."""
    denial(store, reason=("CO", "109" if why.startswith("another") else "16"))
    if why == "returned":
        store.conn.execute("UPDATE findings SET rarc='MA130', deadline_basis=? WHERE finding_id='F1'",
                           ("Medicare returned the claim as unprocessable (MA130): a new claim goes within a year of the service",))
        store.conn.commit()
    ema(store, ledger, tmp_path, [new_claim(primary=to)])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", after(d(45), wait_on(store, group))), \
        (x["rule"], x["follow_up_on"], x["state_basis"])
    assert group.split(" (")[0] in x["state_basis"] and x["work"]["payer_group"] == group, x["state_basis"]
    # refused there too: that answer is the one to work
    load(store, ledger, tmp_path, [later(posted=dd(60))], ar_rows=[new_claim(primary=to, status="Denied", aging=dd(60)), other_row(dd(60))])
    y = st(store, d(61))
    assert (y["work_state"], y["rule"]) == ("work_now", "new_claim_denied_in_ema"), (y["rule"], y["state_basis"])


@pytest.mark.parametrize("to", [MEDICARE, P["medicare"]], ids=["the same contractor", "Medicare, with no contractor's name"])
def test_a_control_a_new_claim_to_the_medicare_that_refused_it_is_no_claim_to_another_payer(store, ledger, tmp_path, to):
    """EMA often writes only "Medicare": such a claim is the refused one sent again (rules 2.24). It waits for Medicare's answer as any claim
    sent again to it does, back two weeks before the appeal's last day at the latest; never as a claim another payer owes an answer on."""
    denial(store)
    ema(store, ledger, tmp_path, [new_claim(primary=to)])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (x["rule"], x["state_basis"])
    assert x["state_basis"].startswith("EMA has a new claim for the visit to Medicare KY"), x["state_basis"]
    near = after(d(146), -13)                 # the appeal's last day is day 146 (Medicare's 120 days from the remittance)
    newer(store, ledger, tmp_path, near, new_claim(primary=to, aging=dt.date.fromisoformat(near)))
    assert st(store, near)["work_state"] == "work_now"


def test_a_control_where_the_remittance_names_no_contractor_a_claim_to_one_is_the_claim_sent_again(store, ledger, tmp_path):
    """The remittance came from a Medicare no list knows by name: EMA's Medicare of Kentucky may be the very one, so nobody can call it another."""
    denial(store, payer="MEDICARE TEST CONTRACTOR", group="Medicare (other)")
    ema(store, ledger, tmp_path, [new_claim(primary="Medicare of Kentucky - J15")])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (x["rule"], x["state_basis"])
    assert x["work"].get("kind") != "new_claim", x["work"]


def test_a_the_follow_up_day_passed_with_nothing_from_that_payer_is_a_follow_up_with_it(store, ledger, tmp_path):
    """Nothing came from Testcare Health by the follow-up day: back on Work now, a follow-up with Testcare Health (never
    an appeal to Medicare), the new claim's A/R row its evidence."""
    denial(store)
    ema(store, ledger, tmp_path, [new_claim()])
    follow = after(d(45), wait_on(store))
    newer(store, ledger, tmp_path, follow, new_claim(aging=dt.date.fromisoformat(follow)))
    x = st(store, after(follow))
    assert (x["work_state"], x["rule"], x["route"]) == ("work_now", "follow_up_due", "call"), (x["rule"], x["state_basis"])
    assert "Testcare Health" in x["state_basis"], x["state_basis"]
    from remitwatch import story
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today=after(follow))
    plain(out)
    assert "Testcare Health" in out["next_step"]["action"], out["next_step"]["action"]
    assert "Medicare" not in out["next_step"]["action"].split(":")[0], out["next_step"]["action"]


def test_a_a_follow_up_date_a_person_set_in_ema_later_than_the_wait_wins(store, ledger, tmp_path):
    denial(store)
    ema(store, ledger, tmp_path, [new_claim(follow=dd(150))])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", d(150)), (x["rule"], x["state_basis"])


def test_a_the_words_end_whole_with_a_billing_note_and_a_newer_ar(store, ledger, tmp_path):
    """A basis is cut at 300 characters. With a billing note on the line (the words then ask to read it) and an A/R newer
    than the one that first showed the claim, each state's words still end whole: waiting, the follow-up, the claim
    denied, and lost to the deadline."""
    noted = "Test note: fixture text for this invented line"
    denial(store)
    ema(store, ledger, tmp_path, [new_claim(note=noted)], [new_claim(aging=dd(52), note=noted)])
    follow = after(d(45), wait_on(store))
    x = st(store, d(55))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", follow), (x["rule"], x["state_basis"])
    lost = st(store, "2029-06-01")
    assert (lost["work_state"], lost["rule"]) == ("expired", "work_unanswered_expired"), (lost["rule"], lost["state_basis"])
    newer(store, ledger, tmp_path, follow, new_claim(aging=dt.date.fromisoformat(follow), note=noted))
    due = st(store, after(follow))
    assert (due["work_state"], due["rule"]) == ("work_now", "follow_up_due"), (due["rule"], due["state_basis"])
    seen = dt.date.fromisoformat(after(follow, 2))
    load(store, ledger, tmp_path, [later(posted=seen)], ar_rows=[new_claim(status="Denied", aging=seen, note=noted), other_row(seen)])
    denied = st(store, after(follow, 4))
    assert (denied["work_state"], denied["rule"]) == ("work_now", "new_claim_denied_in_ema"), (denied["rule"], denied["state_basis"])
    for one in (x, due, denied):
        assert one["state_basis"].endswith("read it then") and len(one["state_basis"]) <= 300, one["state_basis"]
    assert lost["state_basis"].endswith(states.day(d(45))), lost["state_basis"]


def test_a_a_newer_ar_that_shows_the_new_claim_denied_is_work_now(store, ledger, tmp_path):
    """The A/R of day 45 shows the new claim Payment Pending; the A/R of day 60 shows it Denied: back on Work now (the
    new payer's denial to work), and the newest A/R decides: Payment Pending again on day 75 waits again."""
    denial(store)
    ema(store, ledger, tmp_path, [new_claim()])
    assert st(store, d(50))["rule"] == "new_claim_pending_in_ema"
    load(store, ledger, tmp_path, [later(posted=dd(60))], ar_rows=[new_claim(status="Denied", aging=dd(60)), other_row(dd(60))])
    x = st(store, d(62))
    assert (x["work_state"], x["rule"], x["route"]) == ("work_now", "new_claim_denied_in_ema", "call"), (x["rule"], x["state_basis"])
    assert "Testcare Health" in x["state_basis"] and "Denied" in x["state_basis"], x["state_basis"]
    from remitwatch import story
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today=d(62))
    plain(out)
    assert "Testcare Health" in out["next_step"]["action"], out["next_step"]["action"]
    # the claim was worked: never "nobody has worked it"
    assert out["verdict"]["sentence"].startswith("Work now: ") and "nobody has worked it" not in out["verdict"]["sentence"], out["verdict"]
    load(store, ledger, tmp_path, [later(posted=dd(75))], ar_rows=[new_claim(aging=dd(75)), other_row(dd(75))])
    assert st(store, d(77))["rule"] == "new_claim_pending_in_ema"


def test_a_a_new_claim_the_newest_ar_no_longer_lists_with_nothing_paid_is_work_now(store, ledger, tmp_path):
    """The new claim was Payment Pending on the A/R of day 45; the A/R of day 60 no longer lists it and nothing was paid:
    back on Work now, never waiting on a claim EMA no longer holds."""
    denial(store)
    ema(store, ledger, tmp_path, [new_claim()])
    load(store, ledger, tmp_path, [later(posted=dd(60))], ar_rows=[other_row(dd(60))])
    x = st(store, d(62))
    assert x["work_state"] == "work_now" and x["rule"] not in NEW_RULES, (x["rule"], x["state_basis"])


def test_a_the_new_payers_answer_on_file_decides_as_before(store, ledger, tmp_path):
    """Testcare Health answered the new claim (its 835, day 58): its answer decides, as before (never waiting on a payer
    that answered)."""
    denial(store)
    ema(store, ledger, tmp_path, [new_claim(aging=dd(60))])
    remit(store, trace=F.check_no(2), paid_on=d(58), payer="TESTCARE HEALTH", claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "4", "received": d(40), "lines": [ln("99213", 150, 0, [("CO", "97", 150)])]}])
    x = st(store, d(62))
    assert x["rule"] not in NEW_RULES, (x["rule"], x["state_basis"])


def test_a_lost_once_every_window_closed_with_nothing_from_that_payer(store, ledger, tmp_path):
    """Years on, nothing from Testcare Health and every window closed (the denial's and Testcare Health's own limit for
    the claim): lost to the deadline (work_unanswered_expired), never Work now for years."""
    denial(store)
    ema(store, ledger, tmp_path, [new_claim()])
    x = st(store, "2029-06-01")
    assert (x["work_state"], x["rule"]) == ("expired", "work_unanswered_expired"), (x["rule"], x["state_basis"])
    assert "Testcare Health" in x["state_basis"], x["state_basis"]


def test_a_a_new_claim_already_on_the_first_ar_waits_but_gives_no_work_day(store, ledger, tmp_path):
    """The new claim was already on the very first A/R on file (day 45): its own date is unknown, so it waits all the same
    but gives no work day (work_days never counts work the first report already showed)."""
    denial(store)
    load(store, ledger, tmp_path, [charge(F.link_no(1), primary=P["medicare"]), later(posted=dd(45))],
         ar_rows=[new_claim(), other_row(dd(45))])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"]) == ("waiting", "new_claim_pending_in_ema"), (x["rule"], x["state_basis"])
    assert d(45) not in x["work_days"], x["work_days"]


def plain_verdict(out: dict) -> None:
    """The story's wording rules (tests/test_story.plain) on everything but the next step: an open denial's next step
    keeps the words it had on 0acc5ab, and those break the rule for a long first sentence."""
    from tests.test_story import plain
    plain(dict(out, next_step=dict(out["next_step"], headline="Stub.", why="", action="Stub.", steps=[])))


@pytest.mark.parametrize("case", ["before_denial", "secondary", "paid", "denied", "first_claim", "other_service", "zero"])
def test_a_controls_what_is_not_a_new_claim_pending_at_another_payer_keeps_its_state(store, ledger, tmp_path, case):
    """Controls, each keeps the state it had (work now, as a denial nobody worked): an A/R pulled before the denial; the new
    claim on the Secondary coverage (the second
    payer's claim: P3's rule, for SECONDARY_NOT_BILLED items); the new claim Paid, or Denied from the start; the
    service on the denied claim itself (C001); another service; a $0 balance. A new claim to another payer made after
    the denial is a day of work whatever became of it (paid, denied, $0): only the wait is the rule's. The review of 7 Dec
    (K706-3): an item that new claim gave a day of work never reads 'nobody has worked it'. Its basis and its verdict name
    the new claim's payer and its status on EMA's A/R; the others keep their words."""
    from remitwatch import story
    denial(store)
    row = {"before_denial": new_claim(aging=dd(20)),
           "secondary": new_claim(coverage="Secondary", primary=P["medicare"], secondary=TCARE),
           "paid": new_claim(status="Resolved/Paid"), "denied": new_claim(status="Denied"), "first_claim": new_claim(sub=1),
           "other_service": new_claim(cpt="99212"), "zero": new_claim(balance=0.0)}[case]
    if case == "before_denial":
        load(store, ledger, tmp_path, [charge(F.link_no(1), primary=P["medicare"]), later(posted=dd(10))], ar_rows=[other_row(dd(10))])
        load(store, ledger, tmp_path, [later(posted=dd(20))], ar_rows=[row, other_row(dd(20))])
    else:
        ema(store, ledger, tmp_path, [row])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"]) == ("work_now", "open"), (case, x["rule"], x["state_basis"])
    assert x["work_days"] == ([d(45)] if case in ("paid", "denied", "zero") else []), (case, x["work_days"])
    out = story.explain(store.conn, "F1", ledger=None, today=d(50))
    said = {"paid": "Resolved/Paid: work its answer", "denied": "Denied: work its answer", "zero": "Payment Pending, $0 open on it"}
    if case in said:
        claim = f"EMA shows a new claim to Testcare Health, {said[case]}"
        for words in (x["state_basis"], out["verdict"]["sentence"]):
            assert "nobody has worked it" not in words and claim in words, (case, words)
        plain_verdict(out)
    else:
        assert x["state_basis"].startswith("Not paid and nobody has worked it"), (case, x["state_basis"])
        assert "new claim" not in x["state_basis"] + out["verdict"]["sentence"], (case, x["state_basis"], out["verdict"]["sentence"])


def test_a_control_a_coordination_denial_billed_again_to_the_same_company_is_no_claim_to_another_payer(store, ledger, tmp_path):
    """Control: Blue Cross denied the service for coordination of benefits (CO-22) and the service went on a new claim
    (C002) to Blue Cross itself as the primary payer, Payment Pending. That is no claim to another payer: it is Blue Cross's own
    claim sent again (rules 2.24), and it waits for Blue Cross's answer from the A/R that first showed it."""
    denial(store, reason=("CO", "22"), payer="BLUE CROSS TEST", group="Anthem / BCBS", kind="commercial")
    ema(store, ledger, tmp_path, [new_claim(primary=P["bcbs"])], primary=P["bcbs"])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (x["rule"], x["state_basis"])
    assert x["state_basis"].startswith("EMA has a new claim for the visit to Anthem / BCBS") and x["work_days"] == [d(45)], (x["state_basis"], x["work_days"])


@pytest.mark.parametrize("case", ["no_new_claim", "reason_names_no_other_payer"])
def test_a_no_other_item_moves(store, ledger, tmp_path, case):
    """An ordinary denial (Blue Cross, CO-197: no authorization) keeps its state with no new claim, and with a new claim to
    another payer pending (its reason names no other payer, so the new claim is not the denial's work)."""
    tk = remit(store, trace=F.check_no(1), paid_on=d(26), claims=[
        {"pcn": F.claim_id(1), "received": d(5), "lines": [ln("99213", 150, 0, [("CO", "197", 150)], lcn="1")]}])
    item(store, payment_date=d(26), line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, ema_link=F.link_no(1))
    rows = {"no_new_claim": [], "reason_names_no_other_payer": [new_claim()]}[case]
    ema(store, ledger, tmp_path, *([rows] if rows else []), primary=P["bcbs"])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"], x["state_basis"]) == BASE_ORDINARY, (case, x["rule"], x["state_basis"])


@pytest.mark.parametrize("svc, paid_on, first_ar, ar_day", [("2024-01-08", "2024-02-03", "2024-02-10", "2024-02-29"),
                                                          ("2025-10-20", "2025-11-10", "2025-11-20", "2025-12-31")])
def test_a_a_leap_day_ar_and_a_year_end_ar(store, ledger, tmp_path, svc, paid_on, first_ar, ar_day):
    """The A/R of Feb 29, 2024 (a leap day) first shows the new claim: the wait runs from the leap day, which is a work
    day. The A/R of Dec 31, 2025 first shows it: the wait runs into the new year, and the follow-up falls due the day
    after it."""
    base = dt.date.fromisoformat(svc)
    tk = remit(store, trace=F.check_no(1), paid_on=paid_on, payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": (base + dt.timedelta(days=5)).isoformat(),
         "lines": [ln("99213", 150, 0, [("CO", "109", 150)], lcn="1", svc=svc)]}])
    item(store, signal="DENIED_NONCOVERED", carc="109", procedure_code="99213", billed_code="99213", charge_cents=15000,
         payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", payment_date=paid_on, service_date=svc, year=svc[:4],
         appeal_deadline=after(paid_on, 120), deadline_basis=MBASIS, ema_link=F.link_no(1), line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    fa, ad = dt.date.fromisoformat(first_ar), dt.date.fromisoformat(ar_day)
    other = dict(claim=F.claim_id(7), link=F.link_no(7), svc=base, cpt="99212", patient=3)
    load(store, ledger, tmp_path, [charge(F.link_no(1), svc=base, primary=P["medicare"]), later(posted=fa)],
         ar_rows=[F.ar_row(aging=fa, **other)])
    load(store, ledger, tmp_path, [later(posted=ad)], ar_rows=[
        F.ar_row(claim=F.claim_id(1, sub=2), link=F.link_no(1), svc=base, cpt="99213", status="Payment Pending", current=150.0,
                 aging=ad, primary=TCARE), F.ar_row(aging=ad, **other)])
    follow = after(ar_day, wait_on(store))
    x = st(store, after(ar_day, 2))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", follow), (x["rule"], x["state_basis"])
    assert ar_day in x["work_days"], x["work_days"]
    assert st(store, after(follow))["rule"] == "cant_check_files_end"
    at = dt.date.fromisoformat(follow)
    load(store, ledger, tmp_path, [later(posted=at)], ar_rows=[
        F.ar_row(claim=F.claim_id(1, sub=2), link=F.link_no(1), svc=base, cpt="99213", status="Payment Pending", current=150.0,
                 aging=at, primary=TCARE), F.ar_row(aging=at, **other)])
    y = st(store, after(follow))
    assert (y["work_state"], y["rule"]) == ("work_now", "follow_up_due"), (y["rule"], y["state_basis"])


# ======================================================================================== (b) a takeback being worked
TB = "2026-04-20"               # the day Blue Cross took its payment back


def takeback(s) -> str:
    """Blue Cross paid the visit $34.00 on March 28 (its check 1) and took it back on April 20, naming the claim (WO): the
    TAKEBACK item, as tests/test_taken_back_states.py builds it."""
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 34.00, [("CO", "45", 66.00), ("PR", "3", 50)], allowed=84.00)]}])
    remit(s, trace=F.check_no(2), paid_on=TB, claims=[{"pcn": F.claim_id(9), "lines": [ln("99212", 90, 50, [("CO", "45", 40)])]}],
          plb=[("WO", f"Q{F.claim_id(1)}/123456789012345", 34.00)])
    item(s, signal="TAKEBACK", category="fees", actionable="review", title="99213 paid, then taken back", line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk, payment_date=TB, paid_cents=3400, expected_cents=3400, shortfall_cents=3400,
         carc=None, appeal_deadline="2028-04-19", evidence={"taken_back": {"date": TB, "cents": 3400, "payer": "BLUE CROSS TEST",
                                                                             "reasons": ["WO"]}, "reference": "WO"})
    return tk


def line_row(*, note: str | None = None, aging: dt.date = dt.date(2026, 5, 4), status: str = "Payment Pending",
             balance: float = 34.00, follow: dt.date | None = None, primary: str = P["bcbs"]) -> dict:
    """The A/R line of the service on its own claim (C001), Blue Cross its primary payer."""
    return F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=SVC, cpt="99213", status=status, current=balance, aging=aging,
                    note=note, follow=follow, primary=primary)


def tb_ema(s, ledger, tmp_path, *rows: dict, aging: dt.date = dt.date(2026, 5, 4)) -> None:
    """EMA's side: the payment, the takeback and a first A/R of Apr 10 without the line, then the A/R of `aging` with the
    rows given."""
    load(s, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                               pay(F.link_no(1), F.check_no(2), -34.00, posted=dt.date(2026, 4, 22)), later(posted=dt.date(2026, 4, 10))],
         ar_rows=[other_row(dt.date(2026, 4, 10))])
    load(s, ledger, tmp_path, [later(posted=aging)], ar_rows=list(rows) + [other_row(aging)])


CALLED = "Test note: called the payer about this fixture claim"


def test_b_a_call_after_the_takeback_with_the_line_payment_pending_waits_on_the_payer(store, ledger, tmp_path):
    """The judge's two items ($42.88): Blue Cross took its payment back on Apr 20; EMA's A/R of May 4 shows the line Payment
    Pending with a billing note read as a call dated Apr 27. The takeback's work is on file: it waits on Blue Cross for
    a call's answer time from the call, then is a follow-up with it. Base: work now ('find out why, then dispute')."""
    takeback(store)
    tb_ema(store, ledger, tmp_path, line_row(note=f"{CALLED} 4/27/26"))
    wait = states.response_days(store.conn, "Anthem / BCBS", "call")
    follow = after("2026-04-27", wait)
    x = st(store, "2026-05-06")
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "takeback_call_pending", follow), (x["rule"], x["state_basis"])
    assert x["route"] == "wait" and x["appeal_block"] == "waiting"
    assert states.day("2026-04-27") in x["state_basis"] and "Payment Pending" in x["state_basis"], x["state_basis"]
    assert x["work"]["kind"] == "call" and x["work"]["date"] == "2026-04-27", x["work"]
    assert "2026-04-27" in x["work_days"], x["work_days"]
    from remitwatch import story
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today="2026-05-06")
    plain(out)
    # the wait is for the payer's answer about the takeback, from the call
    assert "takeback" in out["next_step"]["action"] and states.day(follow) in out["next_step"]["action"], out["next_step"]["action"]
    newer(store, ledger, tmp_path, follow, line_row(note=f"{CALLED} 4/27/26", aging=dt.date.fromisoformat(follow)))
    due = st(store, after(follow))
    assert (due["work_state"], due["rule"], due["route"]) == ("work_now", "follow_up_due", "call"), (due["rule"], due["state_basis"])
    out = story.explain(store.conn, "F1", ledger=None, today=after(follow))
    plain(out)
    # a follow-up's verdict (never the fees sentence with the item's title), and the action asks where the takeback
    # stands (never whether the payer "received" a call)
    assert out["verdict"]["sentence"].startswith("Work now: ") and "then taken back (" not in out["verdict"]["sentence"], out["verdict"]
    action = out["next_step"]["action"]
    assert "where its takeback" in action and "received" not in action, action


def test_b_a_note_that_says_to_allow_days_sets_the_wait(store, ledger, tmp_path):
    takeback(store)
    tb_ema(store, ledger, tmp_path, line_row(note=f"{CALLED} 4/27/26, allow 10 days"))
    x = st(store, "2026-05-06")
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "takeback_call_pending", "2026-05-07"), (x["rule"], x["state_basis"])


def test_b_a_note_that_the_claim_was_sent_again_after_the_takeback_waits_on_the_payer(store, ledger, tmp_path):
    """A billing note says the claim was sent again a week after Blue Cross took its payment back: that is the takeback's work, so
    the item waits for the payer's answer to it (the review of release 3; until then the takeback stayed on Work now and told the
    biller to send the claim that had just gone out)."""
    takeback(store)
    tb_ema(store, ledger, tmp_path, line_row(note="Test note: resubmitted fixture claim 4/27/26"))
    x = st(store, "2026-05-06")
    assert (x["work_state"], x["rule"], x["work"]["date"]) == ("waiting", "work_waiting", "2026-04-27"), (x["rule"], x["state_basis"])
    follow = x["follow_up_on"]
    newer(store, ledger, tmp_path, follow, line_row(note="Test note: resubmitted fixture claim 4/27/26", aging=dt.date.fromisoformat(follow)))
    due = st(store, after(follow))
    assert (due["work_state"], due["rule"]) == ("work_now", "follow_up_due"), (due["rule"], due["state_basis"])


@pytest.mark.parametrize("case", ["call_before", "sent_before", "no_note", "not_pending", "zero", "undated_first_ar", "other_payer"])
def test_b_controls_keep_the_takeback_on_work_now(store, ledger, tmp_path, case):
    """Controls, each work now as before ('find out why, then dispute'): a call note, or a note that the claim was sent again, dated
    before the takeback; no note; the line Denied, not Payment Pending; a $0 balance; a call note with no date
    of its own already on the very first A/R (its date unknown, so maybe before the takeback); and the line's row on
    another payer's claim (the call was not to the payer that took the money back)."""
    takeback(store)
    if case == "undated_first_ar":
        load(store, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 34.00),
                                       pay(F.link_no(1), F.check_no(2), -34.00, posted=dt.date(2026, 4, 22)), later(posted=dt.date(2026, 5, 4))],
             ar_rows=[line_row(note=CALLED), other_row(dt.date(2026, 5, 4))])
    else:
        row = {"call_before": line_row(note=f"{CALLED} 4/15/26"),
               "sent_before": line_row(note="Test note: resubmitted fixture claim 4/10/26"),
               "no_note": line_row(), "not_pending": line_row(note=f"{CALLED} 4/27/26", status="Denied"),
               "zero": line_row(note=f"{CALLED} 4/27/26", balance=0.0),
               "other_payer": line_row(note=f"{CALLED} 4/27/26", primary=TCARE)}[case]
        tb_ema(store, ledger, tmp_path, row)
    x = st(store, "2026-05-06")
    assert (x["work_state"], x["rule"]) == ("work_now", "fees"), (case, x["rule"], x["state_basis"])


def test_b_a_call_note_with_no_date_of_its_own_first_on_an_ar_after_the_takeback_waits_from_that_ar(store, ledger, tmp_path):
    """The note states no date, and the A/R of May 4 is the first to show it (the A/R of Apr 10 did not list the line): it
    is dated by that A/R, as every billing note is (states._evidence), and waits from it."""
    takeback(store)
    tb_ema(store, ledger, tmp_path, line_row(note=CALLED))
    x = st(store, "2026-05-06")
    wait = states.response_days(store.conn, "Anthem / BCBS", "call")
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "takeback_call_pending", after("2026-05-04", wait)), \
        (x["rule"], x["state_basis"])


def test_b_the_payers_answer_after_the_call_decides_as_before(store, ledger, tmp_path):
    """Blue Cross answered the line again after the call (its 835 of May 1, $0): its answer decides, never a wait."""
    takeback(store)
    tb_ema(store, ledger, tmp_path, line_row(note=f"{CALLED} 4/27/26"))
    remit(store, trace=F.check_no(3), paid_on="2026-05-01", claims=[
        {"pcn": F.claim_id(1), "received": "2026-04-28", "lines": [ln("99213", 150, 0, [("CO", "45", 66.00), ("CO", "97", 84.00)])]}])
    x = st(store, "2026-05-06")
    assert x["rule"] != "takeback_call_pending", (x["rule"], x["state_basis"])


# ================================================================================================= both rules, the story
@pytest.mark.parametrize("rule", ["new_claim_pending_in_ema", "takeback_call_pending"])
def test_the_story_of_a_stored_wait_whose_work_the_newest_data_does_not_show_names_no_empty_date(store, ledger, tmp_path, rule):
    """The dashboard keeps the state the last analysis stored until the next one, and the next step reads the work from
    the newest data. When that data no longer shows the work the stored wait was on (no new claim on the A/R, no call note
    on the line), the step still reads whole: never a date left empty, as in "(first on the A/R of)"."""
    from remitwatch import story
    from tests.test_story import plain
    if rule == "new_claim_pending_in_ema":
        denial(store)
        ema(store, ledger, tmp_path)
        today = d(50)
    else:
        takeback(store)
        tb_ema(store, ledger, tmp_path, line_row())
        today = "2026-05-06"
    assert st(store, today)["work_state"] == "work_now"
    store.conn.execute("UPDATE findings SET work_state='waiting', state_rule=?, follow_up_on=?, state_basis=? WHERE finding_id='F1'",
                       (rule, after(today, 30), "Waiting for the payer's answer"))
    store.conn.commit()
    out = story.explain(store.conn, "F1", ledger=None, today=today)
    plain(out)
    action = out["next_step"]["action"]
    assert out["verdict"]["state"] == "waiting" and states.day(after(today, 30)) in action, (out["verdict"], action)
    # a date the words lost leaves its preposition before the punctuation ("of)", "on ;"), the space folded away
    assert not re.search(r"\b(of|on|by|dated)\s*[);,.]", action) and "()" not in action, action


# ====================================================================== the review of 7 Dec 2026 (K706-1 to K706-4)
# ------------------------------------------------------------- K706-1: a wait never runs an item past its window
def _last_open(x: dict) -> str:
    """The last day a window of the item is open: its last window, or the payer's own last day when that is later."""
    return max(w for w in ((x.get("last_window") or {}).get("date"), x.get("legal_deadline")) if w)


def _back_before_the_window_closes(s, rule: str, work_day: str, deadline: str) -> None:
    """The house rule for work nobody can confirm (states._follow, FOLLOW_UP_MARGIN): the wait falls due FOLLOW_UP_MARGIN
    days before the item's deadline, never before the work's own day. From the next day the item is Work now, a
    follow-up, while a window is open, and it is lost to the deadline only the day after the last one closed: never from
    Waiting straight to Expired."""
    due = max(after(deadline, -states.FOLLOW_UP_MARGIN), work_day)
    x = st(s, due)
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", rule, due), (x["rule"], x["follow_up_on"], x["state_basis"])
    y = st(s, after(due))
    assert (y["work_state"], y["rule"], y["follow_up_on"]) == ("work_now", "follow_up_due", due), (y["rule"], y["state_basis"])
    last = _last_open(y)
    assert last >= deadline, (last, deadline)
    z = st(s, last)
    assert (z["work_state"], z["rule"]) == ("work_now", "follow_up_due"), (last, z["rule"], z["state_basis"])
    gone = st(s, after(last))
    assert (gone["work_state"], gone["rule"]) == ("expired", "work_unanswered_expired"), (after(last), gone["rule"], gone["state_basis"])


def payer_takeback(s, *, payer: str, group: str, kind: str, cfi: str = "12") -> str:
    """takeback() under another payer: `payer` paid 99213 $34.00 on Mar 28 and took it back on Apr 20 (WO naming the
    claim). The item is dated by that payer's own window for disputing it (codes.appeal_rule, as detection dates a
    TAKEBACK). Returns the window's last day."""
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-28", payer=payer, claims=[
        {"pcn": F.claim_id(1), "cfi": cfi, "lines": [ln("99213", 150, 34.00, [("CO", "45", 66.00), ("PR", "3", 50)], allowed=84.00)]}])
    remit(s, trace=F.check_no(2), paid_on=TB, payer=payer,
          claims=[{"pcn": F.claim_id(9), "cfi": cfi, "lines": [ln("99212", 90, 50, [("CO", "45", 40)])]}],
          plb=[("WO", f"Q{F.claim_id(1)}/123456789012345", 34.00)])
    rule = codes.appeal_rule(group, kind)
    end, legal = codes.window_end(TB, rule), codes.legal_deadline(TB, rule)
    item(s, signal="TAKEBACK", category="fees", actionable="review", title="99213 paid, then taken back", line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk, payment_date=TB, paid_cents=3400, expected_cents=3400, shortfall_cents=3400,
         payer_name=payer, payer_group=group, payer_kind=kind, carc=None, appeal_deadline=end,
         legal_deadline=legal if legal and legal > end else None, deadline_basis=rule.get("label"),
         evidence={"taken_back": {"date": TB, "cents": 3400, "payer": payer, "reasons": ["WO"]}, "reference": "WO"})
    return end


def payer_tb_ema(s, ledger, tmp_path, name: str, row: dict, aging: dt.date) -> None:
    """tb_ema() with EMA's own name for the payer: the payment, the takeback, a first A/R of Apr 10 without the line, then
    the A/R of `aging` with the row given."""
    load(s, ledger, tmp_path, [charge(F.link_no(1), primary=name), pay(F.link_no(1), F.check_no(1), 34.00, payer=name),
                               pay(F.link_no(1), F.check_no(2), -34.00, posted=dt.date(2026, 4, 22), payer=name),
                               later(posted=dt.date(2026, 4, 10))], ar_rows=[other_row(dt.date(2026, 4, 10))])
    load(s, ledger, tmp_path, [later(posted=aging)], ar_rows=[row, other_row(aging)])


KY_MEDICAID = ("KY MEDICAID TEST", "Medicaid KY", "medicaid", "KY Medicaid Test")


@pytest.mark.parametrize("payer, group, kind, name, call, aging", [
    # Kentucky Medicaid: 30 days from the takeback (May 20), its own last day 5 days later
    (*KY_MEDICAID, "4/27/26", dt.date(2026, 5, 4)),
    # Anthem Medicaid: 60 days (Jun 19)
    ("BLUE CROSS TEST", "Anthem / BCBS", "medicaid", P["bcbs"], "5/10/26", dt.date(2026, 5, 18)),
    # Anthem Medicare Advantage: 120 days (Aug 18)
    ("BLUE CROSS TEST", "Anthem / BCBS", "medicare_advantage", P["bcbs"], "7/10/26", dt.date(2026, 7, 13)),
], ids=["kentucky_medicaid_30_days", "anthem_medicaid_60_days", "anthem_medicare_advantage_120_days"])
def test_k706_1_a_takeback_waiting_on_a_call_is_back_on_work_now_before_its_window_closes(store, ledger, tmp_path, payer, group, kind,
                                                                                          name, call, aging):
    """A takeback whose dispute window, by the payer's own rule, closes inside a call's usual answer time. The billing note
    of the call is work nobody can confirm, so the wait falls due two weeks before the window closes (as _follow caps a
    call note on any other item). From the next day the takeback is Work now, a follow-up with the payer, until the last
    window closes; then it is lost to the deadline. On 82aab6d it waited a call's whole answer time past the window and
    went from Waiting straight to Expired."""
    end = payer_takeback(store, payer=payer, group=group, kind=kind, cfi="MC" if kind == "medicaid" else "12")
    payer_tb_ema(store, ledger, tmp_path, name, line_row(note=f"{CALLED} {call}", aging=aging, primary=name), aging)
    m, dd_, yy = (int(p) for p in call.split("/"))
    called = dt.date(2000 + yy, m, dd_).isoformat()
    # the call's usual answer time runs past the margin day: only the house rule brings the item back in time
    assert after(called, states.response_days(store.conn, group, "call")) > after(end, -states.FOLLOW_UP_MARGIN)
    _back_before_the_window_closes(store, "takeback_call_pending", called, end)


@pytest.mark.parametrize("first", [102, 130, 140])
def test_k706_1_a_new_claim_is_followed_up_until_the_last_day_of_the_payer_it_went_to(store, ledger, tmp_path, first):
    """Medicare KY denied CO-109 on day 26 (Mar 28; its appeal ends Jul 26, day 146). EMA's A/R first shows the new claim to Blue Cross, Payment
    Pending, on day 102 (Jun 12), day 130 (Jul 10) or day 140 (Jul 20), and Blue Cross's usual answer time runs past Jul 26. On 82aab6d the item
    waited past that day and was lost the day after its wait. Since 29 Dec 2026 a claim another payer has to get is dated by that payer's own last
    day, a year from the service here: Medicare's appeal ends nothing. The wait runs to Blue Cross's usual answer day; the item is work again two
    weeks before Blue Cross's last day at the latest, whatever EMA's reports show; and it is lost the day after that day."""
    denial(store)
    ema(store, ledger, tmp_path, [new_claim(aging=dd(first), primary=P["bcbs"])])
    due, last = after(d(first), wait_on(store, "Anthem / BCBS")), "2027-03-02"
    assert due > d(146)
    x = st(store, due)
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", due), x["state_basis"]
    y = st(store, after(due))           # (EMA's reports end before that answer was due: what came since is not known yet)
    assert (y["work_state"], y["rule"]) == ("cant_check", "cant_check_files_end"), y["state_basis"]
    for day_ in (after(last, -states.FOLLOW_UP_MARGIN), last):
        z = st(store, day_)
        assert (z["work_state"], z["rule"]) == ("work_now", "follow_up_due"), (day_, z["rule"], z["state_basis"])
    gone = st(store, after(last))
    assert (gone["work_state"], gone["rule"], gone["closed_on"]) == ("expired", "work_unanswered_expired", last), gone["state_basis"]


def test_k706_1_a_new_claim_wait_ends_two_weeks_before_the_last_day_of_the_payer_it_went_to(store, ledger, tmp_path):
    """The claim on EMA's A/R is work nobody can confirm, so its wait falls due two weeks before the last day it could still be sent
    (states.margin_cap). The VA's network takes a claim for 180 days from the service, to Aug 29. First on the A/R of Jul 10, its usual answer
    time runs past Aug 15: the wait ends that day, and nobody finds out too late that the claim never arrived."""
    denial(store)
    ema(store, ledger, tmp_path, [new_claim(aging=dd(130), primary=P["va"])])
    due = after(d(180), -states.FOLLOW_UP_MARGIN)
    assert after(d(130), wait_on(store, "VA Community Care")) > due
    x = st(store, due)
    assert (x["work_state"], x["rule"], x["follow_up_on"], x["deadline"]) == ("waiting", "new_claim_pending_in_ema", due, d(180)), x["state_basis"]
    y = st(store, after(due))
    assert (y["work_state"], y["rule"], y["follow_up_on"]) == ("work_now", "follow_up_due", due), (y["rule"], y["state_basis"])
    gone = st(store, "2026-12-01")      # (its rule counts the 180 days from the other payer's answer too: to Sep 24)
    assert (gone["work_state"], gone["closed_on"]) == ("expired", "2026-09-24"), (gone["closed_on"], gone["state_basis"])


def test_k706_1_a_claim_made_after_its_payers_last_day_still_gets_its_usual_answer_time(store, ledger, tmp_path):
    """The VA's network took the claim until Aug 29; EMA's A/R first showed one to it on Sep 8. That day no longer cuts the wait short: the answer
    (paid by an exception, or refused as late) is what decides, and the payer that refused first can be asked for months more."""
    denial(store, deadline=d(400))
    ema(store, ledger, tmp_path, [new_claim(aging=dd(190), primary=P["va"])])
    due = after(d(190), wait_on(store, "VA Community Care"))
    x = st(store, after(d(190)))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", due), (x["follow_up_on"], x["state_basis"])


@pytest.mark.parametrize("first, until", [(170, 177), (176, None), (180, None)])
def test_k706_1_a_claim_made_near_its_payers_last_day_is_not_asked_about_the_next_day(store, ledger, tmp_path, first, until):
    """The VA's network takes a claim until day 180. One first seen on EMA's A/R ten days before is asked about a week later, while it can still
    be sent again; one seen later went in time all the same, so it gets the payer's usual time (29 Dec 2026)."""
    denial(store)
    ema(store, ledger, tmp_path, [new_claim(aging=dd(first), primary=P["va"])])
    due = d(until) if until else after(d(first), wait_on(store, "VA Community Care"))
    x = st(store, after(d(first)))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", due), (x["follow_up_on"], x["state_basis"])


def test_k706_1_a_claim_made_after_its_payers_last_day_is_looked_at_before_the_refusals_own_last_day(store, ledger, tmp_path):
    """The VA's network took a claim until day 180, and this one was first seen on day 185: it may come back as late. The refusal itself can be
    disputed until day 210, so the item is back two weeks before that, not a whole answer time later."""
    denial(store, deadline=d(210))
    ema(store, ledger, tmp_path, [new_claim(aging=dd(185), primary=P["va"])])
    x = st(store, d(186))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", d(196)), (x["follow_up_on"], x["state_basis"])


def test_k706_1_a_claim_of_unknown_age_near_its_payers_last_day_is_asked_about_at_once(store, ledger, tmp_path):
    """The same claim, already on the first A/R on file: nobody knows how long it has been out, so it gets no week of its own."""
    denial(store)
    load(store, ledger, tmp_path, [charge(F.link_no(1), primary=P["medicare"]), later(posted=dd(170))],
         ar_rows=[new_claim(aging=dd(170), primary=P["va"]), other_row(dd(170))])
    x = st(store, d(171))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("work_now", "follow_up_due", d(170)), (x["follow_up_on"], x["state_basis"])


def test_k706_1_a_call_made_after_the_takebacks_last_day_waits_its_usual_time(store, ledger, tmp_path):
    """Kentucky Medicaid's 30 days to dispute the takeback ended on May 20. The biller called on May 22: no wait can cost that window any more, so
    the call gets the usual time for an answer."""
    end = payer_takeback(store, payer=KY_MEDICAID[0], group=KY_MEDICAID[1], kind=KY_MEDICAID[2], cfi="MC")
    assert end == "2026-05-20", end
    aging = dt.date(2026, 5, 25)
    payer_tb_ema(store, ledger, tmp_path, KY_MEDICAID[3], line_row(note=f"{CALLED} 5/22/26", aging=aging, primary=KY_MEDICAID[3]), aging)
    usual = after("2026-05-22", states.response_days(store.conn, KY_MEDICAID[1], "call"))
    x = st(store, "2026-05-26")
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "takeback_call_pending", usual), (x["rule"], x["follow_up_on"], x["state_basis"])


def test_a_claim_on_emas_ar_names_the_right_plan_and_is_asked_about_before_another_goes(store, ledger, tmp_path):
    """EMA's A/R shows a claim to another payer made since the refusal, denied from the start: that payer is the one to work with, whatever
    first payer the refused claim's own line still names, and "no claim to it on file" would send the claim a second time."""
    from remitwatch import story
    denial(store)
    ema(store, ledger, tmp_path, [new_claim(status="Denied")])
    got = story.explain(store.conn, "F1", ledger=ledger, today=d(60))
    got = got.get("explain", got)
    said = " ".join([got["verdict"]["sentence"], got["next_step"]["action"], *got["next_step"]["steps"]])
    assert got["next_step"]["action"].startswith("Send the claim to Testcare Health"), said
    assert "EMA's A/R shows a claim to Testcare Health since Apr 16, 2026 and no answer is on file: ask it about that claim before sending another." in said, said
    assert "no claim to it on file" not in said and "First look in EMA for a claim" not in said, said


def test_k706_1_a_later_follow_up_date_a_person_set_in_ema_keeps_its_day(store, ledger, tmp_path):
    """A follow-up date a person set in EMA, later than the call's own answer time, is that person's: the takeback waits
    until it, as _follow keeps a person's date, never cut back to the margin day."""
    payer, group, kind, name = KY_MEDICAID
    payer_takeback(store, payer=payer, group=group, kind=kind, cfi="MC")
    payer_tb_ema(store, ledger, tmp_path, name, line_row(note=f"{CALLED} 4/27/26", primary=name, follow=dt.date(2026, 6, 15)),
                 dt.date(2026, 5, 4))
    x = st(store, "2026-05-20")
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "takeback_call_pending", "2026-06-15"), (x["rule"], x["state_basis"])


def test_k706_1_control_a_call_note_on_a_denial_falls_due_14_days_before_its_deadline(store, ledger, tmp_path):
    """Control (the same on 82aab6d): the same call note on an ordinary denial with the same deadline (May 20) is capped
    by _follow's FOLLOW_UP_MARGIN: due May 6, Work now on May 15."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[
        {"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("CO", "50", 150)], lcn="1")]}])
    item(store, signal="DENIED_MEDICAL_NECESSITY", carc="50", payment_date="2026-03-28", appeal_deadline="2026-05-20",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, ema_link=F.link_no(1))
    load(store, ledger, tmp_path, [charge(F.link_no(1)), later(posted=dt.date(2026, 4, 10))], ar_rows=[other_row(dt.date(2026, 4, 10))])
    load(store, ledger, tmp_path, [later(posted=dt.date(2026, 5, 4))],
         ar_rows=[line_row(note=f"{CALLED} 4/27/26", status="Denied"), other_row(dt.date(2026, 5, 4))])
    x = st(store, "2026-05-15")
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("work_now", "follow_up_due", "2026-05-06"), x["state_basis"]
    assert states.FOLLOW_UP_MARGIN == 14


# ----------------------------------------------- K706-2: a claim-level denial waits only when every service is pending
def claim_denial(s) -> str:
    """Medicare KY denied a whole claim of two services CO-109 on day 26 (99213 $150, 11102 $120): one claim-level item."""
    tk = remit(s, trace=F.check_no(1), paid_on=d(26), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": d(5), "status": "4",
         "lines": [ln("99213", 150, 0, [("CO", "109", 150)], lcn="1"), ln("11102", 120, 0, [("CO", "109", 120)], lcn="2")]}])
    item(s, signal="CLAIM_DENIED_UNPAID", category="denial", severity="medium", actionable="review", carc="109", rarc=None,
         procedure_code=None, billed_code=None, charge_cents=27000, expected_cents=27000, shortfall_cents=27000,
         payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", payment_date=d(26), appeal_deadline=d(146),
         deadline_basis=MBASIS, ema_link=F.link_no(1), line_key=None, claim_key=f"{tk}-0", transaction_key=tk,
         title="Claim denied (109) and never paid: 11102, 99213",
         evidence={"codes": ["11102", "99213"], "unpaid": [["11102", SVC.isoformat()], ["99213", SVC.isoformat()]]})
    return tk


def claim_ema(s, ledger, tmp_path, *ars) -> None:
    """EMA's side of the claim: its two lines (Medicare on file) and a first A/R of day 30 without them, then the A/Rs
    given (each a list of rows, oldest first)."""
    load(s, ledger, tmp_path, [charge(F.link_no(1), primary=P["medicare"]),
                               charge(F.link_no(1), cpt="11102", amount=120, primary=P["medicare"]), later(posted=dd(30))],
         ar_rows=[other_row(dd(30))])
    for rows in ars:
        aging = max(r["Aging Date"] for r in rows)
        load(s, ledger, tmp_path, [later(posted=aging)], ar_rows=list(rows) + [other_row(aging)])


@pytest.mark.parametrize("case", ["left_on_the_denied_claim", "on_a_claim_denied_from_the_start", "on_a_claim_denied_after_pending"])
def test_k706_2_a_claim_level_denial_does_not_wait_whole_on_one_services_new_claim(store, ledger, tmp_path, case):
    """A partial rebill, one status per claim as EMA keeps it: 99213 went on a new claim (C002) to Testcare Health, Payment
    Pending, and 11102 stayed on Medicare's denied claim (C001, Denied, $120 open), or went on a claim of its own (C003)
    that Testcare Health denied from the start, or denied after it was Payment Pending. The whole $270 item never waits
    on Testcare Health for 99213 alone. A service the new payer denied after it was pending is that payer's denial to
    work (new_claim_denied_in_ema); otherwise the usual rules decide, and the words name the new claim (K706-3). On
    82aab6d the whole item waited on Testcare Health until Jun 7."""
    from remitwatch import story
    claim_denial(store)
    pend = new_claim()
    if case == "left_on_the_denied_claim":
        claim_ema(store, ledger, tmp_path, [pend, new_claim(sub=1, cpt="11102", balance=120.0, status="Denied", primary=P["medicare"])])
        today = d(50)
    elif case == "on_a_claim_denied_from_the_start":
        claim_ema(store, ledger, tmp_path, [pend, new_claim(sub=3, cpt="11102", balance=120.0, status="Denied")])
        today = d(50)
    else:
        claim_ema(store, ledger, tmp_path, [pend, new_claim(sub=3, cpt="11102", balance=120.0)],
                  [new_claim(aging=dd(60)), new_claim(sub=3, cpt="11102", balance=120.0, status="Denied", aging=dd(60))])
        today = d(62)
    x = st(store, today)
    if case == "on_a_claim_denied_after_pending":
        assert (x["work_state"], x["rule"], x["route"]) == ("work_now", "new_claim_denied_in_ema", "call"), (x["rule"], x["state_basis"])
        assert "Testcare Health" in x["state_basis"] and "Denied" in x["state_basis"], x["state_basis"]
        assert x["work"]["kind"] == "new_claim" and x["evidence"][0]["kind"] == "new_claim_denied", (x["work"], x["evidence"])
        return
    assert (x["work_state"], x["rule"]) == ("work_now", "open"), (case, x["rule"], x["follow_up_on"], x["state_basis"])
    # the new claim is still a day of work, and the words name it, never 'nobody has worked it'
    assert d(45) in x["work_days"], x["work_days"]
    claim = ("EMA shows a new claim to Testcare Health, Payment Pending, without 11102" if case == "left_on_the_denied_claim" else
             "EMA shows a new claim to Testcare Health, Denied: work its answer")
    out = story.explain(store.conn, "F1", ledger=None, today=today)
    for words in (x["state_basis"], out["verdict"]["sentence"]):
        assert "nobody has worked it" not in words and claim in words, (case, words)
    plain_verdict(out)


@pytest.mark.parametrize("claims", ["one_claim", "two_claims"])
def test_k706_2_a_claim_level_denial_with_every_service_pending_on_the_new_claim_still_waits(store, ledger, tmp_path, claims):
    """Control: both services went to Testcare Health, Payment Pending, on one new claim (C002), or on two (99213 on C002,
    11102 on C003). The whole item waits on Testcare Health, for the $270 on its new claims."""
    claim_denial(store)
    claim_ema(store, ledger, tmp_path, [new_claim(), new_claim(sub=2 if claims == "one_claim" else 3, cpt="11102", balance=120.0)])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "new_claim_pending_in_ema", after(d(45), wait_on(store))), \
        (x["rule"], x["state_basis"])
    on = "a new claim" if claims == "one_claim" else "new claims"
    assert x["evidence"][0]["kind"] == "new_claim_pending" and f"$270.00 on {on} to Testcare Health" in x["evidence"][0]["text"], \
        x["evidence"]


@pytest.mark.parametrize("case", ["denied_after_pending", "denied_from_the_start"])
def test_k706_2_a_claim_level_denial_whose_new_claim_was_denied_whole(store, ledger, tmp_path, case):
    """Controls: the new claim with both services, denied by Testcare Health after it was Payment Pending (its denial to
    work: new_claim_denied_in_ema), or denied from the start (the usual rules, the new claim named)."""
    claim_denial(store)
    if case == "denied_after_pending":
        claim_ema(store, ledger, tmp_path, [new_claim(), new_claim(cpt="11102", balance=120.0)],
                  [new_claim(aging=dd(60), status="Denied"), new_claim(cpt="11102", balance=120.0, status="Denied", aging=dd(60))])
        x = st(store, d(62))
        assert (x["work_state"], x["rule"]) == ("work_now", "new_claim_denied_in_ema"), (x["rule"], x["state_basis"])
    else:
        claim_ema(store, ledger, tmp_path, [new_claim(status="Denied"), new_claim(cpt="11102", balance=120.0, status="Denied")])
        x = st(store, d(50))
        assert (x["work_state"], x["rule"]) == ("work_now", "open"), (x["rule"], x["state_basis"])
        assert "EMA shows a new claim to Testcare Health, Denied: work its answer" in x["state_basis"], x["state_basis"]


# ------------------------------------------- K706-3: the words of an open item the new claim gave a day of work
@pytest.mark.parametrize("case", ["coordination_22", "written_off_at_posting", "answered_on_its_835"])
def test_k706_3_an_open_item_with_a_new_claim_never_reads_nobody_worked_it(store, ledger, tmp_path, case):
    """A new claim to Testcare Health no rule holds the item on, with the other words an open item can have: a
    coordination-of-benefits denial (CO-22: the story's own sentence for it), a denial EMA's posting rule wrote off the day
    the remittance posted ('nobody worked it' in the basis and the story), and Testcare Health's answer of the new claim
    on its 835 (no received date: the item is open). The basis and the verdict name the new claim, its payer and its
    status, never 'nobody worked it'."""
    from remitwatch import story
    if case == "coordination_22":
        denial(store, reason=("CO", "22"))
        ema(store, ledger, tmp_path, [new_claim(status="Denied")])
        claim = "EMA shows a new claim to Testcare Health, Denied: work its answer"
    elif case == "written_off_at_posting":
        denial(store)
        load(store, ledger, tmp_path, [charge(F.link_no(1), primary=P["medicare"]), pay(F.link_no(1), F.check_no(1), 0, payer=P["medicare"]),
                                       adj(F.link_no(1), "CO-109", 150, payer=P["medicare"]), later(posted=dd(30))], ar_rows=[other_row(dd(30))])
        load(store, ledger, tmp_path, [later(posted=dd(45))], ar_rows=[new_claim(status="Denied"), other_row(dd(45))])
        claim = "EMA shows a new claim to Testcare Health, Denied: work its answer"
    else:
        denial(store)
        ema(store, ledger, tmp_path, [new_claim(aging=dd(60))])
        remit(store, trace=F.check_no(2), paid_on=d(58), payer="TESTCARE HEALTH", claims=[
            {"pcn": F.claim_id(1, sub=2), "status": "4", "lines": [ln("99213", 150, 0, [("CO", "97", 150)])]}])
        claim = f"EMA shows a new claim to Testcare Health, Payment Pending; Testcare Health answered it on {states.day(d(58))}: work its answer"
    today = d(62) if case == "answered_on_its_835" else d(50)
    x = st(store, today)
    assert (x["work_state"], x["rule"]) == ("work_now", "open"), (case, x["rule"], x["state_basis"])
    out = story.explain(store.conn, "F1", ledger=None, today=today)
    for words in (x["state_basis"], out["verdict"]["sentence"]):
        assert "nobody" not in words and claim in words, (case, words)
    plain_verdict(out)
    if case == "written_off_at_posting":
        # EMA's posting rule's write-off is named as before, without its 'nobody worked it'
        assert "EMA's posting rule wrote it off the day the remittance posted" in x["state_basis"], x["state_basis"]
        assert "EMA's posting rule wrote off the denial" in out["verdict"]["sentence"], out["verdict"]["sentence"]


# --------------------------------------------------------- K706-4: a Medicare takeback under EMA's own Medicare name
def medicare_takeback(s, *, payer: str = MEDICARE, group: str = MCARE, kind: str = "medicare") -> str:
    """Medicare KY paid 99213 $34.00 on Mar 28 and took it back on Apr 20 (WO naming the claim): the TAKEBACK item (or the
    same under another payer: a Medicare Advantage plan)."""
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-28", payer=payer, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "lines": [ln("99213", 150, 34.00, [("CO", "45", 66.00), ("PR", "3", 50)], allowed=84.00)]}])
    remit(s, trace=F.check_no(2), paid_on=TB, payer=payer,
          claims=[{"pcn": F.claim_id(9), "cfi": "MB", "lines": [ln("99212", 90, 50, [("CO", "45", 40)])]}],
          plb=[("WO", f"Q{F.claim_id(1)}/123456789012345", 34.00)])
    item(s, signal="TAKEBACK", category="fees", actionable="review", title="99213 paid, then taken back", line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk, payment_date=TB, paid_cents=3400, expected_cents=3400, shortfall_cents=3400,
         payer_name=payer, payer_group=group, payer_kind=kind, deadline_basis=MBASIS, carc=None, appeal_deadline="2026-08-18",
         evidence={"taken_back": {"date": TB, "cents": 3400, "payer": payer, "reasons": ["WO"]}, "reference": "WO"})
    return tk


@pytest.mark.parametrize("case", ["medicare", "medicare_advantage", "other_payer", "no_note"])
def test_k706_4_a_call_after_a_medicare_takeback_waits_on_medicare_under_emas_own_medicare_name(store, ledger, tmp_path, case):
    """Medicare KY (CGS J15) took $34.00 back on Apr 20. EMA's A/R of May 4 lists the line on Medicare's own claim (C001)
    under EMA's own name for Medicare, which falls in Medicare (other), Payment Pending, under a call note dated Apr 27.
    Two traditional Medicare groups are one payer here, as in rule (a)'s _not_the_denier: the call is the takeback's work,
    and it waits on Medicare as a Blue Cross takeback does. On 82aab6d the row read as another payer's, and the item stayed
    Work now. Controls: a Medicare Advantage plan's takeback beside EMA's Medicare row (another company), the line on
    another payer's claim, and no note: each stays Work now ('find out why, then dispute')."""
    if case == "medicare_advantage":
        medicare_takeback(store, payer="HUMANA MEDICARE ADVANTAGE TEST", group="Humana Medicare Advantage", kind="medicare_advantage")
    else:
        medicare_takeback(store)
    load(store, ledger, tmp_path, [charge(F.link_no(1), primary=P["medicare"]), pay(F.link_no(1), F.check_no(1), 34.00, payer=P["medicare"]),
                                   pay(F.link_no(1), F.check_no(2), -34.00, posted=dt.date(2026, 4, 22), payer=P["medicare"]),
                                   later(posted=dt.date(2026, 4, 10))], ar_rows=[other_row(dt.date(2026, 4, 10))])
    row = line_row(note=None if case == "no_note" else f"{CALLED} 4/27/26", primary=TCARE if case == "other_payer" else P["medicare"])
    load(store, ledger, tmp_path, [later(posted=dt.date(2026, 5, 4))], ar_rows=[row, other_row(dt.date(2026, 5, 4))])
    grp = store.conn.execute("SELECT payer_group FROM ema_ar WHERE cpt='99213'").fetchone()[0]
    assert grp == ("Testcare Health" if case == "other_payer" else "Medicare (other)"), grp
    x = st(store, "2026-05-06")
    if case == "medicare":
        follow = after("2026-04-27", states.response_days(store.conn, MCARE, "call"))
        assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "takeback_call_pending", follow), (x["rule"], x["state_basis"])
        assert "Medicare KY (CGS J15)" in x["state_basis"], x["state_basis"]
    else:
        assert (x["work_state"], x["rule"]) == ("work_now", "fees"), (case, x["rule"], x["state_basis"])
