"""A claim that went to another payer first, and reached the refusing payer too late (the hand read of 24 Dec 2026).

A payer refuses a claim as filed too late (CO-29). The page asked for proof that it was sent in time, while the claims on
file already showed that this payer first received it after its own limit, counted even from the other payer's answer. Four
such items were on the billers' list:
  a second payer's refusal after a first payer that answered without an 835 (EMA alone shows the payment);
  a Medicare contractor's, whose group read again as a name is another group, so that no send ever matched it;
  a whole claim's item, which only EMA's charge entry was asked about.
Each is lost to the deadline, with its dated proof. A claim sent inside the limit, or within the limit counted from the
other payer's answer, stays listed: proof that it was filed in time may win it.

Every claim, payer and amount is invented. Each test runs on the server's file store and on the compact in-memory image.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tests import ema_fixtures as F
from tests import test_states as TS
from tests.test_guard_jlm import _send837, _tables_837
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import charge, later, ledger, load, pay  # noqa: F401


def on(n: int) -> str:
    return (dt.date.fromisoformat(TS.S) + dt.timedelta(days=n)).isoformat()


def d(n: int) -> dt.date:
    return dt.date.fromisoformat(TS.S) + dt.timedelta(days=n)


def refused(store, *, day: int, payer: str, group: str, kind: str, whole=False, received=None):
    tk = TS.remit(store, trace=F.check_no(1), paid_on=on(day), payer=payer, claims=[
        {"pcn": F.claim_id(1), "received": on(received) if received else None,
         "lines": [TS.ln("99213", 150, 0, [("CO", "29", 150)], svc=TS.S)]}])
    more = dict(signal="CLAIM_DENIED_UNPAID", procedure_code=None, billed_code=None, line_key=None,
                evidence={"unpaid": [["99213", TS.S]], "codes": ["99213"]}) if whole else \
        dict(signal="DENIED_TIMELY_FILING", procedure_code="99213", line_key=TS.line_key(store, tk))
    TS.item(store, carc="29", category="denial", service_date=TS.S, payment_date=on(day), payer_group=group, payer_kind=kind,
            payer_name=payer, claim_key=f"{tk}-0", transaction_key=tk, appeal_deadline="2028-12-31", **more)


def world(store):
    """The claim files on file reach back before the service."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(9), "2026-01-10", [("99212", "", 1, "2026-01-05")], sub="OTHER")


def first_answer(store, day: int, payer="UMR TEST", code="99213"):
    TS.remit(store, trace=F.check_no(2), paid_on=on(day), payer=payer, claims=[
        {"pcn": F.claim_id(1), "lines": [TS.ln(code, 150, 0, [("CO", "22", 150)], svc=TS.S)]}])


@pytest.mark.parametrize("sent,lost", [(593, True), (375, False), (381, True), (380, False)])
def test_medicare_got_it_a_year_after_the_other_insurers_answer(store, sent, lost):
    """Another insurer answered on day 15. Medicare's year counted even from that answer ends on day 380: a claim Medicare
    first got on day 593 is lost, one it got inside that year may still be proved."""
    world(store)
    _send837(store, "K1", F.claim_id(1), on(5), [("99213", "", 1, TS.S)], payer="UMR TEST", payer_id="39026")
    _send837(store, "K2", F.claim_id(1, 2), on(sent), [("99213", "", 1, TS.S)], payer="MEDICARE KY", payer_id="15102")
    first_answer(store, 15)
    refused(store, day=sent + 8, payer="MEDICARE KY", group="Medicare KY (CGS J15)", kind="medicare", received=sent)
    x = TS.state(store, today=on(sent + 20))
    assert (x["rule"] == "filed_late") is lost, (x["work_state"], x["rule"], x["state_basis"])
    if lost:
        assert x["work_state"] == "expired" and "reached Medicare KY (CGS J15) only on" in x["state_basis"], x["state_basis"]
        assert [r["source"] for r in x["evidence"]] == ["837", "835", "837", "codes", "835"], x["evidence"]
    else:
        assert x["work_state"] == "work_now", x["state_basis"]


@pytest.mark.parametrize("sent,sent_other_bill,lost", [(190, None, True), (100, None, False), (190, 60, False)])
def test_a_whole_claims_refusal_is_read_by_its_own_sends(store, sent, sent_other_bill, lost):
    """The whole claim was refused as filed late after another payer's answer of day 16: its own two sends date both. The
    same services on another bill of the patient, sent in between, prove nothing: listed."""
    world(store)
    _send837(store, "K1", F.claim_id(1), on(11), [("99213", "", 1, TS.S)], payer="MEDICAID TEST IN", payer_id="77001")
    _send837(store, "K2", F.claim_id(1, 2), on(sent), [("99213", "", 1, TS.S)], payer="ANTHEM TEST", payer_id="00227")
    if sent_other_bill:
        _send837(store, "K3", F.claim_id(5), on(sent_other_bill), [("99213", "", 1, TS.S)], payer="ANTHEM TEST", payer_id="00227")
    first_answer(store, 16, payer="MEDICAID TEST IN")
    refused(store, day=sent + 13, payer="ANTHEM TEST", group="Anthem / BCBS", kind="commercial", whole=True, received=sent)
    x = TS.state(store, today=on(sent + 30))
    assert (x["rule"] == "filed_late") is lost, (x["work_state"], x["rule"], x["state_basis"])
    if lost:
        assert x["work_state"] == "expired" and x["state_basis"].startswith("Lost to timely filing: the claim of "), x["state_basis"]
        assert "None" not in x["state_basis"], x["state_basis"]


def test_a_whole_claim_first_sent_after_the_limit_says_so(store):
    world(store)
    _send837(store, "K1", F.claim_id(1), on(120), [("99213", "", 1, TS.S)], payer="ANTHEM TEST", payer_id="00227")
    refused(store, day=130, payer="ANTHEM TEST", group="Anthem / BCBS", kind="commercial", whole=True)
    x = TS.state(store, today=on(140))
    assert (x["work_state"], x["rule"]) == ("expired", "filed_late"), x["state_basis"]
    assert "the first claim for the services of " in x["state_basis"] and "None" not in x["state_basis"], x["state_basis"]


@pytest.mark.parametrize("sent,posted,lost", [(146, 33, True), (120, 33, False), (146, None, False), (146, 150, False)])
def test_the_first_payers_answer_ema_alone_shows_counts_from_its_posting(store, ledger, tmp_path, sent, posted, lost):
    """The first payer answered without an 835: EMA posted its answer on day 33. The second payer's 90 days counted even
    from that posting end on day 123: a claim it first got on day 146 is lost, one it got on day 120 may be proved. No
    posting, or one after the claim went out, dates no answer: listed."""
    world(store)
    _send837(store, "K1", F.claim_id(1), on(4), [("99213", "", 1, TS.S)], payer="UMR TEST", payer_id="39026")
    _send837(store, "K2", F.claim_id(1, 2), on(sent), [("99213", "", 1, TS.S)], payer="ANTHEM TEST", payer_id="00227")
    refused(store, day=sent + 7, payer="ANTHEM TEST", group="Anthem / BCBS", kind="commercial", received=sent)
    rows = [charge(F.link_no(1), amount=150, posted=d(4)), pay(F.link_no(1), F.check_no(1), 0, posted=d(sent + 8))]
    if posted:
        rows.append(pay(F.link_no(1), F.check_no(8), 0, posted=d(posted), payer="UMR TEST PLAN"))
    load(store, ledger, tmp_path, rows + [later(posted=d(sent + 20))])
    x = TS.state(store, today=on(sent + 30))
    assert (x["rule"] == "filed_late") is lost, (x["work_state"], x["rule"], x["state_basis"])
    if lost:
        assert "answered (EMA posted it on" in x["state_basis"], x["state_basis"]
        assert any(r["source"] == "production" and "posted in EMA on" in r["text"] for r in x["evidence"]), x["evidence"]


@pytest.mark.parametrize("whole", [False, True])
def test_a_payment_taken_back_as_filed_late_is_disputed(store, whole):
    """The payer took the claim in after its limit and paid it, then took its payment back 337 days later as filed late. It had
    accepted the claim: the takeback is disputed, whatever the day it was sent (the hand read of 24 Dec 2026)."""
    world(store)
    _send837(store, "K1", F.claim_id(1), on(98), [("99213", "", 1, TS.S)], payer="ANTHEM TEST", payer_id="00227")
    TS.remit(store, trace=F.check_no(3), paid_on=on(113), payer="ANTHEM TEST", claims=[
        {"pcn": F.claim_id(1), "received": on(98), "lines": [TS.ln("99213", 150, 98, [("CO", "45", 52)], svc=TS.S)]}])
    TS.remit(store, trace=F.check_no(4), paid_on=on(450), payer="ANTHEM TEST", claims=[
        {"pcn": F.claim_id(1), "status": "22", "received": on(98), "lines": [TS.ln("99213", -150, -98, [("CO", "45", -52)], svc=TS.S)]}])
    refused(store, day=450, payer="ANTHEM TEST", group="Anthem / BCBS", kind="commercial", whole=whole, received=98)
    x = TS.state(store, today=on(470))
    assert x["rule"] != "filed_late" and x["work_state"] == "work_now", (x["work_state"], x["rule"], x["state_basis"])


def test_a_claim_first_sent_after_the_limit_and_never_paid_is_lost(store):
    """The control: the same dates with no payment before the refusal."""
    world(store)
    _send837(store, "K1", F.claim_id(1), on(98), [("99213", "", 1, TS.S)], payer="ANTHEM TEST", payer_id="00227")
    refused(store, day=450, payer="ANTHEM TEST", group="Anthem / BCBS", kind="commercial", received=98)
    assert TS.state(store, today=on(470))["rule"] == "filed_late"
