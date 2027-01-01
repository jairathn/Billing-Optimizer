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

import pytest

from remitwatch import codes, states
from tests import ema_fixtures as F
from tests.limits import every_limit_confirmed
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


def p1_world(s, ledger, tmp_path, *, action: str = CORRECTED, report: int = 415, feed: int | None = 430, sent: int = 22) -> str:
    """Medicare KY answered 88331-59 ($90.44) CO-16 MA130 on day 29, to the claim sent on day `sent` (22) that it received
    on day 24. EMA's claim action on the line is already on the first Production report (day `report`): its own date is
    unknown. Another bill's claim carries the 837 feed to day `feed` (None: the feed ends with this bill's own send)."""
    send(s, day=b(sent), payer=MEDICARE, payer_id="MCR15", code="88331", svc=S1)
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
    """Three of the sweep's four: EMA's claim action says a corrected claim was sent, but no 837 of the bill reached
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


def test_p1_a_the_claims_only_837_dated_the_day_after_the_payer_received_it_is_no_corrected_claim(store, ledger, tmp_path):
    """The claim's only 837 is dated day 25, the day after Medicare says it received the claim (day 24): an 837 is dated by
    the day its file was made, and in about one claim in forty on file that is the day after the received date. That send
    is the claim Medicare answered on day 29, not a corrected claim after it: no corrected claim reached the payer, and
    every window has closed. Lost to the deadline, as when the 837 is dated before the receipt."""
    p1_world(store, ledger, tmp_path, sent=25)
    x = st(store, b(420))
    assert (x["work_state"], x["rule"]) == ("expired", "work_unanswered_expired"), (x["rule"], x["state_basis"])
    assert x["state_basis"].startswith("No corrected claim reached the payer"), x["state_basis"]


def p1_sends(s, ledger, tmp_path, *, received: int, sends: tuple, start: int | None = None) -> None:  # noqa: F811
    """p1_world with the receipt and the bill's sends (day, frequency, payer id, payer name) as given, and, when `start` is
    given, another bill's claim on that day, so the 837 feed on file starts before the answer. Medicare answers 88331-59
    CO-16 MA130 on day 29, an original by its 835 (CLP09 1); EMA's corrected-claim action is first on the report of day
    415; the feed runs to day 430; every window has closed by day 420."""
    if start is not None:
        send(s, day=b(start), payer=MEDICARE, payer_id="MCR15", n=8, svc=S1)
    for day_, freq, pid, pname in sends:
        send(s, day=b(day_), payer=pname, payer_id=pid, code="88331", svc=S1, freq=freq)
    tk = remit(s, trace=F.check_no(1), paid_on=b(29), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": b(received), "freq": "1",
         "lines": [ln("88331", 90.44, 0, [("CO", "16", 90.44)], rmk=("MA130",), lcn="1", mods="59", svc=S1)]}])
    item(s, signal="DENIED_MISSING_INFO", carc="16", rarc="MA130", procedure_code="88331", billed_code="88331", modifiers="59",
         service_date=S1, charge_cents=9044, expected_cents=9044, shortfall_cents=9044, payer_name=MEDICARE, payer_group=MCARE,
         payer_kind="medicare", payment_date=b(29), appeal_deadline=b(149), deadline_basis=MBASIS, actionable="correct_and_resubmit",
         line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    send(s, day=b(430), payer=MEDICARE, payer_id="MCR15", n=9, svc=S1)
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="88331", amount=90.44, action=CORRECTED, status="Denied", svc=B1, payer=P["medicare"],
                                      primary=P["medicare"]),
                               pay(F.link_no(1), F.check_no(1), 0, cpt="88331", svc=B1, posted=dd(31, B1), payer=P["medicare"],
                                   primary=P["medicare"]),
                               later(posted=dd(415, B1))])


@pytest.mark.parametrize("received, sent, start", [(27, 28, None), (29, 30, 1)],
                         ids=["day_after_receipt_before_the_answer", "day_after_a_same_day_answer"])
def test_p1_a_replacement_sent_the_day_after_the_receipt_is_a_corrected_claim_still_at_the_payer(store, ledger, tmp_path,  # noqa: F811
                                                                                                received, sent, start):
    """The independent check of 5 Dec 2026. The original went on paper. Medicare received it on day `received` and answered
    it (an original, CLP09 1) on day 29. The bill's only 837 to Medicare is a replacement (frequency 7) dated the day after
    the receipt, which Medicare has not answered: a replacement is not the original Medicare answered, so a corrected claim
    did reach the payer and may still be there. A follow-up, never 'No corrected claim reached the payer'."""
    p1_sends(store, ledger, tmp_path, received=received, sends=((sent, "7", "MCR15", MEDICARE),), start=start)
    x = st(store, b(420))
    assert x["work_state"] != "expired" and not x["state_basis"].startswith("No corrected claim reached the payer"), (
        x["work_state"], x["rule"], x["state_basis"])


def test_p1_a_bill_to_another_payer_the_day_after_the_receipt_is_not_the_bills_own_claim(store, ledger, tmp_path):  # noqa: F811
    """The independent check of 5 Dec 2026. Medicare's own claim is not among the 837s (paper). The only 837 of the claim id
    went to another payer (Testcare) on day 25, the day after Medicare's receipt. That bill is not the claim Medicare
    received, so it never stands for it: P1 needs the bill's own claim to the payer among the 837s before it can say none
    went, and the item is never expired on another payer's bill."""
    p1_sends(store, ledger, tmp_path, received=24, sends=((25, "1", "TC001", TESTCARE),))
    x = st(store, b(420))
    assert x["work_state"] != "expired", (x["rule"], x["state_basis"], [r["text"] for r in rows_of(x, "837")])


def test_p1_a_same_day_answer_names_the_file_dated_the_day_after_as_the_claim_it_answered(store, ledger, tmp_path):  # noqa: F811
    """The independent check of 5 Dec 2026. Medicare received the claim on day 29 (Feb 4, 2025) and answered it that same
    day; the claim's only 837 is an original dated day 30, the day after: the claim Medicare answered, so no corrected claim
    reached the payer and the item is lost to the deadline. Its proof never says no 837 went after the answer while it
    lists one dated after it: it names the day-after file as the claim the payer answered."""
    p1_sends(store, ledger, tmp_path, received=29, sends=((30, "1", "MCR15", MEDICARE),), start=1)
    x = st(store, b(420))
    assert (x["work_state"], x["rule"]) == ("expired", "work_unanswered_expired"), (x["rule"], x["state_basis"])
    assert x["state_basis"].startswith(f"No corrected claim reached the payer: EMA's claim action says one was sent, but no 837 of "
                                       f"the bill went to {MCARE} after the claim the payer answered on Feb 4, 2025 (its file is "
                                       f"dated Feb 5, 2025, the day after the payer received it)"), x["state_basis"]
    text = [r["text"] for r in rows_of(x, "837") if r.get("kind") == "sends"]
    assert text and text[0].startswith(f"837 claim files of this bill to {MCARE}: sent on Feb 5, 2025; none after the one dated "
                                       "Feb 5, 2025, the claim the payer answered on Feb 4, 2025"), text
    assert not any("none after the answer" in t for t in text) and "after its answer of" not in x["state_basis"], (text, x["state_basis"])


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


def test_p1_b_a_resend_the_payer_answered_before_its_denial_is_no_corrected_claim_at_the_payer(store, ledger, tmp_path, monkeypatch):
    """The sweep's fourth: the claim was sent on day 1 and again on day 43; the payer answered OA-18 on day 48 and CO-97 on day 55
    (the item). EMA's action, first on the report of day 395, says a corrected claim; no 837 went after day 55, and every
    window closed (the payer's 180 days): lost to the deadline, never a follow-up of a claim that never went."""
    every_limit_confirmed(monkeypatch)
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


def test_p1_b_a_resend_the_payer_rejected_before_answering_an_earlier_claim_is_answered(store, ledger, tmp_path, monkeypatch):
    """The mend's own measurement (Dec 3, 2026): the denial of day 55 answers a claim Medicare's 835 says it received on day
    30, before the resend of day 43 went; the resend was answered on day 48 (OA-18, a claim received on day 44). The resend
    is a claim the payer answered before the denial came, never one still at the payer: with every window closed the item
    is lost, the resend's answer as proof (P1 case b, as the sweep's spec has it)."""
    every_limit_confirmed(monkeypatch)
    send(store, day=b(1), payer=TESTCARE, payer_id="TC001", code="99212", svc=S1)
    send(store, day=b(43), payer=TESTCARE, payer_id="TC001", code="99212", svc=S1)
    remit(store, trace=F.check_no(1), paid_on=b(48), payer=TESTCARE, claims=[
        {"pcn": F.claim_id(1), "received": b(44), "lines": [ln("99212", 120, 0, [("OA", "18", 120)], lcn="1", mods="25", svc=S1)]}])
    tk = remit(store, trace=F.check_no(2), paid_on=b(55), payer=TESTCARE, claims=[
        {"pcn": F.claim_id(1), "received": b(30), "lines": [ln("99212", 120, 0, [("CO", "97", 120)], lcn="1", mods="25", svc=S1)]}])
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
    assert x["state_basis"].startswith("The payer answered the corrected claim"), x["state_basis"]
    assert any(r.get("kind") == "answer" and r.get("date") == b(48) for r in x["evidence"]), x["evidence"]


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


def test_p1_e_a_leap_day_service_and_a_year_end_window(store, ledger, tmp_path, monkeypatch):
    """Edge dates: a service on Feb 29, 2024, answered CO-16 on Mar 28; the item's last window closes on Dec 31, 2024 (its
    own deadline); EMA's corrected-claim action first shows on the report of Dec 30 and the run is on Jan 2, 2025. Lost on
    Dec 31, never a day early: on Dec 31 the window is still open and the item is not lost."""
    every_limit_confirmed(monkeypatch)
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


# ================================================================================================================= P2
STATE_COLS = ("work_state", "state_rule", "state_basis", "owner_policy", "follow_up_on", "late_until", "late_kind", "closes_on")


def restate(s, today: str) -> dict:
    """The run's own state step (detect.Detector._set_states) on the rows as stored, written back as its save writes them."""
    from remitwatch.detect import Detector
    rows = [dict(r) for r in s.conn.execute("SELECT * FROM findings WHERE COALESCE(stale,0)=0")]
    Detector(s, run_id="sweep", today=today)._set_states(rows)
    cols = STATE_COLS + ("shortfall_cents",)
    s.conn.executemany(f"UPDATE findings SET {', '.join(c + '=?' for c in cols)} WHERE finding_id=?",
                       [tuple(r.get(c) for c in cols) + (r["finding_id"],) for r in rows])
    s.conn.commit()
    return {r["finding_id"]: r for r in rows}


def p2_world(s, ledger, tmp_path, *, note: str, aging: dt.date = dt.date(2026, 4, 28)) -> str:
    """Medicare KY answered 99212-57 CO-97 M144 on day 29 (Mar 31, 2026), $55.50 short. The first A/R (Apr 28) carries the
    line's billing note, read by the A/R reader."""
    tk = remit(s, trace=F.check_no(1), paid_on=d(29), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": d(5),
         "lines": [ln("99212", 120, 0, [("CO", "97", 120)], rmk=("M144",), lcn="1", mods="57")]}])
    item(s, signal="EM_BUNDLED_MOD57_MINOR", category="bundling", carc="97", rarc="M144", procedure_code="99212", billed_code="99212",
         modifiers="57", charge_cents=12000, expected_cents=5550, shortfall_cents=5550, payer_name=MEDICARE, payer_group=MCARE,
         payer_kind="medicare", payment_date=d(29), appeal_deadline=d(149), deadline_basis=MBASIS, line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=SVC, cpt="99212", current=120, denial=120, status="Denied",
                   note=note, aging=aging, primary=P["medicare"])]
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="99212", amount=120, status="Denied", payer=P["medicare"], primary=P["medicare"]),
                               pay(F.link_no(1), F.check_no(1), 0, cpt="99212", posted=dd(31), payer=P["medicare"], primary=P["medicare"]),
                               later(posted=aging)], ar_rows=ar)
    return tk


def test_p2_a_decision_not_to_appeal_in_emas_billing_note_is_accepted_never_work_now(store, ledger, tmp_path):
    """The sweep's one: EMA's billing note records a decision not to appeal ('per payer rules no appeal, adjust'), written after the
    payer's answer, with no work, send or answer since. A person's decision in EMA: accepted (decided_no_appeal), off the
    billers' Work now, the note and the denial as proof, and counted every week with the staff's decisions by payer and
    reason, with what can still be recovered while the window is open; never 'given up without a decision'."""
    p2_world(store, ledger, tmp_path, note="per payer rules no appeal, adjust")
    x = st(store, "2026-05-01")
    assert (x["work_state"], x["rule"]) == ("accepted", "decided_no_appeal"), (x["rule"], x["state_basis"])
    assert not listed(x, "2026-05-01")
    lw = x["last_window"]["date"]
    assert "decided in EMA not to appeal" in x["state_basis"] and states.day(lw) in x["state_basis"], x["state_basis"]
    note = [r for r in x["evidence"] if r.get("source") == "ar"]
    assert note and note[0]["kind"] == "no_appeal" and "no_appeal" in (note[0].get("note_kinds") or []), x["evidence"]
    assert any("CO-97" in r["text"] and "M144" in r["text"] for r in rows_of(x, "835")), x["evidence"]
    from remitwatch import settled, story
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today="2026-05-01")
    plain(out)
    assert out["next_step"]["route"] == "nothing" and "reopen" in out["next_step"]["buttons"], out["next_step"]
    restate(store, "2026-05-01")
    fig = settled.staff_figure(store.conn, "2026-05-01")
    assert (fig["items"], fig["recoverable_cents"], fig["lost_cents"]) == (1, 5550, 0), fig
    assert fig["rows"][0]["payer_group"] == MCARE and fig["rows"][0]["reason"] == "97"
    from remitwatch import selfcheck
    week = selfcheck.given_up(store.conn, today="2026-05-01")
    assert week["by_staff"]["items"] == 1 and week["weeks"][-1]["staff_items"] == 1


def test_p2_a_past_every_window_the_decision_stays_the_persons_never_a_loss(store, ledger, tmp_path):
    """The same decision after Medicare's window closed: still the person's decision (accepted), never lost to the
    deadline; the staff figure counts it as past its window."""
    p2_world(store, ledger, tmp_path, note="per payer rules no appeal, adjust")
    lw = st(store, "2026-05-01")["last_window"]["date"]         # Medicare's reopening of a clerical error, a year on
    today = (dt.date.fromisoformat(lw) + dt.timedelta(days=10)).isoformat()
    x = st(store, today)
    assert (x["work_state"], x["rule"]) == ("accepted", "decided_no_appeal"), (x["rule"], x["state_basis"])
    assert f"every window closed on {states.day(lw)}" in x["state_basis"], x["state_basis"]
    restate(store, today)
    from remitwatch import settled
    fig = settled.staff_figure(store.conn, today)
    assert (fig["items"], fig["recoverable_cents"], fig["lost_cents"]) == (1, 0, 5550), fig


def test_p2_b_a_payers_answer_after_the_decision_brings_it_back(store, ledger, tmp_path):
    """Worked once is never done: Medicare answered the claim again on May 11, after the note: its answer is worked."""
    p2_world(store, ledger, tmp_path, note="per payer rules no appeal, adjust")
    remit(store, trace=F.check_no(2), paid_on="2026-05-11", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": d(5), "lines": [ln("99212", 120, 0, [("CO", "97", 120)], lcn="1", mods="57")]}])
    x = st(store, "2026-05-15")
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (x["rule"], x["state_basis"])


def test_p2_c_a_persons_to_do_after_the_decision_is_work(store, ledger, tmp_path):
    """A person who sets the item To do after the note (the drawer's Reopen) decides it is work again."""
    p2_world(store, ledger, tmp_path, note="per payer rules no appeal, adjust")
    event(store, "F1", "manual", at="2026-04-30T15:00:00+00:00", frm="open", to="open", note="Reopened")
    x = st(store, "2026-05-01")
    assert x["work_state"] == "work_now" and x["rule"] != "decided_no_appeal", (x["rule"], x["state_basis"])


def test_p2_d_a_note_that_records_work_too_stays_for_a_person_to_read(store, ledger, tmp_path):
    """Control: 'not appealed yet, sent records' records work (records) beside the words 'not appeal': a person reads the
    note first, on Work now, as before."""
    p2_world(store, ledger, tmp_path, note="not appealed yet, sent records")
    x = st(store, "2026-05-01")
    assert (x["work_state"], x["rule"]) == ("work_now", "decided_no_appeal"), (x["rule"], x["state_basis"])


def test_p2_e_a_write_off_only_a_note_records_is_read_by_a_person_first(store, ledger, tmp_path):
    """Control: a billing note that says the line was written off, with no write-off EMA posted, is no write-off (the note
    reader's rule of Dec 2, 2026: only EMA's posting of a write-off is one, and guard A's staff write-off rule accepts a
    posted one). A person reads it first, on Work now, as before."""
    p2_world(store, ledger, tmp_path, note="written off, small balance")
    x = st(store, "2026-05-01")
    assert (x["work_state"], x["rule"]) == ("work_now", "decided_no_appeal"), (x["rule"], x["state_basis"])


def test_p2_f_a_decision_dated_before_the_payers_answer_is_about_something_earlier(store, ledger, tmp_path):
    """Control: the note's own date (Mar 15) is before the payer's answer of Mar 31: it decided something earlier, never
    this denial."""
    p2_world(store, ledger, tmp_path, note="3/15/2026 per payer rules no appeal")
    x = st(store, "2026-05-01")
    assert x["rule"] != "decided_no_appeal" and x["work_state"] == "work_now", (x["rule"], x["state_basis"])


# ================================================================================================================= P3
UMR = "UMR"                     # the second payer EMA holds (payer group UMR)


def p3_item(s, *, base: dt.date = SVC, paid_on: int = 29) -> str:
    """Medicare KY paid 11103 x4 on day `paid_on`, leaving $35.81 coinsurance (PR-2) on the patient; EMA holds UMR as the
    second payer: the SECONDARY_NOT_BILLED item, as the detection run raises it."""
    svc = base.isoformat()
    tk = remit(s, trace=F.check_no(1), paid_on=d(paid_on, base), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": d(5, base),
         "lines": [ln("11103", 200, 143.24, [("CO", "45", 20.95), ("PR", "2", 35.81)], lcn="1", units=4, allowed=179.05, svc=svc)]}])
    item(s, signal="SECONDARY_NOT_BILLED", category="denial", severity="low", actionable="review", carc=None, rarc=None,
         procedure_code="11103", billed_code="11103", service_date=svc, charge_cents=20000, paid_cents=14324, expected_cents=3581,
         shortfall_cents=3581, payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", payment_date=d(paid_on, base),
         appeal_deadline=d(365, base), deadline_basis="UMR's filing limit", ema_link=F.link_no(1), line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk, title="11103: Medicare KY paid and left $35.81 (coinsurance); UMR is on file",
         evidence={"first_payer": MCARE, "second_payer": UMR, "second_payer_kind": "commercial", "share": "coinsurance",
                   "patient_share_cents": 3581, "ema_link": F.link_no(1), "ema_line_on_file": True})
    return tk


def p3_ema(s, ledger, tmp_path, *, base: dt.date = SVC, ar: list | None = None, report: dt.date | None = None, extra=()) -> None:
    """EMA's side: the line (Medicare's payment posted, UMR on file as the second payer) and, when given, an A/R."""
    kw = dict(svc=base, cpt="11103", primary=P["medicare"], secondary=UMR)
    rows = [charge(F.link_no(1), amount=200, units=4.0, **kw),
            pay(F.link_no(1), F.check_no(1), 143.24, posted=base + dt.timedelta(days=31), payer=P["medicare"], **kw),
            *extra, later(posted=report or (base + dt.timedelta(days=45)))]
    load(s, ledger, tmp_path, rows, ar_rows=ar)


def p3_newer(s, ledger, tmp_path, to: str, **kw) -> None:
    """EMA's next Production report, which runs to `to`, with the line as it was: "nothing came by the day it was due" is a fact only on
    reports that run to that day (remitwatch.silence, 29 Dec 2026); until one is loaded nobody can tell."""
    p3_ema(s, ledger, tmp_path, report=dt.date.fromisoformat(to), **kw)


def sec_row(*, coverage: str = "Secondary", status: str = "Payment Pending", balance: float = 35.81, sub: int = 24,
            aging: dt.date = dd(45), second: str = UMR, svc: dt.date = SVC, note: str | None = None) -> dict:
    """The A/R line of the share: the second payer's claim (submission `sub` of the bill) on `coverage`."""
    return F.ar_row(claim=F.claim_id(1, sub=sub), link=F.link_no(1), svc=svc, cpt="11103", coverage=coverage, status=status,
                    current=balance, aging=aging, primary=P["medicare"], secondary=second, note=note)


def other_row(aging: dt.date) -> dict:
    """Another patient's line, so an A/R without the share's line is still a whole A/R."""
    return F.ar_row(claim=F.claim_id(7), link=F.link_no(7), svc=SVC, cpt="99213", aging=aging, patient=3)


def test_p3_a_the_second_payers_claim_pending_in_emas_ar_waits_for_its_answer(store, ledger, tmp_path):
    """The 34 items of the sweep: EMA's A/R (16 days after Medicare's payment) shows the $35.81 on UMR's claim (submission
    C024, Secondary coverage, Payment Pending), no 837 to UMR on file. UMR was billed: the item waits for its answer, from
    the A/R that first showed the claim, for UMR's answer time (a claim's week added); never 'never billed' on Work now.
    That day passed with nothing from UMR: a follow-up with UMR ('ask UMR about its claim'), never 'bill it'. UMR's payment
    in EMA closes it."""
    p3_item(store)
    p3_ema(store, ledger, tmp_path, ar=[sec_row(), sec_row()])          # a duplicate row of the line counts once
    wait = states.response_days(store.conn, UMR, "secondary")
    follow = (dd(45) + dt.timedelta(days=wait)).isoformat()
    x = st(store, d(50))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "second_pending_in_ema", follow), (x["rule"], x["state_basis"])
    assert not listed(x, d(50)) and x["route"] == "wait"
    assert "UMR" in x["state_basis"] and "Payment Pending" in x["state_basis"], x["state_basis"]
    assert [r["kind"] for r in x["evidence"]] == ["secondary_pending"] and x["evidence"][0]["source"] == "ar", x["evidence"]
    after = (dt.date.fromisoformat(follow) + dt.timedelta(days=1)).isoformat()
    assert (st(store, after)["work_state"], st(store, after)["rule"]) == ("cant_check", "cant_check_files_end")
    p3_newer(store, ledger, tmp_path, follow)
    due = st(store, after)
    assert (due["work_state"], due["rule"], due["route"]) == ("work_now", "follow_up_due", "call"), (due["rule"], due["state_basis"])
    from remitwatch import story
    from tests.test_story import plain
    today = (dt.date.fromisoformat(follow) + dt.timedelta(days=1)).isoformat()
    out = story.explain(store.conn, "F1", ledger=None, today=today)
    plain(out)
    assert out["next_step"]["action"].startswith("Ask UMR whether it received the claim"), out["next_step"]["action"]
    # UMR's payment in EMA closes it
    since = dt.date.fromisoformat(follow) + dt.timedelta(days=5)
    load(store, ledger, tmp_path, [pay(F.link_no(1), "PAPER-24", 35.81, svc=SVC, cpt="11103", posted=since, payer=UMR,
                                       primary=P["medicare"], secondary=UMR)])
    paid = st(store, (since + dt.timedelta(days=5)).isoformat())
    assert (paid["work_state"], paid["rule"]) == ("done", "second_payer_paid"), (paid["rule"], paid["state_basis"])


def test_p3_b_a_newer_ar_that_shows_the_claim_rejected_is_work_now_and_the_newest_ar_wins(store, ledger, tmp_path):
    """The A/R of day 45 shows UMR's claim Payment Pending; the A/R of day 60 shows it Rejected: work now, correct it and
    send it to UMR again (second_rejected_in_ema). The newest A/R decides: Payment Pending again on day 75 waits again."""
    p3_item(store)
    p3_ema(store, ledger, tmp_path, ar=[sec_row()])
    assert st(store, d(50))["rule"] == "second_pending_in_ema"
    load(store, ledger, tmp_path, [later(posted=dd(60))], ar_rows=[sec_row(status="Rejected", aging=dd(60))])
    x = st(store, d(62))
    assert (x["work_state"], x["rule"], x["route"]) == ("work_now", "second_rejected_in_ema", "call"), (x["rule"], x["state_basis"])
    assert "Rejected" in x["state_basis"] and "send it to UMR again" in x["state_basis"], x["state_basis"]
    from remitwatch import story
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today=d(62))
    plain(out)
    assert out["next_step"]["action"].startswith("Correct UMR's claim"), out["next_step"]["action"]
    load(store, ledger, tmp_path, [later(posted=dd(75))], ar_rows=[sec_row(aging=dd(75))])
    assert st(store, d(77))["rule"] == "second_pending_in_ema"


def test_p3_c_a_claim_the_newest_ar_no_longer_lists_with_nothing_paid_is_a_follow_up(store, ledger, tmp_path):
    """UMR's claim was Payment Pending on the A/R of day 45; the A/R of day 60 no longer lists the line and nothing came
    from UMR: a follow-up with UMR at once, never waiting on a claim EMA no longer holds."""
    p3_item(store)
    p3_ema(store, ledger, tmp_path, ar=[sec_row()])
    load(store, ledger, tmp_path, [later(posted=dd(60))], ar_rows=[other_row(dd(60))])
    x = st(store, d(62))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["rule"], x["state_basis"])
    assert "no longer lists" in x["state_basis"] and x["evidence"][0]["kind"] == "secondary_gone", x["evidence"]


def test_p3_c2_a_line_the_newest_ar_shows_back_on_another_coverage_is_never_billed_again(store, ledger, tmp_path):
    """UMR's claim was Payment Pending on the A/R of day 45; the A/R of day 60 shows the line back on the Primary coverage
    (the first payer's claim, open), with nothing from UMR: no claim of UMR's own is pending any more, so it is 'never
    billed' again (open), never a follow-up of a claim EMA moved away."""
    p3_item(store)
    p3_ema(store, ledger, tmp_path, ar=[sec_row()])
    load(store, ledger, tmp_path, [later(posted=dd(60))], ar_rows=[sec_row(coverage="Primary", sub=1, aging=dd(60)), other_row(dd(60))])
    x = st(store, d(62))
    assert (x["work_state"], x["rule"]) == ("work_now", "open"), (x["rule"], x["state_basis"])


def test_p3_d_a_second_claim_rejected_from_the_start_is_fixed_and_sent_again_at_once(store, ledger, tmp_path):
    """EMA's first A/R of UMR's claim shows it Rejected. The share was billed, so it is no bill to wait for (it waited out the usual
    time to bill, then read 'never billed', until the read of every item of 24 Dec 2026): work on the day the A/R shows it, until UMR
    pays. Payment Pending on a later A/R waits for UMR's answer as any claim sent does."""
    p3_item(store)
    p3_ema(store, ledger, tmp_path, ar=[sec_row(status="Rejected")])
    for day in (50, 29 + states.SECOND_BILL_DAYS):
        x = st(store, d(day))
        assert (x["work_state"], x["rule"], x["route"], x["follow_up_on"]) == ("work_now", "second_rejected", "bill_secondary", None), (day, x["rule"], x["state_basis"])
        assert "EMA shows UMR's claim rejected" in x["state_basis"] and "send it again for $35.81" in x["state_basis"], x["state_basis"]
    load(store, ledger, tmp_path, [later(posted=dd(75))], ar_rows=[sec_row(aging=dd(75))])
    assert st(store, d(77))["rule"] == "second_pending_in_ema"


@pytest.mark.parametrize("case", ["primary", "own_claim", "zero", "before_answer", "other_payer"])
def test_p3_d_what_is_not_the_second_payers_claim_pending_stays_never_billed(store, ledger, tmp_path, case):
    """Controls, each 'never billed' as before: the share on the Primary coverage; a Secondary row on the first payer's own
    claim (C001: EMA's next bucket, no claim of the second payer's own); a $0 balance; a Secondary row of an A/R older than
    Medicare's answer; another payer named on it. Never billed means waiting for the practice's usual time to bill the
    second payer (states.SECOND_BILL_DAYS after Medicare's payment of day 29), then open on Work now."""
    p3_item(store)
    row = {"primary": sec_row(coverage="Primary"), "own_claim": sec_row(sub=1),
           "zero": sec_row(balance=0.0), "before_answer": sec_row(aging=dd(20)), "other_payer": sec_row(second="AETNA TEST")}[case]
    p3_ema(store, ledger, tmp_path, ar=[row])
    x = st(store, d(50))
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "second_bill_wait", d(29 + states.SECOND_BILL_DAYS)), \
        (case, x["rule"], x["state_basis"])
    p3_newer(store, ledger, tmp_path, d(29 + states.SECOND_BILL_DAYS))
    x = st(store, d(29 + states.SECOND_BILL_DAYS))
    assert (x["work_state"], x["rule"]) == ("work_now", "open"), (case, x["rule"], x["state_basis"])


def test_p3_e_a_billing_note_on_the_line_is_read_when_it_comes_back(store, ledger, tmp_path):
    """The five of the 34 with a billing note RemitWatch cannot read: the second payer's claim pending in EMA waits all the
    same, and says the note is to be read when it comes back."""
    p3_item(store)
    p3_ema(store, ledger, tmp_path, ar=[sec_row(note="Test note: see attached")])
    store.conn.execute("UPDATE ema_ar SET note_kind=NULL, note_date=NULL")
    store.conn.commit()
    x = st(store, d(50))
    assert (x["work_state"], x["rule"]) == ("waiting", "second_pending_in_ema"), (x["rule"], x["state_basis"])
    assert "billing note" in x["state_basis"], x["state_basis"]


def test_p3_f_a_year_end_ar(store, ledger, tmp_path):
    """The A/R of Dec 31, 2025 first shows the claim: the wait runs into the new year, and the follow-up falls due the day
    after it."""
    base = dt.date(2025, 11, 3)
    p3_item(store, base=base)
    p3_ema(store, ledger, tmp_path, base=base, ar=[sec_row(aging=dt.date(2025, 12, 31), svc=base)], report=dt.date(2025, 12, 31))
    wait = states.response_days(store.conn, UMR, "secondary")
    follow = (dt.date(2025, 12, 31) + dt.timedelta(days=wait)).isoformat()
    x = st(store, "2026-01-05")
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "second_pending_in_ema", follow), (x["rule"], x["state_basis"])
    assert follow.startswith("2026-")
    p3_newer(store, ledger, tmp_path, follow, base=base)
    y = st(store, (dt.date.fromisoformat(follow) + dt.timedelta(days=1)).isoformat())
    assert (y["work_state"], y["rule"]) == ("work_now", "follow_up_due"), (y["rule"], y["state_basis"])


# ================================================================================================================= P4
BLUE, SECOND, SECOND_GRP = "BLUE CROSS TEST", "SECOND PAYER CO", "Second Payer Co"


def p4_item(s, *, paid_on: str, share: float = 45.0, svc: str = S, extra_claims=()) -> str:
    """Blue Cross (the payer that pays first) answered 99213 on `paid_on`: $60 paid, `share` left to the patient (PR-3);
    Second Payer Co is on file as the second payer: the SECONDARY_NOT_BILLED item, as the detection run raises it."""
    tk = remit(s, trace=F.check_no(9), paid_on=paid_on, payer=BLUE, claims=[
        {"pcn": F.claim_id(1), "received": svc, "lines": [ln("99213", 150, 60, [("PR", "3", share), ("CO", "45", 90 - share)],
                                                               lcn="1", svc=svc, allowed=60 + share)]}, *extra_claims])
    item(s, signal="SECONDARY_NOT_BILLED", category="denial", severity="low", actionable="review", carc=None, rarc=None,
         service_date=svc, charge_cents=15000, paid_cents=6000, expected_cents=round(share * 100), shortfall_cents=round(share * 100),
         payment_date=paid_on, appeal_deadline=(dt.date.fromisoformat(paid_on) + dt.timedelta(days=365)).isoformat(),
         deadline_basis="Second Payer Co's filing limit", line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk,
         evidence={"first_payer": "Anthem / BCBS", "second_payer": SECOND_GRP, "share": "copay",
                   "patient_share_cents": round(share * 100)})
    return tk


def second_wait(s) -> int:
    """The second payer's answer time after a send (nothing is measured here: the default and a claim's week)."""
    return states.response_days(s.conn, SECOND_GRP, "secondary")


def test_p4_a_the_second_payer_billed_a_day_before_the_first_payers_payment_date_waits_for_its_answer(store):
    """The 837 to Second Payer Co went out on Mar 27, the day before the payment date of Blue Cross's 835 (Mar 28: the ERA
    was posted before the EFT's date), carrying Blue Cross's answer in its COB loop ($60 paid). Billed, never 'never
    billed': it waits from the send for the second payer's answer time, then is a follow-up with Second Payer Co."""
    p4_item(store, paid_on="2026-03-28")
    # before the claim file is on file: never billed, inside the practice's usual time to bill the second payer
    assert st(store, "2026-04-07")["rule"] == "second_bill_wait"
    send(store, day="2026-03-27", payer=SECOND, payer_id="SPC1", sub=24, other_payer=BLUE, other_paid=6000)
    x = st(store, "2026-04-07")
    follow = (dt.date(2026, 3, 27) + dt.timedelta(days=second_wait(store))).isoformat()
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "work_waiting", follow), (x["rule"], x["state_basis"])
    assert "Billed to Second Payer Co as the second payer on Mar 27, 2026" in x["state_basis"], x["state_basis"]
    assert "it carries Anthem / BCBS's answer" in x["state_basis"], x["state_basis"]
    due = st(store, "2026-10-14")
    assert (due["work_state"], due["rule"]) == ("work_now", "follow_up_due"), (due["rule"], due["state_basis"])
    from remitwatch import story
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today="2026-10-14")
    plain(out)
    assert out["next_step"]["action"].startswith("Ask Second Payer Co whether it received the claim billed on Mar 27, 2026"), out["next_step"]


def test_p4_a_three_days_before_the_first_answer_without_a_cob_loop_counts_and_four_do_not(store):
    """Rule (a): a send to another company dated no earlier than 3 days before the first payer's first answer of the
    service was built from that answer. Four days before it, with no COB loop naming the first payer, nothing says so:
    'never billed', as before."""
    p4_item(store, paid_on="2026-03-28")
    send(store, day="2026-03-24", payer=SECOND, payer_id="SPC1", sub=24)
    assert st(store, "2026-04-07")["rule"] == "second_bill_wait"     # never billed (inside the usual time to bill it)
    send(store, day="2026-03-25", payer=SECOND, payer_id="SPC1", sub=25)
    assert st(store, "2026-04-07")["rule"] == "work_waiting"


def test_p4_b_a_cob_loop_naming_the_first_payer_counts_whatever_the_date_and_a_zero_paid_too(store):
    """Rule (b): the COB loop names the first payer's company with what it paid ($0 included): the claim was built from its
    answer. Two sends on the same day are one bill."""
    p4_item(store, paid_on="2026-03-28")
    send(store, day="2026-03-10", payer=SECOND, payer_id="SPC1", sub=24, other_payer=BLUE, other_paid=0)
    send(store, day="2026-03-10", payer=SECOND, payer_id="SPC1", sub=25, other_payer=BLUE, other_paid=0)
    x = st(store, "2026-04-07")
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (x["rule"], x["state_basis"])
    store.conn.execute("UPDATE claims_837 SET other_payer_name='AETNA TEST'")       # another company named: not this answer
    store.conn.commit()
    assert st(store, "2026-04-07")["rule"] == "second_bill_wait"     # never billed (inside the usual time to bill it)


def p4_reprocessed(s) -> None:
    """Blue Cross answered 99213 on Mar 28 ($45 copay); the second payer was billed on Mar 29 with that answer; Blue Cross
    reversed it and answered again on Aug 5 (the item's own answer), now $75 on the patient."""
    first = remit(s, trace=F.check_no(1), paid_on="2026-03-28", payer=BLUE, claims=[
        {"pcn": F.claim_id(1), "received": S, "lines": [ln("99213", 150, 60, [("PR", "3", 45), ("CO", "45", 45)], lcn="1", allowed=105)]}])
    assert first
    send(s, day="2026-03-29", payer=SECOND, payer_id="SPC1", sub=24, other_payer=BLUE, other_paid=6000)
    reversal = {"pcn": F.claim_id(1), "status": "22", "received": S,
                "lines": [ln("99213", -150, -60, [("PR", "3", -45), ("CO", "45", -45)], lcn="1")]}
    p4_item(s, paid_on="2026-08-05", share=75.0, extra_claims=[reversal])


def test_p4_c_a_newer_first_payer_answer_that_changed_the_share_needs_sending_to_the_second_payer(store):
    """The second payer was billed on Mar 29, the day after Blue Cross's first answer (Mar 28: $45 copay). Blue Cross then
    reversed that answer and answered again on Aug 5 (the item's own answer), now $75 on the patient: the claim the second
    payer holds carries the old answer. Work now: send Second Payer Co the new answer (second_needs_new_answer). The same
    reprocessing with the share unchanged leaves the bill standing: its follow-up with the second payer, due since May."""
    p4_reprocessed(store)
    x = st(store, "2026-08-10")
    assert (x["work_state"], x["rule"]) == ("work_now", "second_needs_new_answer"), (x["rule"], x["state_basis"])
    assert "Aug 5, 2026" in x["state_basis"] and "$75.00" in x["state_basis"] and "$45.00" in x["state_basis"], x["state_basis"]
    from remitwatch import story
    from tests.test_story import plain
    out = story.explain(store.conn, "F1", ledger=None, today="2026-08-10")
    plain(out)
    assert out["next_step"]["action"].startswith("Send Anthem / BCBS's new answer of Aug 5, 2026 to Second Payer Co:"), out["next_step"]["action"]
    # the same reprocessing with the share unchanged: the bill the second payer holds still stands
    store.conn.execute("UPDATE adjustments SET amount_cents = 4500 WHERE reason_code='3' AND amount_cents = 7500")
    store.conn.commit()
    y = st(store, "2026-08-10")
    assert (y["work_state"], y["rule"]) == ("work_now", "follow_up_due"), (y["rule"], y["state_basis"])
    assert y["follow_up_on"] == (dt.date(2026, 3, 29) + dt.timedelta(days=second_wait(store))).isoformat()


def test_p4_d_leap_day_and_year_end_payment_dates(store):
    """Edge dates: Blue Cross's payment dated Feb 29, 2024 with the second payer billed Feb 28; and one dated Jan 2, 2026
    with the bill sent Dec 31, 2025, across the year's end. Both wait on the second payer."""
    p4_item(store, paid_on="2024-02-29", svc="2024-02-12")
    send(store, day="2024-02-28", payer=SECOND, payer_id="SPC1", sub=24, svc="2024-02-12")
    x = st(store, "2024-03-05")
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting"), (x["rule"], x["state_basis"])
    assert x["follow_up_on"] == (dt.date(2024, 2, 28) + dt.timedelta(days=second_wait(store))).isoformat()
    store.conn.execute("DELETE FROM findings")
    store.conn.execute("DELETE FROM claims_837")
    store.conn.execute("DELETE FROM lines_837")
    store.conn.commit()
    p4_item(store, paid_on="2026-01-02", svc="2025-12-15")
    send(store, day="2025-12-31", payer=SECOND, payer_id="SPC1", sub=24, svc="2025-12-15")
    y = st(store, "2026-01-08")
    assert (y["work_state"], y["rule"]) == ("waiting", "work_waiting"), (y["rule"], y["state_basis"])


# ======================================================================================== the rules version (all of them)
def test_a_change_to_the_states_own_rule_files_reanalyses_the_archive_on_both_hosts():
    """settled.py and stakes.py hold rules the states decide by (the second payer's bill, a decision on file, what is at
    stake): a change to either changes the rules version, as a change to states.py does, or neither host analyses again
    after a deploy until new data arrives (the sweep's rules live in settled.py)."""
    from remitwatch import detect
    assert {"settled.py", "stakes.py", "states.py"} <= set(detect.RULE_FILES)


# ================================================================================================================= P5
def p5_world(s, *, code_new: str = "99213", base: dt.date = SVC, second_unpaid: bool = False, send_day: int = 77) -> str:
    """Anthem: the claim of day 6 billed 99203 ($182.95); its 835 of day 15 paid $54.22. The practice's corrected claim
    (837 frequency 7, day `send_day`) billed `code_new` only. The 835 of day 113 reversed the 99203 payment, denied 99203
    CO-97 on the claim the item is about (a whole-claim denial), and paid the new code $26.00 on the corrected claim. With
    second_unpaid, the denied claim also billed 17000, which no later claim replaced. Returns the denied claim's key."""
    svc = base.isoformat()
    codes = ["99203"] + (["17000"] if second_unpaid else [])
    for c in codes:
        send(s, day=d(6, base), payer=BLUE, payer_id="BCBS1", code=c, svc=svc)
    send(s, day=d(send_day, base), payer=BLUE, payer_id="BCBS1", sub=2, freq="7", code=code_new, svc=svc)
    first_lines = [ln("99203", 182.95, 54.22, [("CO", "45", 128.73)], lcn="1", svc=svc)]
    remit(s, trace=F.check_no(1), paid_on=d(15, base), payer=BLUE, claims=[
        {"pcn": F.claim_id(1), "pccn": "PCN-P5", "received": d(8, base), "lines": first_lines}])
    denied_lines = [ln("99203", 182.95, 0, [("CO", "97", 182.95)], lcn="1", svc=svc)]
    if second_unpaid:
        denied_lines.append(ln("17000", 95, 0, [("CO", "97", 95)], lcn="2", svc=svc))
    tk = remit(s, trace=F.check_no(2), paid_on=d(113, base), payer=BLUE, claims=[
        {"pcn": F.claim_id(1), "status": "22", "pccn": "PCN-P5", "received": d(8, base),
         "lines": [ln("99203", -182.95, -54.22, [("CO", "45", -128.73)], lcn="1", svc=svc)]},
        {"pcn": F.claim_id(1), "status": "4", "pccn": "PCN-P5", "received": d(8, base), "lines": denied_lines},
        {"pcn": F.claim_id(1, sub=2), "freq": "7", "pccn": "PCN-P5B", "received": d(send_day + 2, base),
         "lines": [ln(code_new, 120, 26.00, [("CO", "45", 70), ("PR", "2", 24)], lcn="1", svc=svc)]}])
    unpaid = [["99203", svc]] + ([["17000", svc]] if second_unpaid else [])
    item(s, signal="CLAIM_DENIED_UNPAID", category="denial", carc="97", rarc=None, procedure_code=None, billed_code=None,
         modifiers=None, line_key=None, claim_key=f"{tk}-1", transaction_key=tk, service_date=svc, payment_date=d(113, base),
         charge_cents=18295 + (9500 if second_unpaid else 0), expected_cents=11000 + (6000 if second_unpaid else 0),
         shortfall_cents=11000 + (6000 if second_unpaid else 0), appeal_deadline=d(113 + 365, base),
         evidence={"codes": codes, "unpaid": unpaid, "claim_charge_cents": 18295,
                   "rate_expected": {f"99203 {svc}": 11000, **({f"17000 {svc}": 6000} if second_unpaid else {})}})
    return tk


def test_p5_a_whole_claim_denial_whose_code_a_paid_corrected_claim_replaced_is_done_recoded(store):
    """The sweep's sample: the payer denied the claim (99203, CO-97, its earlier payment reversed) after the practice's corrected
    claim replaced 99203 with 99213, which the payer paid. A whole-claim denial carries its codes only in its evidence; the
    recode rule now reads each unpaid service of it: done, recoded, with the 837 and the payment as proof."""
    p5_world(store)
    x = st(store, d(120))
    assert (x["work_state"], x["rule"]) == ("done", "recoded"), (x["rule"], x["state_basis"])
    assert "99213" in x["state_basis"] and "99203" in x["state_basis"], x["state_basis"]
    kinds = [(r["source"], r["kind"]) for r in x["evidence"]]
    assert ("837", "rebill") in kinds and ("835", "proof") in kinds, x["evidence"]
    assert any("no 99203" in r["text"] for r in x["evidence"] if r["source"] == "837"), x["evidence"]
    assert any("99213 paid $26.00" in r["text"] for r in x["evidence"] if r["source"] == "835"), x["evidence"]


def test_p5_b_only_some_services_recoded_stays_work_now_with_the_recoded_one_named_and_its_money_off(store):
    """Two unpaid services, 99203 (replaced by 99213, paid) and 17000 (nothing replaced it): the item stays work now for
    17000, its words name the recoded 99203, and the run sizes it without 99203's $110.00."""
    p5_world(store, second_unpaid=True)
    x = st(store, d(120))
    assert x["work_state"] == "work_now" and x["rule"] != "recoded", (x["rule"], x["state_basis"])
    assert "99203" in x["state_basis"] and "99213" in x["state_basis"], x["state_basis"]
    assert (x.get("recoded_part") or {}).get("cents") == 11000, x.get("recoded_part")
    restate(store, d(120))
    assert store.conn.execute("SELECT shortfall_cents FROM findings WHERE finding_id='F1'").fetchone()[0] == 6000


def test_p5_c_a_reversal_of_the_replacements_payment_or_the_old_code_billed_again_brings_it_back(store):
    """Worked once is never done: the payer took the 99213 payment back on day 140 (status 22) with no new payment, or the
    practice billed 99203 again on day 150: either way the item is work again, never recoded."""
    p5_world(store)
    remit(store, trace=F.check_no(3), paid_on=d(140), payer=BLUE, claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "22", "freq": "7", "pccn": "PCN-P5B", "received": d(79),
         "lines": [ln("99213", -120, -26.00, [("CO", "45", -70), ("PR", "2", -24)], lcn="1")]}])
    x = st(store, d(145))
    assert x["rule"] != "recoded" and x["work_state"] != "done", (x["rule"], x["state_basis"])
    store.conn.execute("DELETE FROM transactions WHERE trace_number=?", (F.check_no(3),))
    store.conn.commit()
    assert st(store, d(145))["rule"] == "recoded"
    send(store, day=d(150), payer=BLUE, payer_id="BCBS1", sub=3, freq="7", code="99203")
    y = st(store, d(155))
    assert y["rule"] != "recoded" and y["work_state"] != "done", (y["rule"], y["state_basis"])


def test_p5_d_a_replacement_of_another_family_or_one_sent_the_day_of_the_first_answer_is_no_recode(store):
    """Controls: 11102 (a biopsy) is never a visit's recode; a corrected claim sent the same day as the payer's first
    answer of 99203 (day 15, not after it) is not either. Both stay listed."""
    p5_world(store, code_new="11102")
    assert st(store, d(120))["rule"] != "recoded"
    store.conn.execute("DELETE FROM findings")
    store.conn.execute("DELETE FROM claims_837")
    store.conn.execute("DELETE FROM lines_837")
    store.conn.commit()
    p5_world(store, send_day=15)
    x = st(store, d(120))
    assert x["rule"] != "recoded", (x["rule"], x["state_basis"])


def test_p5_e_a_leap_day_service(store):
    """Edge date: the service on Feb 29, 2024, the same story: done, recoded."""
    p5_world(store, base=dt.date(2024, 2, 29))
    x = st(store, d(120, dt.date(2024, 2, 29)))
    assert (x["work_state"], x["rule"]) == ("done", "recoded"), (x["rule"], x["state_basis"])


# ======================================================================= the mend after the independent check (Dec 3, 2026)
# What the checker found the sweep's rules still did wrong: a note with work still to do accepted as a decision (and an AI
# reading alone deciding it), a corrected claim sent days before the answer's payment date called lost, a bill with no 837
# of its own called lost on the feed's span, a decision counted twice and filed as the owner's policy, and the second
# payer's work states that never expired.
DECISION_ONLY = "decision_only"     # the keyword reader's mark: the note records the decision and nothing else


@pytest.mark.parametrize("note", [
    "no appeal rights, resubmit corrected claim",       # the payer's words, and a corrected claim to send
    "not appealable, resubmitted corrected claim",      # a fact about the denial, and the corrected claim sent
    "not yet appealed, will appeal",                    # the appeal still to do
    "did not appeal yet",                               # nothing decided
    "no appeal rights",                                 # Medicare's own words (MA130) copied into the note
    "decided not to appeal for now",                    # a decision for now only
])
def test_p2_g_words_of_a_decision_beside_work_a_fact_or_a_not_yet_stay_on_work_now(store, ledger, tmp_path, note):
    """The checker's finding: the keyword reader dropped the appeal and the resubmission a note records beside words such
    as 'no appeal', so a note with work still to do was accepted as a person's decision and left Work now for good (a
    corrected claim that never went was never followed up). Only a note that records the decision and nothing else is
    accepted: words that state a fact about the payer, work not done yet or work beside them keep the item on Work now
    for a person to read, as before the sweep."""
    p2_world(store, ledger, tmp_path, note=note)
    x = st(store, "2026-05-01")
    assert x["work_state"] == "work_now" and listed(x, "2026-05-01"), (note, x["rule"], x["state_basis"])
    assert x["rule"] == "decided_no_appeal" and x["appeal_block"] == "decided", (note, x["rule"], x["appeal_block"])


def test_p2_g_the_keyword_reader_keeps_the_work_beside_a_decision_and_marks_only_a_decision_alone():
    """What the keyword reader stores (ema_ar.note_kind): the work a note records beside the words of a decision (a
    resubmission, an appeal to make), and its mark of a decision alone only for a person's choice with nothing else in the
    note: never a fact about the payer, a 'not yet', a decision 'for now', or a note that records anything more."""
    def kinds(note: str) -> list:
        return states.classify_note(note, "2026-04-28")["kinds"]
    assert "resubmitted" in kinds("no appeal rights, resubmit corrected claim")
    assert "resubmitted" in kinds("not appealable, resubmitted corrected claim")
    assert "appeal" in kinds("not yet appealed, will appeal")
    for note in ("no appeal rights, resubmit corrected claim", "not appealable, resubmitted corrected claim", "not yet appealed, will appeal",
                 "did not appeal yet", "no appeal rights", "not appealable", "decided not to appeal for now", "no appeal filed",
                 "not appealed yet, sent records", "will not appeal until the records come", "no appeal, written off"):
        got = kinds(note)
        assert "no_appeal" in got and DECISION_ONLY not in got, (note, got)
    for note in ("per payer rules no appeal, adjust", "reviewed, decided not to appeal: correct per contract", "do not appeal per provider",
                 "05/20 reviewed with the provider, will not appeal", "won't appeal - per provider", "not worth appealing"):
        assert kinds(note) == ["no_appeal", DECISION_ONLY], (note, kinds(note))
    assert DECISION_ONLY not in kinds("appeal sent 4/20") and kinds("") == []


def test_p2_h_the_ai_reader_keeps_the_work_it_reads_beside_a_decision():
    """The note reader's facts kept only the decision when the AI read a corrected claim beside it ('as the keyword reader'),
    so the work never reached the rules. The AI's fixed facts have no words to confuse: every kind it read is kept."""
    from remitwatch import note_reader as NR
    from tests.test_note_reader import reading
    got = NR.facts(reading(["decided_not_to_appeal", "corrected_claim"]), {}, [], "test-model")
    assert {"no_appeal", "resubmitted"} <= set(got["kinds"]), got["kinds"]
    got = NR.facts(reading(["appeal", "decided_not_to_appeal"]), {}, [], "test-model")
    assert {"no_appeal", "appeal"} <= set(got["kinds"]), got["kinds"]


def test_p2_h_a_kept_reading_is_read_again_from_its_facts_and_a_malformed_one_keeps_its_kind():
    """fill_stage works each kept reading's kinds out again from its facts (its 'done' list); a reading whose list cannot
    be read keeps the kind it was stored with, and the reason is logged (never its words)."""
    from remitwatch import note_reader as NR
    assert NR._done_list('["decided_not_to_appeal", "corrected_claim"]') == ["decided_not_to_appeal", "corrected_claim"]
    for raw in ("not json", '{"done": 1}', None, "", "[1, 2"):
        assert NR._done_list(raw) is None, raw


def test_p2_h_a_decision_only_the_ai_read_is_never_accepted(store, ledger, tmp_path, monkeypatch):
    """The checker's finding: on a host where the AI reads the notes, its reading 'decided not to appeal' alone put the
    item in the accepted state with no person involved. The rules decide (CLAUDE.md: never AI): a decision only the AI
    read stays on Work now for a person to read, its sentence shown, as before the sweep."""
    from remitwatch import note_reader as NR
    from tests.test_note_reader import FakeClaude, reading
    monkeypatch.setattr(NR, "_CLIENT", FakeClaude(lambda n: reading(["decided_not_to_appeal"], said="The office chose not to pursue it.")))
    note = "Talked it over with the office manager, leaving this one"
    assert "no_appeal" not in states.classify_note(note, "2026-04-28")["kinds"]
    p2_world(store, ledger, tmp_path, note=note)
    assert tuple(store.conn.execute("SELECT note_by, note_kind FROM ema_ar WHERE has_note = 1").fetchone()) == ("ai", "no_appeal")
    x = st(store, "2026-05-01")
    assert (x["work_state"], x["rule"]) == ("work_now", "decided_no_appeal"), (x["rule"], x["state_basis"])


@pytest.mark.parametrize("done,accepted", [(["decided_not_to_appeal"], True), (["decided_not_to_appeal", "corrected_claim"], False),
                                           (["decided_not_to_appeal", "call"], False)])
def test_p2_h_the_ai_can_only_take_away_a_decision_the_keywords_read(store, ledger, tmp_path, monkeypatch, done, accepted):
    """The keywords read 'per payer rules no appeal, adjust' as that decision and nothing else (a rule). Where the AI reads
    the same note, its reading can only take that away, never add it: the decision alone, the item is accepted on the
    rule's reading; a corrected claim or a call beside it, a person reads the note first (Work now)."""
    from remitwatch import note_reader as NR
    from tests.test_note_reader import FakeClaude, reading
    monkeypatch.setattr(NR, "_CLIENT", FakeClaude(lambda n: reading(done, said="The note records a decision.")))
    p2_world(store, ledger, tmp_path, note="per payer rules no appeal, adjust")
    assert store.conn.execute("SELECT note_by FROM ema_ar WHERE has_note = 1").fetchone()[0] == "ai"
    x = st(store, "2026-05-01")
    want = ("accepted", "decided_no_appeal") if accepted else ("work_now", "decided_no_appeal")
    assert (x["work_state"], x["rule"]) == want, (done, x["rule"], x["state_basis"])


def test_p2_h_a_decision_read_before_the_reader_kept_the_work_is_read_by_a_person_first(store, ledger, tmp_path):
    """An A/R read before this release stored 'no_appeal' alone for 'no appeal rights, resubmit corrected claim' (the
    resubmission dropped): what else such a note recorded is unknown, so a person reads it first (Work now), until the next
    A/R reads the note again."""
    p2_world(store, ledger, tmp_path, note="per payer rules no appeal, adjust")
    store.conn.execute("UPDATE ema_ar SET note_kind = 'no_appeal'")
    store.conn.commit()
    x = st(store, "2026-05-01")
    assert (x["work_state"], x["rule"]) == ("work_now", "decided_no_appeal"), (x["rule"], x["state_basis"])


def test_p2_i_a_decision_not_to_appeal_is_counted_once_as_a_persons_decision(store, ledger, tmp_path):
    """The checker's finding: an accepted decision not to appeal on a line EMA wrote off at posting was counted twice each
    week (given up without a decision, and with the staff's decisions), and the Results tab filed it as the owner's policy.
    It is a person's decision: counted with the staff's alone, closed as a person's decision in EMA, never the owner's
    policy."""
    p2_world(store, ledger, tmp_path, note="per payer rules no appeal, adjust")
    restate(store, "2026-05-01")
    store.conn.execute("UPDATE findings SET written_off_cents = 12000, written_off_when = 'at_posting' WHERE finding_id = 'F1'")
    store.conn.commit()
    from remitwatch import results, selfcheck
    week = selfcheck.given_up(store.conn, today="2026-05-01")
    assert (week["items"], week["cents"]) == (0, 0), week
    assert week["by_staff"]["items"] == 1, week["by_staff"]
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id = 'F1'").fetchone())
    assert f["work_state"] == "accepted" and results._closure({}, f, 0) == "staff", (f["work_state"], f["state_rule"])
    assert "policy" not in results.CLOSURE_LABELS["staff"].lower()
    from remitwatch import settled
    assert set(results.STAFF_DECISION_RULES) == set(settled.STAFF_RULES + settled.DECIDED_RULES)
    _payload, out = results.compute(store.conn, today="2026-05-01")
    assert ["F1", 0] not in out["lists"]["work:policy"], out["lists"]["work:policy"]
    # control: the owner's skin substitute policy and a hide rule stay the owner's policy
    assert results._closure({}, dict(f, state_rule="skin_policy"), 0) == "policy"
    assert results._closure({}, dict(f, state_rule="hidden_rule", status="dismissed", state_basis="Hidden by the rule for X"), 0) == "policy"


@pytest.mark.parametrize("sent", [25, 26, 27, 29])
def test_p1_f_a_corrected_claim_sent_before_the_answers_payment_date_is_still_at_the_payer(store, ledger, tmp_path, sent):
    """The checker's finding: an ERA reaches the practice a day or three before the payment date it carries
    (settled.SEND_LEAD_DAYS), so a corrected claim can go out on the denial's payment date (day 29) or before it. P1
    counted only sends after that date: such a claim, unanswered and still at the payer, was called lost with a proof row
    saying none was sent. A claim sent after the payer received the claim it answered (day 24) is not the one it answered:
    with no answer of its own (the denial of day 29 answers the claim of day 22), it may be at the payer: a follow-up."""
    p1_world(store, ledger, tmp_path)
    send(store, day=b(sent), payer=MEDICARE, payer_id="MCR15", freq="7", code="88331", svc=S1)
    x = st(store, b(520))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (sent, x["rule"], x["state_basis"])


@pytest.mark.parametrize("sent,lost", [(26, False), (29, False), (25, True)])
def test_p1_f_with_no_received_date_a_send_from_three_days_before_the_payment_date_may_be_the_corrected_claim(store, ledger, tmp_path,
                                                                                                          sent, lost):
    """The same when the 835 gives no date the payer received the claim: a corrected claim sent from 3 days before the
    payment date on may be one sent after the ERA came, and the denial of day 29 is its answer to the claim before it, never
    to this one: a follow-up. A send 4 days before (day 25) went before the ERA could come: no corrected claim of this
    denial, and with every window closed the item is lost, as before."""
    p1_world(store, ledger, tmp_path)
    store.conn.execute("UPDATE claims SET received_date = NULL")
    store.conn.commit()
    send(store, day=b(sent), payer=MEDICARE, payer_id="MCR15", freq="7", code="88331", svc=S1)
    x = st(store, b(520))
    want = ("expired", "work_unanswered_expired") if lost else ("work_now", "follow_up_due")
    assert (x["work_state"], x["rule"]) == want, (sent, x["rule"], x["state_basis"])


def test_p1_f_an_answer_to_the_claim_before_the_corrected_one_is_no_answer_to_it(store, ledger, tmp_path):
    """The corrected claim (837, frequency 7, day 200) billed the service as 88332. Medicare's answer of day 230 is of the
    first claim (88331, a claim it received on day 24): it answered that claim again, never the corrected one, which has no
    answer and may still be at the payer: a follow-up, never 'the payer answered the corrected claim'. test_p1_b holds the
    other side: the corrected claim's own answer (a claim received on day 202) makes it lost."""
    p1_world(store, ledger, tmp_path)
    send(store, day=b(200), payer=MEDICARE, payer_id="MCR15", freq="7", code="88332", svc=S1)
    remit(store, trace=F.check_no(3), paid_on=b(230), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": b(24),
         "lines": [ln("88331", 90.44, 0, [("CO", "16", 90.44)], rmk=("MA130",), lcn="1", mods="59", svc=S1)]}])
    x = st(store, b(520))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["rule"], x["state_basis"])


def test_p1_g_a_bill_whose_own_claim_is_not_in_the_837s_proves_nothing(store, ledger, tmp_path):
    """The checker's finding: the 837s on file span the window (other bills' claims), but this bill's own claim to Medicare
    is not among them (sent on paper or through a portal): its corrected claim would not be either, so nothing shows that
    none went. A follow-up, as before the sweep, never lost."""
    p1_world(store, ledger, tmp_path)
    store.conn.execute("DELETE FROM lines_837 WHERE patient_control_number = ?", (F.claim_id(1),))
    store.conn.execute("DELETE FROM claims_837 WHERE patient_control_number = ?", (F.claim_id(1),))
    store.conn.commit()
    send(store, day=b(5), payer=MEDICARE, payer_id="MCR15", n=8, svc=S1)        # another bill's claim: the feed still spans
    x = st(store, b(520))
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["rule"], x["state_basis"])


def _lost_past_every_window(s, today: str) -> dict:
    """Lost to the deadline on the later of the item's last window and the second payer's own limit, with the window as a
    proof row, and nothing left to do in the words a person reads."""
    x = st(s, today)
    assert (x["work_state"], x["rule"]) == ("expired", "work_unanswered_expired"), (today, x["rule"], x["state_basis"])
    lw = x["last_window"]["date"]
    assert x["closed_on"] and lw <= x["closed_on"] < today and not listed(x, today), (x["closed_on"], lw)
    assert "last window closed on" in x["state_basis"] and "lost to the deadline" in x["state_basis"], x["state_basis"]
    assert any(r.get("kind") == "window" and r.get("date") == x["closed_on"] for r in x["evidence"]), x["evidence"]
    from remitwatch import story
    from tests.test_story import plain
    out = story.explain(s.conn, "F1", ledger=None, today=today)
    plain(out)
    assert out["next_step"]["route"] == "nothing" and "lost to the deadline" in out["next_step"]["action"], out["next_step"]
    return x


def test_p4_e_the_new_answer_to_send_the_second_payer_is_lost_once_every_window_closed(store):
    """The checker's finding: second_needs_new_answer never expired (work now in 2028 and 2030, its last window Aug 5,
    2027), while the same item with the share unchanged expires as any follow-up does. Once the item's own windows and the
    second payer's own limit for the claim have closed, it is lost to the deadline, on the later of them; never a day early."""
    p4_reprocessed(store)
    assert st(store, "2026-08-10")["rule"] == "second_needs_new_answer"
    for today in ("2028-06-01", "2030-01-01"):
        x = _lost_past_every_window(store, today)
    shut = x["closed_on"]
    on = st(store, shut)
    assert (on["work_state"], on["rule"]) == ("work_now", "second_needs_new_answer"), (shut, on["rule"], on["state_basis"])


@pytest.mark.parametrize("case", ["pending", "rejected", "gone"])
def test_p3_g_the_second_payers_claim_in_ema_is_lost_once_every_window_closed(store, ledger, tmp_path, case):
    """The checker's finding: the follow-up of the second payer's claim pending in EMA, the claim EMA shows rejected and the
    claim that left the A/R stayed on Work now years after every window closed (the item's last window Mar 2, 2027). As any
    follow-up: lost to the deadline once the item's windows and UMR's own limit have closed, on the later; never a day
    early."""
    p3_item(store)
    p3_ema(store, ledger, tmp_path, ar=[sec_row()])
    if case == "rejected":
        load(store, ledger, tmp_path, [later(posted=dd(60))], ar_rows=[sec_row(status="Rejected", aging=dd(60))])
    elif case == "gone":
        load(store, ledger, tmp_path, [later(posted=dd(60))], ar_rows=[other_row(dd(60))])
    rule = {"pending": "follow_up_due", "rejected": "second_rejected_in_ema", "gone": "follow_up_due"}[case]
    p3_newer(store, ledger, tmp_path, "2026-12-01")
    assert st(store, "2027-01-15")["rule"] == rule
    for today in ("2028-06-01", "2031-01-01"):
        x = _lost_past_every_window(store, today)
    shut = x["closed_on"]
    on = st(store, shut)
    assert (on["work_state"], on["rule"]) == ("work_now", rule), (shut, on["rule"], on["state_basis"])
