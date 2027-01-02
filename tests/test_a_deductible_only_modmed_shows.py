"""
A first insurer's answer that EMA's postings alone show, where it priced the visit and paid nothing: all of it is the patient's
deductible (or a copay as large). With a second insurer on file that share is that one's to answer, as it is where the first
insurer's remittance is on file.

The rule for a share EMA alone shows (detect.run_secondary_ema_alone) started from a first insurer's PAYMENT, so such a visit was
on no list, and the weekly check, which reads the same rows, named nothing either. Three visits of one year, found on 1 Jan 2027
by rerunning the site for past days and reading what the second insurers paid later. And the same rule only counted every share
whose second insurer is a Medicaid plan, where the remittances' rule weighs it by the plan's own answers.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions
from tests import ema_fixtures as F
from tests.limits import confirm_filing
from tests.test_deductible_with_a_second_insurer import NEVER_SAYS, _record
from tests.test_deductible_with_medicaid_second import KYM, every_text, medicaid_pays, sends_to_the_patient, told
from tests.test_detect_second_payer_more import (SEC, _env, ar, ema_claim, first_payer, late, patient_paid, pay,  # noqa: F401
                                                 w)
from tests.test_ema_wiring import adj
from tests.test_second_payer_known_to_ema_alone import LATER, the_item
from tests.test_what_a_medicaid_second_still_owes import DOC, OTHER, counted, refusals, sent_by, shares

D = dt.date
P = F.PAYERS
KK = dict(patient=2, secondary=SEC, primary=P["bcbs"])


def put_on_patient(n=8, *, allowed=120, co45=30, **kw):
    """EMA's claim n: the $150 charge and the first insurer's own $0 posting, $120 allowed and $30 written down."""
    return ema_claim(n, paid=0, allowed=allowed, co45=co45, **kw)


def run(w, *rows, today=LATER, ar_rows=None):
    w.load([r for part in rows for r in (part if isinstance(part, list) else [part])] + [late(D(2026, 5, 19))], ar_rows)
    w.run(today)


def our_claim(w, n=8, *, npi=DOC, to=P["bcbs"], resp="P", sent="2026-03-03", code="99213", cents=15000, freq="1", sub=1):
    """Our claim of EMA's visit `n` as the claim files hold it: EMA gives the visit no claim number, and only the patient, day, code and charge tie them."""
    person, = w.conn.execute("SELECT DISTINCT person FROM ema_lines WHERE link = ?", (F.link_no(n),)).fetchone()
    assert person is not None
    cid = F.claim_id(n, sub)
    sent_by(w, npi, cid, payer=to)
    key = f"K{cid}{resp}{freq if freq != '1' else ''}"
    w.conn.execute("UPDATE claims_837 SET claim_837_key = ?, person_key = ?, payer_resp = ?, bht_created = ?, frequency_code = ? WHERE claim_837_key = ?",
                   (key, person, resp, sent, freq, f"K{cid}"))
    w.conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, charge_cents, units,
                      service_date) VALUES (?, ?, ?, 1, ?, '', ?, 1, '2026-03-02')""", (key + "-1", key, cid, code, cents))
    w.conn.commit()


def none_listed(w, today=LATER):
    got = w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")
    assert got == [], [(x["shortfall_cents"], x["work_state"]) for x in got]
    lists = w.audit(today)
    assert lists["gap"] == [] and lists["listed"] == [], lists
    return w.wiring()


# =================================================================================================== listed, and said as it is
def test_a_deductible_only_ema_shows_is_listed_for_the_second_insurer(w):
    """Blue Cross allowed $120 of the $150 visit, paid nothing and left it all to the patient, by a check no remittance on file carries. Cigna is the
    second insurer in EMA and never answered: $120 on EMA's claim, and the weekly check holds it at the same money."""
    run(w, put_on_patient(), ar_rows=[ar(8, current=120)])
    f = the_item(w)
    assert (f["shortfall_cents"], f["work_state"], f["state_rule"], f["ema_link"]) == (12000, "work_now", "open", F.link_no(8)), f["state_basis"]
    assert (f["line_key"], f["source"], f["payment_date"], f["paid_cents"]) == (None, "ema", "2026-04-03", 0)
    ev = json.loads(f["evidence"])
    assert (ev["wholly_on_patient"], ev["first_remittance"], ev.get("share_unknown")) == (True, "not on file", None), ev
    got = w.audit(LATER)
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", 12000)], got


@pytest.mark.parametrize("rows,basis", [
    (dict(allowed=120), "the share the first payer left, by EMA's postings (its remittance is not on file)"),
    (dict(paid=60, allowed=120), "the share the first payer left, by EMA's postings (its remittance is not on file)"),
    (dict(paid=60, co45=None), "the most the first payer's share can be: EMA's balance after its payment (its remittance is not on file)")],
    ids=["a_deductible", "beside_a_payment", "no_amount_allowed"])
def test_the_page_says_what_its_amount_rests_on(w, rows, basis):
    """Never the first insurer's 835: nobody has it."""
    run(w, ema_claim(8, **rows) if "paid" in rows else put_on_patient(**rows))
    assert told(w, LATER)["basis"] == basis, told(w, LATER)["basis"]


def test_it_never_says_that_the_first_insurer_paid(w):
    """Its title, its Why line, its verdict and its step: the whole price was left to the patient, $120, and its EOB has to be got first, for the
    remittance is not on file and that paper may say that the claim was forwarded."""
    run(w, put_on_patient(), ar_rows=[ar(8, current=120)])
    said = told(w, LATER)
    for place, text in said.items():
        assert not any(x in text for x in (*NEVER_SAYS, "payment of $0.00", "its payment")), (place, text)
    for place in ("title", "verdict", "action"):
        assert "$120.00" in said[place] and "on the patient" in said[place], (place, said[place])
    assert "remittance is not on file" in said["verdict"] and "EOB" in said["action"] and "forwarded" in said["steps"], said
    every = every_text(w, LATER)
    assert "paid $0.00" not in every and "payment of $0.00" not in every, every


@pytest.mark.parametrize("paid", [11, 2])
def test_it_is_ranked_by_what_second_insurers_did_with_such_shares(w, paid):
    """Cigna answered 12 shares that a first insurer left whole to the patient, and paid 11 of them, or 2: the row's chance, and its step says so."""
    _record(w, 400, 12, paid)
    run(w, put_on_patient(), ar_rows=[ar(8, current=120)])
    f = the_item(w)
    odds = json.loads(f["evidence"])["second_odds"]
    assert (odds["level"], odds["n"], odds["paid_n"]) == ("payer", 12, paid), odds
    assert (f["recovery_n"], round(f["recovery_rate"], 2)) == (12, round(paid / 12, 2)) and f"{paid} of the 12" in f["recovery_basis"], f["recovery_basis"]
    assert abs(f["expected_value_cents"] - 12000 * paid / 12) < 2, f["expected_value_cents"]
    assert f"Cigna paid something on {paid} of the 12 bills like this one it answered." in told(w, LATER)["steps"], told(w, LATER)["steps"]


def test_a_claim_of_ours_to_the_second_insurer_keeps_the_row_past_its_limit(w, monkeypatch):
    """Cigna's 90 days for the claim are confirmed here and over, and our claim to it went out inside them, without an answer: its answer is still asked
    for, a year from the visit at most. With no such claim the share is too late. EMA gives the visit no claim number: the claim file's own charge ties them."""
    confirm_filing(monkeypatch, r"^Cigna$")
    w.load(put_on_patient() + [late(D(2026, 7, 29))])
    our_claim(w, to="CIGNA", resp="S", sent="2026-04-10")
    w.run("2026-07-30")
    assert the_item(w)["work_state"] in ("work_now", "waiting"), the_item(w)["state_basis"]


def test_without_one_it_is_too_late(w, monkeypatch):
    confirm_filing(monkeypatch, r"^Cigna$")
    run(w, put_on_patient(), late(D(2026, 7, 29)), today="2026-07-30")
    assert w.snb() == [] and w.wiring().get("snb_past_limit_cents") == 12000, (w.snb(), w.wiring())


def test_what_the_patient_paid_comes_off(w):
    """$50 of the $120 is paid by the patient: $70 is left for Cigna. Paid whole, nothing is, and the rule says why."""
    run(w, put_on_patient(), patient_paid(8, 5000, on_link=True, secondary=SEC, primary=P["bcbs"]),
        put_on_patient(9, patient=3), patient_paid(9, 12000, on_link=True, patient=3, secondary=SEC, primary=P["bcbs"]))
    f = the_item(w)
    assert (f["ema_link"], f["shortfall_cents"]) == (F.link_no(8), 7000)


def test_a_part_staff_let_go_leaves_the_rest_and_the_page_still_says_the_whole_price(w):
    """$30 of the patient's $120 was written off on the patient's side: $90 is left for Cigna. What Blue Cross left the patient is still $120."""
    run(w, put_on_patient(), F.production_row(link=F.link_no(8), cpt="99213", pat_adj=30, posted=D(2026, 4, 12), payer="Patient", **KK))
    f = the_item(w)
    assert (f["shortfall_cents"], json.loads(f["evidence"])["patient_share_cents"]) == (9000, 12000)
    assert "$120.00" in told(w, LATER)["verdict"]


def test_the_companys_plain_name_is_the_plans_own(w):
    """EMA posts a Medicare Advantage plan's answer under its company's plain name."""
    run(w, put_on_patient(primary="Humana Medicare Advantage", payer="Humana"))
    f = the_item(w)
    assert (f["shortfall_cents"], f["payer_group"]) == (12000, "Humana Medicare Advantage"), (f["payer_group"], w.wiring())


# =================================================================================================== what is no such answer
def test_a_price_beside_the_plans_own_payment_is_no_deductible(w):
    """The plan paid $90 under its own name, and EMA posted the same price with nothing paid under the company's plain name: $30 is left, not $120."""
    hma = "Humana Medicare Advantage"
    run(w, ema_claim(8, allowed=120, primary=hma, payer=hma), pay(F.link_no(8), F.check_no(300), 0, posted=D(2026, 4, 5), payer="Humana", allowed=120,
                                                                 patient=2, secondary=SEC, primary=hma))
    f = the_item(w)
    assert (f["shortfall_cents"], json.loads(f["evidence"]).get("wholly_on_patient")) == (3000, None), w.wiring()


def test_a_price_beside_a_payment_the_plan_took_back_is_no_deductible(w):
    """The same two names, and the plan took its $90 back: that is the takeback's story, as it is under one name."""
    hma = "Humana Medicare Advantage"
    kk = dict(patient=2, secondary=SEC, primary=hma)
    run(w, ema_claim(8, allowed=120, primary=hma, payer=hma), pay(F.link_no(8), F.check_no(300), 0, posted=D(2026, 4, 5), payer="Humana", allowed=120, **kk),
        pay(F.link_no(8), F.check_no(208), -90, posted=D(2026, 4, 20), payer=hma, **kk))
    none_listed(w)


def test_a_posting_with_no_price_is_no_answer(w):
    """EMA fills in the charge as the amount allowed where nobody typed one. That says nothing of what the insurer left."""
    run(w, put_on_patient(allowed=150, co45=None))
    none_listed(w)


def test_a_price_with_nothing_written_down_still_says_it(w):
    """$120 typed as allowed of the $150 charge, and no write-down posted: EMA's balance is $150, and the share is the $120 allowed."""
    run(w, put_on_patient(co45=None))
    assert the_item(w)["shortfall_cents"] == 12000


@pytest.mark.parametrize("co45,carc,off,on", [(None, "CO-96", 30, D(2026, 4, 3)), (20, "CO-50", 40, D(2026, 4, 10))], ids=["with the answer", "a week later"])
def test_a_refusal_is_the_denials(w, co45, carc, off, on):
    """What is off is no contract write-down but a reason that refuses: that is a denial EMA shows, and its item is the denial's. Nor does the weekly check
    take what is left beside it for a share the second insurer owes."""
    run(w, put_on_patient(co45=co45), adj(F.link_no(8), carc, off, posted=on, payer=P["bcbs"], **KK))
    none_listed(w)


def test_a_payment_it_took_back_is_no_deductible(w):
    """Blue Cross paid $90 and took it back: the first payment is the takeback's story, and nothing says the patient owes the visit."""
    run(w, ema_claim(8), pay(F.link_no(8), F.check_no(208), -90, posted=D(2026, 4, 20), **KK))
    none_listed(w)


@pytest.mark.parametrize("paid,counter", [(120, None), (40, "snb_other_paid_ema"), (0, "snb_second_answered_ema")],
                         ids=["it_paid_all", "it_paid_a_part", "it_paid_nothing"])
def test_the_second_insurers_answer_in_ema_ends_it(w, paid, counter):
    more = [] if paid else [adj(F.link_no(8), "CO-16", 0.01, posted=D(2026, 4, 28), payer=SEC, **KK)]
    run(w, put_on_patient(), pay(F.link_no(8), "PAPER-8", paid, posted=D(2026, 4, 28), payer=SEC, **KK), *more)
    got = none_listed(w)
    assert got.get(counter) == 1 if counter else got == {}, got         # (paid whole, nothing is open: the service is no candidate)


def test_it_waits_as_long_as_a_forwarded_claim_does(w):
    """37 days after the posting nothing says whether Blue Cross sent the claim on itself: counted with its dollars, and no gap in the weekly check."""
    run(w, put_on_patient(), today="2026-05-10")
    got = none_listed(w, "2026-05-10")
    assert (got.get("snb_crossover_wait"), got.get("snb_crossover_wait_cents")) == (1, 12000), got


def test_a_check_that_is_on_a_remittance_is_not_known_to_ema_alone(w):
    first_payer(w, 9, trace=F.check_no(108), last="OTHER", first="PERSON", lines=[("2026-03-05", "11102", 100, 100, [], {"allowed_cents": 10000})])
    run(w, put_on_patient())
    assert w.snb() == [] and w.wiring().get("snb_check_on_835_cents") == 12000, (w.snb(), w.wiring())


# =================================================================================================== a person's work on it
def test_a_person_bills_it_and_the_second_insurer_pays(w):
    run(w, put_on_patient(), ar_rows=[ar(8, current=120)])
    f = the_item(w)
    assert actions.apply_status(w.conn, f["finding_id"], "appealed", "Billed: Cigna, May 21", None, "Biller One", at="2026-05-21T15:00:00Z")
    w.conn.commit()
    w.run("2026-05-22")
    assert the_item(w)["work_state"] == "waiting", the_item(w)["state_basis"]
    w.load([pay(F.link_no(8), "PAPER-8", 120, posted=D(2026, 6, 10), payer=SEC, **KK), late(D(2026, 6, 12))])
    w.run("2026-06-12")
    got = the_item(w)
    assert (got["finding_id"], got["state_rule"]) == (f["finding_id"], "person_billed_paid"), got["state_basis"]


def test_its_remittance_takes_the_row_over_when_it_arrives(w):
    """Blue Cross's own remittance arrives: one row, on that remittance's line, and the old one is folded into it."""
    run(w, put_on_patient(), ar_rows=[ar(8, current=120)])
    f = the_item(w)
    first_payer(w, 8, lines=[("2026-03-02", "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})])
    w.load([late(D(2026, 5, 22))])
    w.run("2026-05-23")
    got = the_item(w)
    assert got["line_key"] and got["source"] == "835" and got["shortfall_cents"] == 12000
    assert [x["finding_id"] for x in json.loads(got["evidence"])["folded"]] == [f["finding_id"]]


# =================================================================================================== a Medicaid plan second
def test_medicaid_is_asked_up_to_its_own_price(w):
    """Kentucky Medicaid pays $70 for the code: $70 of the $120, and no word of it sends anyone to the patient."""
    medicaid_pays(w, 70)
    run(w, put_on_patient(second=KYM), ar_rows=[ar(8, second=KYM, current=120)])
    f = the_item(w)
    ev = json.loads(f["evidence"])
    assert (f["shortfall_cents"], ev["share_left_cents"], ev["medicaid_price_cents"], ev["second_payer_kind"]) == (7000, 12000, 7000, "medicaid"), ev
    said = told(w, LATER)
    for place in ("title", "verdict", "action"):
        assert "usually $70.00 for this service" in said[place] and "$120.00" in said[place], (place, said[place])
    assert not sends_to_the_patient(every_text(w, LATER)), sends_to_the_patient(every_text(w, LATER))
    got = w.audit(LATER)
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", 7000)], got


def test_with_no_price_of_medicaids_on_file_the_row_says_less_may_come(w):
    run(w, put_on_patient(second=KYM), ar_rows=[ar(8, second=KYM, current=120)])
    f = the_item(w)
    assert f["shortfall_cents"] == 12000 and "not on file, so less may come" in f["title"], f["title"]


def test_a_clinician_medicaid_refuses_is_no_work_for_a_biller(w):
    """It has refused every claim of that clinician over enrollment: the owner's question, and counted here by that name."""
    refusals(w, 8)
    sent_by(w, DOC, F.claim_id(8))
    run(w, put_on_patient(second=KYM), ar_rows=[ar(8, second=KYM, current=120)])
    assert none_listed(w) and counted(w) == {"snb_medicaid_not_enrolled": (1, 12000)}, w.wiring()


def test_the_clinician_is_read_from_our_claim_of_the_visit(w):
    """EMA gives the visit no claim number (no payment ties it to one, and the A/R report doesn't hold it): our claim is the one of the same patient,
    day, code and charge. The rule and the weekly check both read its clinician there."""
    refusals(w, 8)
    w.load(put_on_patient(second=KYM) + [late(D(2026, 5, 19))])
    our_claim(w)
    w.run(LATER)
    assert none_listed(w) and counted(w) == {"snb_medicaid_not_enrolled": (1, 12000)}, w.wiring()


def test_a_claim_sent_to_cancel_another_says_nothing_of_the_clinician(w):
    """The visit's first claim named a clinician the plan refuses. It was sent again under the one who saw the patient, whom the plan takes, and the
    first was cancelled after that: the claim that cancels bills nothing, and the share is asked for."""
    refusals(w, 8)
    w.load(put_on_patient(second=KYM) + [late(D(2026, 5, 19))])
    our_claim(w)
    our_claim(w, npi=OTHER, sent="2026-03-20", sub=2)
    our_claim(w, sent="2026-04-03", freq="8")
    w.run(LATER)
    assert the_item(w)["shortfall_cents"] == 12000 and counted(w) == {}, w.wiring()
    assert w.audit(LATER)["gap"] == []


def test_another_patients_claim_says_nothing_of_its_clinician(w):
    """The only claim of the day is another charge: nobody says who saw the patient, and the share is asked for."""
    refusals(w, 8)
    w.load(put_on_patient(second=KYM) + [late(D(2026, 5, 19))])
    our_claim(w, cents=15100)
    w.run(LATER)
    assert the_item(w)["shortfall_cents"] == 12000 and counted(w) == {}, w.wiring()


def test_a_price_of_a_dollar_or_less_is_no_work(w):
    medicaid_pays(w, 0.8)
    run(w, put_on_patient(second=KYM), ar_rows=[ar(8, second=KYM, current=120)])
    assert none_listed(w) and counted(w) == {"snb_medicaid_pays_nothing": (1, 12000)}, w.wiring()


@pytest.mark.parametrize("paid,price,left", [(60, 70, 1000), (90, 70, None), (60, None, 6000)],
                         ids=["a_part_of_its_price_is_left", "nothing_is_left", "its_price_is_not_known"])
def test_beside_a_payment_ema_alone_shows_medicaid_owes_what_is_left_of_its_price(w, paid, price, left):
    """Blue Cross paid $60 (or $90) of the $120 it allowed, by a check no remittance carries. Until rules 2.30 every such share was only counted."""
    if price:
        medicaid_pays(w, price)
    run(w, ema_claim(8, second=KYM, paid=paid, allowed=120), ar_rows=[ar(8, second=KYM, current=120 - paid)])
    if left is None:
        assert w.snb() == [] and counted(w) == {"snb_medicaid_pays_nothing": (1, 3000)}, (w.snb(), w.wiring())
        return
    f = the_item(w)
    ev = json.loads(f["evidence"])
    assert (f["shortfall_cents"], ev["medicaid_less_paid"], ev["share_left_cents"]) == (left, True, 6000), ev
    said = told(w, LATER)
    for place in ("title", "verdict", "action"):
        assert "less what the first insurer paid" in said[place], (place, said[place])
    assert "payment of $60.00 on Apr 3, 2026" in said["verdict"] and "which left $60.00." in said["verdict"], said["verdict"]
    assert not sends_to_the_patient(every_text(w, LATER)), sends_to_the_patient(every_text(w, LATER))
    assert w.audit(LATER)["gap"] == []


def test_a_plan_that_pays_next_to_none_of_them_is_not_asked(w):
    """Its price is not known and it paid one of the ten shares it answered: counted, as the remittances' rule counts it."""
    shares(w, [5] + [[("CO", "16", 150)]] * 9)
    run(w, ema_claim(8, second=KYM, paid=60, allowed=120), ar_rows=[ar(8, second=KYM, current=60)])
    assert w.snb() == [] and counted(w).get("snb_medicaid_second") == (1, 6000), (w.snb(), w.wiring())


def test_a_row_a_person_billed_to_medicaid_stays_theirs(w):
    """Billed to Medicaid on May 20; its price then turns out to be a dollar or less. The biller's row still waits for the answer."""
    run(w, put_on_patient(second=KYM), ar_rows=[ar(8, second=KYM, current=120)])
    f = the_item(w)
    assert actions.apply_status(w.conn, f["finding_id"], "appealed", "Billed: Medicaid, May 20", None, "Biller One", at="2026-05-20T15:00:00Z")
    w.conn.commit()
    medicaid_pays(w, 0.8)
    w.run("2026-05-22")
    got = the_item(w)
    assert (got["finding_id"], got["status"], got["work_state"]) == (f["finding_id"], "appealed", "waiting"), got["state_basis"]


def test_a_row_listed_before_leaves_by_the_named_reason(w):
    """Listed, and then the plan's refusals of that clinician arrive: the row leaves, and the decision log says why."""
    sent_by(w, DOC, F.claim_id(8))
    run(w, put_on_patient(second=KYM), ar_rows=[ar(8, second=KYM, current=120)])
    fid = the_item(w)["finding_id"]
    refusals(w, 8)
    w.run("2026-05-21")
    assert w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0") == []
    gone = w.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (fid,)).fetchall()
    assert [tuple(r) for r in gone] == [("detect:snb_medicaid_not_enrolled",)], gone
