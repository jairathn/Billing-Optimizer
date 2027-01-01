"""
A late-filing write-off the practice posted in EMA while the payer's filing limit is still open is reversed, and the
denial is worked by its own fix.

The judge's reads of 11 Dec 2026: Medicare returned a visit as unprocessable (CO-16 with MA130 and N382, an invalid
patient identifier) a week after the service. Months later EMA wrote the line off as late filing (CO-29), in a posting
of many patients' lines the same day. No remittance ever said CO-29, and Medicare's limit (a calendar year from the
service) was months away. EMA's outcome read the line as lost to late filing, so its step said "appeal only with proof
the claim reached the payer in time ... else let it go as lost to timely filing": the money was still owed, and the fix
was a new claim with the patient's right identifier. Now, while no remittance of the service says CO-29 and the payer's
filing limit for the service has not passed, the item is routed by its own denial (MA130: a new claim) and says to
reverse the write-off. A payer's own late-filing denial (an 835 with CO-29), and a write-off after the filing limit
passed, keep the late-filing step.

Invented data only (the builders of tests/test_states.py, tests/ema_fixtures.py), on the server's store file with its
ledger and on the compact image the serverless cycle analyses (the review of 11 Dec 2026, L6), each with the dashboard's
copy the serverless site serves built from it.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import ema_checks as ec, settled, states, story
from tests import ema_fixtures as F
from tests.test_states import SVC, adj, charge, item, later, line_key, ln, load, remit, pay
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_story import _env, dashboard_copy, ledger  # noqa: F401  (fixtures, as the suite imports them)

D = dt.date
P = F.PAYERS
TODAY = "2026-09-14"
WROTE_OFF = D(2026, 7, 27)
MA130 = ("Medicare Part B: a claim returned as unprocessable (MA130) is fixed by sending a new claim within 1 calendar year of the "
         "date of service (42 CFR 424.44)")


def _world(store, ledger, tmp_path, *, payer_29: bool = False, svc: D = SVC) -> None:
    """Medicare's answer of the visit (99203) eight days after it: CO-16 with MA130 and N382. EMA posted it at $0, then
    wrote the line off as late filing (CO-29) on a day it did the same to ten other patients' lines (a bulk posting)."""
    day = svc.isoformat()
    paid_on = (svc + dt.timedelta(days=8)).isoformat()
    tk = remit(store, trace=F.check_no(1), paid_on=paid_on, payer="MEDICARE PART B TEST",
               claims=[{"pcn": F.claim_id(1), "cfi": "MB", "received": (svc + dt.timedelta(days=2)).isoformat(),
                        "lines": [ln("99203", 140, 0, [("CO", "16", 140)], svc=day, lcn="1", rmk=["MA130", "N382"])]}])
    if payer_29:
        # the payer's own late-filing denial of the service, on a later remittance
        remit(store, trace=F.check_no(2), paid_on=(svc + dt.timedelta(days=60)).isoformat(), payer="MEDICARE PART B TEST",
              claims=[{"pcn": F.claim_id(1, sub=2), "cfi": "MB", "received": (svc + dt.timedelta(days=50)).isoformat(),
                       "lines": [ln("99203", 140, 0, [("CO", "29", 140)], svc=day, lcn="1")]}])
    item(store, signal="DENIED_MISSING_INFO", carc="16", rarc="MA130,N382", actionable="correct_and_resubmit",
         title="Denied: information missing", procedure_code="99203", billed_code="99203", charge_cents=14000,
         expected_cents=7230, shortfall_cents=7230, payer_name="MEDICARE PART B TEST", payer_group="Medicare KY (CGS J15)",
         payer_kind="medicare", service_date=day, payment_date=paid_on,
         appeal_deadline=(svc.replace(year=svc.year + 1)).isoformat(), deadline_basis=MA130,
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    rows = [charge(F.link_no(1), cpt="99203", amount=140, svc=svc, payer=P["medicare"], primary=P["medicare"]),
            pay(F.link_no(1), F.check_no(1), 0, cpt="99203", svc=svc, posted=svc + dt.timedelta(days=14), payer=P["medicare"],
                primary=P["medicare"]),
            adj(F.link_no(1), "CO-29", 140, cpt="99203", svc=svc, posted=WROTE_OFF, payer=P["medicare"], primary=P["medicare"])]
    for i in range(1, settled.BATCH_PATIENTS + 1):
        lk = F.link_no(10 + i)
        s_, dob = D(2026, 1, 5) + dt.timedelta(days=i), D(1950, 1, i + 1)
        rows += [charge(lk, amount=150, patient=i % 4, svc=s_, dob=dob),
                 adj(lk, "CO-29", 150, patient=i % 4, svc=s_, dob=dob, posted=WROTE_OFF)]
    load(store, ledger, tmp_path, rows + [later(posted=D(2026, 9, 1))])


def _explain(store, ledger, tmp_path, host: str) -> dict:
    if host == "server":
        return story.explain(store.conn, "F1", ledger=ledger, today=TODAY)
    # the dashboard's copy shows the state the run stored on the full store (story._state_of), as the cycle saves it
    st = states.states_of(store.conn, [dict(r) for r in store.conn.execute("SELECT * FROM findings")], today=TODAY)["F1"]
    store.conn.execute("UPDATE findings SET work_state=?, follow_up_on=?, state_basis=?, state_rule=?, appeal_block=? WHERE finding_id='F1'",
                       (st["work_state"], st["follow_up_on"], st["state_basis"], st["rule"], st["appeal_block"]))
    store.conn.commit()
    mem = dashboard_copy(store, tmp_path)
    try:
        return story.explain(mem.conn, "F1", today=TODAY)
    finally:
        mem.close()


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_a_late_filing_write_off_no_remittance_gave_is_reversed_and_the_denial_worked(store, ledger, tmp_path, host):
    _world(store, ledger, tmp_path)
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    assert ec.line_outcomes(store.conn, [f], code_once=lambda x: True, today=TODAY)["F1"]["outcome"] == "lost_to_timely_filing"
    out = _explain(store, ledger, tmp_path, host)
    n = out["next_step"]
    assert out["state"]["work_state"] == "work_now", out["state"]
    assert n["route"] == "corrected", (n["route"], n["action"])
    words = " ".join([n["action"]] + list(n["steps"]))
    assert "proof" not in n["action"] and "lost to timely filing" not in words, words
    assert "new claim" in n["action"], n["action"]
    # the write-off is the practice's own, made early: reverse it
    assert "reverse EMA's write-off of $140.00" in words and "CO-29" in words, words
    assert "no remittance" in words and "Mar 2, 2027" in words, words
    # N382: the claim went out with an identifier Medicare could not match
    assert "Medicare ID" in words, words


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_the_payers_own_late_filing_denial_keeps_the_late_filing_step(store, ledger, tmp_path, host):
    _world(store, ledger, tmp_path, payer_29=True)
    n = _explain(store, ledger, tmp_path, host)["next_step"]
    assert n["route"] == "decide" and "proof" in n["action"], (n["route"], n["action"])


def test_the_route_reads_the_payers_answers_and_its_filing_limit():
    """route_of on the facts alone: an EMA write-off read as late filing routes by the denial's own fix only while no
    remittance of the service says CO-29 and the payer's filing limit for the service has not passed."""
    f = {"signal": "DENIED_MISSING_INFO", "category": "denial", "actionable": "correct_and_resubmit", "carc": "16", "rarc": "MA130",
         "payer_group": "Medicare KY (CGS J15)", "payer_kind": "medicare", "service_date": "2026-03-02", "payment_date": "2026-03-10"}
    row = {"line_key": "L1", "status": "1", "date": "2026-03-10", "svc": "2026-03-02", "code": "99203", "adj": [("CO", "16", 14000)],
           "cadj": [], "reversed_by": None}
    fx = {"item": f, "outcome": {"outcome": "lost_to_timely_filing", "carcs": ["CO-29"]}, "r835": {"rows": [row]},
          "ctx": {"today": "2026-09-14"}}
    st = {"work_state": "work_now", "rule": "open"}
    assert states.route_of(fx, st) == "corrected"
    assert states.route_of(dict(fx, ctx={"today": "2027-03-03"}), st) == "decide"
    late = dict(row, adj=[("CO", "29", 14000)], date="2026-05-01")
    assert states.route_of(dict(fx, r835={"rows": [row, late]}), st) == "decide"
    assert states.route_of(dict(fx, ctx={}), st) == "decide"         # no day to measure the limit by: as before


def _refused_visit(store, ledger, tmp_path, *, payer_29: bool = False, until: str = "2027-09-30", payer: str = "HUMANA TEST", cfi: str = "16",
                   group: str = "Humana", kind: str = "medicare_advantage") -> None:
    """Humana refused a visit billed with modifier 25 as bundled (CO-236) 20 days after it. EMA posted that answer at $0 and, on
    a later day with no remittance, wrote the visit off as filed late (CO-29), with ten other patients' lines."""
    hum = payer
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-22", payer=hum,
               claims=[{"pcn": F.claim_id(1), "cfi": cfi, "received": "2026-03-07",
                        "lines": [ln("99213", 140, 0, [("CO", "236", 140)], svc=SVC.isoformat(), lcn="1", mods="25"),
                                  ln("17000", 160, 80, [("CO", "45", 80)], svc=SVC.isoformat(), lcn="2")]}])
    if payer_29:
        remit(store, trace=F.check_no(2), paid_on="2026-05-20", payer=hum,
              claims=[{"pcn": F.claim_id(1, sub=2), "cfi": cfi, "received": "2026-05-10",
                       "lines": [ln("99213", 140, 0, [("CO", "29", 140)], svc=SVC.isoformat(), lcn="1", mods="25")]}])
    item(store, signal="EM_BUNDLED_MOD25", category="bundling", carc="236", rarc=None, actionable="appeal", modifiers="25",
         title="99213 (25) bundled", procedure_code="99213", billed_code="99213", charge_cents=14000, expected_cents=7230,
         shortfall_cents=7230, payer_name=hum, payer_group=group, payer_kind=kind, service_date=SVC.isoformat(),
         payment_date="2026-03-22", appeal_deadline=until, deadline_basis="the plan's window to dispute",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, evidence={"same_day_codes": ["17000"]})
    kw = dict(cpt="99213", svc=SVC, payer=hum, primary=hum)
    rows = [charge(F.link_no(1), amount=140, **kw), pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 27), **kw),
            adj(F.link_no(1), "CO-29", 140, posted=WROTE_OFF, **kw)]
    for i in range(1, settled.BATCH_PATIENTS + 1):
        lk = F.link_no(10 + i)
        s_, dob = D(2026, 1, 5) + dt.timedelta(days=i), D(1950, 1, i + 1)
        rows += [charge(lk, amount=150, patient=i % 4, svc=s_, dob=dob),
                 adj(lk, "CO-29", 150, patient=i % 4, svc=s_, dob=dob, posted=WROTE_OFF)]
    load(store, ledger, tmp_path, rows + [later(posted=D(2026, 9, 1))])


PAST_FILING = "2027-04-15"          # past the plan's year to file, inside its window to dispute


@pytest.mark.parametrize("today", [TODAY, PAST_FILING], ids=["filing limit open", "filing limit passed"])
@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_a_refusal_still_open_is_answered_whatever_the_practice_wrote_off_as_late(store, ledger, tmp_path, host, today, monkeypatch):
    """The read of 24 Dec 2026, rows 121 and 134: the payer took the visit and refused it as bundled, no remittance said it was
    late, and its window to dispute that refusal is open. The step was "appeal only with proof the claim reached the payer in
    time ... else let it go as lost to timely filing" once the filing limit had passed. It is the refusal's own step, and the
    item says no proof of timely filing is needed."""
    monkeypatch.setitem(globals(), "TODAY", today)
    _refused_visit(store, ledger, tmp_path)
    out = _explain(store, ledger, tmp_path, host)
    n = out["next_step"]
    words = " ".join([out["verdict"]["sentence"], n["action"]] + list(n["steps"]))
    assert out["state"]["work_state"] == "work_now", out["state"]
    assert n["route"] == "appeal", (n["route"], n["action"])
    assert "lost to timely filing" not in words and "appeal only with proof" not in words, words
    assert "ran out of time" not in words and "no remittance says it was late" in words, words
    assert "reverse EMA's write-off of $140.00" in words, words
    if today == PAST_FILING:
        # (the dashboard's copy shows the state's own reason as its verdict)
        assert "o proof of timely filing is needed" in words and "Sep 30, 2027" in out["verdict"]["sentence"], words
        assert "after an earlier denial" not in words, words


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_a_refusal_the_payer_answered_as_late_too_is_never_told_that_no_proof_is_needed(store, ledger, tmp_path, host, monkeypatch):
    """The control: a remittance of the service that says CO-29 is the payer's own word."""
    monkeypatch.setitem(globals(), "TODAY", PAST_FILING)
    _refused_visit(store, ledger, tmp_path, payer_29=True)
    out = _explain(store, ledger, tmp_path, host)
    n = out["next_step"]
    assert "proof of timely filing is needed" not in " ".join([out["verdict"]["sentence"], n["action"]] + list(n["steps"])), n["action"]


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
@pytest.mark.parametrize("payer_29", [False, True], ids=["no payer said late", "the payer said late"])
def test_past_a_limit_nobody_confirmed_the_payers_own_answer_still_proves_it_was_in_time(store, ledger, tmp_path, host, payer_29, monkeypatch):
    """1 Jan 2027: Cigna refused the visit 20 days after it, so it had the claim in time. Its usual 180 days to dispute had ended, and nobody has
    confirmed Cigna's own, so the row stays. Its step asked for proof of timely filing, or to let it go as lost to it."""
    monkeypatch.setitem(globals(), "TODAY", "2026-12-15")
    _refused_visit(store, ledger, tmp_path, payer_29=payer_29, until="2026-09-18", payer="CIGNA TEST", cfi="12", group="Cigna", kind="commercial")
    out = _explain(store, ledger, tmp_path, host)
    n = out["next_step"]
    words = " ".join([out["verdict"]["sentence"], n["action"]] + list(n["steps"]))
    if payer_29:
        assert "proof of timely filing is needed" not in words, words
        return
    assert (out["state"]["work_state"], out["state"]["rule"]) == ("work_now", "past_usual_limit"), out["state"]
    assert n["route"] == "appeal" and "25" in n["action"], (n["route"], n["action"])
    assert "lost to timely filing" not in words and "only with proof" not in words and "ran out of time" not in words, words
    assert "no remittance says it was late" in words and "o proof of timely filing is needed" in words, words
    assert "Mar 22, 2027" not in words and "None" not in words, words          # (the day the row ends is ours, not the payer's)
