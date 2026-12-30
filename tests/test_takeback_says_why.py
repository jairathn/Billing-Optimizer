"""29 Dec 2026: the 21 open takebacks ($1,266.66) read one by one against their claims. Five pages said "match it to the payer's letter" where the
payer's own remittance gives the reason (the patient was not eligible that day), one where it refused the service as a duplicate of the very payment it
took back, one said the first payer's answer was not on file though the same insurer had given it, one asked to post a takeback EMA already shows, and
one asked for money the practice's own corrected claim had taken off. Invented data only."""
from __future__ import annotations

from datetime import date

import pytest

from remitwatch import story
from remitwatch import states as S
from remitwatch.ema_ledger import Ledger
from tests import ema_fixtures as F, test_ema_wiring as EW, test_states as TS
from tests.review3.r3helpers import clm, sv, visit_paid
from tests.test_837_sends import clm837, send
from tests.test_features import clean_visits
from tests.test_fx_ledger import World

PCN, OTHER, TODAY = "CB0000410C017", "CB0000411C017", "2026-07-01"
DOS, PAID, BACK = "20260401", "20260415", "20260610"
CUT = "CAS*CO*45*106.05~"
CHECK = "TRACE%09d"                 # the n-th remittance's check number, which ties EMA's posting to it


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    got = World(tmp_path, request.param)
    got.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    yield got
    got.store.close()


def _reversed(*remarks: str, cas: str = "CAS*CO*45*-106.05~", paid: str = "117.60") -> str:
    """The payer's reversal of its payment of the visit, with the remarks it gives."""
    return clm(PCN, "22", "-223.65", f"-{paid}", sv("99214", "-223.65", f"-{paid}", -1, cas, DOS) + "".join(f"LQ*HE*{r}~" for r in remarks), payer_ctl="PC1", dos=DOS)


def _taken(w) -> dict:
    (f,) = w.rows("signal='TAKEBACK' AND COALESCE(stale, 0) = 0")
    return f


def _page(w, f, ledger=None) -> dict:
    return story.explain(w.store.conn, f["finding_id"], ledger=ledger, today=TODAY)["next_step"]


def _all(nxt: dict) -> str:
    return " ".join([nxt["action"], *nxt["steps"]])


# ------------------------------------------------------------------------------------------------ the reason on the payer's own remittance
def test_a_takeback_for_a_patient_not_eligible_says_so_and_asks_for_the_right_plan(w):
    w.remit([visit_paid(PCN, dos=DOS)], PAID)
    w.remit([_reversed("N30")], BACK)
    w.run("r1", today=TODAY)
    f = _taken(w)
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "fees", 11760), f["state_basis"]
    assert "the patient was not eligible that day (N30)" in f["state_basis"] and len(f["state_basis"]) <= 300, f["state_basis"]
    assert "the patient was not eligible that day (N30)" in f["title"] and "find out why" not in f["title"], f["title"]
    nxt = _page(w, f)
    who = S.payer_words(f)
    assert nxt["action"].startswith(f"Check the patient's coverage on Apr 1, 2026: {who} took back the $117.60 it had paid for 99214 because the patient was not "
                                    "eligible that day (N30)."), nxt["action"]
    assert f"If another plan covered the day, send it the claim now; if none did, bill the patient; if {who} did cover it, dispute the takeback by" in nxt["action"], nxt["action"]
    assert "overpayment letter" not in nxt["action"], nxt["action"]
    assert "every insurance card" in _all(nxt), nxt["steps"]
    if w.store.compact is False:
        assert f["page_step"].startswith("Check the patient's coverage on Apr 1, 2026:"), f["page_step"]


@pytest.mark.parametrize("remarks", [(), ("N381",), ("MA18", "N381")], ids=["none", "an alert", "two alerts"])
def test_a_takeback_with_no_reason_still_says_to_find_out_why(w, remarks):
    w.remit([visit_paid(PCN, dos=DOS)], PAID)
    w.remit([_reversed(*remarks)], BACK)
    w.run("r1", today=TODAY)
    f = _taken(w)
    assert f["state_basis"].endswith("find out why, then dispute or bill the right payer"), f["state_basis"]
    nxt = _page(w, f)
    assert nxt["action"].startswith("Match the takeback to the payer's overpayment letter"), nxt["action"]
    assert "gives the reason" not in _all(nxt), nxt


def test_any_other_reason_on_the_remittance_is_passed_on(w):
    w.remit([visit_paid(PCN, dos=DOS)], PAID)
    w.remit([_reversed("N362", "N381", cas="CAS*CO*45*-6.05~CAS*CO*186*-100.00~")], BACK)
    w.run("r1", today=TODAY)
    f = _taken(w)
    said = "(CO-186 with N362)"
    assert said in f["state_basis"], f["state_basis"]
    nxt = _page(w, f)
    assert f"Its remittance gives the reason {said}: " in nxt["action"] and "exceeds our acceptable maximum" in nxt["action"], nxt["action"]
    assert "N381" not in _all(nxt), nxt


def _run_again(w, code: str, charge: str, paid: str, day: str = BACK, status: str = "1") -> None:
    """The payer ran the claim again: it took its payment back and refused the service as a duplicate, by default on the same remittance."""
    cut = f"CAS*CO*45*{float(charge) - float(paid):.2f}~"
    w.remit([clm(PCN, "1", charge, paid, sv(code, charge, paid, 1, cut, DOS, allowed=paid), payer_ctl="PC1", dos=DOS)], PAID)
    back = clm(PCN, "22", f"-{charge}", f"-{paid}", sv(code, f"-{charge}", f"-{paid}", -1, cut.replace("*45*", "*45*-"), DOS), payer_ctl="PC1", dos=DOS)
    again = clm(PCN, status, charge, "0.00", sv(code, charge, "0.00", 1, f"CAS*OA*18*{charge}~", DOS), payer_ctl="PC2", dos=DOS)
    w.remit([back, again] if day == BACK else [back], BACK)
    if day != BACK:
        w.remit([again], day)


def test_a_drug_refused_as_a_duplicate_of_the_payment_taken_back_is_asked_for_again(w):
    """Where the refusal has no item of its own (a drug with no price on file), the takeback's page is all a biller sees."""
    _run_again(w, "J3490", "96.00", "72.15")
    w.run("r1", today=TODAY)
    f = _taken(w)
    assert f["title"].endswith(" and refused as a duplicate of that payment"), f["title"]
    w.store.conn.execute("DELETE FROM findings WHERE signal = 'DENIED_DUPLICATE_UNPAID'")
    w.store.conn.execute("UPDATE findings SET work_state = NULL, state_rule = NULL, state_basis = NULL")
    w.store.conn.commit()
    st = S.state_of(w.store.conn, _taken(w), today=TODAY)
    assert (st["work_state"], st["rule"]) == ("work_now", "fees") and "refused it as a duplicate of the payment it took back" in st["state_basis"], st["state_basis"]
    nxt = _page(w, f)
    assert nxt["action"].startswith(f"Ask {S.payer_words(f)} to pay J3490 again: on Jun 10, 2026 it took back its $72.15 and refused the service as a duplicate of "
                                    "that same payment"), nxt["action"]


@pytest.mark.parametrize("day, status, then", [(BACK, "1", ""), ("20260620", "1", " on Jun 20, 2026"), (BACK, "4", "")],
                         ids=["the same day", "a later day", "the whole claim"])
def test_the_refusal_of_a_visit_whose_payment_was_taken_back_says_the_same(w, day, status, then):
    """The refusal has an item of its own, and the takeback waits under it. Its page said to find the payment the refusal points to."""
    _run_again(w, "99214", "223.65", "117.60", day, status)
    w.run("r1", today=TODAY)
    f = next(r for r in w.rows("work_state = 'work_now' AND COALESCE(stale, 0) = 0"))
    assert f["signal"] in ("DENIED_DUPLICATE_UNPAID", "CLAIM_DENIED_UNPAID") and f["carc"] == "18", f["signal"]
    nxt = _page(w, f)
    assert nxt["action"].startswith(f"Ask {S.payer_words(f)} to pay 99214 again: on Jun 10, 2026 it took back its $117.60 and{then} refused the service as a duplicate "
                                    "of that same payment, so nothing it paid for it stands."), nxt["action"]


def test_a_duplicate_refused_while_the_payment_stood_is_no_copy_of_a_takeback(w):
    """The refusal came first and was right then: the payment it repeats stood. The takeback came later, for a reason not given."""
    w.remit([visit_paid(PCN, dos=DOS)], PAID)
    w.remit([clm(PCN, "1", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, "CAS*OA*18*223.65~", DOS), payer_ctl="PC2", dos=DOS)], "20260501")
    w.remit([_reversed()], BACK)
    w.run("r1", today=TODAY)
    for f in w.rows("work_state = 'work_now' AND COALESCE(stale, 0) = 0"):
        assert not _page(w, f)["action"].startswith("Ask Anthem / BCBS to pay 99214 again"), (f["signal"], _page(w, f)["action"])


@pytest.mark.parametrize("beside", [True, False], ids=["another service paid again", "alone"])
def test_a_visit_answered_again_with_no_charge_and_no_reason_was_taken_back(w, beside):
    """The payer turned its answer round and answered the claim again: the visit now with a $0.00 charge, no payment and no reason. That line read
    as a new answer to work, no rule listed it, and the $117.60 was on no list (read on 30 Dec 2026 beside the audit that named it)."""
    lesion = lambda sign, n: sv("17110", f"{sign}177.56", f"{sign}60.00", n, f"CAS*CO*45*{sign}117.56~", DOS, allowed=f"{sign}60.00") if beside else ""     # noqa: E731
    w.remit(clean_visits(200, 25, "17110", "177.56", "60.00"), "20260302")
    visit = lambda sign, n: sv("99214", f"{sign}223.65", f"{sign}117.60", n, f"CAS*CO*45*{sign}106.05~", DOS, allowed=f"{sign}117.60")                     # noqa: E731
    w.remit([clm(PCN, "1", "401.21" if beside else "223.65", "177.60" if beside else "117.60", visit("", 1) + lesion("", 1), payer_ctl="PC1", dos=DOS)], PAID)
    w.remit([clm(PCN, "22", "-401.21" if beside else "-223.65", "-177.60" if beside else "-117.60", visit("-", -1) + lesion("-", -1), payer_ctl="PC1", dos=DOS),
             clm(PCN, "1", "177.56" if beside else "0.00", "60.00" if beside else "0.00", sv("99214", "0.00", "0.00", 0, "", DOS) + lesion("", 1), payer_ctl="PC2", dos=DOS)], BACK)
    w.run("r1", today=TODAY)
    (f,) = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["patient_control_number"] == PCN]
    assert (f["signal"], f["procedure_code"], f["work_state"], f["shortfall_cents"]) == ("TAKEBACK", "99214", "work_now", 11760), f
    assert _page(w, f)["action"].startswith("Match the takeback to the payer's overpayment letter"), _page(w, f)["action"]


# ------------------------------------------------------------------------------------------------ the first payer's answer by the same insurer
def test_the_first_answer_of_an_insurer_that_is_both_payers_is_found(w):
    """A patient with two plans of one insurer: it answered as first payer (the whole price on the deductible), then paid $71.25 as second payer and took
    that back. The first answer is on file, under the same name."""
    w.remit([clm(PCN, "1", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, CUT + "CAS*PR*1*117.60~", DOS, allowed="117.60"), payer_ctl="PC1", dos=DOS)], PAID)
    w.remit([clm(PCN, "2", "223.65", "71.25", sv("99214", "223.65", "71.25", 1, "CAS*OA*23*106.05~CAS*PR*3*46.35~", DOS), payer_ctl="PC2", dos=DOS)], "20260422")
    w.remit([clm(PCN, "22", "-223.65", "-71.25", sv("99214", "-223.65", "-71.25", -1, "CAS*OA*23*-106.05~CAS*PR*3*-46.35~", DOS), payer_ctl="PC2", dos=DOS)], BACK)
    w.run("r1", today=TODAY)
    f = _taken(w)
    assert "not on file" not in f["state_basis"] and (f["work_state"], f["state_rule"]) == ("work_now", "bill_patient"), f["state_basis"]
    assert _page(w, f)["action"].startswith("Ask "), _page(w, f)["action"]


def test_a_second_plans_share_refused_as_a_duplicate_of_itself_is_asked_for_before_the_patient(w):
    """The patient's second plan with the same insurer took its share back and refused it as a duplicate of that very payment: its own slip, so it is
    asked first, not the patient."""
    w.remit([clm(PCN, "1", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, CUT + "CAS*PR*1*117.60~", DOS, allowed="117.60"), payer_ctl="PC1", dos=DOS)], PAID)
    w.remit([clm(PCN, "2", "223.65", "71.25", sv("99214", "223.65", "71.25", 1, "CAS*OA*23*106.05~CAS*PR*3*46.35~", DOS), payer_ctl="PC2", dos=DOS)], "20260422")
    back = clm(PCN, "22", "-223.65", "-71.25", sv("99214", "-223.65", "-71.25", -1, "CAS*OA*23*-106.05~CAS*PR*3*-46.35~", DOS), payer_ctl="PC2", dos=DOS)
    w.remit([clm(PCN, "2", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, "CAS*OA*18*223.65~", DOS), payer_ctl="PC3", dos=DOS), back], BACK)
    w.run("r1", today=TODAY)
    f = _taken(w)
    assert f["state_rule"] in ("fees", "listed_under") and not S._ev(f).get("taken_part"), f["state_basis"]
    nxt = _page(w, f if f["work_state"] == "work_now" else next(r for r in w.rows("work_state = 'work_now' AND COALESCE(stale, 0) = 0")))
    name = S.payer_words(f)
    assert nxt["action"] == f"Ask {name} which claim its duplicate refusal points to, and to restore the $71.25 it paid on Apr 22, 2026 and took back."
    assert f"The first {name} plan may have forwarded the claim itself too: " in nxt["steps"][1]
    assert nxt["steps"][2].startswith(f"That one never paid: ask {name} to put its payment back ($71.25), or to pay the copy it kept."), nxt["steps"]


# ------------------------------------------------------------------------------------------------ EMA's side
def _ema(w, tmp_path, *more) -> Ledger:
    lg = Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    svc, link = date(2026, 4, 1), F.link_no(41)
    rows = [TS.charge(link, cpt="99214", amount=223.65, svc=svc, posted=date(2026, 4, 3), claim_id=PCN),
            TS.pay(link, CHECK % 2, 117.60, cpt="99214", svc=svc, posted=date(2026, 4, 17), claim_id=PCN), *more,
            TS.charge(F.link_no(99), cpt="99212", patient=3, svc=date(2026, 6, 20), posted=date(2026, 6, 29))]
    TS.load(w.store, lg, tmp_path, rows)
    return lg


@pytest.mark.parametrize("posted", [True, False], ids=["posted", "not posted"])
def test_a_takeback_ema_already_shows_is_not_posted_again(w, tmp_path, posted):
    w.remit([visit_paid(PCN, dos=DOS)], PAID)
    w.remit([_reversed()], BACK)
    back = [TS.pay(F.link_no(41), CHECK % 3, -117.60, cpt="99214", svc=date(2026, 4, 1), posted=date(2026, 6, 12), claim_id=PCN)] if posted else []
    lg = _ema(w, tmp_path, *back)
    w.run("r1", today=TODAY)
    f = _taken(w)
    nxt = _page(w, f, lg)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "fees"), f["state_basis"]
    assert ("either way post it in EMA" in nxt["action"]) != posted, nxt["action"]
    assert ("EMA already shows the takeback (posted Jun 12, 2026)" in _all(nxt)) == posted, nxt
    lg.close()


@pytest.mark.parametrize("case", ["left off", "still charged", "still on the claim", "an original claim", "charged again"])
def test_a_service_the_practices_corrected_claim_left_off_is_owed_nothing(w, tmp_path, case):
    """The practice sent a corrected claim without the visit and took its charge off in EMA. The payer then took back what it had paid on the first claim."""
    first = clm837(PCN, [("99214", "223.65", DOS), ("17110", "210.00", DOS)])
    codes = [("99214", "223.65", DOS), ("17110", "210.00", DOS)] if case == "still on the claim" else [("17110", "210.00", DOS)]
    w.remit([visit_paid(PCN, dos=DOS)], PAID)
    send(w.store, tmp_path, [first], "20260403")
    send(w.store, tmp_path, [clm837(PCN, codes, freq="1" if case == "an original claim" else "7")], "20260420")
    w.remit([_reversed()], BACK)
    svc, link = date(2026, 4, 1), F.link_no(41)
    off = [] if case == "still charged" else [
        TS.charge(link, cpt="99214", amount=-223.65, svc=svc, posted=date(2026, 4, 20), claim_id=PCN, units=-1),
        TS.adj(link, "45", -117.60, cpt="99214", svc=svc, posted=date(2026, 4, 20), contractual=True, claim_id=PCN)]
    if case == "charged again":
        off.append(TS.charge(F.link_no(42), cpt="99214", amount=223.65, svc=svc, posted=date(2026, 4, 22), claim_id=PCN))
    lg = _ema(w, tmp_path, *off)
    w.run("r1", today=TODAY)
    f = _taken(w)
    if case == "left off":
        assert (f["work_state"], f["state_rule"]) == ("done", "service_left_off"), f["state_basis"]
        assert "The practice's corrected claim of Apr 20, 2026 left 99214 off" in f["state_basis"] and "nothing is owed" in f["state_basis"], f["state_basis"]
        st = S.state_of(w.store.conn, f, today=TODAY)
        assert [(p["source"], p["kind"]) for p in st["evidence"]] == [("837", "resend"), ("production", "reversal")], st
    elif case == "charged again":
        # the practice moved the visit to another claim: its money is followed there
        assert (f["work_state"], f["state_rule"]) == ("done", "service_left_off") and "billed again" in f["state_basis"], f["state_basis"]
        assert "nothing is owed" not in f["state_basis"], f["state_basis"]
    else:
        assert f["work_state"] != "done", (case, f["state_rule"], f["state_basis"])
    lg.close()
