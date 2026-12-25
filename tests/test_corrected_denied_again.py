"""
A corrected claim the payer denied again the same way is worked work with the denial upheld: a person's decision.

The judge's reads of 11 Dec 2026: a visit billed with modifier 24 was denied as part of a procedure's global period (CO-97,
M144). The practice sent a corrected claim six weeks later; the payer processed it, then reversed its first answer and
denied the visit again the same way. The item was built on that newest answer, so the corrected claim came before it and
the item read "Not paid and nobody has worked it", with a step offering to fix and resubmit. The corrected claim was the
work, and it lost: what is left is a person's decision, to dispute it where the note shows a separate problem, or to let it
go (the skeptic's reading, which both judges' steps share: nothing to send now).

Now states.corrected_denied_again reads it (rule corrected_denied_again, a decision rule: route decide, the kind "Check
first"): the item's own answer repeats the payer's first answer of the service with the same reason and nothing paid, and
answers a claim the 837s show the practice sent after that first answer, with nothing of the bill sent since. The step says
not to send it again, and for a global-period reason to read the visit note, then dispute or let go. A new answer with
another reason, no claim sent in between, and a claim sent after the answer keep their rules. Invented data only (the
builders of tests/test_states.py), on the file store and the compact image, and the drawer on the server and on the
dashboard's copy.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import insights, states, story, x12_837
from tests import ema_fixtures as F
from tests.test_ema_checks import adj
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, charge, item, later, ledger, ln, load, new_store, pay, remit  # noqa: F401
from tests.test_story import dashboard_copy

VISIT = D(2025, 1, 27)


def dd(n: int) -> str:
    return (VISIT + dt.timedelta(days=n)).isoformat()


TODAY = dd(651)


ORIGINAL = (("99214", "24"), ("11305", None))


def _send(s, *, day: str, freq: str = "1", lines=ORIGINAL) -> None:
    x12_837.ensure_schema(s.conn)
    cid = F.claim_id(1)
    key = f"K837-{day}-{freq}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                   "VALUES (?,?,?,?,?,?)", (key, cid, day, freq, "BLUE CROSS TEST", "BCBS1"))
    for i, (code, mods) in enumerate(lines):
        s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, "
                       "service_date, units) VALUES (?,?,?,?,?,?,?,?)", (f"{key}-{i + 1}", key, cid, i + 1, code, mods, VISIT.isoformat(), 1))
    s.conn.commit()


def _world(s, ledger, tmp_path, *, corrected: str | None = dd(40), again: tuple = ("CO", "97"), resent_after: str | None = None,
           freq: str = "7", lines=ORIGINAL) -> None:
    """The claim (the visit and a shave the payer paid) went on day 2; Blue Cross denied the visit on day 9 (CO-97, M144);
    the corrected claim (frequency `freq`, its lines `lines`) went on `corrected`; Blue Cross processed it on day 47 (CO-129,
    N770), then on day 82 reversed its first answer and answered the corrected claim (`again`). EMA wrote the visit off the
    day it posted that answer."""
    svc = VISIT.isoformat()
    _send(s, day=dd(2))
    if corrected:
        _send(s, day=corrected, freq=freq, lines=lines)
    if resent_after:
        _send(s, day=resent_after, freq="7")
    remit(s, trace=F.check_no(1), paid_on=dd(9), claims=[{"pcn": F.claim_id(1), "status": "4", "received": dd(2), "pccn": "PCN-A",
          "lines": [ln("99214", 185, 0, [("CO", "97", 185)], svc=svc, lcn="1", rmk=["M144"], mods="24")]}])
    remit(s, trace=F.check_no(2), paid_on=dd(47), claims=[{"pcn": F.claim_id(1), "status": "4", "received": corrected or dd(2),
          "pccn": "PCN-A", "freq": "7", "lines": [ln("99214", 185, 0, [("CO", "129", 185)], svc=svc, lcn="1", rmk=["N770"], mods="24")]}])
    tk = remit(s, trace=F.check_no(3), paid_on=dd(82), claims=[
        {"pcn": F.claim_id(1), "status": "22", "received": dd(2), "pccn": "PCN-A",
         "lines": [ln("99214", -185, 0, [("CO", "97", -185)], svc=svc, lcn="1", mods="24")]},
        {"pcn": F.claim_id(1), "status": "4", "received": corrected or dd(2), "pccn": "PCN-B", "freq": "7",
         "lines": [ln("99214", 185, 0, [(again[0], again[1], 185)], svc=svc, lcn="1", rmk=["M144"], mods="24")]}])
    item(s, signal="CLAIM_DENIED_UNPAID", category="denial", carc=again[1], rarc="M144", actionable="appeal", procedure_code="99214",
         billed_code="99214", modifiers="24", charge_cents=18500, expected_cents=6125, shortfall_cents=6125, payment_date=dd(82),
         service_date=svc, appeal_deadline=dd(812), deadline_basis="Anthem: two years from the remittance",
         claim_key=f"{tk}-1", transaction_key=tk, evidence={"codes": ["99214"], "unpaid": [["99214", svc]]})
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=185, svc=VISIT, status="Resolved/Other"),
                               pay(F.link_no(1), F.check_no(3), 0, cpt="99214", svc=VISIT, posted=D(2025, 4, 21), reason=f"{again[0]}-{again[1]}"),
                               adj(F.link_no(1), f"{again[0]}-{again[1]}", 185, cpt="99214", svc=VISIT, posted=D(2025, 4, 21), check=F.check_no(3)),
                               later(posted=D(2026, 11, 2))])


def _state(s) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=TODAY)


def test_a_corrected_claim_denied_again_the_same_way_is_a_persons_decision(store, ledger, tmp_path):
    _world(store, ledger, tmp_path)
    x = _state(store)
    assert (x["work_state"], x["rule"], x["route"]) == ("work_now", states.CORRECTED_AGAIN_RULE, "decide"), (x["rule"], x["state_basis"])
    assert "nobody has worked it" not in x["state_basis"], x["state_basis"]
    assert "corrected claim of Mar 8, 2025 was denied again the same way on Apr 19, 2025" in x["state_basis"], x["state_basis"]
    assert x["appeal_block"] == "check_first"
    assert [r["kind"] for r in x["evidence"]][:2] == ["answer", "sends"], x["evidence"]
    assert insights.work_type("CLAIM_DENIED_UNPAID", "appeal", "97", x["rule"]) == "check"


@pytest.mark.parametrize("case", ["another_reason", "nothing_sent_between", "sent_after"])
def test_another_reason_no_claim_in_between_or_one_sent_after_keep_their_rules(store, ledger, tmp_path, case):
    kw = {"another_reason": dict(again=("CO", "16")), "nothing_sent_between": dict(corrected=None),
          "sent_after": dict(resent_after=dd(100))}[case]
    _world(store, ledger, tmp_path, **kw)
    x = _state(store)
    assert x["rule"] != states.CORRECTED_AGAIN_RULE, (case, x["rule"], x["state_basis"])
    if case == "nothing_sent_between":
        # both refusals are named with their days (the read of 24 Dec 2026), and no corrected claim
        assert "has refused it 2 times the same way (Feb 5, 2025 and Apr 19, 2025)" in x["state_basis"], x["state_basis"]
        assert "corrected claim" not in x["state_basis"], x["state_basis"]


@pytest.mark.parametrize("case", ["another_line_corrected", "sent_again_unchanged"])
def test_a_claim_that_left_the_items_line_as_it_was_is_not_its_work(store, ledger, tmp_path, case):
    """The review of 11 Dec 2026 (M1): only a claim that changed the item's own line (or a corrected claim that changed no
    line the 837s show: its fix is in what they do not compare, the diagnoses say) is the work the payer denied again. A
    corrected claim that changed only another line of the claim, or a claim sent again unchanged, never fixed this one: its
    denial's own fix is still due."""
    kw = {"another_line_corrected": dict(lines=(("99214", "24"), ("11305", "59"))),
          "sent_again_unchanged": dict(freq="1")}[case]
    _world(store, ledger, tmp_path, **kw)
    x = _state(store)
    assert x["rule"] != states.CORRECTED_AGAIN_RULE, (case, x["rule"], x["state_basis"])
    assert x["work_state"] == "work_now" and x["rule"] == "open", (case, x["work_state"], x["rule"], x["state_basis"])
    assert "has refused it 2 times the same way (Feb 5, 2025 and Apr 19, 2025)" in x["state_basis"] and "corrected claim" not in x["state_basis"], (
        case, x["state_basis"])


def test_a_claim_that_changed_the_items_own_line_is_its_work(store, ledger, tmp_path):
    """A claim sent again (an original, frequency 1) whose visit line changed (modifier 25 beside 24), denied again the
    same way: the work was done and the denial upheld."""
    _world(store, ledger, tmp_path, freq="1", lines=(("99214", "24,25"), ("11305", None)))
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("work_now", states.CORRECTED_AGAIN_RULE), (x["rule"], x["state_basis"])
    assert "claim sent again of Mar 8, 2025 was denied again the same way" in x["state_basis"], x["state_basis"]


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_the_drawer_says_not_to_send_it_again_and_to_read_the_note(tmp_path, host):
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
    assert (out["state"]["rule"], n["route"]) == (states.CORRECTED_AGAIN_RULE, "decide"), (out["state"]["rule"], n["route"])
    assert n["action"].startswith("Do not send it again: the corrected claim of Mar 8, 2025"), n["action"]
    assert "visit note" in n["action"] and "Let go" in n["action"] and "fix and resubmit" not in n["action"], n["action"]
    assert f"by {story.day(n['deadline'])}" in n["action"], (n["deadline"], n["action"])


def test_the_page_is_dated_by_the_day_its_step_names(store, ledger, tmp_path, monkeypatch):
    """The step counts from the payer's first refusal. An answer with a step of its own (a course of treatment, a visit) dated the page by its
    own day, 78 to 99 days after the one the step named (7 pages of 25 Dec 2026)."""
    from remitwatch import answer_steps
    _world(store, ledger, tmp_path)
    real = answer_steps.own

    def own(f, fx, today):
        out = real(f, fx, today)
        return dict(out or {"kind": "course", "do": "Dispute it", "line": "", "steps": [], "needs": [], "who": "Biller", "packet": True}, until=dd(700))
    monkeypatch.setattr(answer_steps, "own", own)
    out = story.explain(store.conn, "F1", ledger=ledger, today=TODAY)
    n = out["next_step"]
    assert n["deadline"] == dd(812) and f"by {story.day(n['deadline'])}" in n["action"], (n["deadline"], n["action"])
