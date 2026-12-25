"""
The day a step is dated by, once the payer's window to appeal has closed while a corrected claim could still go (the review of
22 Dec 2026). A step that appeals, or disputes a denial with the note, is dated by its own window, closed or not: never by the
corrected claim's later limit, which would tell a biller an appeal can wait until next April. And a claim the payer answered
twice under one claim number hands on its first answer's own last day to appeal, never that later limit.

Each test runs detection on the server's store file and on the compact in-memory store the serverless cycle builds. Every
claim, patient, payer and amount here is invented (tests/review3/r3helpers, tests/test_expected_amounts, tests/test_states).
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import ema_ledger as el
from remitwatch import states, story, x12_837
from tests import ema_fixtures as F
from tests.review3.r3helpers import clm, sv
from tests.test_corrected_claim_limit_late import VISIT
from tests.test_expected_amounts import World, usual, who
from tests.test_states import charge as billed
from tests.test_states import later, load, patient_pay, pay

SVC = dt.date(2026, 4, 1)
# a Medicare Advantage plan: 120 days from the remittance to appeal; and a Medicaid plan: 90 days (125 its own last day). Both
# take a corrected claim within 365 days of the date of service (April 1, 2027)
PLANS = {"medicare_advantage": ({"payer": "ANTHEM MEDICARE ADVANTAGE TEST", "payer_id": "AMATS"}, "16"),
         "medicaid": ({"payer": "ANTHEM KENTUCKY MEDICAID TEST", "payer_id": "AKMTS"}, "MC")}


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture(params=list(PLANS))
def plan(request):
    """(the payer, a claim's text filed under the plan's kind)."""
    payer, filed = PLANS[request.param]
    return request.param, payer, lambda text: text.replace("*0.00*12*", f"*0.00*{filed}*")


def denied(filed, carc: str, on: str, w: World, payer: dict, number: str = "KX801A") -> None:
    """The visit's one line denied whole for `carc` on the remittance of `on` (YYYYMMDD), under the payer's claim `number`."""
    w.remit([filed(clm(VISIT, "1", "210.00", "0.00", sv("99214", "210.00", "0.00", 1, f"CAS*CO*{carc}*210.00~", "20260401"), who=who(801),
                       payer_ctl=number, dos="20260401"))], on, **payer)


def the_item(w: World) -> dict:
    (f,) = w.rows("patient_control_number=? AND signal NOT IN ('EMA_NOT_POSTED')", VISIT)
    return f


def test_a_visit_the_patient_paid_is_a_refund_question_with_no_payers_day(tmp_path, kind, plan):
    """The payer's denial for no authorization (CO-197) puts the visit on the practice, and EMA shows the patient paid it: their money,
    unless they had agreed to pay for it. No payer's window is a day for it. The step was dated by the appeal's window until 24
    Dec 2026, and once "by April 1, 2027", the day a corrected claim could go until."""
    name, payer, filed = plan
    w = World(tmp_path, kind)
    w.remit([filed(x) for x in usual("99214", "210.00", "88.00", 100)], "20260320", **payer)
    denied(filed, "197", "20260510", w, payer)
    ledger = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    link = F.link_no(1)
    load(w.store, ledger, tmp_path,
         [billed(link, cpt="99214", amount=210, svc=SVC, status="Paid"),
          pay(link, F.check_no(1), 0, cpt="99214", svc=SVC, posted=dt.date(2026, 5, 12), status="Denied"),
          patient_pay(210, cpt="99214", svc=SVC, posted=dt.date(2026, 5, 30)), later(posted=dt.date(2026, 6, 9))],
         ar_rows=[F.ar_row(claim=VISIT, link=link, svc=SVC, cpt="99214", current=0, denial=210, status="Paid", note="", aging=dt.date(2026, 6, 5))])
    ledger.close()
    w.run(today="2026-10-15")
    f = the_item(w)
    step = story.next_step(w.store.conn, f["finding_id"], today="2026-10-15")
    w.store.close()
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "patient_paid_co", 21000), f["state_rule"]
    assert "the patient is owed this back" in step["action"] and "appeal" not in step["action"], step["action"]
    assert not [f[k] for k in ("late_until", "appeal_deadline", "legal_deadline", "closes_on") if f[k]] and step["deadline"] is None, step


def test_a_corrected_claim_denied_again_never_says_another_can_still_go(tmp_path, kind, plan):
    """The visit was denied, corrected (modifier 24) and denied again the same way: do not send it again, dispute it with the
    note. Past the window to dispute it, the step is dated by that window, and nothing says a corrected claim can still go."""
    name, payer, filed = plan
    w = World(tmp_path, kind)
    w.remit([filed(x) for x in usual("99214", "210.00", "88.00", 100)], "20260320", **payer)
    line = lambda m: (sv("99214", "210.00", "0.00", 1, "CAS*CO*97*210.00~LQ*HE*M144~", "20260401", mods=m)      # noqa: E731
                      + sv("81002", "20.00", "4.00", 2, "AMT*B6*4.00~CAS*CO*45*16.00~", "20260401"))
    w.remit([filed(clm(VISIT, "1", "230.00", "4.00", line("25"), who=who(801), payer_ctl="KX801A", dos="20260401"))], "20260510", **payer)
    undone = (line("25").replace("210.00", "-210.00").replace("*20.00*4.00", "*-20.00*-4.00")
              .replace("AMT*B6*4.00~CAS*CO*45*16.00", "CAS*CO*45*-16.00"))
    w.remit([filed(clm(VISIT, "22", "-230.00", "-4.00", undone, who=who(801), payer_ctl="KX801A", dos="20260401")),
             filed(clm(VISIT, "1", "230.00", "4.00", line("24"), who=who(801), payer_ctl="KX801B", dos="20260401"))], "20260710", **payer)
    x12_837.ensure_schema(w.store.conn)
    for sent, freq, mod in (("2026-04-03", "1", "25"), ("2026-06-15", "7", "24")):
        key = f"K837-{sent}-{freq}"
        w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                             "VALUES (?,?,?,?,?,?)", (key, VISIT, sent, freq, payer["payer"], payer["payer_id"]))
        for i, (code, mods) in enumerate((("99214", mod), ("81002", None)), 1):
            w.store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, "
                                 "modifiers, service_date, units) VALUES (?,?,?,?,?,?,?,?)", (f"{key}-{i}", key, VISIT, i, code, mods, "2026-04-01", 1))
    w.store.conn.commit()
    w.run(today="2026-12-01")
    f = the_item(w)
    step = story.next_step(w.store.conn, f["finding_id"], today="2026-12-01")
    why = story.explain(w.store.conn, f["finding_id"], today="2026-12-01")["verdict"]["sentence"]
    w.store.close()
    assert (f["work_state"], f["state_rule"], f["late_until"]) == ("work_now", "corrected_denied_again", "2027-04-01"), f["state_rule"]
    assert "Do not send it again" in step["action"], step["action"]
    assert step["deadline"] == f["appeal_deadline"] == {"medicare_advantage": "2026-11-07", "medicaid": "2026-10-08"}[name]
    assert "can still go" not in why and "closed on Nov" in why, why


@pytest.mark.parametrize("first,second", [("197", "50"), ("197", "197"), ("50", "50")])
def test_a_claim_answered_twice_hands_on_the_first_answers_own_last_day_to_appeal(tmp_path, kind, plan, first, second):
    """The payer denied the claim and gave its answer again under the same claim number two months later: the clock to appeal runs
    from the first answer. Whatever the two reasons are, the item's last day to appeal is the appeal's own (September 12, 2026 at the
    Medicaid plan; the safe day itself at the Medicare Advantage plan), as it is when both answers give the same reason. An
    authorization denial (CO-197) first handed on the corrected claim's limit: every page said the appeal could go until April 1, 2027."""
    name, payer, filed = plan
    w = World(tmp_path, kind)
    w.remit([filed(x) for x in usual("99214", "210.00", "88.00", 100)], "20260320", **payer)
    denied(filed, first, "20260510", w, payer)
    denied(filed, second, "20260710", w, payer)
    w.run(today="2026-08-20")
    f = the_item(w)
    step = story.next_step(w.store.conn, f["finding_id"], today="2026-08-20")
    w.store.close()
    assert json.loads(f["evidence"]).get("folded"), "one item for the claim, its first answer folded in"
    assert (f["appeal_deadline"], states.row_legal(f)) == {"medicare_advantage": ("2026-09-07", None),
                                                           "medicaid": ("2026-08-08", "2026-09-12")}[name]
    # (an authorization denial keeps the corrected claim's limit too, as its own and not the appeal's)
    assert f["legal_deadline"] == ("2027-04-01" if second == "197" else states.row_legal(f))
    assert "2027" not in step["action"], step["action"]


@pytest.mark.parametrize("first,second", [("B7", "B7"), ("197", "B7"), ("50", "B7"), ("50", "197"), ("197", "197")])
def test_a_claim_answered_twice_keeps_its_own_corrected_claim_limit(tmp_path, kind, plan, first, second):
    """The same two answers, the newer one a denial a corrected claim can fix (the clinician not enrolled, CO-B7; no authorization,
    CO-197): a corrected claim can go until April 1, 2027, a year from the visit, whatever day the payer answered again. In
    January the appeal is closed and the item is still worked, as it is when the payer answered once. With the limit lost, it was
    closed in November: "Nothing can be recovered"."""
    _name, payer, filed = plan
    got = []
    for answers in ([(first, "20260510"), (second, "20260710")], [(second, "20260510")]):
        (tmp_path / str(len(answers))).mkdir()
        w = World(tmp_path / str(len(answers)), kind)
        w.remit([filed(x) for x in usual("99214", "210.00", "88.00", 100)], "20260320", **payer)
        for carc, on in answers:
            denied(filed, carc, on, w, payer)
        w.run(today="2027-01-15")
        f = the_item(w)
        step = story.next_step(w.store.conn, f["finding_id"], today="2027-01-15")
        w.store.close()
        got.append((f["work_state"], f["state_rule"], f["closes_on"], f["legal_deadline"], states.row_legal(f), f["appeal_deadline"],
                    f["late_kind"], f["late_until"], step["deadline"]))
    twice, once = got
    assert twice == once and twice[:4] == ("work_now", "open_late", "2027-04-01", "2027-04-01"), got
