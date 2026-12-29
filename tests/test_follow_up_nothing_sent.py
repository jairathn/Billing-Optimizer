"""
A follow-up date set in EMA on a Medicare claim returned as unprocessable is no follow-up when no claim went out since.

The judge's reads of 11 Dec 2026: Medicare returned a pathology service as unprocessable, CO-16 with MA130 (no appeal
rights: a new claim fixes it) and N286 (the referring provider's NPI missing), the day after the claim went out. A month
later a person wrote a billing note that only set a follow-up date in EMA. That day passed, and the item said "that day
passed with no answer from the payer on file: read the claim's notes in EMA, then follow up". But Medicare's answer was on
file, and the 837s, which ran months past the follow-up date, showed no claim sent after it: nothing was at the payer to
follow up. Now such an item stays the denial's own work: send the new claim with what the remark asks for (rule
follow_up_nothing_sent, route corrected, the kind "Fix and resubmit"), by Medicare's year from the service.

Only where an 837 would show the fix: traditional Medicare's new claim after MA130 goes through the clearinghouse. A claim
sent after the answer, an 837 feed that ends before the follow-up date, a follow-up date still ahead and another payer's
denial (a corrected claim can go through its portal, which leaves no 837) keep their rules. Invented data only (the
builders of tests/test_states.py and tests/test_guard_a.py), on the server's store file and on the compact image the
serverless cycle analyses (the review of 11 Dec 2026, L6), each with the dashboard's copy built from it.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states, story, x12_837
from tests import ema_fixtures as F
from tests.test_guard_a import ar_line, send_837
from tests.test_states import item, line_key, ln, pay, remit
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_story import _env, dashboard_copy, ledger  # noqa: F401  (fixtures, as the suite imports them)

D = dt.date
P = F.PAYERS
TODAY = "2026-11-25"
ANSWER = "2026-03-08"
MA130 = ("Medicare Part B: a claim returned as unprocessable (MA130) is fixed by sending a new claim within 1 calendar year of the "
         "date of service (42 CFR 424.44)")
NOTE = "Test note: fixture claim reviewed"


def _feed_to(store, day: str) -> None:
    """Another bill's claim sent on `day`: the 837 feed on file runs to it."""
    x12_837.ensure_schema(store.conn)
    key = f"K837-OTHER-{day}"
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                       "VALUES (?,?,?,?,?,?)", (key, F.claim_id(7), day, "1", "KY MEDICARE TEST", "MCRKY"))
    store.conn.commit()


def _world(store, ledger, tmp_path, *, follow: D = D(2026, 5, 1), feed_to: str = "2026-11-20", resent: str | None = None,
           medicare: bool = True) -> None:
    """The claim went out Mar 7 and Medicare answered Mar 8 (CO-16, MA130, N286); a billing note and a follow-up date in EMA."""
    payer = "KY MEDICARE TEST" if medicare else "BLUE CROSS TEST"
    send_837(store, day="2026-03-07", payer=payer, payer_id="MCRKY" if medicare else "BCBS1", code="88305")
    if resent:
        send_837(store, day=resent, payer=payer, payer_id="MCRKY" if medicare else "BCBS1", sub=2, code="88305")
    _feed_to(store, feed_to)
    tk = remit(store, trace=F.check_no(1), paid_on=ANSWER, payer=payer,
               claims=[{"pcn": F.claim_id(1), "cfi": "MB" if medicare else "12", "received": "2026-03-07",
                        "lines": [ln("88305", 175, 0, [("CO", "16", 175)], lcn="1", rmk=["MA130", "N286"])]}])
    kw = (dict(payer_name=payer, payer_group="Medicare KY (CGS J15)", payer_kind="medicare", deadline_basis=MA130)
          if medicare else dict(payer_name=payer, payer_group="Anthem / BCBS", payer_kind="commercial",
                                deadline_basis="Anthem: a corrected claim within 90 days of the date of service"))
    item(store, signal="DENIED_MISSING_INFO", carc="16", rarc="MA130,N286", actionable="correct_and_resubmit",
         title="Denied: information missing", procedure_code="88305", billed_code="88305", charge_cents=17500,
         expected_cents=8420, shortfall_cents=8420, payment_date=ANSWER, appeal_deadline="2027-03-02",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, **kw)
    ar_line(store, ledger, tmp_path, note=NOTE, follow=follow, aging=D(2026, 4, 7), status="Denied", cpt="88305", amount=175,
            rows=[pay(F.link_no(1), F.check_no(1), 0, cpt="88305", posted=D(2026, 3, 10), payer=P["medicare"] if medicare else P["bcbs"])])


def _state(store) -> dict:
    return states.states_of(store.conn, [dict(r) for r in store.conn.execute("SELECT * FROM findings")], today=TODAY)["F1"]


def _explain(store, ledger, tmp_path, host: str) -> dict:
    if host == "server":
        return story.explain(store.conn, "F1", ledger=ledger, today=TODAY)
    st = _state(store)      # the dashboard's copy shows the state the run stored on the full store
    store.conn.execute("UPDATE findings SET work_state=?, follow_up_on=?, state_basis=?, state_rule=?, appeal_block=? WHERE finding_id='F1'",
                       (st["work_state"], st["follow_up_on"], st["state_basis"], st["rule"], st["appeal_block"]))
    store.conn.commit()
    mem = dashboard_copy(store, tmp_path)
    try:
        return story.explain(mem.conn, "F1", today=TODAY)
    finally:
        mem.close()


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_a_passed_follow_up_date_with_no_claim_sent_since_is_the_new_claim_still_to_send(store, ledger, tmp_path, host):
    _world(store, ledger, tmp_path)
    out = _explain(store, ledger, tmp_path, host)
    st, n = out["state"], out["next_step"]
    assert (st["work_state"], st["rule"]) == ("work_now", "follow_up_nothing_sent"), (st["rule"], st["state_basis"])
    assert "no answer from the payer" not in st["state_basis"], st["state_basis"]
    assert "Mar 8, 2026" in st["state_basis"] and "Nov 20, 2026" in st["state_basis"], st["state_basis"]
    assert n["route"] == "corrected" and "new claim" in n["action"], (n["route"], n["action"])
    assert n["deadline"] == "2027-03-02"
    words = " ".join([n["action"]] + list(n["steps"]))
    assert "nothing is at the payer to follow up" in words and "Do not call" in words, words
    assert "referring" in words, words           # N286: the fix the new claim carries
    from remitwatch import insights
    assert insights.work_type("DENIED_MISSING_INFO", "correct_and_resubmit", "16", st["rule"]) == "fix"


@pytest.mark.parametrize("case", ["resent", "feed_ends_early", "follow_up_ahead", "commercial"])
def test_where_an_837_cannot_show_it_or_a_claim_went_the_follow_up_stands(store, ledger, tmp_path, case):
    kw = {"resent": dict(resent="2026-04-20"), "feed_ends_early": dict(feed_to="2026-04-15"),
          "follow_up_ahead": dict(follow=D(2026, 12, 10)), "commercial": dict(medicare=False)}[case]
    _world(store, ledger, tmp_path, **kw)
    st = _state(store)
    assert st["rule"] != "follow_up_nothing_sent", (case, st["rule"], st["state_basis"])
    if case in ("feed_ends_early", "commercial"):
        # EMA's reports end on Apr 7, before the follow-up day of May 1: nobody can tell from them whether it was done (remitwatch.silence)
        assert (st["work_state"], st["rule"]) == ("cant_check", "cant_check_files_end"), (case, st["rule"], st["state_basis"])
        ar_line(store, ledger, tmp_path, note=NOTE, follow=D(2026, 5, 1), aging=D(2026, 5, 4), status="Denied", cpt="88305", amount=175)
        st = _state(store)
        assert (st["work_state"], st["rule"]) == ("work_now", "follow_up_due"), (case, st["rule"], st["state_basis"])
    if case == "follow_up_ahead":
        assert (st["work_state"], st["rule"]) == ("waiting", "ema_follow_up"), (case, st["rule"], st["state_basis"])
