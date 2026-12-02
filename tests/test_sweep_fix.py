"""
The sweep of every listed item (2 Dec 2026): items on the billers' Work now that were already worked, decided or settled,
which the rules missed. Each pattern below has its rule (the specs of the sweep) and its tests:

  P1  EMA's claim action for a corrected claim kept an item a follow-up after every window closed, though no corrected
      claim reached the payer after its answer (the 837s), or the payer answered the last one: lost to the deadline
  P2  a decision not to appeal recorded in EMA's billing note: the person's decision (accepted), never Work now
  P3  EMA's A/R shows the share on the second payer's claim (Secondary coverage, Payment Pending): it waits for that payer
  P4  the second payer billed (837) a day or three before the first payer's payment date, or after an earlier answer the
      first payer later reprocessed, or with the first payer's answer in the claim's COB loop: billed, never 'never billed'
  P5  a whole-claim denial whose code the practice replaced on a corrected claim the payer paid: recoded, done

Worked once is never done: a newer payer answer, a new send or a person's To do brings an item back. Every patient,
claim, payer and amount is invented (the builders of tests/test_states.py and tests/ema_fixtures.py). Each test that
decides a state runs on the server's file store and on the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt

from remitwatch import codes, states
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import (P, SVC, S, _env, charge, event, item, later, ledger, line_key, ln, load, pay,  # noqa: F401
                               remit)

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"
MBASIS = codes.APPEAL_DEFAULTS["medicare"][1]
TESTCARE, TCARE = "TESTCARE HEALTH", "Testcare Health"      # a payer whose appeal window is the default 180 days
CORRECTED = "Corrected Claim Submission Electronic"


def d(n: int, base: dt.date = SVC) -> str:
    """The day n days after the date of service (S, Mar 2, 2026, unless another base is given)."""
    return (base + dt.timedelta(days=n)).isoformat()


def dd(n: int, base: dt.date = SVC) -> dt.date:
    return base + dt.timedelta(days=n)


def st(s, today: str, fid: str = "F1") -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def listed(x: dict, today: str) -> bool:
    """On the billers' Work now: work now, or waiting with its follow-up day reached."""
    return x["work_state"] == "work_now" or (x["work_state"] == "waiting" and (x.get("follow_up_on") or "") <= today)


def send(s, *, day: str, payer: str, payer_id: str, n: int = 1, sub: int = 1, freq: str = "1", code: str = "99213", svc: str = S,
         other_payer: str | None = None, other_paid: int | None = None, resp: str | None = None) -> None:
    """One 837 claim the practice sent (claims_837 and its line), as x12_837 keeps it: bill n, submission sub, and for a
    claim to a later payer the payer that answered before it (2330B) with what it paid (AMT*D, cents)."""
    from remitwatch import x12_837
    x12_837.ensure_schema(s.conn)
    cid = F.claim_id(n, sub=sub)
    key = f"K837-{day}-{payer_id}-{freq}-{n}-{sub}-{code}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id, "
                   "other_payer_name, other_paid_cents, payer_resp) VALUES (?,?,?,?,?,?,?,?,?)",
                   (key, cid, day, freq, payer, payer_id, other_payer, other_paid, resp))
    s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, service_date) "
                   "VALUES (?,?,?,?,?,?)", (key + "-1", key, cid, 1, code, svc))
    s.conn.commit()


def rows_of(x: dict, source: str) -> list[dict]:
    return [r for r in x["evidence"] if r.get("source") == source]


# ================================================================================================================= P1
B1 = dt.date(2025, 1, 6)        # P1's date of service: its windows close, and EMA's reports come, before the real today
S1 = B1.isoformat()


def b(n: int) -> str:
    return d(n, B1)


def p1_world(s, ledger, tmp_path, *, action: str = CORRECTED, report: int = 415, feed: int | None = 430) -> str:
    """Medicare KY answered 88331-59 ($90.44) CO-16 MA130 on day 29, to the claim sent on day 22. EMA's claim action on
    the line is already on the first Production report (day `report`): its own date is unknown. Another bill's claim
    carries the 837 feed to day `feed` (None: the feed ends with this bill's own send)."""
    send(s, day=b(22), payer=MEDICARE, payer_id="MCR15", code="88331", svc=S1)
    tk = remit(s, trace=F.check_no(1), paid_on=b(29), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": b(24),
         "lines": [ln("88331", 90.44, 0, [("CO", "16", 90.44)], rmk=("MA130",), lcn="1", mods="59", svc=S1)]}])
    item(s, signal="DENIED_MISSING_INFO", carc="16", rarc="MA130", procedure_code="88331", billed_code="88331", modifiers="59",
         service_date=S1, charge_cents=9044, expected_cents=9044, shortfall_cents=9044, payer_name=MEDICARE, payer_group=MCARE,
         payer_kind="medicare", payment_date=b(29), appeal_deadline=b(149), deadline_basis=MBASIS, actionable="correct_and_resubmit",
         line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    if feed is not None:
        send(s, day=b(feed), payer=MEDICARE, payer_id="MCR15", n=9, svc=S1)
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="88331", amount=90.44, action=action, status="Denied", svc=B1, payer=P["medicare"],
                                      primary=P["medicare"]),
                               pay(F.link_no(1), F.check_no(1), 0, cpt="88331", svc=B1, posted=dd(31, B1), payer=P["medicare"],
                                   primary=P["medicare"]),
                               later(posted=dd(report, B1))])
    return tk


def test_p1_a_corrected_claim_action_with_no_corrected_claim_sent_is_lost_once_every_window_closed(store, ledger, tmp_path):
    """54f25e43, c8a63667, f3d752f3: EMA's claim action says a corrected claim was sent, but no 837 of the bill reached
    Medicare after its answer of day 29, and every window has closed: the action is not work still at the payer. Lost to
    the deadline (expired, work_unanswered_expired) on the last window, right after the report that first showed the action
    as well as months later, never 'follow up' or 'waiting' on a claim that never went. The proof: the denial, the 837s
    ('none after the answer'), the action and the report that first showed it, the last window."""
    p1_world(store, ledger, tmp_path)
    for today in (b(420), b(520)):
        x = st(store, today)
        assert (x["work_state"], x["rule"]) == ("expired", "work_unanswered_expired"), (today, x["rule"], x["state_basis"])
        lw = x["last_window"]["date"]
        assert x["closed_on"] == lw and lw < today and not listed(x, today)
        assert "lost to the deadline" in x["state_basis"] and "corrected claim" in x["state_basis"], x["state_basis"]
        assert any("none after the answer of" in r["text"] for r in rows_of(x, "837")), x["evidence"]
        assert any("CO-16" in r["text"] and "MA130" in r["text"] for r in rows_of(x, "835")), x["evidence"]
        assert any(CORRECTED in r["text"] for r in rows_of(x, "production")), x["evidence"]
        assert any(r.get("kind") == "window" and r.get("date") == lw for r in x["evidence"]), x["evidence"]
    # the words a person reads: plain, and nothing to recover
    from remitwatch import story
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today=b(420))
    plain(out)
    assert out["next_step"]["route"] == "nothing" and "lost to the deadline" in out["next_step"]["action"], out["next_step"]


def test_p1_b_a_corrected_claim_under_another_code_that_the_payer_answered_is_lost_too(store, ledger, tmp_path):
    """The corrected claim (837, frequency 7, day 200) billed the service as 88332, and Medicare answered it CO-16 on day
    230: the corrected claim reached the payer and was answered, and every window closed. Lost to the deadline, the send
    and its answer as proof. Control: with no answer to that corrected claim, it may still be at the payer: a follow-up."""
    p1_world(store, ledger, tmp_path)
    send(store, day=b(200), payer=MEDICARE, payer_id="MCR15", freq="7", code="88332", svc=S1)
    x = st(store, b(520))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["rule"], x["state_basis"])
    remit(store, trace=F.check_no(3), paid_on=b(230), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "freq": "7", "received": b(202),
         "lines": [ln("88332", 90.44, 0, [("CO", "16", 90.44)], lcn="1", svc=S1)]}])
    y = st(store, b(520))
    assert (y["work_state"], y["rule"]) == ("expired", "work_unanswered_expired"), (y["rule"], y["state_basis"])
    assert y["state_basis"].startswith("The payer answered the corrected claim"), y["state_basis"]
    assert any(r.get("kind") == "answer" and r.get("date") == b(230) for r in y["evidence"]), y["evidence"]


def test_p1_a_a_payers_answer_after_the_report_brings_it_back_to_work(store, ledger, tmp_path):
    """Worked once is never done: Medicare answered the claim again after the report that first showed the action (a new
    835, CO-50): the answer is worked (work_answered), never lost."""
    p1_world(store, ledger, tmp_path)
    remit(store, trace=F.check_no(2), paid_on=b(425), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": b(24), "lines": [ln("88331", 90.44, 0, [("CO", "50", 90.44)], lcn="1", svc=S1)]}])
    x = st(store, b(430))
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (x["rule"], x["state_basis"])


def test_p1_a_a_new_send_of_the_bill_or_a_persons_to_do_brings_it_back(store, ledger, tmp_path):
    """A person who sets the item To do after the action's report decides it is work (a person's decision is never
    overwritten by an automatic one). A new 837 of the bill to Medicare after that report is a claim at the payer: it waits
    for its answer, never lost."""
    p1_world(store, ledger, tmp_path)
    event(store, "F1", "manual", at=f"{b(417)}T15:00:00+00:00", frm="in_progress", to="open")
    x = st(store, b(420))
    assert x["work_state"] != "expired", (x["rule"], x["state_basis"])
    store.conn.execute("DELETE FROM finding_events")
    store.conn.commit()
    assert st(store, b(420))["work_state"] == "expired"
    send(store, day=b(418), payer=MEDICARE, payer_id="MCR15", freq="7", code="88331", svc=S1)
    y = st(store, b(420))
    assert y["work_state"] == "waiting" and y["follow_up_on"] > b(420), (y["rule"], y["state_basis"])


def test_p1_b_a_resend_the_payer_answered_before_its_denial_is_no_corrected_claim_at_the_payer(store, ledger, tmp_path):
    """904e7a87: the claim was sent on day 1 and again on day 43; the payer answered OA-18 on day 48 and CO-97 on day 55
    (the item). EMA's action, first on the report of day 395, says a corrected claim; no 837 went after day 55, and every
    window closed (the payer's 180 days): lost to the deadline, never a follow-up of a claim that never went."""
    send(store, day=b(1), payer=TESTCARE, payer_id="TC001", code="99212", svc=S1)
    send(store, day=b(43), payer=TESTCARE, payer_id="TC001", code="99212", svc=S1)
    remit(store, trace=F.check_no(1), paid_on=b(48), payer=TESTCARE, claims=[
        {"pcn": F.claim_id(1), "received": b(44), "lines": [ln("99212", 120, 0, [("OA", "18", 120)], lcn="1", mods="25", svc=S1)]}])
    tk = remit(store, trace=F.check_no(2), paid_on=b(55), payer=TESTCARE, claims=[
        {"pcn": F.claim_id(1), "received": b(44), "lines": [ln("99212", 120, 0, [("CO", "97", 120)], lcn="1", mods="25", svc=S1)]}])
    item(store, signal="EM_BUNDLED_MOD25", category="bundling", carc="97", procedure_code="99212", billed_code="99212", modifiers="25",
         service_date=S1, charge_cents=12000, expected_cents=6500, shortfall_cents=6500, payer_name=TESTCARE, payer_group=TCARE,
         payer_kind="other", payment_date=b(55), appeal_deadline=b(180), deadline_basis="Default 180 days", line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    send(store, day=b(398), payer=TESTCARE, payer_id="TC001", n=9, svc=S1)
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99212", amount=120, action=CORRECTED, status="Denied", svc=B1,
                                          payer=P["commercial"], primary=P["commercial"]),
                                   pay(F.link_no(1), F.check_no(2), 0, cpt="99212", svc=B1, posted=dd(57, B1), payer=P["commercial"],
                                       primary=P["commercial"]),
                                   later(posted=dd(395, B1))])
    x = st(store, b(399))
    assert (x["work_state"], x["rule"]) == ("expired", "work_unanswered_expired"), (x["rule"], x["state_basis"])
    assert x["closed_on"] == x["last_window"]["date"] < b(399)
    assert any("none after the answer of" in r["text"] for r in rows_of(x, "837")), x["evidence"]


def test_p1_c_a_corrected_claim_sent_with_no_answer_stays_a_follow_up(store, ledger, tmp_path):
    """Control: a corrected claim the 837s show went to Medicare on day 300 (after its answer) and was never answered is
    a claim at the payer: a follow-up past every window, never lost."""
    p1_world(store, ledger, tmp_path)
    send(store, day=b(300), payer=MEDICARE, payer_id="MCR15", freq="7", code="88331", svc=S1)
    x = st(store, b(520))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["rule"], x["state_basis"])


def test_p1_d_an_appeal_action_is_left_as_it_was(store, ledger, tmp_path):
    """Control: an appeal filed in time waits for its answer whatever the windows say: an 'Initial Appeal Electronic'
    action is not touched (a follow-up, as before)."""
    p1_world(store, ledger, tmp_path, action="Initial Appeal Electronic")
    x = st(store, b(520))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["rule"], x["state_basis"])


def test_p1_d_an_837_feed_that_ends_before_the_last_window_proves_nothing(store, ledger, tmp_path):
    """Control: the 837s on file end with the bill's own send of day 22, long before the last window: a corrected claim
    sent later would not be on file, so nothing proves that none went. A follow-up, as before."""
    p1_world(store, ledger, tmp_path, feed=None)
    x = st(store, b(520))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["rule"], x["state_basis"])


def test_p1_e_a_leap_day_service_and_a_year_end_window(store, ledger, tmp_path):
    """Edge dates: a service on Feb 29, 2024, answered CO-16 on Mar 28; the item's last window closes on Dec 31, 2024 (its
    own deadline); EMA's corrected-claim action first shows on the report of Dec 30 and the run is on Jan 2, 2025. Lost on
    Dec 31, never a day early: on Dec 31 the window is still open and the item is not lost."""
    base = dt.date(2024, 2, 29)
    svc = base.isoformat()
    send(store, day="2024-03-20", payer=TESTCARE, payer_id="TC001", code="17000", svc=svc)
    tk = remit(store, trace=F.check_no(1), paid_on="2024-03-28", payer=TESTCARE, claims=[
        {"pcn": F.claim_id(1), "received": "2024-03-21", "lines": [ln("17000", 95, 0, [("CO", "16", 95)], svc=svc, lcn="1",
                                                                     rmk=("N382",))]}])
    item(store, signal="DENIED_MISSING_INFO", carc="16", rarc="N382", procedure_code="17000", billed_code="17000", service_date=svc,
         charge_cents=9500, expected_cents=9500, shortfall_cents=9500, payer_name=TESTCARE, payer_group=TCARE, payer_kind="other",
         payment_date="2024-03-28", appeal_deadline="2024-12-31", deadline_basis="the payer's window", line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    send(store, day="2025-01-01", payer=TESTCARE, payer_id="TC001", n=9, svc=svc)
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="17000", amount=95, action=CORRECTED, status="Denied", svc=base,
                                          payer=P["commercial"], primary=P["commercial"]),
                                   pay(F.link_no(1), F.check_no(1), 0, cpt="17000", svc=base, posted=dt.date(2024, 3, 30),
                                       payer=P["commercial"], primary=P["commercial"]),
                                   later(posted=dt.date(2024, 12, 30))])
    on_31 = st(store, "2024-12-31")
    assert on_31["last_window"]["date"] == "2024-12-31", on_31["last_window"]
    assert on_31["work_state"] != "expired", (on_31["rule"], on_31["state_basis"])
    x = st(store, "2025-01-02")
    assert (x["work_state"], x["rule"], x["closed_on"]) == ("expired", "work_unanswered_expired", "2024-12-31"), (x["rule"], x["state_basis"])
