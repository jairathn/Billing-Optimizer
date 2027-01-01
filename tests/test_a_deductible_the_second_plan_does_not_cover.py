"""
A plan that comes second and does not cover what the first payer left (the read of every new row, 1 Jan 2027).

Medicare puts a visit on the patient's yearly deductible and sends it on; the supplement answers that its plan does not cover it. Most supplements sold today never pay
that deductible (medicare.gov, "Choosing a Medigap Policy"), and none of the 714 refusals of this kind in the practice's files was ever changed. The pages told staff to
dispute it with the visit's note, and 275 older ones ended as money lost to a deadline.
 - A share that is a deductible alone, refused as outside the plan's benefits: the patient's, whoever posted what since. No insurer is asked again, and no deadline loses it.
 - Any other share (a coinsurance, a copay): more than half were paid later, so the second insurer is asked whether the plan pays it. The note of the visit answers nothing:
   the first payer took the service as it was billed.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from remitwatch import flags
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import MED835, P, S, SEC, SUP, SVC, _env, ema_claim, first_payer, late, patient_paid, w  # noqa: F401
from tests.test_ema_wiring import adj
from tests.test_every_refusal_put_on_the_patient import page
from tests.test_second_payer_read_by_hand import second_835

D = dt.date
TODAY = "2026-07-10"
AARP = "AARP MEDICARE SUPPLEMENT"
DEDUCTIBLE, COINSURANCE, BOTH = [("PR", "1", 90)], [("PR", "2", 18)], [("PR", "1", 40), ("PR", "2", 10)]
REFUSALS = {"CO-96 N130": ("CO", "96", ("N130",)), "PI-204": ("PI", "204", ()), "OA-A1 N130": ("OA", "A1", ("N130",)), "OA-96": ("OA", "96", ())}


def remark(w, tk, codes):
    for r in codes:
        w.conn.execute("""INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code)
                          SELECT transaction_key, claim_key, line_key, 'line', 'HE', ? FROM lines WHERE transaction_key = ?""", (r, tk))
    w.conn.commit()


def told(w, share, why, *, second=AARP, first=MED835, on="2026-06-20", ema=True, rows=(), first_remarks=(), run=TODAY, status="2", code="99213", beside=()):
    """Medicare's answer of May 20 to a $150 visit (`share`: what it put on the patient), and the second plan's of June 20 (`why`: its reason and remarks)."""
    left = sum(a for _g, _c, a in share)
    paid = 0 if {c for _g, c, _a in share} == {"1"} else 72
    lines = [(S, code, 150, paid, [("CO", "45", 150 - paid - left), *share], {"allowed_cents": (paid + left) * 100}), *beside]
    remark(w, first_payer(w, 8, payer=first, paid_on="2026-05-20", lines=lines), first_remarks)
    group, reason, codes = why
    remark(w, second_835(w, 1, on, [(S, code, 150, 0, [(group, reason, left), ("OA", "23", 150 - left)])], payer=second, status=status), codes)
    primary = P["medicare"] if first == MED835 else P["bcbs"]
    mine = ema_claim(8, second=second, paid=paid, co45=150 - paid - left, posted=D(2026, 5, 22), cpt=code, primary=primary, payer=primary) if ema else []
    w.load(mine + list(rows) + [late(D(2026, 7, 8))])
    w.run(run)


def refusal(w):
    """The item of the second plan's answer (the service has no other in Work now)."""
    got = [f for f in w.items("COALESCE(stale, 0) = 0") if f["category"] in ("denial", "bundling")]
    assert len(got) == 1, [(f["signal"], f["carc"], f["work_state"], f["state_rule"]) for f in got]
    return got[0]


def state(w):
    f = refusal(w)
    return f["work_state"], f["state_rule"], f["shortfall_cents"]


def said(w):
    f = refusal(w)
    got = page(w, f)
    return " ".join([f["state_basis"], got["action"], *(got.get("steps") or [])])


NOTE = ("visit note", "dispute the denial", "care around a surgery", "modifier 25")


# ----------------------------------------------------------------------------------------- a deductible alone: the patient's
@pytest.mark.parametrize("why", list(REFUSALS))
def test_medicares_deductible_a_supplement_does_not_cover_is_billed_to_the_patient(w, why):
    told(w, DEDUCTIBLE, REFUSALS[why])
    assert state(w)[:2] == ("work_now", "bill_patient_denial"), (state(w), said(w))
    f, words = refusal(w), said(w)
    assert f["shortfall_cents"] == 9000 and flags.BILL in flags.keys_of(f), (f["shortfall_cents"], flags.keys_of(f))
    assert "plan does not cover a deductible" in words and "ill the patient $90.00" in words, words
    assert not [x for x in NOTE if x in words.lower()], words


def test_a_plan_says_so_by_the_reason_made_for_it(w):
    """275: the payer before it left it to the patient, and this plan does not cover that."""
    told(w, DEDUCTIBLE, ("OA", "275", ()))
    assert state(w)[:2] == ("work_now", "bill_patient_denial"), (state(w), said(w))


def test_what_the_patient_paid_closes_it(w):
    told(w, DEDUCTIBLE, REFUSALS["CO-96 N130"])
    assert state(w)[1] == "bill_patient_denial", state(w)
    w.load(ema_claim(8, second=AARP, paid=0, co45=60, posted=D(2026, 5, 22), primary=P["medicare"], payer=P["medicare"])
           + [patient_paid(8, 9000, posted=D(2026, 7, 9), on_link=True), late(D(2026, 7, 9))])
    w.run("2026-07-11")
    left = [(f["work_state"], f["state_rule"]) for f in w.items("COALESCE(stale, 0) = 0") if f["category"] in ("denial", "bundling")]
    assert left in ([], [("done", "paid_by_patient_after_first_payer")]), left


def test_nothing_is_listed_where_the_patient_had_paid_it(w):
    told(w, DEDUCTIBLE, REFUSALS["CO-96 N130"], rows=[patient_paid(8, 9000, posted=D(2026, 7, 1), on_link=True)])
    assert not [f for f in w.items("COALESCE(stale, 0) = 0 AND work_state = 'work_now'")]


def test_a_part_the_patient_paid_leaves_the_rest_to_bill(w):
    told(w, DEDUCTIBLE, REFUSALS["CO-96 N130"], rows=[patient_paid(8, 4000, posted=D(2026, 7, 1), on_link=True)])
    assert state(w)[:2] == ("work_now", "bill_patient_denial") and "ill the patient $50.00" in said(w), (state(w), said(w))


@pytest.mark.parametrize("run", ["2026-07-10", "2027-09-01"], ids=["soon", "past every window"])
def test_with_no_report_of_the_visit_nobody_is_asked_and_no_deadline_loses_it(w, run):
    told(w, DEDUCTIBLE, REFUSALS["CO-96 N130"], ema=False, run=run)
    f = refusal(w)
    assert (f["work_state"], f["state_rule"]) == ("done", "applied_to_patient_share"), (f["work_state"], f["state_rule"], f["state_basis"])
    assert "no EMA report shows whether the patient paid it" in f["state_basis"] and "does not cover a deductible" in f["state_basis"], f["state_basis"]


def test_a_write_off_of_the_posting_rule_is_no_bill_of_the_second_plans(w):
    """EMA's rule took the $90 off under the second plan's reason the day its remittance was posted: nobody decided it, and it is counted so, never as the second
    plan's money."""
    kk = dict(patient=2, secondary=AARP, primary=P["medicare"])
    told(w, DEDUCTIBLE, REFUSALS["CO-96 N130"], rows=[adj(F.link_no(8), "CO-96", 90, cpt="99213", svc=SVC, posted=D(2026, 6, 22), contractual=True, payer=AARP, **kk)])
    assert state(w)[0] != "expired" and "dispute" not in said(w).lower(), (state(w), said(w))


# --------------------------------------------------------------------------------------- what is not the patient's by that answer
@pytest.mark.parametrize("share,what", [(COINSURANCE, "the coinsurance Medicare"), (BOTH, "deductible")], ids=["a coinsurance", "a deductible and a coinsurance"])
def test_any_other_share_is_a_question_about_the_patients_plan(w, share, what):
    told(w, share, REFUSALS["CO-96 N130"])
    f, words = refusal(w), said(w)
    assert f["work_state"] == "work_now" and f["state_rule"] != "bill_patient_denial", (f["work_state"], f["state_rule"])
    assert "whether the patient's plan pays" in words and what in words, words
    assert not [x for x in NOTE if x in words.lower().replace("no visit note is needed", "")], words
    assert "If it does not" in words and "bill them" in words, words


def test_a_visit_beside_a_surgery_asks_for_no_note_either(w):
    """The plan's own papers (N130) on a visit with a surgery that day read as the rules for care around a surgery: the first payer had taken both."""
    told(w, COINSURANCE, REFUSALS["CO-96 N130"], beside=[(S, "17000", 200, 80, [("CO", "45", 100), ("PR", "2", 20)], {"allowed_cents": 10000})])
    words = " ".join(" ".join([f["state_basis"], page(w, f)["action"], *page(w, f)["steps"]]) for f in w.items("COALESCE(stale, 0) = 0 AND carc = '96'"))
    assert "whether the patient's plan pays" in words and "care around a surgery" not in words and "visit note of" not in words, words


def test_a_plan_under_contract_may_forbid_the_bill(w):
    """CO-96 from a commercial plan that comes second: what the practice's contract with it says decides, so nobody bills the patient by itself."""
    told(w, DEDUCTIBLE, REFUSALS["CO-96 N130"], second=SEC)
    f = refusal(w)
    assert f["state_rule"] != "bill_patient_denial" and "whether the patient's plan pays the deductible" in said(w), (f["state_rule"], said(w))


def test_one_that_files_it_under_no_contract_leaves_it_to_the_patient(w):
    told(w, DEDUCTIBLE, REFUSALS["PI-204"], second=SEC)
    assert state(w)[:2] == ("work_now", "bill_patient_denial"), (state(w), said(w))


def test_an_answer_that_asks_for_medicares_own_is_answered_with_it(w):
    told(w, DEDUCTIBLE, ("CO", "96", ("MA04",)))
    f = refusal(w)
    assert f["state_rule"] != "bill_patient_denial" and "remittance" in said(w), (f["state_rule"], said(w))


@pytest.mark.parametrize("remarks", [("N781",), ("N782",)])
def test_a_qualified_medicare_beneficiary_is_never_billed(w, remarks):
    told(w, DEDUCTIBLE, REFUSALS["CO-96 N130"], first_remarks=remarks)
    f = refusal(w)
    words = said(w)
    assert f["state_rule"] != "bill_patient_denial" and flags.BILL not in flags.keys_of(f), (f["state_rule"], words)
    assert "nobody may bill this patient" in words and "bill them" not in words, words


def test_the_weekly_check_agrees(w):
    told(w, DEDUCTIBLE, REFUSALS["PI-204"], rows=[patient_paid(8, 9000, posted=D(2026, 7, 1), on_link=True)])
    got = {k: v for k, v in w.audit(TODAY).items() if k in ("gap", "missed") and v}
    assert not got, got


# ------------------------------------------------------------------------------------------- the paper a supplement goes by
ANSWER = "MEDICARE TEST REGION's remittance of May 20, 2026"


def letter(w):
    """The letter the app writes for the item, from the facts its page reads."""
    from remitwatch import answer_letters, appeals, states
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        f = dict(refusal(w))
        f["evidence"] = states._ev(f)
        d = {"finding": f, "remit": {}, "claim": {}, "lines": []}
        d.update(answer_letters.facts(w.conn, f, TODAY))
        text = appeals.build_packet(d)["letter"]
    finally:
        w.conn.row_factory = was
    return text[text.index("Re: "):]


@pytest.mark.parametrize("why", [("OA", "250", ("N705",)), ("CO", "250", ()), ("CO", "252", ("N706",)), ("CO", "226", ())],
                         ids=["the wrong paper", "the wrong paper, no remark", "a paper nobody names", "an answer it never got"])
def test_a_supplement_that_lacks_a_paper_gets_medicares_answer(w, why):
    """1 Jan 2027: Medicare had corrected its answer and sent it on; the supplement said it had got the wrong paper. The page asked for the visit's note, which a
    supplement never reads: it pays by what Medicare allowed and left."""
    told(w, COINSURANCE, why)
    got, words = page(w, refusal(w)), said(w)
    assert got["action"].startswith(f"Send AARP Medicare Supplement (UHC) {ANSWER}"), got["action"]
    assert "only if its letter asks for it" in words, words
    if why[1] == "250":
        assert "it got the wrong paper" in got["action"] and "until the right one comes" in got["action"], got["action"]
    assert got["needs"] == [f"{ANSWER} (its EOB: what it allowed, paid and left)"], got["needs"]
    text = letter(w)
    assert "MEDICARE TEST REGION answered this claim first, on May 20, 2026: it paid $72.00 and left $18.00. Its remittance is attached." in text, text
    assert "It did not say which paper it needs" in text and "It asked for" not in text and "visit note" not in text.lower(), text
    assert "pay the $18.00 that MEDICARE TEST REGION left." in text and "allowed amount" not in text, text


@pytest.mark.parametrize("why,second", [(("CO", "252", ("M127",)), AARP), (("OA", "250", ("N705",)), "CIGNA TEST PLAN")], ids=["it names the record", "no supplement"])
def test_a_plan_that_wants_the_record_still_gets_it(w, why, second):
    told(w, COINSURANCE, why, second=second)
    words = said(w)
    assert "the visit note" in words and "only if its letter asks for it" not in words, words
    assert ANSWER.split(" of ")[0] in words, words             # (a second payer needs that with whatever goes)
    assert ("the complete papers and pays nothing until they come" in words) == (why[1] == "250"), words
    assert "visit note" in letter(w), letter(w)
