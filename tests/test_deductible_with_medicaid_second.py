"""
A bill the first payer allowed and put wholly on the patient (its deductible, a copay or coinsurance as large as the allowed
amount), with a Medicaid plan on file as the second insurer that nothing says was asked: listed, as the same bill with any other
second insurer is (the owner's decision of 23 Dec 2026). Until then it was only counted.

What each test holds:
- only the bills the first payer paid NOTHING on: what Medicaid owes of a share left beside its payment is read by the plan's
  own answers (remitwatch.medicaid_second, tests/test_what_a_medicaid_second_still_owes.py);
- the amount is what Medicaid can be expected to pay: the share left, and at most Medicaid's own usual price for the code and
  units where its remittances give one. Never Medicare's fee schedule, nor the price of the company's other plans. With no
  price on file the item says so; a known price of $1 or less makes no item and is counted apart;
- a Medicaid member cannot be billed: no text of the item, in any of its states, sends anyone to the patient;
- it goes through the checks every other second payer goes through (paid by the patient, answered, voided, a crossover's time,
  the filing limit), and Medicaid's own answer closes it;
- the plan's own filing limit dates it, a managed plan's too, in Kentucky and in Indiana;
- the weekly check counts the same bills, at the same money, by rules of its own.

Every row is invented (tests/ema_fixtures.py, the builders of tests/test_detect_second_payer_more.py). Each test runs on the
server's file store, the compact in-memory store a serverless run works on, and that store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3

import pytest

from remitwatch import actions, appeals, codes, ema_reports as er, hindsight, insights, once, stakes, states, story
from tests import ema_fixtures as F
from tests.test_deductible_with_a_second_insurer import (TODAY, checked, ema_on_patient, item, on_patient, paid_on_paper, state,
                                                         whole_claim_answer)
from tests.test_detect_second_payer_more import _env, w, S, ar, ema_claim, first_payer, late, patient_paid     # noqa: F401
from tests.test_ema_wiring import pay, remit

D = dt.date
KYM = "KENTUCKY MEDICAID"            # the state's own Medicaid: the payer group 'Medicaid KY' in EMA and on its remittances
HORIZONS = "HUMANA HEALTHY HORIZONS IN KENTUCKY"        # a company's Medicaid plan, by the name EMA gives it


# ------------------------------------------------------------------------------------------------------------ the world
def medicaid_pays(w, dollars=70, *, n=8, payer="KENTUCKY MEDICAID", code="99213", start=300, cfi="MC"):
    """`n` clean bills of other patients that this plan answered as the only payer: `dollars` allowed and paid, one unit."""
    for i in range(n):
        tk = remit(w.s, trace=F.check_no(start + i), paid_on="2026-03-20", payer=payer,
                   claims=[{"pcn": F.claim_id(start + i), "last": "INVENTED", "first": f"PERSON{chr(65 + i)}", "member": f"MEMBER{start + i:06d}",
                            "lines": [("2026-02-10", code, 150, dollars, [("CO", "45", 150 - dollars)],
                                       {"allowed_cents": round(dollars * 100), "paid_units": 1})]}])
        w.conn.execute("UPDATE claims SET claim_filing_indicator = ? WHERE transaction_key = ?", (cfi, tk))
    w.conn.commit()


def open_bill(w, *, second=KYM, today=TODAY, late_on=D(2026, 5, 18), price=None, ar_rows=None, day=None, **kw):
    """The bill wholly on the patient, `second` on file, nothing from it, and the run of `today`. `day`: its date of service."""
    on_patient(w, **kw, **({"svc": day.isoformat()} if day else {}))
    if price is not None:
        medicaid_pays(w, price)
    w.load(ema_on_patient(second=second, **({"svc": day} if day else {})) + [late(late_on)], ar_rows)
    w.run(today)
    return item(w)


def answers(w, paid=0, *, on="2026-05-25", payer="KENTUCKY MEDICAID", status="2", adj_=None, allowed=None):
    """Medicaid's own 835 of the claim."""
    tk = remit(w.s, trace=F.check_no(208), paid_on=on, payer=payer, status=status,
               claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                        "lines": [(S, "99213", 150, paid, adj_ or [("CO", "45", 150 - paid)],
                                   {"allowed_cents": round((paid if allowed is None else allowed) * 100)})]}])
    w.conn.execute("UPDATE claims SET claim_filing_indicator = 'MC' WHERE transaction_key = ?", (tk,))
    w.conn.commit()


def told(w, today=TODAY) -> dict:
    """The item's sentences by place: its title, the Why line, the drawer's verdict, and the next step's action, steps and what its
    amount rests on."""
    f = item(w)
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        got = story.explain(w.conn, f["finding_id"], today=today)
    finally:
        w.conn.row_factory = was
    step = got["next_step"]
    return {"title": f["title"] or "", "why": f["state_basis"] or "", "verdict": got["verdict"]["sentence"], "action": step["action"],
            "steps": " ".join(step["steps"]), "basis": step["expected_basis"] or ""}


def every_text(w, today=TODAY) -> str:
    """Every sentence the app says of the item: its title, its hint, the Why line, the drawer's story and the next step with its
    steps, amounts and buttons, the lists' and the export's "what to do", and the words of its kind of problem."""
    f = item(w)
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        told = story.explain(w.conn, f["finding_id"], today=today)
        step = story.next_step(w.conn, f["finding_id"], today=today)
    finally:
        w.conn.row_factory = was
    return "\n".join([f["title"] or "", f["hint"] or "", f["state_basis"] or "", f["deadline_basis"] or "",
                      appeals.next_step(dict(f)) or "", *insights.SIGNAL_LABELS[f["signal"]],
                      json.dumps(told, ensure_ascii=False, default=str), json.dumps(step, ensure_ascii=False, default=str)])


SENDS_TO_THE_PATIENT = re.compile(
    r"bill the (patient|member)|move (it|the \w+( \w+)?) to the patient|(one|another|a|send|monthly) statements?\b|to be the patient's|"
    r"the patient's to pay|the patient owes|collect (it |this )?from the patient|bill_patient", re.I)
NOT_THE_PATIENT = re.compile(r"never bill(ed)? (to )?the (patient|member)|(is|are) not billed|not bill(ed)? (to )?the (patient|member)", re.I)


def sends_to_the_patient(text: str) -> list[str]:
    """The places of `text` that tell a person to bill the patient, with the warnings never to do so left out."""
    return [text[max(0, m.start() - 80):m.end() + 60] for m in SENDS_TO_THE_PATIENT.finditer(NOT_THE_PATIENT.sub("(warned)", text))]


# =============================================================================== listed, at what Medicaid can be expected to pay
def test_medicaid_never_asked_is_listed_at_its_own_price(w):
    f = open_bill(w, price=70, ar_rows=[ar(8, second=KYM, current=120)])
    assert f and state(w) == ("work_now", "open", 7000), (w.snb(), w.wiring())
    ev = json.loads(f["evidence"])
    assert (ev["second_payer"], ev["second_payer_kind"], ev["wholly_on_patient"]) == ("Medicaid KY", "medicaid", True), ev
    assert (ev["patient_share_cents"], ev["share_left_cents"], ev["medicaid_price_cents"]) == (12000, 12000, 7000), ev
    assert "$120.00" in f["title"] and "$70.00" in f["title"] and "never billed" in f["title"], f["title"]
    text = every_text(w)
    assert "up to its own price" in text and "$70.00" in text and "never" in text, text
    assert "Jun 2, 2026" not in text and f["appeal_deadline"] == "2027-03-02", (f["appeal_deadline"], f["deadline_basis"])
    assert not sends_to_the_patient(text), sends_to_the_patient(text)
    counts = w.wiring()
    assert not any(k.startswith("snb_medicaid") for k in counts), counts      # listed, so counted nowhere else


def test_with_no_medicaid_price_on_file_the_share_is_listed_and_the_item_says_so(w):
    f = open_bill(w)
    assert f and state(w) == ("work_now", "open", 12000), (w.snb(), w.wiring())
    ev = json.loads(f["evidence"])
    assert ev["medicaid_price_cents"] is None and "not on file" in ev["basis"], ev
    text = every_text(w)
    assert "not on file, so less may come" in f["title"] and "not on file, so less" in text, text
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


@pytest.mark.parametrize("price,says", [(70, "usually $70.00 for this service"), (None, "for this code is not on file, so less may come")])
@pytest.mark.parametrize("sent_on", [False, True])
def test_every_place_that_asks_for_it_says_what_medicaid_pays(w, price, says, sent_on):
    """The title, the Why line, the drawer's sentence and its step each name the $120 left, who has never been asked (or never
    answered), and what Medicaid pays of it; the amount says what it rests on; and the step ends at a write-off, never a bill."""
    open_bill(w, price=price, **({"status": "19", "crossover": "KENTUCKY MEDICAID"} if sent_on else {}))
    said = told(w)
    for place in ("title", "why", "verdict", "action"):
        assert "up to its own price" in said[place] and says in said[place], (place, said[place])
    for place in ("title", "verdict", "action"):
        assert "$120.00" in said[place], (place, said[place])
    assert "still open" not in " ".join(said.values()), said          # (nobody paid a part of the $120: the $70 is no rest of it)
    assert ("usually allows" if price else "price for the code is not on file") in said["basis"], said["basis"]
    assert "payment in full" in said["steps"] and "written off" in said["steps"] and "Mar 2, 2027" in said["verdict"], said
    never = "no answer" if sent_on else "never billed"
    assert never in said["title"] and ("Ask Medicaid KY" if sent_on else "Bill Medicaid KY") in said["action"], said


def test_what_medicaid_did_with_this_patients_last_bill_is_a_reason_to_read_not_a_bill_to_the_patient(w):
    """It paid nothing on the patient's bill of January: the step says to read why before this one goes, and nothing more."""
    svc = "2026-01-20"
    lines = [(svc, "99213", 150, 0, [("CO", "45", 50), ("PR", "1", 100)], {"allowed_cents": 10000})]
    remit(w.s, trace=F.check_no(500), paid_on="2026-02-10", payer="BLUE CROSS TEST", status="1",
          claims=[{"pcn": F.claim_id(50), "last": "SAMPLE", "first": "DELTA", "lines": lines}])
    tk = remit(w.s, trace=F.check_no(501), paid_on="2026-03-05", payer="KENTUCKY MEDICAID", status="2",
               claims=[{"pcn": F.claim_id(50), "last": "SAMPLE", "first": "DELTA", "lines": [(svc, "99213", 150, 0, [("CO", "45", 150)])]}])
    w.conn.execute("UPDATE claims SET claim_filing_indicator = 'MC' WHERE transaction_key = ?", (tk,))
    f = open_bill(w, price=70)
    assert json.loads(f["evidence"])["second_odds"]["last"] == "nothing", f["evidence"]
    assert "read why before you send this one" in told(w)["steps"], told(w)["steps"]
    assert not sends_to_the_patient(every_text(w)), sends_to_the_patient(every_text(w))


def test_the_companys_other_plans_never_price_its_medicaid_plan(w):
    """EMA names Humana's Medicaid plan 'Humana Healthy Horizons', which its payer names read as Humana. Humana's commercial
    price for the code is on file and says nothing of what the Medicaid plan pays; the plan's own remittances do."""
    medicaid_pays(w, 95, payer="HUMANA", start=340, cfi="12")
    f = open_bill(w, second=HORIZONS)
    ev = json.loads(f["evidence"])
    assert (f["shortfall_cents"], ev["medicaid_price_cents"], ev["second_payer"], ev["second_payer_kind"]) == \
        (12000, None, "Humana Medicaid", "medicaid"), (f["shortfall_cents"], ev)
    assert "Humana Medicaid" in f["title"] and f["appeal_deadline"] > "2027-01-01", (f["title"], f["appeal_deadline"])
    medicaid_pays(w, 65, payer="HUMANA", start=360)             # the plan's own, by Medicaid's filing indicator
    w.run("2026-05-21")
    f = item(w)
    assert (f["shortfall_cents"], json.loads(f["evidence"])["medicaid_price_cents"]) == (6500, 6500), f


def test_a_drug_is_never_priced_by_its_units_and_the_item_says_no_price_is_on_file(w):
    """Medicaid pays the drug's code by the dose. What one bill's doses cost says nothing of another's, so the share is asked for."""
    first_payer(w, 8, lines=[(S, "J3301", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000, "paid_units": 4})])
    medicaid_pays(w, 2, code="J3301")
    w.load(ema_claim(8, second=KYM, paid=0, co45=30, cpt="J3301") + [late(D(2026, 5, 18))])
    w.run(TODAY)
    f = item(w)
    assert f and (f["shortfall_cents"], json.loads(f["evidence"])["medicaid_price_cents"]) == (12000, None), (f, w.wiring())


def test_other_insurers_prices_never_price_medicaid(w):
    """Aetna, Cigna and Humana all pay the code about $90, so there is a usual amount for it, and it is not Medicaid's."""
    for i, name in enumerate(("AETNA", "CIGNA TEST", "HUMANA")):
        medicaid_pays(w, 90 + i, payer=name, start=340 + 20 * i, cfi="12")
    f = open_bill(w)
    assert f and (f["shortfall_cents"], json.loads(f["evidence"])["medicaid_price_cents"]) == (12000, None), (f, w.wiring())


def test_other_medicaid_plans_prices_never_price_this_one(w):
    """Two other Medicaid plans pay the code about $60, the usual amount among Medicaid plans. Each plan pays its own price, and
    this one's is not on file: the item asks for the share and says so."""
    medicaid_pays(w, 60, payer="MOLINA HEALTHCARE", start=340)
    medicaid_pays(w, 62, payer="AETNA BETTER HEALTH", start=360)
    f = open_bill(w)
    ev = json.loads(f["evidence"])
    assert (f["shortfall_cents"], ev["medicaid_price_cents"]) == (12000, None), (f["shortfall_cents"], ev)
    assert "for this code is not on file" in f["title"], f["title"]


def test_a_share_smaller_than_medicaids_price_stays_the_share(w):
    """The patient's coinsurance of a bill is $50 and Medicaid allows $70 for the code: $50 is all there is to ask for."""
    f = open_bill(w, price=70, cents=50, allowed=50, extra=[("CO", "45", 70)])
    assert f["shortfall_cents"] == 5000, (f, w.wiring())


def test_what_the_patient_paid_comes_off_before_medicaids_price(w):
    on_patient(w)
    medicaid_pays(w, 70)
    w.load(ema_on_patient(second=KYM) + [patient_paid(8, 9000), late(D(2026, 5, 18))])
    w.run(TODAY)
    f = item(w)
    assert f["shortfall_cents"] == 3000 and json.loads(f["evidence"])["share_left_cents"] == 3000, f
    text = every_text(w)
    assert "$30.00" in text and not sends_to_the_patient(text), text


def test_medicaids_price_counts_the_units_billed(w):
    """Two units of the service: Medicaid's $70 is for one."""
    lines = [(S, "99213", 300, 0, [("CO", "45", 60), ("PR", "1", 240)], {"allowed_cents": 24000, "paid_units": 2})]
    first_payer(w, 8, lines=lines)
    medicaid_pays(w, 70)
    w.load(ema_claim(8, second=KYM, paid=0, co45=60, amount=300) + [late(D(2026, 5, 18))])
    w.run(TODAY)
    f = item(w)
    assert f and f["shortfall_cents"] == 14000, (f and f["shortfall_cents"], w.wiring())
    assert checked(w)[0]["listed"] == [("secondary_not_billed", 14000)], checked(w)


def test_a_price_of_a_dollar_or_less_makes_no_item_and_is_counted_apart(w):
    f = open_bill(w, price=0.8)
    counts = w.wiring()
    assert f is None and (counts.get("snb_medicaid_pays_nothing"), counts.get("snb_medicaid_pays_nothing_cents")) == (1, 12000), counts
    assert not counts.get("snb_medicaid_second"), counts


def test_a_share_beside_a_payment_of_more_than_medicaids_price_stays_counted(w):
    """The first payer paid $90, and left $30: Medicaid pays such a share only up to its own price, and that is $70."""
    first_payer(w, 8)
    medicaid_pays(w, 70)
    w.load(ema_claim(8, second=KYM) + [late(D(2026, 5, 18))])
    w.run(TODAY)
    counts = w.wiring()
    assert item(w) is None and (counts.get("snb_medicaid_pays_nothing"), counts.get("snb_medicaid_pays_nothing_cents")) == (1, 3000), counts


@pytest.mark.parametrize("price,asked", [(70, 10), (60, None), (None, 60)])
@pytest.mark.parametrize("listed_before", [False, True])
def test_what_is_left_once_the_first_payer_paid_a_part_itself_is_read_as_a_share_beside_its_payment(w, price, asked, listed_before):
    """Blue Cross put the $120 on the deductible and then paid $60 of it itself. What is left is a share beside its payment, and
    Medicaid takes that payment off its own price: $10 of its $70, never the $60; and nothing of a price of $60, which is then
    counted. An item listed before the payment leaves by that named rule. With no price on file it is asked for the $60 left, and
    the item says that less may come. The weekly check has no line for any of them."""
    fid = None
    if listed_before:
        f = open_bill(w, price=price)
        fid = f["finding_id"]
        assert f["shortfall_cents"] == (price or 120) * 100, f
        w.load([paid_on_paper(60, posted=D(2026, 5, 21), secondary=KYM)])
    else:
        on_patient(w)
        if price:
            medicaid_pays(w, price)
        w.load(ema_on_patient(second=KYM) + [paid_on_paper(60, secondary=KYM), late(D(2026, 5, 18))])
    w.run("2026-05-28")
    counts, f = w.wiring(), item(w)
    lists, notes = checked(w, "2026-05-28")
    assert lists["listed"] == [] and lists["gap"] == [], (lists, notes)
    if asked:
        ev = json.loads(f["evidence"])
        assert f["shortfall_cents"] == asked * 100 and ev["medicaid_less_paid"] is True and ev["share_left_cents"] == 6000, (f, ev)
        assert not listed_before or f["finding_id"] == fid
        assert "less what the first insurer paid" in f["title"] and not sends_to_the_patient(every_text(w, "2026-05-28")), f["title"]
        return
    assert f is None and (counts.get("snb_medicaid_pays_nothing"), counts.get("snb_medicaid_pays_nothing_cents")) == (1, 6000), (f, counts)
    assert not counts.get("SECONDARY_NOT_BILLED"), counts
    if listed_before:
        gone = w.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (fid,)).fetchall()
        assert [tuple(r) for r in gone] == [("detect:snb_medicaid_pays_nothing",)], gone


def test_a_bill_a_person_sent_to_medicaid_stays_theirs_when_the_first_payer_pays_a_part(w):
    """Billed to Medicaid on May 20, and Blue Cross then paid $60 of the $120 itself: the biller's item still waits for Medicaid."""
    fid = billed(w, price=70)["finding_id"]
    w.load([paid_on_paper(60, posted=D(2026, 5, 24), secondary=KYM)])
    w.run("2026-05-28")
    f = item(w)
    assert f and (f["finding_id"], f["status"], f["work_state"]) == (fid, "appealed", "waiting"), f
    assert not w.wiring().get("snb_medicaid_second"), w.wiring()
    assert not sends_to_the_patient(every_text(w, "2026-05-28")), sends_to_the_patient(every_text(w, "2026-05-28"))


# =========================================================================================== the checks every second payer goes through
def test_paid_by_the_patient_makes_no_item(w):
    on_patient(w)
    w.load(ema_on_patient(second=KYM) + [patient_paid(8, 12000), late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None and w.wiring().get("snb_patient_paid") == 1, w.wiring()


@pytest.mark.parametrize("paid,status", [(70, "2"), (0, "2"), (0, "4")])
def test_medicaids_own_answer_closes_it(w, paid, status):
    """Listed, and then Medicaid answers the bill (it pays, pays nothing as second payer, or denies it): the item is off the lists,
    and the self-check knows why it went."""
    assert open_bill(w, price=70)
    answers(w, paid, status=status, adj_=None if status == "2" else [("CO", "16", 150)])
    w.run("2026-05-28")
    f = item(w)
    assert f is None, f and (f["work_state"], f["state_rule"], f["title"])
    assert w.wiring().get("snb_second_answered_835") == 1 or status == "4", w.wiring()


def test_medicaids_payment_in_ema_closes_it(w):
    assert open_bill(w, price=70)
    w.load([pay(F.link_no(8), F.check_no(208), 70, payer=KYM, posted=D(2026, 5, 26), patient=1)])
    w.run("2026-05-28")
    assert item(w) is None, w.snb()


def test_a_crossover_waits_its_time_and_is_then_asked_about(w):
    """The first payer sent the claim on itself on April 1: listed only once 45 days passed, and then as a question to Medicaid."""
    f = open_bill(w, price=70, status="19", crossover="KENTUCKY MEDICAID", today="2026-05-10", late_on=D(2026, 5, 8))
    assert f is None and w.wiring().get("snb_crossover_wait") == 1, w.wiring()
    w.run(TODAY)
    f = item(w)
    assert f and f["shortfall_cents"] == 7000 and json.loads(f["evidence"])["crossover"], f
    text = every_text(w)
    assert "sent the claim on to Medicaid KY" in f["title"] and "Ask Medicaid KY for its answer" in text, text
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


def test_past_medicaids_filing_limit_it_is_counted_not_listed(w):
    """Kentucky Medicaid takes a claim for a year from the service (April 14, 2025): a month after that it is a loss, counted
    with its dollars."""
    open_bill(w, price=70, day=D(2025, 4, 14))
    counts = w.wiring()
    assert item(w) is None and (counts.get("snb_past_limit"), counts.get("snb_past_limit_cents")) == (1, 7000), counts


def test_once_medicaids_window_has_closed_no_word_sends_it_to_the_patient(w):
    """Inside the month after the limit (May 5) the item is on the closed list: what it says there is still no bill to the patient."""
    f = open_bill(w, price=70, day=D(2025, 5, 5))
    assert f and (f["work_state"], f["appeal_deadline"]) == ("expired", "2026-05-05"), f and (f["work_state"], f["state_rule"])
    text = every_text(w)
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


def test_a_bill_not_due_yet_names_what_was_left_not_what_medicaid_pays(w):
    """The first payer's answer is ten days old: the practice bills the next payer within thirty. The $120 is what it left."""
    f = open_bill(w, price=70, paid_on="2026-05-10")
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("waiting", "second_bill_wait", 7000), f
    said = told(w)
    assert "($120.00)" in said["action"] and "$120.00" in said["why"] and "usually allows" in said["basis"], said


# ====================================================================================================== a person billed Medicaid
def billed(w, on="2026-05-20", **kw):
    f = open_bill(w, **kw)
    assert actions.apply_status(w.conn, f["finding_id"], "appealed", "Billed: Medicaid", None, "Biller One", at=f"{on}T15:00:00+00:00")
    w.conn.commit()
    w.run("2026-05-22")
    f = item(w)
    assert (f["status"], f["work_state"]) == ("appealed", "waiting"), f
    assert "up to its own price" in told(w, "2026-05-22")["steps"], told(w, "2026-05-22")
    text = every_text(w, "2026-05-22")
    assert not sends_to_the_patient(text), sends_to_the_patient(text)
    return f


def test_billed_and_paid_its_own_price_is_done_with_the_money(w):
    fid = billed(w, price=70)["finding_id"]
    answers(w, 70, on="2026-06-10")
    w.run("2026-06-12")
    f = item(w)
    assert (f["finding_id"], f["status"], f["work_state"], f["recovered_cents"]) == (fid, "resolved", "done", 7000), f


def test_billed_and_paid_in_ema_says_it_paid_what_it_usually_allows(w):
    """EMA alone shows Medicaid's $70: done, against the price the item asked for, never against "what the first payer left"."""
    billed(w, price=70)
    w.load([pay(F.link_no(8), F.check_no(208), 70, payer=KYM, posted=D(2026, 6, 10), patient=1), late(D(2026, 6, 11))])
    w.run("2026-06-12")
    f = item(w)
    assert (f["status"], f["work_state"]) == ("resolved", "done"), f
    assert "$70.00" in f["state_basis"] and "the first payer left" not in f["state_basis"], f["state_basis"]


def test_billed_with_no_price_on_file_medicaids_payment_is_payment_in_full(w):
    """The item asked for the whole share, for want of a price. Medicaid pays $62 and names no allowed amount: that is its price,
    and the rest is nobody's to bill."""
    billed(w)
    answers(w, 62, on="2026-06-10", allowed=0)
    w.run("2026-06-12")
    f = item(w)
    assert (f["status"], f["work_state"], f["recovered_cents"]) == ("resolved", "done", 6200), f
    text = every_text(w, "2026-06-12")
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


@pytest.mark.parametrize("reasons", [[("PR", "1", 120), ("CO", "45", 30)], [("CO", "22", 150)], [("OA", "23", 150)], [("PR", "31", 150)]])
def test_billed_and_refused_is_worked_and_never_sent_to_the_patient(w, reasons):
    """Medicaid pays nothing: it puts the bill on the patient, says another payer comes first, or refuses the member. The item
    stays, to work its answer; no answer of Medicaid makes the bill the patient's."""
    fid = billed(w, price=70)["finding_id"]
    answers(w, 0, on="2026-06-10", adj_=reasons, allowed=0)
    w.run("2026-06-12")
    f = item(w)
    assert (f["finding_id"], f["status"], f["work_state"]) == (fid, "appealed", "work_now"), f
    assert f["state_rule"] != "second_pays_nothing" and f["shortfall_cents"] == 7000, f
    # (the $70 is said once, as what Medicaid still owes: never as what is left of the share the first payer put on the patient)
    assert "put the whole allowed amount on the patient ($120.00, deductible); billed to Medicaid KY" in f["title"], f["title"]
    assert f["title"].count("$70.00 left") == 1, f["title"]
    text = every_text(w, "2026-06-12")
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


def test_billed_and_the_whole_claim_refused_is_worked_and_never_sent_to_the_patient(w):
    """Medicaid refuses the claim and names no service of it: the biller's own item says so, with what is still open."""
    fid = billed(w, price=70)["finding_id"]
    whole_claim_answer(w, [("CO", "16", 150)], on="2026-06-10", payer="KENTUCKY MEDICAID")
    w.run("2026-06-12")
    f = item(w)
    assert (f["finding_id"], f["status"], f["work_state"], f["shortfall_cents"]) == (fid, "appealed", "work_now", 7000), f
    text = every_text(w, "2026-06-12")
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


def test_a_plans_payment_that_ema_posts_under_the_companys_name_closes_the_bill(w):
    """The biller billed Humana's Medicaid plan. EMA posts its $62 under the plan's EMA name, which its payer names read as
    Humana, the company: it is the plan's payment all the same, for the company is not the first payer."""
    fid = billed(w, second=HORIZONS)["finding_id"]
    w.load([pay(F.link_no(8), F.check_no(208), 62, payer=HORIZONS, posted=D(2026, 6, 10), patient=1), late(D(2026, 6, 11))])
    w.run("2026-06-12")
    f = item(w)
    assert (f["finding_id"], f["status"], f["work_state"]) == (fid, "resolved", "done"), f
    text = every_text(w, "2026-06-12")
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


def of_the_plan(second="Humana Medicaid", kind="medicaid", first="Anthem / BCBS", price=None, **kw):
    ev = {"second_payer": second, "second_payer_kind": kind, "medicaid_price_cents": price}
    return {"signal": "SECONDARY_NOT_BILLED", "payer_group": first, "evidence": json.dumps(ev), **kw}


@pytest.mark.parametrize("group", ["Humana Medicaid", "Humana"])
@pytest.mark.parametrize("price,against", [(7000, "the $70.00 it usually allows"), (None, "the $70.00 the first payer left")])
def test_a_payment_ema_alone_shows_is_held_against_what_the_item_asked_for(group, price, against):
    """The item's state read again between two runs: EMA posted the plan's $70 since, under its own name or the company's."""
    f = of_the_plan(price=price, shortfall_cents=7000, payment_date="2026-04-15")
    posted = {"cents": 7000, "posted": "2026-06-10", "payer": HORIZONS, "group": group, "check_tail": "0208"}
    got = states._second_payer_paid({"item": f, "ema": {"pays": [posted]}})
    assert got and (got["rule"], got["cents"]) == ("second_payer_paid", 7000) and against in got["text"], got


@pytest.mark.parametrize("group,second,kind,theirs", [
    ("Humana Medicaid", "Humana Medicaid", "medicaid", True), ("Humana", "Humana Medicaid", "medicaid", True),
    ("Cigna", "Humana Medicaid", "medicaid", False), ("Anthem / BCBS", "Humana Medicaid", "medicaid", False),
    ("Humana Medicaid", "Humana", "commercial", False), (None, "Humana Medicaid", "medicaid", False)])
def test_the_companys_name_on_a_medicaid_plans_money_is_the_plans(group, second, kind, theirs):
    """Read one way wherever a payer's name is matched with the bill's second insurer: the item's state, the claim that went to it
    and nobody answered (once), and where a claim was sent (hindsight)."""
    f = of_the_plan(second, kind, finding_id="B", ema_link=8, service_date=S, procedure_code="99213", shortfall_cents=7000)
    assert states._from_second(f, group, second) is theirs
    assert hindsight._to_first_payer({"item": f}, {}, group, "") is (group == "Anthem / BCBS"), group
    claim = {"finding_id": "A", "signal": "NO_ANSWER", "payer_group": group, "shortfall_cents": 7000, "ema_link": None,
             "evidence": json.dumps({"visit_ema_claim": 8, "lines": [["99213", S, 7000]]})}
    rows, waits = {"A": claim, "B": f}, []
    once._second_bill_once(rows, lambda fid: json.loads(rows[fid]["evidence"]), lambda fid: True, lambda fid: True,
                           lambda fid, keep, why=None: waits.append((fid, keep)), {})
    assert waits == ([("B", "A")] if theirs else []), waits


def test_the_first_payers_own_money_is_never_the_medicaid_plans():
    """Where the company itself answered first, its name on a posting is its own answer's: its Medicaid plan was not heard from."""
    f = of_the_plan(first="Humana")
    assert states._from_second(f, "Humana", "Humana Medicaid") is False
    assert states._from_second(f, "Humana Medicaid", "Humana Medicaid") is True, "its own remittances still are"


def test_a_send_to_the_plan_under_the_companys_name_never_went_back_to_the_first_payer():
    """A clearinghouse can send two payers' claims under one payer id: the name on the send says whose it is."""
    f = of_the_plan(patient_control_number="CB0000308", payment_date="2026-04-01")
    sent = [{"payer_id": "P100", "date": "2026-03-04", "claim_id": "CB0000308"}]
    again = lambda group: hindsight._to_first_payer({"item": f, "s837": sent}, {"payer_id": "P100"}, group, "")      # noqa: E731
    assert again("Humana") is False and again("Humana Medicaid") is False
    assert again("Cigna") is True, "another name under the first payer's id is the first payer's"


def test_billed_and_silent_is_asked_about_and_never_sent_to_the_patient(w):
    """Nothing comes back by the follow-up day, whatever Medicaid did with this patient's earlier bills."""
    f = billed(w, price=70)
    ev = json.loads(f["evidence"])
    ev["second_history"] = {"n": 4, "left_n": 4, "paid_cents": 0, "other_paid_cents": 0, "first": "2024-02-01", "last": "2026-02-01",
                            "share": "deductible"}
    assert states.second_pays_nothing({"evidence": json.dumps(ev)}) is None
    ev["second_payer_kind"] = "commercial"
    ev["second_payer"] = "Cigna"
    assert states.second_pays_nothing({"evidence": json.dumps(ev)}), "the same record of another insurer does make it the patient's"
    w.run("2026-09-20")
    f = item(w)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "follow_up_due"), f
    assert "up to its own price" in told(w, "2026-09-20")["action"], told(w, "2026-09-20")
    text = every_text(w, "2026-09-20")
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


# ==================================================================================================== ranked by Medicaid's own record
def answered_before(w, n0, bills, paid, *, second="KENTUCKY MEDICAID", dollars=30, cfi="MC"):
    """`bills` earlier bills of other patients ($100 each, all on the first payer's deductible) that `second` answered: it paid
    the first `paid` of them `dollars`, its own price, and nothing on the others."""
    for i in range(bills):
        n, svc = n0 + i, D(2025, 1 + i % 12, 3 + i % 20)
        who, got = {"last": f"SAMPLE{n}", "first": f"DELTA{n}", "member": f"TESTMEMBER{n}"}, dollars if i < paid else 0
        remit(w.s, trace=F.check_no(n * 2), paid_on=(svc + dt.timedelta(days=20)).isoformat(), payer="BLUE CROSS TEST", status="1",
              claims=[{"pcn": F.claim_id(n), **who,
                       "lines": [(svc.isoformat(), "99213", 150, 0, [("CO", "45", 50), ("PR", "1", 100)], {"allowed_cents": 10000})]}])
        tk = remit(w.s, trace=F.check_no(n * 2 + 1), paid_on=(svc + dt.timedelta(days=40)).isoformat(), payer=second, status="2",
                   claims=[{"pcn": F.claim_id(n), **who,
                            "lines": [(svc.isoformat(), "99213", 150, got, [("CO", "45", 150 - got)], {"allowed_cents": got * 100})]}])
        w.conn.execute("UPDATE claims SET claim_filing_indicator = ? WHERE transaction_key = ?", (cfi, tk))
    w.conn.commit()


def test_the_rank_is_how_often_medicaid_paid_such_a_bill(w):
    """Medicaid paid 9 of 12 such bills, its own $30 of each $100. The item is sized at its price already, so it ranks at three
    quarters of that, never at the 23 cents on the dollar those payments were of the shares."""
    answered_before(w, 400, 12, 9)
    f = open_bill(w, price=70)
    assert f["shortfall_cents"] == json.loads(f["evidence"])["medicaid_price_cents"], f
    assert f["recovery_n"] == 12 and round(f["recovery_rate"], 2) == 0.75, (f["recovery_rate"], f["recovery_basis"])
    assert f["expected_value_cents"] == round(f["shortfall_cents"] * 0.75), f
    assert "9 of the 12" in f["recovery_basis"] and "up to its own price each time" in f["recovery_basis"], f["recovery_basis"]


def test_other_insurers_answers_say_nothing_of_medicaids(w):
    """Cigna paid nothing on 18 such bills: that is its plans' benefits, and no record of what Medicaid does."""
    answered_before(w, 450, 18, 0, second="CIGNA TEST", cfi="12")
    f = open_bill(w, price=70)
    assert "second_odds" not in json.loads(f["evidence"]) and f["expected_value_cents"] == f["shortfall_cents"], f


# ========================================================================================= the plan's own limit, in both states
@pytest.mark.parametrize("name,group,deadline,last", [
    ("KENTUCKY MEDICAID", "Medicaid KY", "2027-03-02", None),
    ("INDIANA MEDICAID", "Medicaid IN", "2026-08-29", None),
    ("HUMANA HEALTHY HORIZONS IN KENTUCKY", "Humana Medicaid", "2027-03-02", None),
    ("AETNA BETTER HEALTH OF KENTUCKY", "Aetna Medicaid", "2027-03-02", None),
    ("UNITEDHEALTHCARE COMMUNITY PLAN OF KENTUCKY", "UnitedHealthcare Medicaid", "2027-03-02", None),
    ("HOOSIER HEALTHWISE", "Hoosier Healthwise Medicaid", "2026-05-31", "2026-08-29"),
    ("HEALTHY INDIANA PLAN", "Healthy Indiana Plan Medicaid", "2026-05-31", "2026-08-29")])
def test_each_medicaid_plan_is_dated_by_its_own_filing_limit(w, name, group, deadline, last):
    """The service was on March 2. Kentucky's Medicaid and its managed plans take a claim for a year from it; Indiana's own
    Medicaid 180 days; an Indiana managed plan 90 days, and 180 for a provider outside its network, which is then the last day."""
    assert er.medicaid_payer(w.conn, name) and er.medicaid_group(w.conn, name) == group, er.medicaid_group(w.conn, name)
    rule = codes.filing_rule(group, "medicaid", payer_name=name)
    first, end, how = codes.second_claim_window(rule, "2026-03-02", "2026-04-01", first_payer="Anthem / BCBS")
    got = stakes.second_limit(rule, first, end, how, "2026-03-02")
    assert got[:2] == (deadline, last), (got, rule)


def test_an_indiana_managed_plan_stays_listed_until_its_last_day(w):
    """Its 90 days ended on May 31. A provider outside the network has 180, to August 29: listed until then."""
    f = open_bill(w, second="HOOSIER HEALTHWISE", today="2026-07-20", late_on=D(2026, 7, 18))
    assert f and (f["appeal_deadline"], f["legal_deadline"]) == ("2026-05-31", "2026-08-29"), (f, w.wiring())
    assert f["work_state"] == "work_now", (f["work_state"], f["state_rule"], f["state_basis"])
    lists, _notes = checked(w, "2026-07-20")
    assert lists["listed"] == [("secondary_not_billed", 12000)] and lists["past_window"] == [], lists
    text = every_text(w, "2026-07-20")
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


# ======================================================================================================== the weekly check agrees
@pytest.mark.parametrize("second,price,cents", [(KYM, 70, 7000), (KYM, None, 12000), (HORIZONS, None, 12000)])
def test_the_weekly_check_counts_the_same_bill_as_listed(w, second, price, cents):
    assert open_bill(w, second=second, price=price)
    lists, notes = checked(w)
    assert lists["listed"] == [("secondary_not_billed", cents)] and lists["gap"] == [], (lists, notes)


def test_the_weekly_check_dates_a_companys_medicaid_plan_by_the_plans_own_limit(w):
    """Seven months after the service Humana's commercial plans take no claim any more. Its Kentucky Medicaid plan does, for a
    year, so the bill is still work for detection and for the check."""
    f = open_bill(w, second=HORIZONS, today="2026-10-01", late_on=D(2026, 9, 28))
    assert f and (f["work_state"], f["appeal_deadline"]) == ("work_now", "2027-03-02"), (f, w.wiring())
    lists, notes = checked(w, "2026-10-01")
    assert lists["listed"] == [("secondary_not_billed", 12000)] and lists["past_window"] == [], (lists, notes)


def test_the_weekly_check_finds_the_bill_detection_did_not_list(w):
    """With no item for it, the bill is money nobody looks at, at Medicaid's price, never at the whole share."""
    assert open_bill(w, price=70)
    w.conn.execute("DELETE FROM findings WHERE signal = 'SECONDARY_NOT_BILLED'")
    w.conn.commit()
    lists, _notes = checked(w)
    assert lists["gap"] == [("secondary_not_billed", 7000)] and lists["listed"] == [], lists


@pytest.mark.parametrize("first,price", [("wholly", 0.8), ("ordinary", 70)])
def test_the_weekly_check_leaves_out_what_medicaid_does_not_pay(w, first, price):
    if first == "wholly":
        open_bill(w, price=price)
    else:
        first_payer(w, 8)
        medicaid_pays(w, price)
        w.load(ema_claim(8, second=KYM) + [late(D(2026, 5, 18))])
        w.run(TODAY)
    lists, _notes = checked(w)
    assert item(w) is None and lists["listed"] == [] and lists["gap"] == [], lists
