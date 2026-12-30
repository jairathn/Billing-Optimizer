"""
A refusal that only asks for something is work, whichever group its dollars stand under.

The hand check of 29 Dec 2026: an insurer that has decided nothing (it waits for the patient's answer, it wants another insurer's EOB, it says
another insurer pays first) usually files the dollars under CO or OA. Some file them under PR, the patient's group. The line rules read PR as the
patient's own share, so 53 such refusals, about $9,900 billed, made no item, the largest a surgery of about $2,500.

- Under PR, a reason that asks (22 another insurer first, 227 the patient's answer; 16, 226, 252 and A1 with a remark that asks for a paper)
  is the insurer's refusal, listed and worded as the same reason under CO, and sized the same.
- A reason that leaves the service to the patient (a deductible, a service the plan does not cover) stays the patient's.
- Nothing tells a biller to bill the patient for it.

Invented patients, claims and amounts only, on the server's store and on the compact one.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import actions, answer_steps, ema_ledger, ema_reports, insights, story
from tests import ema_fixtures as F
from tests.review3.r3helpers import clm, sv
from tests.test_837_sends import send
from tests.test_expected_amounts import World, usual, who
from tests.test_fx_837 import clm837
from tests.test_states import adj, charge, later, load, patient_pay, pay

KINDS = ["file", "compact"]
PCN = "CB0000900C017"
LINK, OF = F.link_no(900), dict(patient="TEST, PATIENT900", svc=dt.date(2026, 3, 10))


def _visit(group: str, carc: str, remark: str = "", *, beside: str = "", charge: str = "210.00", status: str = "1") -> str:
    """One refused visit: the whole charge under `group`-`carc`, with the remark that says what the insurer wants. beside: more CAS segments."""
    rmk = "".join(f"LQ*HE*{r}~" for r in remark.split(",") if r)
    return clm(PCN, status, charge, "0.00", sv("99214", charge, "0.00", 1, f"CAS*{group}*{carc}*{charge}~{beside}", "20260310") + rmk, who=who(900),
               payer_ctl="PW1", dos="20260310")


@pytest.fixture(params=KINDS)
def w(request, tmp_path):
    w = World(tmp_path, request.param)
    w.remit(usual("99214", "210.00", "130.00", 1), "20260401")
    yield w
    w.store.close()


def _item(w, claim: str, today: str = "2026-05-20") -> dict | None:
    w.remit([claim], "20260405")
    w.run(today=today)
    got = w.rows("patient_control_number=?", PCN)
    assert len(got) < 2, [(r["signal"], r["work_state"]) for r in got]
    return got[0] if got else None


ASKS = [("227", ""), ("227", "N179"), ("22", ""), ("22", "MA04"), ("16", "MA04"), ("16", "N479"), ("226", "N706"), ("252", "N479"), ("A1", "N480")]


@pytest.mark.parametrize("carc,remark", ASKS, ids=["-".join(x for x in a if x) for a in ASKS])
def test_the_same_question_under_either_group_is_the_same_item(tmp_path, carc, remark):
    """The control is the same answer under CO, which was always listed."""
    got = {}
    for group in ("CO", "PR"):
        d = tmp_path / group
        d.mkdir()
        x = World(d, "file")
        x.remit(usual("99214", "210.00", "130.00", 1), "20260401")
        r = _item(x, _visit(group, carc, remark))
        assert r, (group, carc, remark)
        got[group] = (r["signal"], r["category"], r["actionable"], r["carc"], r["rarc"], r["shortfall_cents"], r["work_state"], r["appeal_deadline"])
        x.store.close()
    assert got["PR"] == got["CO"], got
    assert got["PR"][5] == 13000 and got["PR"][6] == "work_now", got


@pytest.mark.parametrize("status", ["1", "4"], ids=["the_line", "the_whole_claim"])
@pytest.mark.parametrize("carc,remark", ASKS, ids=["-".join(x for x in a if x) for a in ASKS])
def test_its_page_says_the_same_and_never_bills_the_patient(tmp_path, carc, remark, status):
    """The words of the page under either group: what is wanted, and by when. Only the group in front of the reason differs."""
    got = {}
    for group in ("CO", "PR"):
        d = tmp_path / group
        d.mkdir()
        x = World(d, "file")
        x.remit(usual("99214", "210.00", "130.00", 1), "20260401")
        r = _item(x, _visit(group, carc, remark, status=status))
        assert r and (r["work_state"], r["state_rule"]) == ("work_now", "open"), (group, r and (r["signal"], r["work_state"], r["state_rule"], r["state_basis"]))
        page = story.explain(x.store.conn, r["finding_id"], today="2026-05-20")
        page = page.get("explain", page)
        said = [page["next_step"]["action"], *page["next_step"]["steps"], page["verdict"]["sentence"]]
        assert "bill the patient" not in said[0].lower(), said
        # (who pays where the patient never answers is the one thing the group decides)
        last = {"PR": "bill the patient, the remittance puts the amount on them (PR).", "CO": "bill them only where the remittance puts the amount on the patient."}[group]
        got[group] = [s.replace(f"{group}-{carc}", carc).replace(last, "<the patient's share>") for s in said if s]
        assert (carc == "227") == ("<the patient's share>" in " ".join(got[group])), said
        x.store.close()
    assert got["PR"] == got["CO"], got


# --------------------------------------------------------------------------------------------- what the other insurer said of the visit
def _left_on_the_patient(on: str, *, status: str = "1") -> tuple:
    """Another insurer's answer to the same visit: $120.00 allowed, all of it the patient's deductible."""
    return ([clm(PCN, status, "210.00", "0.00", sv("99214", "210.00", "0.00", 1, "CAS*CO*45*90.00~CAS*PR*1*120.00~", "20260310", allowed="120.00"),
                 who=who(900), payer_ctl="PQ1", dos="20260310")], on, "HUMANA", "61101")


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("carc,remark", [("227", "N179"), ("227", "N479"), ("16", "MA04"), ("A1", "N480"), ("22", "")])
def test_once_the_other_insurer_has_answered_the_question_is_settled(w, group, carc, remark):
    """The insurer waited to hear of another one. The practice billed that one, and it left its whole price on the patient's deductible: neither owes
    anything more. A page asked for the claim to be priced, and named the insurer that had not answered it (30 Dec 2026)."""
    w.remit([_visit(group, carc, remark)], "20260405")
    w.remit(*_left_on_the_patient("20260520"))
    w.run(today="2026-06-20")
    r = next(x for x in w.rows("patient_control_number=?", PCN) if x["payer_group"].startswith("Anthem"))
    assert (r["work_state"], r["state_rule"]) == ("done", "applied_to_patient_share"), (r["state_rule"], r["state_basis"])
    assert "Humana" in r["state_basis"] and "asks nothing more of anyone" in r["state_basis"], r["state_basis"]


@pytest.mark.parametrize("carc,remark", [("227", "N179"), ("227", "N479"), ("16", "MA04")])
def test_the_second_insurers_question_is_not_settled_by_the_first_ones_answer(w, carc, remark):
    """The first insurer had left the visit on the patient's deductible before the second one asked: what it left is the second one's to answer."""
    w.remit(*_left_on_the_patient("20260402"))
    w.remit([_visit("PR", carc, remark, status="2")], "20260505")
    w.run(today="2026-06-20")
    r = next(x for x in w.rows("patient_control_number=?", PCN) if x["payer_group"].startswith("Anthem"))
    assert r["work_state"] == "work_now" and r["shortfall_cents"] == 12000, (r["state_rule"], r["state_basis"], r["shortfall_cents"])


@pytest.mark.parametrize("cut", ["CO-45", "CO-P24", "OA-P12"])
@pytest.mark.parametrize("paid", [0, 10.0], ids=["nothing paid", "a copay paid"])
def test_the_first_insurers_price_is_no_write_off_of_the_second_ones_refusal(w, tmp_path, cut, paid):
    """EMA posts the price of a network (P24) or of a state's fee schedule (P12) as if no contract had asked for it. It is the first insurer's price all the
    same: the page of a visit with about $100 open said that EMA had written it off, and to reverse that (30 Dec 2026)."""
    w.remit([clm(PCN, "1", "210.00", "0.00", sv("99214", "210.00", "0.00", 1, f"CAS*{cut.replace('-', '*')}*90.00~CAS*PR*1*120.00~", "20260310", allowed="120.00"),
                 who=who(900), payer_ctl="PQ1", dos="20260310")], "20260402", "HUMANA", "61101")
    first = w.n
    w.remit([_visit("PR", "227", "N179", status="2")], "20260505")
    ema_reports.ensure_schema(w.store.conn)
    both, by = dict(primary="HUMANA TEST", secondary=F.PAYERS["bcbs"]), "HUMANA TEST"
    rows = [charge(LINK, "99214", 210.0, **both, **OF), pay(LINK, f"TRACE{first:09d}", 0, "99214", posted=dt.date(2026, 4, 6), payer=by, **both, **OF),
            adj(LINK, cut, 90.0, "99214", posted=dt.date(2026, 4, 6), contractual=cut == "CO-45", payer=by, **both, **OF),
            pay(LINK, f"TRACE{w.n:09d}", 0, "99214", posted=dt.date(2026, 5, 7), payer=F.PAYERS["bcbs"], **both, **OF), later(posted=dt.date(2026, 6, 15))]
    rows += [patient_pay(paid, "99214", posted=dt.date(2026, 5, 20), **OF)] if paid else []
    load(w.store, ema_ledger.Ledger.open(str(tmp_path / "ema_ledger.sqlite")), tmp_path, rows, None)
    w.run(today="2026-06-20")
    r = next(x for x in w.rows("patient_control_number=?", PCN) if x["payer_group"].startswith("Anthem"))
    page = story.explain(w.store.conn, r["finding_id"], today="2026-06-20")
    page = page.get("explain", page)
    said = " ".join([page["verdict"]["sentence"], page["next_step"]["action"], *page["next_step"]["steps"], r["state_basis"]])
    assert r["work_state"] == "work_now" and f"EMA shows ${120 - paid:.2f} still open" in said, said
    assert "wrote off" not in said and "write-off" not in said and "written off" not in said, said


def _two_services(group: str, status: str, remark: str = "") -> str:
    """The visit with a second service of $40.00 beside it, both refused by `group`-22."""
    rmk = "".join(f"LQ*HE*{r}~" for r in remark.split(",") if r)
    return clm(PCN, status, "250.00", "0.00", "".join(sv(code, c, "0.00", 1, f"CAS*{group}*22*{c}~", "20260310") + rmk for code, c in (("99214", "210.00"), ("G2211", "40.00"))),
               who=who(900), payer_ctl="PW1", dos="20260310")


def _both_answered(on: str) -> tuple:
    """The other insurer's answer to both services: $120.00 of the visit left on the patient's deductible, the second one counted in the visit."""
    return ([clm(PCN, "1", "250.00", "0.00", sv("99214", "210.00", "0.00", 1, "CAS*CO*45*90.00~CAS*PR*1*120.00~", "20260310", allowed="120.00")
                 + sv("G2211", "40.00", "0.00", 1, "CAS*CO*97*40.00~", "20260310"), who=who(900), payer_ctl="PQ1", dos="20260310")], on, "HUMANA", "61101")


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("remark", ["", "N503"])
@pytest.mark.parametrize("status,whole", [("2", False), ("1", False), ("4", False), ("4", True)],
                         ids=["as_second", "the_line", "the_claim", "a_claim_of_two_services"])
def test_a_second_insurer_that_points_to_the_first_is_sent_the_first_ones_answer(w, group, remark, status, whole):
    """The second insurer said that another plan pays first, though the first one had answered and left its whole price on the patient. No plan is left
    to find, and what the first one left is what is asked for: of nine such lines on file, the seven that were settled had been sent again as second
    payer (30 Dec 2026)."""
    w.remit(*(_both_answered if whole else _left_on_the_patient)("20260402"))
    w.remit([_two_services(group, status, remark) if whole else _visit(group, "22", remark, status=status)], "20260505")
    w.run(today="2026-06-20")
    r = next(x for x in w.rows("patient_control_number=?", PCN) if x["payer_group"].startswith("Anthem") and x["procedure_code"] != "G2211")
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "open", 12000), (r["signal"], r["state_rule"], r["shortfall_cents"], r["state_basis"])
    page = story.explain(w.store.conn, r["finding_id"], today="2026-06-20")
    page = page.get("explain", page)
    n = page["next_step"]
    assert n["action"] == "Send Anthem / BCBS the claim again as second payer, with Humana's remittance: Humana has answered first.", n["action"]
    assert ("On Apr 2, 2026 Humana paid nothing and left $120.00 on the patient (deductible). Send the claim with that answer on it and the remittance "
            "attached.") in n["steps"], n["steps"]
    assert n["expected_cents"] == 12000, n["expected_cents"]
    said = " ".join([page["verdict"]["sentence"], str(page["why_unpaid"]), n["action"], *n["steps"]])
    assert "find the plan that pays first" not in said and "Humana answered first, so send the claim as second" in said, said
    assert ("a work status report is missing (N503)" in said) == (remark == "N503"), said


# --------------------------------------------------------------------------- an answer given as second payer to a claim nobody answered first
def _paid(on: str, status: str = "1", payer: tuple = (), claim: str = PCN) -> tuple:
    """A payment of the visit, $130.00 of $130.00 allowed, or the $26.00 a second payer owes of it."""
    paid, cas = ("26.00", "CAS*OA*23*184.00~") if status == "2" else ("130.00", "CAS*CO*45*80.00~")
    return ([clm(claim, status, "210.00", paid, sv("99214", "210.00", paid, 1, cas, "20260310", allowed="130.00"), who=who(900), payer_ctl="PQ2", dos="20260310")], on, *payer)


SINCE_THEN = {
    "nothing since": lambda w, g, st: None,
    "sent to the plan that pays first": lambda w, g, st: _went(w, "20260420", "P", None, PCN[:-3] + "024", ("HUMANA", "61101")),
    "that plan paid": lambda w, g, st: w.remit(*_paid("20260510", payer=("HUMANA", "61101"))),
    "that plan left it on the deductible": lambda w, g, st: w.remit(*_left_on_the_patient("20260510")),
    "the payer paid it after all": lambda w, g, st: w.remit(*_paid("20260510")),
    "the payer refused it the same way again": lambda w, g, st: w.remit([_visit(g, "22", "MA01", status=st)], "20260510"),
}


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("status", ["2", "3", "20", "21"])
@pytest.mark.parametrize("since", SINCE_THEN, ids=list(SINCE_THEN))
def test_a_payer_that_answers_as_second_to_a_claim_nobody_answered_first_has_refused_it(tmp_path, group, status, since):
    """Medicare says "another plan pays first" with a second payer's claim status, though the claim went to it as the first one. No other plan had
    answered, so nothing was a second payer's share, and the refusal was on no list (30 Dec 2026: a surgery of about $1,050 billed, refused that way
    a month after the visit). It is the item the same words with claim status 1 make, and it ends the same way."""
    got = {}
    for st in ("1", status):
        d = tmp_path / st
        d.mkdir()
        x = World(d, "file")
        x.remit(usual("99214", "210.00", "130.00", 1), "20260401")
        x.remit([_visit(group, "22", "MA01", status=st)], "20260405")
        SINCE_THEN[since](x, group, st)
        x.run(today="2026-05-20")
        rows = [r for r in x.rows("patient_control_number LIKE ?", PCN[:9] + "%") if r["carc"] == "22"]
        page = story.explain(x.store.conn, rows[0]["finding_id"], today="2026-05-20") if rows else {}
        page = page.get("explain", page)
        got[st] = [tuple(r[k] for k in ("signal", "category", "actionable", "shortfall_cents", "work_state", "state_rule", "appeal_deadline", "follow_up_on", "recovered_cents")) for r in rows]
        got[st] += [page["next_step"]["action"], page["verdict"]["sentence"]] if rows else []
        x.store.close()
    assert got["1"] and got[status] == got["1"], got


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("files,first,state,cents", [
    # the claim file says it went to this payer as the first one: its refusal, at its own price
    ((("20260401", "P", None),), None, "work_now", 13000),
    # it went as second with nothing of the first one's answer: the first one's claim is what is open, and this refusal is no second item
    ((("20260401", "S", None),), None, None, None),
    ((("20260328", "S", None), ("20260401", "P", None)), None, "work_now", 13000),
    ((("20260328", "P", None), ("20260401", "S", None)), None, None, None),
    # (a file of after the refusal says nothing of the claim it refused)
    ((("20260401", "P", None), ("20260420", "S", None)), None, "waiting", 13000),
    # it went as second with the first one's answer on it, though no remittance of that one is on file: what that answer left is what was asked for
    ((("20260401", "S", "its answer"),), None, "work_now", 12000),
    # the first one had answered in a remittance: its share, as before
    ((("20260401", "S", None),), "20260325", "work_now", 12000),
    # it answered only after this refusal: nobody had asked for a share that day
    ((("20260401", "P", None),), "20260515", "done", 13000),
    # it had paid the visit in full: nothing was left to ask this payer for
    ((("20260401", "P", None),), "paid", None, None),
], ids=["as_first", "as_second_with_nothing", "then_as_first", "then_as_second", "a_later_file", "with_the_answer", "answered_before", "answered_since", "paid_before"])
def test_what_a_refusal_given_as_second_is_worth_by_what_its_claim_file_says(w, group, files, first, state, cents):
    """One listing for one amount: the refusing payer's own price where the claim went to it as the first payer, the share the first one left where it
    went as second, and nothing beside the first one's own unanswered claim."""
    for on, resp, other in files:
        _went(w, on, resp, ITS_ANSWER if other else None)
    if first:
        w.remit(*(_paid("20260325", payer=("HUMANA", "61101")) if first == "paid" else _left_on_the_patient(first)))
    w.remit([_visit(group, "22", "MA01", status="2")], "20260405")
    w.run(today="2026-05-20")
    got = [r for r in w.rows("patient_control_number=?", PCN) if r["carc"] == "22"]
    assert [(r["signal"], r["work_state"], r["shortfall_cents"]) for r in got] == ([("DENIED_OTHER", state, cents)] if state else []), [r["state_rule"] for r in got]


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("first,patient,worth", [
    (None, 0, [("work_now", 13000)]), (104.00, 0, [("work_now", 2600)]), (104.00, 26.00, [("done", 13000)]), (130.00, 0, [("done", 13000)]),
], ids=["nothing_posted", "a_share_left", "a_share_the_patient_paid", "paid_in_full"])
def test_a_first_payment_only_ema_shows_is_the_first_payers_answer(w, group, first, patient, worth):
    """The first insurer paid by a paper check, so only EMA's postings hold its answer. The refusal is worth the share that payment left, and is
    nobody's work where it left nothing, or the patient has paid it."""
    ema_reports.ensure_schema(w.store.conn)
    lg = ema_ledger.Ledger.open(str(w.tmp / "ema_ledger.sqlite"))
    w.remit([_visit(group, "22", "MA01", status="2")], "20260405")
    zero, names = f"TRACE{w.n:09d}", dict(primary="Humana", secondary=F.PAYERS["bcbs"])
    rows = [charge(LINK, "99214", 210.00, status="Payment Pending", **names, **OF), pay(LINK, zero, 0, "99214", posted=dt.date(2026, 4, 7), **names, **OF)]
    if first:
        paid_on = dict(posted=dt.date(2026, 3, 28), payer="Humana")
        rows += [pay(LINK, F.check_no(77), first, "99214", **paid_on, **names, **OF), adj(LINK, "CO-45", 80.00, "99214", contractual=True, **paid_on, **names, **OF)]
    if patient:
        rows.append(patient_pay(patient, "99214", posted=dt.date(2026, 5, 2), **OF))
    load(w.store, lg, w.tmp, [*rows, later(posted=dt.date(2026, 6, 15))], None)
    w.run(today="2026-06-16")
    got = [r for r in w.rows("patient_control_number=?", PCN) if r["carc"] == "22"]
    assert [(r["work_state"], r["shortfall_cents"]) for r in got] == worth, [(r["signal"], r["work_state"], r["state_rule"], r["shortfall_cents"]) for r in got]
    lg.close()


@pytest.mark.parametrize("group", ["PR", "CO"])
def test_a_share_a_person_has_billed_is_not_listed_again_when_its_payer_points_elsewhere(w, group):
    """EMA alone shows the first insurer's payment, and a person billed the share it left. The second insurer then says another plan pays first:
    the person's item works that answer, and the refusal is no second item for the same money."""
    ema_reports.ensure_schema(w.store.conn)
    lg = ema_ledger.Ledger.open(str(w.tmp / "ema_ledger.sqlite"))
    names, paid_on = dict(primary="Humana", secondary=F.PAYERS["bcbs"]), dict(posted=dt.date(2026, 3, 28), payer="Humana")
    load(w.store, lg, w.tmp, [charge(LINK, "99214", 210.00, status="Payment Pending", **names, **OF), pay(LINK, F.check_no(77), 104.00, "99214", **paid_on, **names, **OF),
                              adj(LINK, "CO-45", 80.00, "99214", contractual=True, **paid_on, **names, **OF), later(posted=dt.date(2026, 5, 19))],
         [F.ar_row(claim=PCN, link=LINK, cpt="99214", coverage="Secondary", status="Payment Pending", current=26.00, aging=dt.date(2026, 5, 19),
                   **names, **OF)])
    w.run(today="2026-05-20")
    mine = w.rows("signal='SECONDARY_NOT_BILLED'")
    assert [(r["work_state"], r["shortfall_cents"]) for r in mine] == [("work_now", 2600)], [(r["signal"], r["state_rule"]) for r in w.rows("1")]
    actions.apply_status(w.store.conn, mine[0]["finding_id"], "appealed", "Billed: Anthem", actor="Biller One", at="2026-05-20T15:00:00+00:00")
    w.store.conn.commit()
    w.remit([_visit(group, "22", "MA01", status="2")], "20260525")
    w.run(today="2026-05-30", run_id="r2")
    got = [r for r in w.rows("signal<>'REMIT_NOT_POSTED'")]
    assert [(r["finding_id"], r["status"]) for r in got] == [(mine[0]["finding_id"], "appealed")], [(r["signal"], r["carc"], r["state_rule"]) for r in got]
    lg.close()


def _went(w, on: str, resp: str, other: dict | None, claim: str = PCN, to: tuple = ("ANTHEM", "ANTHM")) -> None:
    """The visit's claim file of that day to `to`, as first payer (P) or as second (S), with what it says of the other insurer's answer."""
    send(w.store, w.tmp, [clm837(claim, [("99214", 210.00, "20260310")], payer=to, resp=resp, other=other, member="Z00000900", subscriber=("PATIENT900", "TEST", None))], on)


ITS_ANSWER = {"payer": ("HUMANA", "61101"), "paid": 0, "left": 120.00, "pr": 120.00}
HELD = "Ask Anthem / BCBS which plan it holds as the one that pays first: the claim it refused already carried Humana's answer."
AGAIN = "Send Anthem / BCBS the claim again as second payer, with Humana's remittance: Humana has answered first."


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("files,remark,do,why", [
    ((("20260408", "P", None),), "", AGAIN, "The claim of Apr 8, 2026 went to Anthem / BCBS as the first payer, without Humana's answer."),
    ((("20260408", "S", None),), "", AGAIN, "The claim of Apr 8, 2026 went to Anthem / BCBS as second payer, without Humana's answer."),
    ((("20260408", "S", ITS_ANSWER),), "", HELD, "so the same claim again will most likely come back the same way"),
    ((("20260404", "S", ITS_ANSWER), ("20260408", "P", None)), "", AGAIN, "The claim of Apr 8, 2026 went to Anthem / BCBS as the first payer, without Humana's answer."),
    ((("20260404", "P", None), ("20260408", "S", ITS_ANSWER)), "N503", HELD, "a work status report is missing (N503)"),
    # the insurer says itself that the other one's payment is not on the claim: it goes again, whatever the file held
    ((("20260408", "S", ITS_ANSWER),), "MA04", AGAIN, "Send the claim with that answer on it and the remittance attached."),
    # a file that went out after the refusal is no part of it
    ((("20260408", "P", None), ("20260506", "S", ITS_ANSWER)), "", AGAIN, "The claim of Apr 8, 2026 went to Anthem / BCBS as the first payer, without Humana's answer."),
], ids=["as_first_payer", "as_second_with_nothing", "with_the_answer", "with_it_then_without", "without_it_then_with", "not_received", "sent_since"])
def test_the_claim_file_says_whether_the_second_insurer_already_had_the_first_ones_answer(w, group, files, remark, do, why):
    """The step of a visit that two plans pass to each other comes from the claim that was refused. On file, three claims refused so had named the
    second insurer as the first payer, and each was paid once it went as second; one of about $1,050 had carried the first insurer's answer, and its
    page told the biller to send the same claim again (30 Dec 2026)."""
    w.remit(*_left_on_the_patient("20260402"))
    for on, resp, other in files:
        _went(w, on, resp, other)
    w.remit([_visit(group, "22", remark, status="2")], "20260505")
    w.run(today="2026-06-20")
    r = next(x for x in w.rows("patient_control_number=?", PCN) if x["payer_group"].startswith("Anthem"))
    assert r["shortfall_cents"] == 12000, (r["signal"], r["work_state"], r["state_rule"], r["shortfall_cents"])
    page = story.explain(w.store.conn, r["finding_id"], today="2026-06-20")
    page = page.get("explain", page)
    n = page["next_step"]
    if files[-1][0] > "20260505":
        assert (r["work_state"], r["state_rule"]) == ("work_now", "follow_up_due") or r["work_state"] == "waiting", (r["work_state"], r["state_rule"])
        return
    assert (r["work_state"], n["action"]) == ("work_now", do), (r["work_state"], n["action"])
    assert why in " ".join(n["steps"]), n["steps"]
    said = " ".join([page["verdict"]["sentence"], n["action"], *n["steps"]])
    assert ("so send the claim as second" in said) == (do == AGAIN) and ("so ask it which plan it holds" in said) == (do == HELD), said


# --------------------------------------------------------------------------------------------- the insurer waits for the patient's answer (227)
UNITED = {"payer": "UNITED HEALTHCARE", "payer_id": "87726"}
CALL_THEM = "Call the patient: {} will not pay until they answer it"


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("remark", ["", "N179", "MA92", "N479", "MA04"])
@pytest.mark.parametrize("payer", ["Anthem / BCBS", "UnitedHealthcare"])
def test_a_question_to_the_patient_is_answered_by_the_patient(w, payer, remark, group):
    """Nothing on the claim is wrong, whatever remark stands beside the reason: the patient answers, then the insurer works the claim again. With no
    other insurer's answer on file the page asked for "the first insurer's EOB", and for one insurer it let the limit of a corrected claim nobody has
    to send run out and had the biller dispute the claim (30 Dec 2026)."""
    kw = UNITED if payer == "UnitedHealthcare" else {}
    w.remit(usual("99214", "210.00", "130.00", 100), "20260401", **kw)
    w.remit([_visit(group, "227", remark)], "20260405", **kw)
    w.run(today="2026-07-20")
    r = next(iter(w.rows("patient_control_number=?", PCN)))
    assert (r["work_state"], r["state_rule"], r["payer_group"]) == ("work_now", "open", payer), (r["state_rule"], r["state_basis"])
    page = story.explain(w.store.conn, r["finding_id"], today="2026-07-20")
    page = page.get("explain", page)
    n, line = page["next_step"], story.list_line(r, page["next_step"], "2026-07-20")
    assert n["action"].startswith(CALL_THEM.format(payer)), n["action"]
    assert line.startswith(CALL_THEM.format(payer)), line
    said = " ".join([page["verdict"]["sentence"], n["action"], *n["steps"]])
    assert "corrected claim" not in said and "Build the appeal packet" not in said and "ispute" not in said.replace("disputed", ""), said
    assert ("bill that plan first" in said) == (remark in ("N479", "MA04")), said
    # (the last day is that of the insurer's window to look at its answer again)
    assert r["appeal_deadline"] > "2027-01-01" and "corrected claim must reach" not in r["deadline_basis"], (r["appeal_deadline"], r["deadline_basis"])


@pytest.mark.parametrize("payer", ["Anthem / BCBS", "UnitedHealthcare"])
def test_the_first_insurers_answer_on_file_goes_to_the_one_that_waits_for_it(w, payer):
    """The second insurer misses the first one's EOB, and it is on file: the practice sends it now, and the patient is called beside it."""
    kw = UNITED if payer == "UnitedHealthcare" else {}
    w.remit(usual("99214", "210.00", "130.00", 100), "20260401", **kw)
    w.remit(*_left_on_the_patient("20260402"))
    w.remit([_visit("PR", "227", "N479", status="2")], "20260505", **kw)
    w.run(today="2026-07-20")
    r = next(x for x in w.rows("patient_control_number=?", PCN) if x["payer_group"] == payer)
    n = story.next_step(w.store.conn, r["finding_id"], today="2026-07-20")
    assert (r["state_rule"], r["shortfall_cents"]) == ("open", 12000), (r["state_rule"], r["state_basis"])
    assert n["action"].startswith(f"Send {payer} Humana's remittance of Apr 2, 2026 (its EOB: what it allowed, paid and left), and call the patient: "
                                  f"{payer} will not pay until they answer it"), n["action"]
    assert "bill that plan first" not in " ".join(n["steps"]) and not any(s.startswith("This is the claim to the second payer") for s in n["steps"]), n["steps"]
    # the patient who never answers owes what the first insurer left, never the whole charge the second one's remittance puts on them
    assert "They do not answer: bill the patient the $120.00 that Humana left on them, not the whole charge." in n["steps"], n["steps"]


def _whole(on: str, group: str, carc: str, remark: str = "", *, status: str, ctl: str, payer: tuple = (), codes=(("99214", "210.00"), ("17110", "140.00"))) -> tuple:
    """One plan's answer to a visit of two services: every line refused for the same reason."""
    rmk = f"LQ*HE*{remark}~" if remark else ""
    total = f"{sum(float(c) for _code, c in codes):.2f}"
    return ([clm(PCN, status, total, "0.00", "".join(sv(code, c, "0.00", 1, f"CAS*{group}*{carc}*{c}~", "20260310") + rmk for code, c in codes),
                 who=who(900), payer_ctl=ctl, dos="20260310")], on, *payer)


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("carc,remark", [("A1", "N480"), ("227", "N179"), ("22", ""), ("16", "MA04")])
@pytest.mark.parametrize("first", [("PR", "200"), ("CO", "200"), ("PR", "26"), ("CO", "109")], ids="-".join)
def test_a_visit_two_plans_refused_is_listed_once(w, first, carc, remark, group):
    """The first plan refused the whole claim, it went to the next one, and that one asks for something: its answer is the work. Filed under the
    patient's name, that answer left the first plan's refusal listed beside it, the same money twice (30 Dec 2026)."""
    w.remit(usual("99214", "210.00", "130.00", 100), "20260401")
    w.remit(usual("17110", "140.00", "90.00", 200), "20260401")
    w.remit(*_whole("20260402", *first, status="4", ctl="PQ1", payer=("HUMANA", "61101")))
    w.run(run_id="r1", today="2026-05-01")
    before = w.rows("patient_control_number=?", PCN)
    assert [r["signal"] for r in before] == ["CLAIM_DENIED_UNPAID"], [(r["signal"], r["work_state"]) for r in before]
    w.remit(*_whole("20260505", group, carc, remark, status="1", ctl="PW1"))
    w.run(run_id="r2", today="2026-06-20")
    now = w.rows("patient_control_number=?", PCN)
    assert sorted((str(r["procedure_code"]), r["payer_group"], r["carc"], r["work_state"], r["shortfall_cents"]) for r in now) == [
        ("17110", "Anthem / BCBS", carc, "work_now", 9000), ("99214", "Anthem / BCBS", carc, "work_now", 13000)], [
        (r["signal"], r["payer_group"], r["work_state"], r["state_basis"]) for r in now]


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("carc,remark,row,short,titled", [
    ("22", "", "The payer says another plan pays first", "Another plan pays first", "99214 refused: the payer says another plan pays first (22)"),
    ("22", "MA04", "The payer says another plan pays first", "Another plan pays first", "99214 refused: the payer says another plan pays first (22)"),
    ("227", "N179", "The payer waits for the patient's answer", "Waits for the patient", "99214 not paid until the patient answers the payer (227 N179)"),
    ("227", "N479", "The payer waits for the patient's answer", "Waits for the patient", "99214 not paid until the patient answers the payer (227 N479)"),
])
def test_the_lists_say_what_the_insurer_said(w, group, carc, remark, row, short, titled):
    """"Paid $0 for another reason" and "denied for missing information" told a biller nothing of either answer."""
    r = _item(w, _visit(group, carc, remark))
    assert (insights.what_happened(r), answer_steps.short_label(r), r["title"]) == (row, short, titled)
    whole = dict(r, signal="CLAIM_DENIED_UNPAID", procedure_code=None)
    assert insights.what_happened(whole) == row
