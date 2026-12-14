"""
A post-op visit whose claim went again with modifier 24 as its only change, denied again the same way, is not owed.

The judge's reads of 11 Dec 2026: a low-level visit eight days after a repair (a 90-day global period) on another
claim the payer paid was denied as bundled (CO-97, a whole-claim denial). The practice sent a replacement claim whose only
change was modifier 24 on the visit; the payer denied it again (CO-97, posted in EMA, the line closed). The item said "work
its answer". It is post-op care, part of the surgery's payment: not owed. Guard JLM's K9 closes such a visit when detection
read it as post-op and the 835s show the resend with 24 denied again; this one was a whole claim's denial (no post-op
reading from detection) and the payer's second answer reached EMA only.

Now guard JLM reads it at the state's time (stakes._postop_facts: the patient's procedure with a 10- or 90-day global a
payer paid, by the same member id and first name, no procedure that day; stakes._postop_resend_denied: the 837s show the
claim sent again with modifier 24 as its only change, and the payer's answer to it, its 835 or EMA's posting, repeats a
bundling reason and pays nothing): done, included in the global period, with the procedure, the 837 and the answer as its
proof. Another change on the resend, a procedure outside the global period, and a procedure the same day keep their rules.
Invented data only (the builders of tests/test_states.py), on the file store and the compact image, and the drawer on the
server and on the dashboard's copy (which keeps no member id: it shows the state the run stored).
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states, story, x12_837
from tests import ema_fixtures as F
from tests.test_ema_checks import adj
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, charge, item, later, ledger, ln, load, new_store, pay, remit  # noqa: F401
from tests.test_story import dashboard_copy

VISIT = D(2025, 3, 3)


def dd(n: int) -> str:
    return (VISIT + dt.timedelta(days=n)).isoformat()


TODAY = dd(446)


def _send(s, *, day: str, freq: str = "1", lines=(("99213", None, 1),)) -> None:
    x12_837.ensure_schema(s.conn)
    cid = F.claim_id(1)
    key = f"K837-{day}-{freq}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                   "VALUES (?,?,?,?,?,?)", (key, cid, day, freq, "BLUE CROSS TEST", "BCBS1"))
    for i, (code, mods, units) in enumerate(lines):
        s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, "
                       "service_date, units) VALUES (?,?,?,?,?,?,?,?)", (f"{key}-{i}", key, cid, i + 1, code, mods, VISIT.isoformat(), units))
    s.conn.commit()


def _world(s, ledger, tmp_path, *, resend=(("99213", "24", 1),), surgery_days_before: int = 8, same_day: bool = False,
           resend_day: int = 26, first_posted: D = D(2025, 3, 26), answered: bool = True, by_835: bool = False,
           first_trace: str | None = None, first_check: str | None = None, answer_check: str | None = None) -> None:
    """The visit's claim went on day 2; Blue Cross paid the patient's skin graft (a 90-day global) on another claim and denied
    the visit (CO-97) on day 21, posted in EMA on `first_posted`; the claim went again on day `resend_day` (`resend`); with
    `answered`, Blue Cross's answer to it reached EMA on day 42 (CO-97, the line closed), else nothing answered it and EMA
    closed the line with the first answer's posting. by_835: that answer's 835 is on file too (dated day 40, the claim
    received on the resend's day), and EMA's posting is of its check. first_trace and first_check: the first answer's
    trace on its 835 and the number EMA posted its check under (both the same invented number unless given); answer_check:
    the number EMA posted the second answer's check under."""
    svc = VISIT.isoformat()
    surgery = (VISIT - dt.timedelta(days=surgery_days_before)).isoformat()
    trace = first_trace or F.check_no(1)
    _send(s, day=dd(2))
    _send(s, day=dd(resend_day), freq="7", lines=resend)
    other = [ln("15260", 1350, 815, [("CO", "45", 535)], svc=surgery, lcn="1")]
    if same_day:
        other.append(ln("11102", 160, 95, [("CO", "45", 65)], svc=svc, lcn="2"))
    tk = remit(s, trace=trace, paid_on=dd(21), claims=[
        {"pcn": F.claim_id(2), "status": "1", "received": dd(-5), "pccn": "PCN-S", "lines": other},
        {"pcn": F.claim_id(1), "status": "4", "received": dd(2), "pccn": "PCN-V",
         "lines": [ln("99213", 125, 0, [("CO", "97", 125)], svc=svc, lcn="1")]}])
    item(s, signal="CLAIM_DENIED_UNPAID", category="denial", carc="97", actionable="appeal", procedure_code="99213", billed_code="99213",
         charge_cents=12500, expected_cents=6610, shortfall_cents=6610, payment_date=dd(21), service_date=svc,
         appeal_deadline=dd(751), deadline_basis="Anthem: two years from the remittance", claim_key=f"{tk}-1", transaction_key=tk,
         evidence={"codes": ["99213"], "unpaid": [["99213", svc]]})
    if by_835:
        remit(s, trace=F.check_no(5), paid_on=dd(40), claims=[
            {"pcn": F.claim_id(1), "status": "4", "received": dd(resend_day), "pccn": "PCN-W", "freq": "7",
             "lines": [ln("99213", 125, 0, [("CO", "97", 125)], svc=svc, lcn="1", mods="24")]}])
    first, second = first_check or trace, answer_check or F.check_no(5)
    rows = [charge(F.link_no(1), cpt="99213", amount=125, svc=VISIT, status="Resolved/Other"),
            pay(F.link_no(1), first, 0, cpt="99213", svc=VISIT, posted=first_posted, reason="CO-97")]
    if answered:
        rows += [pay(F.link_no(1), second, 0, cpt="99213", svc=VISIT, posted=D(2025, 4, 14), reason="CO-97"),
                 adj(F.link_no(1), "CO-97", 125, cpt="99213", svc=VISIT, posted=D(2025, 4, 14), check=second, contractual=True)]
    else:
        rows.append(adj(F.link_no(1), "CO-97", 125, cpt="99213", svc=VISIT, posted=first_posted, check=first, contractual=True))
    load(s, ledger, tmp_path, rows + [later(posted=D(2026, 5, 18))])


def _state(s) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=TODAY)


def test_a_post_op_visit_sent_again_with_24_alone_and_denied_again_is_included_in_the_global(store, ledger, tmp_path):
    _world(store, ledger, tmp_path)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("done", "included_in_global"), (x["rule"], x["state_basis"])
    assert "15260" in x["state_basis"] and "90-day global period" in x["state_basis"], x["state_basis"]
    assert "modifier 24 as its only change" in x["state_basis"] and "(CO-97)" in x["state_basis"], x["state_basis"]
    assert [r["kind"] for r in x["evidence"]] == ["proof", "sends", "proof"], x["evidence"]


@pytest.mark.parametrize("case", ["another_change", "outside_the_global", "procedure_that_day"])
def test_another_change_a_surgery_outside_its_global_or_one_that_day_keep_the_answer_to_work(store, ledger, tmp_path, case):
    kw = {"another_change": dict(resend=(("99213", "24", 1), ("36415", None, 1))), "outside_the_global": dict(surgery_days_before=95),
          "procedure_that_day": dict(same_day=True)}[case]
    _world(store, ledger, tmp_path, **kw)
    x = _state(store)
    assert x["rule"] != "included_in_global", (case, x["rule"], x["state_basis"])
    assert (x["work_state"], x["rule"]) == ("work_now", "work_answered"), (case, x["rule"], x["state_basis"])


def test_the_resends_own_835_denied_again_still_closes_it_with_its_posting_late(store, ledger, tmp_path):
    """The answer to the resend on an 835 of its own (the claim received the day it went), whose check EMA posted two weeks
    later: still the payer's answer to the resend, and the visit is included in the global period. The first answer posted
    after the resend is not read as it either way."""
    _world(store, ledger, tmp_path, by_835=True, first_posted=D(2025, 4, 2))
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("done", "included_in_global"), (x["rule"], x["state_basis"])
    assert "denied again on Apr 12, 2025 (CO-97)" in x["state_basis"], x["state_basis"]
    assert next(r for r in x["evidence"] if r["date"] == dd(40))["source"] == "835", x["evidence"]


@pytest.mark.parametrize("case", ["first_answer_posted_late", "resent_before_the_first_answer"])
def test_the_first_answer_is_never_the_answer_to_the_claim_sent_again(store, ledger, tmp_path, case):
    """The review of 11 Dec 2026 (H2): only an 835 of a claim the payer received on or after the resend, or EMA's posting
    of a check no 835 on file carries, answers the resend. EMA's late posting of the first remittance (its 835 dated before
    the resend), and the first answer of a claim received before the resend, are no answer to it: nothing answered the claim
    sent again, so the visit is never closed as included in the global period on them."""
    kw = {"first_answer_posted_late": dict(first_posted=D(2025, 4, 5), answered=False),
          "resent_before_the_first_answer": dict(resend_day=10, answered=False)}[case]
    _world(store, ledger, tmp_path, **kw)
    x = _state(store)
    assert x["rule"] != "included_in_global" and x["work_state"] != "done", (case, x["work_state"], x["rule"], x["state_basis"])


def _dashed(n: str) -> str:
    """An invented check number as a person may key it in EMA: in groups of three, with dashes."""
    return "-".join(n[i:i + 3] for i in range(0, len(n), 3))


# the first answer's trace on its 835 and the number EMA posted its check under: the check match pairs them loosely (a
# number keyed with dashes; the last 10 characters of a long trace, in the same payer group), or a spreadsheet damaged the
# number (scientific notation: most likely an 835's, as ema_checks reads it)
LOOSE = {"dashes": (F.check_no(1), _dashed(F.check_no(1)), "loose"),
         "last_ten_of_a_long_trace": ("6613579246801", "3579246801", "loose"),
         "damaged_by_a_spreadsheet": (F.check_no(1), "8.80000001E+08", "none")}


@pytest.mark.parametrize("case", sorted(LOOSE))
def test_emas_late_posting_of_the_first_answer_under_a_number_matched_loosely_is_no_answer_to_the_resend(store, ledger, tmp_path,
                                                                                                         case):
    """The review of 11 Dec 2026 (N2): the first answer's check, posted in EMA after the claim went again, repeats that 835
    whatever number EMA keyed it under. The ledger marks a posting as an 835's (in_835) only for an exact match of the
    check; the check match (ema_checks) also pairs it with the 835 loosely (dashes, letters' case, leading zeros, the last
    10 characters of a long trace) or reads a number a spreadsheet damaged as most likely an 835's. Such a posting was read
    as the payer's answer to the resend and closed the visit as included in the global period while nothing had answered
    the claim sent again; with the exact number the item stayed listed."""
    trace, check, match = LOOSE[case]
    _world(store, ledger, tmp_path, first_posted=D(2025, 4, 5), answered=False, first_trace=trace, first_check=check)
    assert store.conn.execute("SELECT match FROM ema_checks WHERE check_no = ?", (check,)).fetchone()[0] == match
    assert store.conn.execute("SELECT MAX(in_835) FROM ema_line_payments WHERE check_no = ?", (check,)).fetchone()[0] == 0
    x = _state(store)
    assert x["rule"] != "included_in_global" and x["work_state"] != "done", (case, x["work_state"], x["rule"], x["state_basis"])


def test_the_resends_own_835_posted_in_ema_under_a_number_matched_loosely_still_closes_it(store, ledger, tmp_path):
    """The answer to the resend on an 835 of its own, its check posted in EMA under the number keyed with dashes: EMA's
    posting is that 835's (read by the claim's received date on the 835), so the visit is still included in the global
    period, with the 835 as the answer's proof."""
    _world(store, ledger, tmp_path, by_835=True, first_posted=D(2025, 4, 2), answer_check=_dashed(F.check_no(5)))
    assert store.conn.execute("SELECT match FROM ema_checks WHERE check_no = ?", (_dashed(F.check_no(5)),)).fetchone()[0] == "loose"
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("done", "included_in_global"), (x["rule"], x["state_basis"])
    assert "denied again on Apr 12, 2025 (CO-97)" in x["state_basis"], x["state_basis"]
    assert next(r for r in x["evidence"] if r["date"] == dd(40))["source"] == "835", x["evidence"]


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_the_drawer_says_nothing_is_owed(tmp_path, host):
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
    assert out["state"]["work_state"] == "done", out["state"]
    assert n["action"].startswith("Nothing to do: Included in the global period"), n["action"]
    assert any(x.startswith("Nothing is owed") and "do not bill the patient" in x for x in n["steps"]), n["steps"]
    assert not any("Close it as Paid" in x for x in n["steps"]), n["steps"]
