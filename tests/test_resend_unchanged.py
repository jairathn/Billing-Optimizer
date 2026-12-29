"""
A claim sent again unchanged after an authorization or referral denial is no work to follow up: the denial's fix is due.

The judge's reads of 11 Dec 2026: a Medicaid plan denied a visit for a missing referral (PR-288). Two weeks later the
practice sent the same claim again: an original, the same lines, nothing added. No answer came, and months later the item
said "Follow up": ask the plan whether it received the claim. A call fixes nothing there: the claim never carried a
referral (the same patient's other visit, sent again that day the same way, was denied again for it). The work is the
referral from the member's primary care office, a retroactive one if needed, then a corrected claim with its number.

Now when the follow-up of such a resend falls due (states.resend_unchanged: the 837s show it went as an original again
with the same lines as the claim the plan answered and no authorization number), the item is the denial's own work under
the rule resend_unchanged: the authorization or referral decision, never a call, with the 837s as proof. Its step says not
to call and to check the plan's portal for a referral put on file before the resend. A corrected claim, a changed line, an
authorization number on the resend, and a denial of another kind keep the follow-up. The dashboard's copy keeps no
authorization number of a claim: it shows the state the run stored. Invented data only (the builders of
tests/test_states.py), on the file store and the compact image, and the drawer on the server and the dashboard's copy.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import insights, states, story, x12_837
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, charge, item, later, ledger, line_key, ln, load, new_store, pay, remit  # noqa: F401
from tests.test_story import dashboard_copy

PLAN_835 = "BIGCO HEALTH"                  # filed as Medicaid (CLP06 MC): the group "Bigco Health Medicaid"
PLAN_EMA = "Bigco Community Plan Test"
VISIT = D(2026, 2, 9)


def dd(n: int) -> str:
    return (VISIT + dt.timedelta(days=n)).isoformat()


TODAY = dd(160)
LINES = (("99204", ""), ("87102", ""))


def _send(s, *, day: str, freq: str = "1", lines=LINES, auth: str | None = None, referral: str | None = None,
          version: int = x12_837.READ_VERSION) -> None:
    """One 837 claim of the bill as the reader of `version` keeps it: its authorization number (REF*G1) and, since version
    7, its referral number (REF*9F)."""
    x12_837.ensure_schema(s.conn)
    cid = F.claim_id(1)
    key = f"K837-{day}-{freq}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id, "
                   "prior_auth, referral, read_version) VALUES (?,?,?,?,?,?,?,?,?)",
                   (key, cid, day, freq, PLAN_835, "BIG01", auth, referral, version))
    for i, (code, mods) in enumerate(lines):
        s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, "
                       "service_date, units) VALUES (?,?,?,?,?,?,?,?)", (f"{key}-{i}", key, cid, i + 1, code, mods or None,
                                                                         VISIT.isoformat(), 1))
    s.conn.commit()


def _world(s, ledger, tmp_path, *, resend: dict | None = None, carc: str = "288", group: str = "PR", ends: dt.date = D(2026, 7, 9)) -> None:
    """The claim went on day 8; the plan answered on day 12 (the visit and the culture {group}-{carc}); the claim went again
    on day 28 (`resend`: how it changed); nothing since. EMA's reports end on `ends` (day 150), and its A/R holds the line Denied
    with a note."""
    _send(s, day=dd(8))
    _send(s, day=dd(28), **(resend or {}))
    ans = dd(12)
    tk = remit(s, trace=F.check_no(1), paid_on=ans, payer=PLAN_835,
               claims=[{"pcn": F.claim_id(1), "cfi": "MC", "received": dd(8),
                        "lines": [ln("99204", 245, 0, [(group, carc, 245)], svc=VISIT.isoformat(), lcn="1"),
                                  ln("87102", 40, 0, [(group, carc, 40)], svc=VISIT.isoformat(), lcn="2")]}])
    sig, act = {"288": "DENIED_REFERRAL", "197": "DENIED_AUTH"}.get(carc, "DENIED_MISSING_INFO"), "correct_and_resubmit"
    ev = {"carc_group": group, "payer_rate_cents": 5115, "payer_rate_basis": "Bigco Health Medicaid's usual 2026 rate for 99204"}
    if group == "PR":
        ev["patient_share"] = {"cents": 24500, "pr": [[f"PR-{carc}", 24500]], "charge_cents": 24500, "payers_paid_cents": 0}
    item(s, signal=sig, category="denial", carc=carc, actionable=act, procedure_code="99204", billed_code="99204",
         charge_cents=24500, expected_cents=5115, shortfall_cents=5115, payment_date=ans, service_date=VISIT.isoformat(),
         payer_name=PLAN_835, payer_group="Bigco Health Medicaid", payer_kind="medicaid", appeal_deadline=dd(365),
         deadline_basis="Bigco Health Medicaid: corrected claim within 365 days of the date of service", evidence=ev,
         line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk)
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=VISIT, cpt="99204", current=245, denial=245, status="Denied",
                   note="resubmitted claim", aging=ends, primary=PLAN_EMA)]
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="99204", amount=245, svc=VISIT, status="Denied", primary=PLAN_EMA,
                                      payer=PLAN_EMA),
                               pay(F.link_no(1), F.check_no(1), 0, cpt="99204", svc=VISIT, posted=D(2026, 2, 24), payer=PLAN_EMA,
                                   reason=f"{group}-{carc}"),
                               later(posted=ends)], ar_rows=ar)


def _state(s) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=TODAY)


def test_a_resend_that_changed_nothing_is_no_follow_up_the_referral_is_the_work(store, ledger, tmp_path):
    _world(store, ledger, tmp_path)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", states.RESEND_UNCHANGED_RULE), (x["rule"], x["state_basis"])
    assert x["route"] == "decide" and x["appeal_block"] == "check_first", (x["route"], x["appeal_block"])
    assert "same lines and no referral or authorization number" in x["state_basis"] and "corrected claim" in x["state_basis"], \
        x["state_basis"]
    row = next(r for r in x["evidence"] if r["source"] == "837" and r["kind"] == "sends")
    assert row["date"] == dd(28), row
    assert insights.work_type("DENIED_REFERRAL", "correct_and_resubmit", "288", x["rule"]) != "follow"


@pytest.mark.parametrize("case", ["corrected", "changed_line", "authorization", "referral", "read_before_referrals_were_kept",
                                  "missing_info"])
def test_a_corrected_claim_a_changed_line_a_number_or_another_denial_keep_the_follow_up(store, ledger, tmp_path, case):
    """The review of 11 Dec 2026 (M2) added two: a resend that carried a referral number (REF*9F, which the 837 reader keeps
    since its version 7) carried what the denial asked for, and a resend read before that version may have carried one
    that was never read (until its file is read again), so neither is read as sent again unchanged."""
    kw = {"corrected": dict(resend={"freq": "7"}), "changed_line": dict(resend={"lines": (("99204", "25"), ("87102", ""))}),
          "authorization": dict(resend={"auth": "REF-TEST-1"}), "referral": dict(resend={"referral": "RFTEST00007"}),
          "read_before_referrals_were_kept": dict(resend={"version": 6}), "missing_info": dict(carc="16", group="CO")}[case]
    _world(store, ledger, tmp_path, **kw)
    x = _state(store)
    assert x["rule"] == "follow_up_due", (case, x["rule"], x["state_basis"])


def test_an_authorization_denials_resend_is_read_by_its_authorization_number_whenever_it_was_read(store, ledger, tmp_path):
    """REF*G1, the authorization number, has always been read: an authorization denial's resend read before version 7, with
    none, is still read as sent again unchanged; the words name the authorization alone."""
    _world(store, ledger, tmp_path, carc="197", group="CO", resend={"version": 6})
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", states.RESEND_UNCHANGED_RULE), (x["rule"], x["state_basis"])
    assert "same lines and no authorization number" in x["state_basis"], x["state_basis"]


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_the_drawer_says_not_to_call_and_to_send_the_corrected_claim(tmp_path, host):
    from remitwatch import ema_ledger as el
    s = new_store(str(tmp_path / "store.sqlite"))
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        _world(s, lg, tmp_path)
        if host == "server":
            out = story.explain(s.conn, "F1", ledger=lg, today=TODAY)
        else:
            st = _state(s)
            s.conn.execute("UPDATE findings SET work_state=?, follow_up_on=?, state_basis=?, state_rule=?, appeal_block=? "
                           "WHERE finding_id='F1'", (st["work_state"], st["follow_up_on"], st["state_basis"], st["rule"], st["appeal_block"]))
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
    assert (out["state"]["work_state"], out["state"]["rule"]) == ("work_now", states.RESEND_UNCHANGED_RULE), out["state"]["rule"]
    assert n["route"] == "decide" and "referral" in n["action"], (n["route"], n["action"])
    assert n["steps"][0].startswith("Do not call Bigco Health Medicaid about the claim sent again on"), n["steps"]
    assert "frequency 7" in n["steps"][0] and "A Medicaid member cannot be billed" in " ".join(n["steps"]), n["steps"]
    assert n["deadline"] == dd(365), n["deadline"]


def test_a_line_whose_units_are_no_number_never_stops_the_states(store, ledger, tmp_path):
    """An 837 line read with units that are no number (a file read wrong) is compared as its text: the state is still
    decided, and a claim whose lines differ so is not read as sent again unchanged."""
    _world(store, ledger, tmp_path)
    store.conn.execute("UPDATE lines_837 SET units = 'n/a' WHERE claim_837_key = ? AND line_seq = 1", (f"K837-{dd(8)}-1",))
    store.conn.commit()
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", "follow_up_due"), (x["rule"], x["state_basis"])
    store.conn.execute("UPDATE lines_837 SET units = 1.0 WHERE claim_837_key = ? AND line_seq = 1", (f"K837-{dd(8)}-1",))
    store.conn.commit()
    assert _state(store)["rule"] == states.RESEND_UNCHANGED_RULE
