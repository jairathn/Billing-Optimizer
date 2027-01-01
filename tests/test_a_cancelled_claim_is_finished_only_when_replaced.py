"""A claim the practice cancelled is finished only when something took its place (the read of 31 Dec 2026).

Nine pathology services had been billed whole and paid; the practice billed each again in its two parts, the reading (26) and the lab's work (TC),
and cancelled the whole claim. The insurer refused both parts, for it had paid the whole service; then it took that payment back, by an entry of a
later check that names the claim, with no reversal. Nobody had paid the service any more, and RemitWatch said of each part "answered as the whole
service", or, where the practice had cancelled the parts as well, "voided by the practice": nothing was on any list. Now a payment an insurer took
back by such an entry answers nothing, and a cancelled claim is finished only where ModMed charges the service no more, or another claim for it was
paid or is still followed.

Every name, claim, amount and date is invented. Both store kinds: the server's file and the compact in-memory image."""
from __future__ import annotations

import os
import sqlite3
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import every_dollar, story  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.states import day  # noqa: E402
from tests import ema_fixtures as F, test_ema_wiring as W  # noqa: E402
from tests.test_a_service_billed_again_in_its_two_parts import (LAB, PLAN835, READING, WHOLE, answer, books, charge, claim, off, on, post,  # noqa: E402,F401
                                                                states)
from tests.limits import confirm_filing  # noqa: E402
from tests.test_payer_windows_review import ema_env  # noqa: E402,F401

PAID = 97.00
PARTS = {READING: "26", LAB: "TC"}


def took_back(st, n: int, cid: str, cents: float, *, code: str = "WO", trace: int = 0) -> None:
    """The insurer keeps the payment of this claim back from a later check, by an entry that names the claim."""
    last, first = F.x12_name(2)
    tk = W.remit(st, trace=F.check_no(trace or n), paid_on=on(n), payer=PLAN835, claims=[{"pcn": F.claim_id(80), "last": last, "first": first, "lines": [
        (on(n - 20), "99213", 240.0, 180.0, [("CO", "45", 60.0)], {"allowed_cents": 18000})]}])
    st.conn.execute("""INSERT INTO plb (transaction_key, file_sha256, provider_id, fiscal_period_date, reason_code, reference, amount_cents, payer_name, payment_date,
                       trace_number) VALUES (?, 'f', '1777777772', '20261231', ?, ?, ?, ?, ?, ?)""",
                    (tk, code, cid, round(cents * 100), PLAN835, on(n).isoformat(), F.check_no(trace or n)))
    st.conn.commit()


def void_answered(st, n: int, cid: str, amount: float, part: str = "", trace: int = 0, marked: bool = True) -> None:
    """The insurer's answer to the practice's own void of the claim: nothing paid, the whole charge cancelled. It says so (CLP09 8), or repeats no
    frequency (`marked` False). Either way it received "a claim" the day after the void went out."""
    answer(st, n, cid, 0, [("CO", "115", amount)], part=part, trace=trace)
    st.conn.execute("UPDATE claims SET claim_frequency_code = ?, received_date = ? WHERE patient_control_number = ? AND payment_date = ?",
                    ("8" if marked else None, on(n - 1).isoformat(), cid, on(n).isoformat()))
    st.conn.commit()


def told(*, back: bool = True, parts_cancelled: bool = False, whole_cancelled: bool = True, reason: str = "234", marked: bool = True):
    """What the insurer's remittances say: the whole service paid, its two parts refused, the cancelled claim's own answer, the payment kept back."""
    def go(st) -> None:
        answer(st, 14, WHOLE, PAID, [("CO", "45", 93.00)], allowed=PAID)
        for cid, part in PARTS.items():
            answer(st, 45, cid, 0, [("CO", reason, {READING: 59.00, LAB: 54.00}[cid])], part=part, trace=45 if cid == READING else 46)
        if whole_cancelled:
            void_answered(st, 43, WHOLE, 190.00, marked=marked)
        if parts_cancelled:
            for cid, part in PARTS.items():
                void_answered(st, 102, cid, {READING: 59.00, LAB: 54.00}[cid], part, trace=102 if cid == READING else 103, marked=marked)
        if back:
            took_back(st, 65, WHOLE, PAID)
    return go


def sent(*, parts_cancelled: bool = False, whole_cancelled: bool = True, again: dict | None = None) -> dict:
    """What the practice's claim files hold: the whole service, its two parts, and each cancelled claim's own void (frequency 8)."""
    out = {4: [claim(WHOLE)], 34: [claim(READING, "26"), claim(LAB, "TC")]}
    if whole_cancelled:
        out[42] = [claim(WHOLE, freq="8")]
    if parts_cancelled:
        out[100] = [claim(READING, "26", freq="8"), claim(LAB, "TC", freq="8")]
    return {**out, **(again or {})}


def modmed(*, back: bool = True, parts: str = "Denied", whole: str = "void") -> list[dict]:
    """ModMed's side: the whole service's charge taken off its account, the two parts refused and open (or taken off as well)."""
    rows = [charge(WHOLE, 4, "Inactive/Voided" if whole == "void" else "Resolved/Paid"),
            post(WHOLE, 15, 14, PAID, "Inactive/Voided" if whole == "void" else "Resolved/Paid", allowed=PAID),
            off(WHOLE, 15, "CO-45", 93.00, "Inactive/Voided" if whole == "void" else "Resolved/Paid")]
    if back:
        rows += [post(WHOLE, 66, 65, -PAID, "Inactive/Voided" if whole == "void" else "Resolved/Paid", allowed=0)]
    if whole == "void":
        rows += [W.charge(W_LINK(WHOLE), cpt="88305", amount=-190.00, patient=1, svc=on(0), posted=on(41), payer=F.PAYERS["bcbs"], primary=F.PAYERS["bcbs"],
                          secondary="None", status="Inactive/Voided"),
                 off(WHOLE, 41, "CO-45", -93.00, "Inactive/Voided")]
    for cid, check in ((READING, 45), (LAB, 46)):
        rows += [charge(cid, 33, parts), post(cid, 47, check, 0, parts)]
        if parts == "Inactive/Voided":
            rows += [W.charge(W_LINK(cid), cpt="88305", amount=-{READING: 59.00, LAB: 54.00}[cid], patient=1, svc=on(0), posted=on(99), payer=F.PAYERS["bcbs"],
                              primary=F.PAYERS["bcbs"], secondary="None", status=parts)]
    return [*rows, W.charge(F.link_no(98), cpt="99212", patient=3, svc=on(150), posted=on(151), payer=F.PAYERS["bcbs"], status="Payment Pending")]


def W_LINK(cid: str) -> int:
    from tests.test_a_service_billed_again_in_its_two_parts import LINK
    return LINK[cid]


def asks(got: dict) -> dict:
    """The claims of the service that ask the billers for work now (money an insurer paid too much is no money owed)."""
    asked = {c: [f["signal"] for f in v if f["work_state"] == "work_now" and f["category"] != "refund"] for c, v in got.items()}
    return {c: v for c, v in asked.items() if v}


def page(books, f: dict) -> dict:
    """The item's own page: its verdict, its step and the day of it."""
    c = books.store.conn
    was, c.row_factory = c.row_factory, sqlite3.Row
    try:
        told = story.explain(c, f["finding_id"], today=on(154).isoformat())
    finally:
        c.row_factory = was
    return {"verdict": told["verdict"]["sentence"], **{k: told["next_step"].get(k) for k in ("action", "steps", "deadline", "route", "appeal_ok", "appeal_block", "asks", "buttons")}}


def no_appeal_of_it(told_: dict) -> None:
    """The service goes out again as a new claim: no letter is offered for it, no card says where to dispute it, and no batch of appeals takes it."""
    assert told_["route"] == "corrected" and not told_["appeal_ok"] and told_["appeal_block"] and not told_["asks"], told_
    assert "build_packet" not in told_["buttons"] and "mark_sent" in told_["buttons"] and "let_go" in told_["buttons"]


def checks(books, without_items: bool = False) -> dict[str, list]:
    """What the site's two own checks say of the three claims: the weekly check's lines by list, and the every-dollar pass's gaps."""
    c = books.store.conn
    if without_items:
        c.execute("DELETE FROM findings")
        c.commit()
    mine, today = {x[:9] for x in (WHOLE, READING, LAB)}, on(154).isoformat()
    sc.self_audit(c, today=today, force=True)
    got = {lst: sorted((x["key"][:9], x["category"]) for x in sc.audit_lists(c, lst, limit=1000) if x["key"][:9] in mine) for lst in ("listed", "gap", "held")}
    got["dollars"] = sorted({g["bill"] for g in every_dollar.account(c, today)["gap_lines"] if g["bill"] in mine and g["part"] in ("refused", "taken_back")})
    return got


STANDS = ["the_parts_stand", "the_parts_cancelled_too"]
YEAR = 365


@pytest.mark.parametrize("parts_cancelled", [False, True], ids=STANDS)
def test_parts_refused_while_the_whole_was_paid_are_owed_once_the_payment_went_back(books, parts_cancelled):       # noqa: F811
    got = books(remits=told(parts_cancelled=parts_cancelled), sends=sent(parts_cancelled=parts_cancelled), rows=modmed())
    assert set(asks(got)) == {READING, LAB}, states(got)
    assert [f["charge_cents"] for c in (READING, LAB) for f in got[c] if f["work_state"] == "work_now"] == [5900, 5400]
    assert states(books.again()) == states(got), "a second run, with nothing new to read"
    # the site's own checks read the same by rules of their own: listed while their rows are there, and a gap with a name once they are not
    both = sorted(x[:9] for x in (READING, LAB))
    now = checks(books)
    assert sorted({b for b, _c in now["listed"]}) == both and not now["gap"] and not now["dollars"], now
    gone = checks(books, without_items=True)
    assert sorted({b for b, _c in gone["gap"]}) == both and gone["dollars"] == both, gone


@pytest.mark.parametrize("parts_cancelled", [False, True], ids=STANDS)
def test_while_the_whole_services_payment_stands_its_parts_ask_for_nothing(books, parts_cancelled):       # noqa: F811
    """(So with a UnitedHealthcare plan that paid the whole claim and refused the two that replaced it: nothing is owed until it takes that payment back.)"""
    got = books(remits=told(back=False, parts_cancelled=parts_cancelled), sends=sent(parts_cancelled=parts_cancelled), rows=modmed(back=False))
    assert not asks(got), states(got)


def test_the_whole_claim_cancelled_in_modmed_alone(books):       # noqa: F811
    """No cancellation of the whole claim is in the claim files: ModMed alone shows its charge taken off. It takes the parts' place no more than one
    cancelled in both."""
    got = books(remits=told(parts_cancelled=True, whole_cancelled=False), sends=sent(parts_cancelled=True, whole_cancelled=False), rows=modmed())
    assert set(asks(got)) == {READING, LAB}, states(got)


@pytest.mark.parametrize("limit", [None, YEAR], ids=["its_usual_limit_is_over", "it_takes_a_claim_for_a_year"])
def test_the_page_of_a_part_whose_whole_service_was_taken_back(books, monkeypatch, limit):       # noqa: F811
    """Not "a specimen of its own": the payment it was counted in is gone. It goes again while the insurer takes a claim, else the insurer is asked."""
    if limit:
        confirm_filing(monkeypatch, "Anthem / BCBS", days=limit)
    got = books(remits=told(), sends=sent(), rows=modmed())
    told_ = page(books, got[READING][0])
    assert "pathology report first" not in told_["action"] and "specimen" not in " ".join([told_["action"], *told_["steps"]])
    if limit:
        by = (on(0) + timedelta(days=limit)).isoformat()
        assert told_["action"].startswith(f"Send 88305-26 again as a new claim by {day(by)}:") and told_["deadline"] == by, told_
        assert "because it had paid 88305 billed whole on another claim, and took that payment back on" in told_["action"]
        assert told_["verdict"].endswith(f"A new claim can go until {day(by)}."), told_["verdict"]
        no_appeal_of_it(told_)
    else:
        assert told_["action"].startswith("Ask Anthem / BCBS to work 88305-26 again by"), told_
        assert "took that claim's payment back on" in told_["action"] and told_["route"] == "appeal" and told_["appeal_ok"]


@pytest.mark.parametrize("marked", [True, False], ids=["the_answer_names_the_void", "the_answer_repeats_no_frequency"])
def test_the_page_of_a_cancelled_part(books, marked):       # noqa: F811
    """The insurer's answer to the practice's own void is no answer to a claim sent again."""
    got = books(remits=told(parts_cancelled=True, marked=marked), sends=sent(parts_cancelled=True), rows=modmed())
    f = got[LAB][0]
    assert f["state_rule"] == "open", states(got)
    told_, steps = page(books, f), " ".join(page(books, f)["steps"])
    cancelled_on = f"you cancelled this claim on {day(on(100).isoformat())}, and nothing was billed in its place"
    assert told_["verdict"].startswith(f"Unpaid: {cancelled_on}"), told_["verdict"]
    assert told_["action"].startswith("Bill 88305-TC again as a new claim by") and cancelled_on in told_["action"]
    assert "paid 88305 billed whole on another claim, and took that payment back on" in told_["action"]
    assert "press Let it go and say why" in steps and "neither corrected nor appealed" in steps and "answered again" not in steps and "appeal until" not in told_["verdict"]
    # the row says the same, and closes by the limit for a new claim, never by the appeal of an answer to a claim that is withdrawn
    assert f["page_step"].startswith("Bill 88305-TC again as a new claim by") and f["title"] == "88305: you cancelled this claim, and nothing was billed in its place"
    assert f["closes_on"] == told_["deadline"] and f["state_basis"].startswith(f"Not paid: {cancelled_on}")
    no_appeal_of_it(told_)


def test_a_cancelled_part_modmed_wrote_off_is_no_pattern_for_the_owner(books):       # noqa: F811
    """ModMed's posting rule wrote the two parts off with the insurer's answer to the cancellation. That answer says nothing about the service, so it is no
    write-off to accept for every claim of its kind: accepted, it would take the parts an insurer truly refused off the list with them."""
    rows = [*modmed(parts="Resolved/Other")[:-1]]
    for cid, check, amount in ((READING, 102, 59.00), (LAB, 103, 54.00)):
        rows += [post(cid, 104, check, 0, "Resolved/Other"),
                 W.adj(W_LINK(cid), "CO-115", amount, cpt="88305", posted=on(104), contractual=False, payer=F.PAYERS["bcbs"], primary=F.PAYERS["bcbs"],
                       secondary="None", patient=1, svc=on(0), status="Resolved/Other", check=F.check_no(check))]
    rows.append(modmed()[-1])
    got = books(remits=told(parts_cancelled=True), sends=sent(parts_cancelled=True), rows=rows)
    assert set(asks(got)) == {READING, LAB}, states(got)
    told_ = page(books, got[LAB][0])
    assert told_["action"].startswith("Bill 88305-TC again as a new claim by"), told_
    assert "accept_pattern" not in told_["buttons"] and "let_go" in told_["buttons"] and "as policy" not in " ".join(told_["steps"]), told_
    assert "reverse EMA's write-off of $54.00 (CO-115)" in " ".join(told_["steps"]), told_["steps"]


# ------------------------------------------------------------------------------------------------- what makes a cancelled claim finished
def whole_again(n: int, freq: str = "") -> dict:
    """A claim for the whole service under a bill of its own, sent on day n."""
    return {n: [claim(NEW, **({"freq": freq} if freq else {}))]}


NEW = F.claim_id(44)


@pytest.mark.parametrize("how", ["billed_whole_again", "billed_to_another_insurer", "the_same_claim_to_another_insurer", "charged_again_in_modmed",
                                 "charge_taken_off", "no_report_of_the_claim", "report_too_old", "person_not_in_the_claim_files"])
def test_what_finishes_a_cancelled_claim(books, how):       # noqa: F811
    """Another claim took its place, or ModMed charges the service no more, or nobody can tell: then the cancellation is the practice's own word."""
    from tests.test_a_service_billed_again_in_its_two_parts import CHARGE, LINK
    CHARGE.setdefault(NEW, 190.00), LINK.setdefault(NEW, F.link_no(44))
    sends, rows, when = sent(parts_cancelled=True), modmed(), 154
    if how.startswith("billed_"):
        new = whole_again(110)
        if how == "billed_to_another_insurer":              # (the first one was the wrong one: whoever pays first now has the claim)
            new = {110: [new[110][0].replace("NM1*PR*2*BLUE CROSS TEST*****PI*00227", "NM1*PR*2*CIGNA TEST PLAN*****PI*62308")]}
            assert "CIGNA TEST PLAN" in new[110][0]
        sends = sent(parts_cancelled=True, again=new)
        rows = [charge(NEW, 109, "Payment Pending"), *rows]
    elif how == "the_same_claim_to_another_insurer":        # (under the numbers the two parts had)
        sends = sent(parts_cancelled=True, again={110: [claim(READING, "26").replace("BLUE CROSS TEST*****PI*00227", "CIGNA TEST PLAN*****PI*62308"),
                                                        claim(LAB, "TC").replace("BLUE CROSS TEST*****PI*00227", "CIGNA TEST PLAN*****PI*62308")]})
        assert all("CIGNA TEST PLAN" in x for x in sends[110])
    elif how == "charged_again_in_modmed":      # (on another visit number, whose claim no file holds yet)
        rows = [charge(NEW, 109, "Ready for Posting"), *rows]
    elif how == "charge_taken_off":
        rows = modmed(parts="Inactive/Voided")
    elif how == "no_report_of_the_claim":
        rows = [r for r in rows if r in modmed()[-1:]]
    elif how == "report_too_old":
        when = 112                  # (the report is of the day of the run: twelve days after the cancellation)
        rows = [r for r in rows[:-1]] + [W.charge(F.link_no(98), cpt="99212", patient=3, svc=on(108), posted=on(109), payer=F.PAYERS["bcbs"], status="Payment Pending")]
    else:
        sends = {n: [x.replace("DMG*", "DMX*") if isinstance(x, str) else x for x in v] for n, v in sends.items()}
    got = books(remits=told(parts_cancelled=True), sends=sends, rows=rows, today=when)
    assert not asks(got), states(got)
    assert not checks(books, without_items=True)["gap"], "the weekly check misses nothing there either"


def test_one_part_charged_again_answers_that_part_alone(books):       # noqa: F811
    """ModMed's reports name no modifier: the price says which part the new charge is."""
    from tests.test_a_service_billed_again_in_its_two_parts import CHARGE, LINK
    LINK.setdefault(NEW, F.link_no(44))
    was = CHARGE.get(NEW)
    CHARGE[NEW] = CHARGE[LAB]
    try:
        got = books(remits=told(parts_cancelled=True), sends=sent(parts_cancelled=True), rows=[charge(NEW, 109, "Ready for Posting"), *modmed()])
    finally:
        CHARGE[NEW] = was or 190.00
    assert set(asks(got)) == {READING}, states(got)


def test_the_second_insurers_claim_takes_no_place(books):       # noqa: F811
    """A claim for the same service to the patient's second insurer went on without the first one's: that one still has to be billed again."""
    from tests.test_a_service_billed_again_in_its_two_parts import CHARGE, LINK
    CHARGE.setdefault(NEW, 190.00), LINK.setdefault(NEW, F.link_no(44))
    second = claim(NEW).replace("SBR*P*", "SBR*S*", 1)
    assert "SBR*S*" in second
    got = books(remits=told(parts_cancelled=True), sends=sent(parts_cancelled=True, again={110: [second]}), rows=modmed())
    assert set(asks(got)) == {READING, LAB}, states(got)


def test_its_replacement_cancelled_as_well(books):       # noqa: F811
    """The whole service billed again and that claim cancelled too: nothing stands for the service once more."""
    from tests.test_a_service_billed_again_in_its_two_parts import CHARGE, LINK
    CHARGE.setdefault(NEW, 190.00), LINK.setdefault(NEW, F.link_no(44))
    again = {**whole_again(110), **whole_again(116, freq="8")}
    got = books(remits=told(parts_cancelled=True), sends=sent(parts_cancelled=True, again=again), rows=modmed())
    assert set(asks(got)) == {READING, LAB}, states(got)


# ------------------------------------------------------------------------------- a paid claim, cancelled, whose payment the insurer took back
def paid_and_gone(*, answered: bool, how: str):
    def go(st) -> None:
        answer(st, 14, WHOLE, PAID, [("CO", "45", 93.00)], allowed=PAID)
        if answered:
            answer(st, 50, WHOLE, 0, [("CO", "129", 190.00)], status="4", trace=51)         # (its answer to the cancellation)
        if how == "entry":
            took_back(st, 60, WHOLE, PAID)
        elif how == "reversal":
            answer(st, 60, WHOLE, -PAID, [("CO", "45", -93.00)], allowed=-PAID, status="22", sign=-1, trace=61)
    return go


def still_booked(status: str = "Resolved/Paid", off_again: bool = False) -> list[dict]:
    rows = [charge(WHOLE, 4, status), post(WHOLE, 15, 14, PAID, status, allowed=PAID), off(WHOLE, 15, "CO-45", 93.00, status)]
    if off_again:
        rows += [W.charge(W_LINK(WHOLE), cpt="88305", amount=-190.00, patient=1, svc=on(0), posted=on(70), payer=F.PAYERS["bcbs"], primary=F.PAYERS["bcbs"],
                          secondary="None", status=status)]
    return [*rows, W.charge(F.link_no(98), cpt="99212", patient=3, svc=on(150), posted=on(151), payer=F.PAYERS["bcbs"], status="Payment Pending")]


@pytest.mark.parametrize("answered", [False, True], ids=["nothing_said_of_the_cancellation", "the_cancellation_answered"])
@pytest.mark.parametrize("how", ["entry", "reversal"])
def test_a_paid_claim_cancelled_with_nothing_in_its_place(books, how, answered):       # noqa: F811
    got = books(remits=paid_and_gone(answered=answered, how=how), sends={4: [claim(WHOLE)], 42: [claim(WHOLE, freq="8")]}, rows=still_booked())
    assert set(asks(got)) == {WHOLE} and len(asks(got)[WHOLE]) == 1, states(got)
    told_ = page(books, next(f for f in got[WHOLE] if f["work_state"] == "work_now"))
    assert told_["action"].startswith("Bill 88305 again as a new claim by") and f"you cancelled this claim on {day(on(42).isoformat())}" in told_["action"], told_
    assert f"took the payment back on {day(on(60).isoformat())}, so nobody has paid it" in told_["action"]
    assert told_["verdict"].startswith("Unpaid: you cancelled this claim on") and told_["verdict"].count("nothing was billed in its place") == 1
    no_appeal_of_it(told_)


@pytest.mark.parametrize("why", ["payment_stands", "billed_again", "charge_taken_off"])
def test_a_paid_claim_cancelled_that_asks_for_nothing(books, why):       # noqa: F811
    sends = {4: [claim(WHOLE)], 42: [claim(WHOLE, freq="8")]}
    if why == "billed_again":
        sends[44] = [claim(READING, "26"), claim(LAB, "TC")]
    rows = still_booked(off_again=why == "charge_taken_off")
    if why == "billed_again":
        rows = [charge(READING, 43, "Payment Pending"), charge(LAB, 43, "Payment Pending"), *rows]
    got = books(remits=paid_and_gone(answered=False, how="none" if why == "payment_stands" else "entry"), sends=sends, rows=rows)
    assert WHOLE not in asks(got), states(got)


# ------------------------------------------------------------------------------------------ a claim cancelled before the insurer had answered it
def other_patients(st) -> None:
    """The insurer answers other patients' claims all the while."""
    last, first = F.x12_name(3)
    for k, n in enumerate(range(10, 152, 7)):
        W.remit(st, trace=F.check_no(300 + k), paid_on=on(n), payer=PLAN835, claims=[{"pcn": F.claim_id(200 + k), "last": last, "first": first, "patient_id": "M-TEST-9",
                "lines": [(on(n - 9), "99213", 240.0, 180.0, [("CO", "45", 60.0)], {"allowed_cents": 18000})]}])


def posted_for_them() -> list[dict]:
    out = []
    for k, n in enumerate(range(10, 152, 7)):
        kw = dict(cpt="99213", patient=3, svc=on(n - 9), payer=F.PAYERS["bcbs"], primary=F.PAYERS["bcbs"], secondary="None", status="Resolved/Paid")
        out += [W.charge(F.link_no(200 + k), amount=240.0, posted=on(n - 8), **kw), W.pay(F.link_no(200 + k), F.check_no(300 + k), 180.0, posted=on(n + 1), allowed=180.0, **kw),
                W.adj(F.link_no(200 + k), "CO-45", 60.0, posted=on(n + 1), contractual=True, **kw)]
    return out


@pytest.mark.parametrize("status,again,listed", [("Payment Pending", False, True), ("Denied", False, True), ("Inactive/Voided", False, False), ("Payment Pending", True, False)],
                         ids=["still_charged", "called_denied", "charge_taken_off", "billed_again"])
def test_a_claim_cancelled_before_any_answer_is_looked_up_while_modmed_charges_it(books, status, again, listed):       # noqa: F811
    from tests.test_a_service_billed_again_in_its_two_parts import CHARGE, LINK
    CHARGE.setdefault(NEW, 190.00), LINK.setdefault(NEW, F.link_no(44))
    sends = {4: [claim(WHOLE)], 42: [claim(WHOLE, freq="8")], **(whole_again(50) if again else {})}
    rows = [charge(WHOLE, 3, status), *([charge(NEW, 49, "Payment Pending")] if again else []), *posted_for_them(), modmed()[-1]]
    got = books(remits=other_patients, sends=sends, rows=rows)
    assert asks(got) == ({WHOLE: ["NO_ANSWER"]} if listed else {}), states(got)
    assert not checks(books)["dollars"]


def test_a_part_takes_the_place_of_its_own_part_or_of_the_whole_never_of_the_other():
    from remitwatch.cancelled import _holds
    assert all(_holds(*x) for x in (("", ""), ("26", "26"), ("26", ""), ("TC", ""), ("", "26"), ("", "TC")))
    assert not _holds("26", "TC") and not _holds("TC", "26")
