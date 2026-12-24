"""
A denial only EMA shows whose reason names a missing referral or authorization is worked by finding one, never by an EOB.

The judge's reads of 11 Dec 2026: the VA's community care denied both lines of a visit for a missing referral (CO-288),
EMA posted it on a $0 check and wrote it off, and no remittance of the VA's reaches the practice. Every denial only EMA
shows took the route 'eob_first' (states.route_of) before its reason was read, so the step said to get the EOB from the
portal and appeal with the record, and the list called it a decision to check. A missing referral is fixed by the referral:
find it, or ask for one after the fact, or let it go; an EOB and the record change nothing.

Now such an item takes the authorization's decision (route 'decide', blocked from a bulk appeal), its step says no EOB is
needed and names the VA's own referral portal, the VA medical center's community care office, every line it denied and
that the veteran is not billed; its kind of work is getting the authorization (insights.CLAIM_KIND_CARCS, on the server and
on the page, today.js kindFor). A denial only EMA shows for any other reason still starts with the EOB. Invented payers,
patients, claims and amounts; the run on the server's store, and the drawer on the server and on the dashboard's copy.
"""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_ledger as el, ema_reports as er, insights, states, story  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_ema_wiring import SALT_HEX, adj, charge, load, one, pay, run  # noqa: E402
from tests.test_rate_of_a_payer_with_no_remittance import _ema_env, _world  # noqa: E402,F401
from tests.test_story import dashboard_copy  # noqa: E402

TODAY = "2026-06-01"
SVC = dt.date(2026, 3, 9)


def _item(tmp_path, payer: str, reason: str, codes=(("99212", 140), ("17110", 90))):
    """The run over Medicare's and a commercial plan's remittances (tests/test_rate_of_a_payer_with_no_remittance.py) and
    EMA's postings: `payer` answered every line of EMA claim 41 on a $0 check with `reason`, written off at posting; no
    remittance covers it. Returns (store, ledger, the item)."""
    w = _world(tmp_path, "file")
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    er.ensure_schema(w.store.conn)
    w.store.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    w.store.conn.commit()
    kw = dict(patient=1, svc=SVC, payer=payer, primary=payer)
    posted = dt.date(2026, 4, 20)
    rows = []
    for code, billed in codes:
        rows += [charge(F.link_no(41), cpt=code, amount=billed, **kw), pay(F.link_no(41), F.check_no(41), 0, cpt=code, posted=posted, **kw),
                 adj(F.link_no(41), reason, billed, cpt=code, posted=posted, **kw)]
    rows.append(charge(F.link_no(99), cpt="99211", patient=3, svc=dt.date(2026, 3, 20), posted=dt.date(2026, 5, 20),
                       status="Payment Pending"))
    load(w.store, lg, tmp_path, rows)
    run(w.store, today=TODAY)
    return w.store, lg, one(w.store, "signal='EMA_DENIED' AND COALESCE(stale,0)=0")


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_a_va_referral_denial_only_ema_shows_is_worked_by_finding_the_referral(tmp_path, _ema_env, host):
    s, lg, f = _item(tmp_path, F.PAYERS["va"], "CO-288")
    try:
        assert (f["payer_group"], f["payer_kind"], f["carc"]) == ("VA Community Care", "va", "288"), (f["payer_group"], f["carc"])
        assert f["work_state"] == "work_now" and f["appeal_block"] == "check_first", (f["work_state"], f["appeal_block"])
        if host == "server":
            out = story.explain(s.conn, f["finding_id"], ledger=lg, today=TODAY)
        else:
            mem = dashboard_copy(s, tmp_path)
            try:
                out = story.explain(mem.conn, f["finding_id"], today=TODAY)
            finally:
                mem.close()
    finally:
        lg.close()
        s.close()
    n = out["next_step"]
    assert n["route"] == "decide" and not n["appeal_ok"], (n["route"], n["appeal_ok"])
    assert n["action"].startswith("VA Community Care denied it because a referral was absent"), n["action"]
    assert "find the veteran's VA referral for Mar 9, 2026" in n["action"] and "EOB" not in n["action"], n["action"]
    said = " ".join(n["steps"])
    assert n["steps"][0].startswith("No EOB is needed first"), n["steps"]
    assert "HealthShare Referral Manager" in said and "community care office" in said, said
    assert "every line it denied (17110, 99212)" in said and "Do not bill the veteran" in said, said
    assert "appeal with the record" not in n["action"].lower()
    # the list's kind of work: getting the authorization, never "check first" or an appeal on the rules
    assert insights.work_type(f["signal"], f["actionable"], f["carc"], f["state_rule"]) == "auth"


def test_another_payers_authorization_denial_only_ema_shows_takes_the_same_decision(tmp_path, _ema_env):
    """A commercial plan's CO-197 (no authorization) known only from EMA: the authorization's decision, in its own words."""
    s, lg, f = _item(tmp_path, F.PAYERS["commercial"], "CO-197", codes=(("17110", 90),))
    try:
        nx = story.next_step(s.conn, f["finding_id"], ledger=lg, today=TODAY)
    finally:
        lg.close()
        s.close()
    assert nx["route"] == "decide" and "find the authorization or referral" in nx["action"], nx["action"]
    assert nx["steps"][0].startswith("No EOB is needed first") and "veteran" not in " ".join(nx["steps"]), nx["steps"]


def test_a_denial_only_ema_shows_for_another_reason_gets_that_reasons_step_and_names_the_eob(tmp_path, _ema_env):
    """A real one stays: CO-50 (medical necessity) is no authorization work. Its step is the one a remittance's CO-50 gets, and it
    says that the EOB is still to be fetched (the read of 24 Dec 2026: "read the reason on the EOB" stood where EMA held it)."""
    s, lg, f = _item(tmp_path, F.PAYERS["commercial"], "CO-50", codes=(("17110", 90),))
    try:
        nx = story.next_step(s.conn, f["finding_id"], ledger=lg, today=TODAY)
        fx = states.facts_of(s.conn, [f], today=TODAY)[f["finding_id"]]
        assert states.route_of(fx, {"work_state": "work_now", "rule": "open"}) == "eob_first"
    finally:
        lg.close()
        s.close()
    assert nx["route"] == "eob_first" and "Get the EOB" not in nx["action"] and "authorization" not in nx["action"], nx["action"]
    assert "17110" in nx["action"] and any("Download the EOB from" in x for x in nx["steps"]), (nx["action"], nx["steps"])


@pytest.mark.parametrize("signal", ["EMA_DENIED", "CLAIM_DENIED_UNPAID"])
def test_a_whole_claim_denied_for_a_missing_referral_or_authorization_is_authorization_work(signal):
    """Every reason the states read as an authorization or referral (states.AUTH_CARCS) is the kind 'auth' on a whole claim
    denied, as the route says; a correction stays a fix, and another reason keeps its kind."""
    for carc in sorted(states.AUTH_CARCS):
        assert insights.work_type(signal, "appeal", carc) == "auth", carc
    assert insights.work_type(signal, "correct_and_resubmit", "288") == "fix"
    assert insights.work_type(signal, "appeal", "50") == "note"
