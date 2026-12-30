"""
A patient's two plans with one insurer are two payers.

The first plan answers the claim, the second is asked for what it left, and both answer under one name. Read as one payer, the first plan's payment
settled what the second refused: since 2024 one insurer had refused about 60 such shares, worth $5,000, as copies of its first plan's claims, and no
list named one (30 Dec 2026). The other way round, the second plan's payment of a copay read as the first plan's answer to a dispute.

So every story here is told twice, once with another insurer in the other plan's place and once with the insurer's own other plan, and has to come out the
same: the items, their states, amounts and days, and every sentence of their pages, but for the other plan's name. One thing differs on purpose: what a
biller does about a share the second plan took for a copy of the first plan's claim.

Invented patients, claims and amounts only. The stories without EMA's reports run on the server's store and on the compact one.
"""
from __future__ import annotations

import datetime as dt
import re

import pytest

from remitwatch import actions, ema_ledger, ema_reports, once, selfcheck, story
from tests import ema_fixtures as F
from tests.review3.r3helpers import clm, sv
from tests.test_837_sends import send
from tests.test_expected_amounts import World, usual, who
from tests.test_fx_837 import clm837
from tests.test_states import adj, charge, later, load, patient_pay, pay
from tests.test_the_group_an_answer_is_filed_under import DEDUCTIBLE, FIRST, HUMANA, LINK, NEXT, OF, PAID, PCN, SHARE, TODAY, _answer, _ar

ANTHEM = ("ANTHEM", "ANTHM")
ONE = (("99214", "210.00"),)
CODE = "99214"
VISIT_DAY = "20260310"
REASONS = {"OA-18": ("OA*18", ""), "CO-18 N522": ("CO*18", "N522"), "CO-16 MA04": ("CO*16", "MA04"), "CO-252 N4": ("CO*252", "N4"), "CO-29": ("CO*29", ""),
           "CO-97": ("CO*97", ""), "CO-96 N130": ("CO*96", "N130"), "CO-119": ("CO*119", ""), "PR-227 N179": ("PR*227", "N179"), "PR-200": ("PR*200", ""),
           "CO-22": ("CO*22", ""), "PR-96": ("PR*96", ""), "PI-22 MA04": ("PI*22", "MA04"), "CO-B7": ("CO*B7", ""), "CO-197": ("CO*197", ""), "CO-50 N115": ("CO*50", "N115"),
           "CO-109 N418": ("CO*109", "N418"), "PR-19 N668": ("PR*19", "N668"), "CO-45": ("CO*45", ""), "OA-23": ("OA*23", "")}
FEW = ("OA-18", "CO-16 MA04", "PR-227 N179", "CO-22")
COPIES = ("OA-18", "CO-18 N522")
LEFT = {"a part": FIRST, "the deductible": DEDUCTIBLE}


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _world(folder, kind: str) -> World:
    folder.mkdir()
    w = World(folder, kind)
    w.remit(usual("99214", "210.00", "130.00", 1) + usual("17110", "140.00", "90.00", 200), "20260301")
    w.remit(usual("99214", "210.00", "130.00", 1) + usual("17110", "140.00", "90.00", 200), "20260302", *HUMANA)
    return w


def _second(why: str = "", remark: str = "", **kw) -> list[str]:
    return _answer(why, remark, **{**dict(pcn=NEXT, status="2", ctl="PW2", codes=ONE), **kw})


def _turned(paid: str, cas: str, *, ctl: str = "PQ1", pcn: str = PCN) -> list[str]:
    """A reversal of one answer to the visit: every amount turned round."""
    return [clm(pcn, "22", "-210.00", f"-{paid}", sv(CODE, "-210.00", f"-{paid}", 1, re.sub(r"\*(\d+\.\d+)(?=[~*])", r"*-\1", cas), VISIT_DAY), who=who(900), payer_ctl=ctl,
                dos=VISIT_DAY)]


def _reversed(first: dict, **kw) -> list[str]:
    paid, _allowed, cas = first[CODE]
    return _turned(paid, cas, **kw)


def _withheld(w: World, on: str, amount: str, pcn: str = NEXT) -> None:
    w.remit(usual("17110", "140.00", "90.00", 300, n=3), on, plb=f"PLB*1777777772*20261231*WO:{pcn}*{amount}~")


def _plain(text) -> str:
    """The words with the two plans of one insurer named as two insurers are: the other one is OTHER."""
    text = re.sub(r"\b[0-9a-f]{24}\b", "<id>", str(text)).replace("ANTHEM's second plan", "ANTHEM")
    text = re.sub(r"[Tt]he (first|second) Anthem / BCBS plan|HUMANA|Humana \(commercial\)|Humana", "OTHER", text)
    return re.sub(r"(?<=aid by )ANTHEM(?= as primary)", "OTHER", text).replace("with the first plan's payment", "with OTHER's payment")


def _mine(w: World) -> list[dict]:
    return [f for f in w.rows("COALESCE(stale, 0) = 0") if (f["patient_control_number"] or "").startswith(PCN[:9]) or f["ema_link"] == LINK]


def _told(w: World, words: bool = True) -> list[tuple]:
    """Each item of the visit as the list and its page give it. The other plan's own items count by what they are and what they are worth: another
    insurer has other days to answer by."""
    answered = dict(w.store.conn.execute("SELECT line_key, claim_status_code FROM lines").fetchall())
    seconds = {f["finding_id"] for f in _mine(w) if answered.get(f["line_key"]) in ("2", "20")}
    out = []
    for f in _mine(w):
        what = (f["signal"], f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"], f["recovered_cents"])
        if f["finding_id"] not in seconds:
            out.append(what)
            continue
        out.append((*what, f["appeal_deadline"], f["closes_on"]))
        if not words:
            continue
        page = story.explain(w.store.conn, f["finding_id"], today=TODAY)
        step = page["next_step"] or {}
        out[-1] += (_plain(f["title"]), _plain(f["hint"]), _plain(f["state_basis"])[:120], _plain(page["verdict"]["sentence"]), _plain(step.get("action")),
                    *map(_plain, step.get("steps") or []), *map(_plain, page.get("why_unpaid") or []))
    return sorted(out, key=str)


def _twice(tmp_path, kind: str, tell) -> dict[str, World]:
    """The story with another insurer as the other plan, and with the insurer's own: {"two insurers": its store, "two plans": its store}."""
    got = {}
    for name, other in (("two insurers", HUMANA), ("two plans", ANTHEM)):
        w = got[name] = _world(tmp_path / name.replace(" ", "_"), kind)
        tell(w, other)
        w.run("r9", TODAY)
    return got


# what a second plan refuses -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("left", list(LEFT))
@pytest.mark.parametrize("name", list(REASONS))
def test_a_share_the_second_plan_refuses_is_the_work_it_would_be_from_another_insurer(tmp_path, name, left, kind):
    why, remark = REASONS[name]
    got = _twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=LEFT[left], codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second(why, remark), "20260505")))
    told = {k: _told(w, words=name not in COPIES) for k, w in got.items()}
    assert told["two plans"] == told["two insurers"]
    if name in ("OA-18", "CO-16 MA04", "CO-29", "CO-97", "PR-227 N179", "CO-22"):
        assert [x[2:5] for x in told["two plans"]] == [("work_now", "open", 2600 if left == "a part" else 13000)]


SINCE = {
    "then paid": lambda w, other, first: w.remit(_second(paid=SHARE, ctl="PW3"), "20260601"),
    "then paid in part": lambda w, other, first: w.remit(_second(paid={CODE: ("10.00", "10.00", "CAS*OA*23*184.00~CAS*CO*45*16.00~")}, ctl="PW3"), "20260601"),
    "then refused as a copy": lambda w, other, first: w.remit(_second("OA*18", ctl="PW3"), "20260601"),
    "then refused for good": lambda w, other, first: w.remit(_second("PR*96", ctl="PW3"), "20260601"),
    "then put on the patient": lambda w, other, first: w.remit(_second(paid=DEDUCTIBLE, ctl="PW3"), "20260601"),
    "then the first plan pays it all": lambda w, other, first: w.remit(_answer(paid=PAID, codes=ONE, ctl="PQ2"), "20260601", *other),
    "then the first plan answers again": lambda w, other, first: w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ2"), "20260601", *other),
    "then the first plan takes its answer back": lambda w, other, first: w.remit(_reversed(first), "20260601", *other),
    "then the first plan takes its answer back and refuses": lambda w, other, first: w.remit(_reversed(first) + _answer("CO*50", codes=ONE, ctl="PQ1"), "20260601", *other),
}


@pytest.mark.parametrize("left", list(LEFT))
@pytest.mark.parametrize("name", FEW)
@pytest.mark.parametrize("since", list(SINCE))
def test_what_either_plan_answers_since_reads_as_two_insurers_answers_do(tmp_path, since, name, left, kind):
    why, remark = REASONS[name]

    def tell(w, other):
        w.remit(_answer(paid=LEFT[left], codes=ONE, ctl="PQ1"), "20260402", *other)
        w.remit(_second(why, remark), "20260505")
        SINCE[since](w, other, LEFT[left])
    told = {k: _told(w, words=name not in COPIES and since != "then refused as a copy") for k, w in _twice(tmp_path, kind, tell).items()}
    assert told["two plans"] == told["two insurers"]


# what a second plan paid and took back --------------------------------------------------------------------------------------------
SHARE_PAID = ("26.00", "CAS*OA*23*184.00~")
NOTHING_LEFT = ("0.00", "CAS*OA*23*210.00~")                    # the first plan's payment covers all this one allows
AS_IF_FIRST = ("90.00", "CAS*CO*45*80.00~CAS*PR*1*40.00~")
REFUSED = ("0.00", "CAS*CO*97*26.00~CAS*OA*23*184.00~")


def _line(paid: str, cas: str, ctl: str = "PQ2") -> list[str]:
    return [clm(NEXT, "2", "210.00", paid, sv(CODE, "210.00", paid, 1, cas, VISIT_DAY), who=who(900), payer_ctl=ctl, dos=VISIT_DAY)]


def _back(paid: str, cas: str) -> list[str]:
    return _turned(paid, cas, ctl="PQ2", pcn=NEXT)


# {what the second plan did: (the day, its claims (None: withheld from a check), what EMA posts of them)}
TOOK_BACK = {
    "paid and reversed": [("20260505", _line(*SHARE_PAID), 26.0), ("20260601", _back(*SHARE_PAID), -26.0)],
    "paid and withheld": [("20260505", _line(*SHARE_PAID), 26.0), ("20260601", None, -26.0)],
    "paid, reversed, the first plan covers it": [("20260505", _line(*SHARE_PAID), 26.0), ("20260601", _back(*SHARE_PAID) + _line(*NOTHING_LEFT, ctl="PQ3"), -26.0)],
    "paid, reversed, refused": [("20260505", _line(*SHARE_PAID), 26.0), ("20260601", _back(*SHARE_PAID) + _line(*REFUSED, ctl="PQ3"), -26.0)],
    "paid, reversed, paid again": [("20260505", _line(*SHARE_PAID), 26.0), ("20260601", _back(*SHARE_PAID) + _line(*SHARE_PAID, ctl="PQ3"), 0.0)],
    "paid twice, one reversed": [("20260505", _line(*SHARE_PAID), 26.0), ("20260520", _line(*SHARE_PAID, ctl="PQ3"), 26.0), ("20260601", _back(*SHARE_PAID), -26.0)],
    "paid as if first, reversed, paid the share": [("20260505", _line(*AS_IF_FIRST), 90.0), ("20260601", _back(*AS_IF_FIRST) + _line(*SHARE_PAID, ctl="PQ3"), -64.0)],
    "paid as if first, reversed, the first plan covers it": [("20260505", _line(*AS_IF_FIRST), 90.0), ("20260601", _back(*AS_IF_FIRST) + _line(*NOTHING_LEFT, ctl="PQ3"), -90.0)],
}
LEFTS = {**LEFT, "nothing": {CODE: ("130.00", "130.00", "CAS*CO*45*80.00~")}}


@pytest.mark.parametrize("ema", ["no report", "posted", "takeback not posted"])
@pytest.mark.parametrize("left", list(LEFTS))
@pytest.mark.parametrize("did", list(TOOK_BACK))
def test_a_payment_the_second_plan_took_back_is_never_netted_against_the_first_plans(tmp_path, did, left, ema):
    """The first plan's payment stood, so the second plan's takeback read as a duplicate returned and its item closed (30 Dec 2026)."""
    first = LEFTS[left]

    def tell(w, other):
        ema_reports.ensure_schema(w.store.conn)
        name = "Humana" if other is HUMANA else F.PAYERS["bcbs"]
        both = dict(primary=name, secondary=F.PAYERS["bcbs"])
        w.remit(_answer(paid=first, codes=ONE, ctl="PQ1"), "20260402", *other)
        rows = [charge(LINK, CODE, 210.0, status="Resolved/Paid", **both, **OF), pay(LINK, f"TRACE{w.n:09d}", float(first[CODE][0]), CODE, posted=dt.date(2026, 4, 4), payer=name, **both, **OF),
                adj(LINK, "CO-45", 80.0, CODE, posted=dt.date(2026, 4, 4), contractual=True, payer=name, **OF)]
        for on, claims, cents in TOOK_BACK[did]:
            _withheld(w, on, "26.00") if claims is None else w.remit(claims, on)
            if cents >= 0 or ema == "posted":
                rows.append(pay(LINK, f"TRACE{w.n:09d}", cents, CODE, posted=dt.datetime.strptime(on, "%Y%m%d").date() + dt.timedelta(days=2), payer=F.PAYERS["bcbs"], **both, **OF))
        if ema != "no report":
            load(w.store, ema_ledger.Ledger.open(str(w.tmp / "ema_ledger.sqlite")), w.tmp, [*rows, later(posted=dt.date(2026, 6, 15))], None)
    got = {k: _told(w) for k, w in _twice(tmp_path, "compact" if ema == "no report" else "file", tell).items()}
    assert got["two plans"] == got["two insurers"]
    if did in ("paid and reversed", "paid and withheld"):
        assert [x[2] != "done" for x in got["two plans"] if x[0] == "TAKEBACK"] == [True]


def test_the_first_plans_payment_taken_back_is_not_made_good_by_the_second_plans(tmp_path, kind):
    """The second plan's payment of the copay stood as the newest payment of the visit, and the first plan's takeback of the whole read as a duplicate returned."""
    got = _twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_line(*SHARE_PAID), "20260505"),
                                                   w.remit(_reversed(FIRST), "20260601", *other)))
    told = {k: _told(w) for k, w in got.items()}
    assert told["two plans"] == told["two insurers"]
    assert [(x[0], x[2]) for x in told["two plans"]] == [("TAKEBACK", "work_now")]


# what the first plan owes ---------------------------------------------------------------------------------------------------------
ALSO = {"17110": ("72.00", "90.00", "CAS*CO*45*50.00~CAS*PR*2*18.00~")}
OWES = {
    "a short payment": lambda: _answer(paid={CODE: ("80.00", "100.00", "CAS*CO*45*110.00~CAS*PR*2*20.00~")}, codes=ONE, ctl="PQ1"),
    "a short amount on the patient": lambda: _answer(paid={CODE: ("0.00", "100.00", "CAS*CO*45*110.00~CAS*PR*1*100.00~")}, codes=ONE, ctl="PQ1"),
    "a visit bundled beside a procedure": lambda: _answer("CO*97", paid=ALSO, ctl="PQ1"),
    "a visit refused beside a procedure": lambda: _answer("CO*16", "N706", paid=ALSO, ctl="PQ1"),
}
PAYS = {c: (s, s, f"CAS*OA*23*{o}~") for c, s, o in ((CODE, "20.00", "190.00"), ("17110", "18.00", "122.00"))}
ON_PATIENT = {c: ("0.00", s, f"CAS*OA*23*{o}~CAS*PR*1*{s}~") for c, s, o in ((CODE, "20.00", "190.00"), ("17110", "18.00", "122.00"))}
THE_SECOND = {
    "pays the share": lambda codes: _second(paid={c: v for c, v in PAYS.items() if c in codes}, codes=[x for x in _LINES if x[0] in codes]),
    "pays the share, under the same number": lambda codes: _second(paid={c: v for c, v in PAYS.items() if c in codes}, codes=[x for x in _LINES if x[0] in codes], pcn=PCN),
    "puts the share on the patient": lambda codes: _second(paid={c: v for c, v in ON_PATIENT.items() if c in codes}, codes=[x for x in _LINES if x[0] in codes]),
    "refuses it as a copy": lambda codes: _second("OA*18", codes=[x for x in _LINES if x[0] in codes]),
    "refuses it as bundled": lambda codes: _second("CO*97", codes=[x for x in _LINES if x[0] in codes]),
}
_LINES = ((CODE, "210.00"), ("17110", "140.00"))


@pytest.mark.parametrize("disputed", [True, False], ids=["disputed", "not worked"])
@pytest.mark.parametrize("then", list(THE_SECOND))
@pytest.mark.parametrize("owes", list(OWES))
def test_what_the_first_plan_owes_is_not_answered_by_the_second(tmp_path, owes, then, disputed, kind):
    """A biller disputes the first plan's short payment; the second plan's copay payment read as its answer: "the payer answered (paid $20.00) ... Close the
    item if that settles it" (30 Dec 2026)."""
    def tell(w, other):
        w.remit(OWES[owes](), "20260402")
        w.run("r1", "2026-04-10")
        for f in _mine(w) if disputed else ():
            if f["status"] == "open" and f["line_key"]:
                actions.apply_status(w.store.conn, f["finding_id"], "appealed", "sent", actor="Biller One", at="2026-04-12T15:00:00+00:00")
        w.store.conn.commit()
        w.remit(THE_SECOND[then]([CODE] if "short" in owes else [CODE, "17110"]), "20260505", *other)
    got = {}
    for name, w in _twice(tmp_path, kind, tell).items():
        got[name] = []
        for f in _mine(w):
            page = story.explain(w.store.conn, f["finding_id"], today=TODAY)
            own = w.store.conn.execute("SELECT claim_status_code FROM lines WHERE line_key = ?", (f["line_key"],)).fetchone()
            words = [_plain(str(x).replace("ANTHEM's second plan", "HUMANA")) for x in (page["verdict"]["sentence"], (page["next_step"] or {}).get("action"))]
            got[name].append((f["signal"], f["status"], f["work_state"], f["state_rule"], f["shortfall_cents"], *(words if own and own[0] == "1" else ())))
        got[name].sort(key=str)
    assert got["two plans"] == got["two insurers"]
    assert got["two plans"] or owes == "a short amount on the patient", "the first plan's own item stays"


# what EMA's reports hold of it: both plans under one name -------------------------------------------------------------------------
MAY = dt.date(2026, 5, 12)
IN_EMA = {
    "open": ("Payment Pending", lambda s, k: [], lambda s, k: [_ar(CODE, s, coverage="Secondary", status="Denied", **k)]),
    "paid by a check with no remittance": ("Resolved/Paid", lambda s, k: [pay(LINK, F.check_no(77), s, CODE, posted=MAY, payer=F.PAYERS["bcbs"], **k, **OF)], None),
    "paid in part by a check with no remittance": ("Resolved/Paid", lambda s, k: [pay(LINK, F.check_no(77), s * 0.3, CODE, posted=MAY, payer=F.PAYERS["bcbs"], **k, **OF)], None),
    "paid and taken back in EMA": ("Resolved/Paid", lambda s, k: [pay(LINK, F.check_no(77), s, CODE, posted=MAY, payer=F.PAYERS["bcbs"], **k, **OF),
                                                                  pay(LINK, F.check_no(78), -s, CODE, posted=dt.date(2026, 5, 20), payer=F.PAYERS["bcbs"], **k, **OF)], None),
    "paid by the patient": ("Resolved/Paid", lambda s, k: [patient_pay(s, CODE, posted=MAY, **OF)], None),
    "on the patient": ("Resolved/Paid", lambda s, k: [], lambda s, k: [_ar(CODE, s, party="Patient", coverage="Self-Pay", claim=None, link=None, status="-")]),
    "written off": ("Resolved/Other", lambda s, k: [adj(LINK, None, s, CODE, posted=MAY, **OF)], None),
    # (by EMA's posting rule, the day it posted the refusal: the payer still owes it)
    "written off by the refusal": ("Resolved/Other", lambda s, k: [adj(LINK, "CO-97", s, CODE, posted=dt.date(2026, 5, 7), contractual=True, payer=F.PAYERS["bcbs"], **k, **OF)], None),
    "sent again": ("Payment Pending", lambda s, k: [], lambda s, k: [_ar(CODE, s, coverage="Secondary", status="Payment Pending", action="Corrected Claim Submission Electronic", **k)]),
    "appealed": ("Denied", lambda s, k: [], lambda s, k: [_ar(CODE, s, coverage="Secondary", action="Initial Appeal Electronic", **k)]),
}


@pytest.mark.parametrize("left", list(LEFT))
@pytest.mark.parametrize("name", FEW)
@pytest.mark.parametrize("shows", list(IN_EMA))
def test_ema_names_both_plans_alike_and_the_remittances_tell_them_apart(tmp_path, shows, name, left):
    """EMA posts two plans of one insurer as one payer, the primary. The first plan's payment is no payment of the share, and the second's is."""
    status, more, ar = IN_EMA[shows]
    why, remark = REASONS[name]
    first, cents = LEFT[left], 26.0 if left == "a part" else 130.0

    def tell(w, other):
        ema_reports.ensure_schema(w.store.conn)
        primary = "Humana" if other is HUMANA else F.PAYERS["bcbs"]
        both = dict(primary=primary, secondary=F.PAYERS["bcbs"])
        w.remit(_answer(paid=first, codes=ONE, ctl="PQ1"), "20260402", *other)
        rows = [charge(LINK, CODE, 210.0, status=status, **both, **OF), pay(LINK, f"TRACE{w.n:09d}", float(first[CODE][0]), CODE, posted=dt.date(2026, 4, 4), payer=primary, **both, **OF),
                adj(LINK, "CO-45", 80.0, CODE, posted=dt.date(2026, 4, 4), contractual=True, payer=primary, **OF)]
        w.remit(_second(why, remark), "20260505")
        rows += [pay(LINK, f"TRACE{w.n:09d}", 0, CODE, posted=dt.date(2026, 5, 7), payer=F.PAYERS["bcbs"], **both, **OF), *more(cents, both)]
        load(w.store, ema_ledger.Ledger.open(str(w.tmp / "ema_ledger.sqlite")), w.tmp, [*rows, later(posted=dt.date(2026, 6, 15))],
             [*ar(cents, both), F.ar_row(aging=dt.date(2026, 6, 14), patient=2, svc=dt.date(2026, 3, 2), claim=F.claim_id(5), link=F.link_no(5))] if ar else None)
    got = {k: _told(w, words=name not in COPIES) for k, w in _twice(tmp_path, "file", tell).items()}
    assert got["two plans"] == got["two insurers"]
    assert got["two plans"] or shows in ("paid by a check with no remittance", "paid by the patient", "written off"), "the refusal is an item"
    if shows in ("paid by a check with no remittance", "paid by the patient", "on the patient"):
        assert all(x[2] == "done" for x in got["two plans"])


# the one step of its own: the second plan took its claim for a copy of the first plan's --------------------------------------------
def _sent(w: World, member: str, first: str = "XYZ100200300") -> None:
    """The claim files of the visit: to the first plan, and with its answer to the second, under the member ID `member`."""
    send(w.store, w.tmp, [clm837(PCN, [(CODE, 210.0, VISIT_DAY)], payer=ANTHEM, member=first)], "20260312")
    if member:
        send(w.store, w.tmp, [clm837(NEXT, [(CODE, 210.0, VISIT_DAY)], payer=ANTHEM, member=member, resp="S",
                                     other={"payer": ANTHEM, "resp": "P", "paid": 104.0, "left": 26.0, "pr": 26.0})], "20260410")


@pytest.mark.parametrize("member,action,how", [
    ("XYZ900800700", "Ask Anthem / BCBS to work this claim under the patient's second plan: it is no copy of the first plan's claim ($26.00).",
     "The claim went out with the second plan's own member ID, so nothing on it has to change: send Anthem / BCBS the first Anthem / BCBS plan's remittance of Apr 2, 2026"),
    ("XYZ100200300", "Send this claim again with the member ID of the patient's second plan: it went out with the first plan's, so Anthem / BCBS took it for a copy ($26.00).",
     "Put the second plan's ID on the patient's second insurance in EMA and send the claim again as second payer"),
    ("", "Look up which member ID this claim went out with: Anthem / BCBS took the second plan's claim for a copy of the first plan's ($26.00).",
     "The second plan's ID is on the claim: send Anthem / BCBS the first Anthem / BCBS plan's remittance of Apr 2, 2026"),
], ids=["its own member ID", "the first plan's member ID", "no claim file"])
def test_a_second_plan_that_took_its_claim_for_a_copy(tmp_path, member, action, how, kind):
    w = _world(tmp_path / "w", kind)
    w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402")
    w.remit(_second("OA*18"), "20260505")
    _sent(w, member)
    w.run("r9", TODAY)
    f, = _mine(w)
    page = story.explain(w.store.conn, f["finding_id"], today=TODAY)
    step = page["next_step"]
    assert (f["signal"], f["work_state"], f["shortfall_cents"], step["action"]) == ("DENIED_DUPLICATE_UNPAID", "work_now", 2600, action)
    assert step["steps"][0] == ("The patient has two plans with Anthem / BCBS. The first one answered on Apr 2, 2026: it paid $104.00 and left $26.00. This claim asked the "
                                "second one for that.")
    assert step["steps"][1].startswith(how)
    assert "The patient has only one plan with Anthem / BCBS: take the second one out of EMA and bill the patient the $26.00." in step["steps"]
    assert "two plans with Anthem / BCBS" in f["state_basis"] and "a copy of the first plan's claim" in f["state_basis"]
    assert not any(x in " ".join([step["action"], *step["steps"]]) for x in ("XYZ", "to find the first payment this denial points to"))


@pytest.mark.parametrize("payer,name", [(("HUMANA HEALTHY HORIZONS MEDICAID", "61103"), "a Medicaid plan"), (ANTHEM, "another plan")], ids=["Medicaid", "commercial"])
def test_the_share_a_medicaid_plan_refuses_is_never_billed_to_the_patient(tmp_path, payer, name, kind):
    w = _world(tmp_path / "w", kind)
    w.remit(usual("99214", "210.00", "130.00", 1), "20260303", *payer)
    w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *payer)
    w.remit(_second("OA*18"), "20260505", *payer)
    w.run("r9", TODAY)
    for f in _mine(w):
        step = story.explain(w.store.conn, f["finding_id"], today=TODAY)["next_step"] or {}
        assert ("bill the patient" in " ".join([step.get("action") or "", *(step.get("steps") or [])])) == (name == "another plan")
    assert len(_mine(w)) == (1 if name == "another plan" else len(_mine(w)))


def test_two_administrators_under_one_label_keep_their_own_names(tmp_path, kind):
    """Plans of many administrators share one group's label. Two different ones are two payers by name, and no page says "two plans" of them."""
    pages = {}
    for name, second in (("two", ("RIVERBEND BENEFIT ADMINISTRATORS", "RBA01")), ("one", ("TESTCARE BENEFIT ADMINISTRATORS", "TBA01"))):
        w = _world(tmp_path / name, kind)
        w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402", "TESTCARE BENEFIT ADMINISTRATORS", "TBA01")
        w.remit(_second("OA*18"), "20260505", *second)
        w.run("r9", TODAY)
        f, = _mine(w)
        page = story.explain(w.store.conn, f["finding_id"], today=TODAY)
        pages[name] = " ".join([f["hint"] or "", f["state_basis"], page["verdict"]["sentence"], page["next_step"]["action"], *page["next_step"]["steps"]])
        assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 2600)
    assert "two plans" not in pages["two"] and "aid by TESTCARE BENEFIT ADMINISTRATORS as primary" in pages["two"] and "first TESTCARE" not in pages["two"]
    assert "two plans with TESTCARE BENEFIT ADMINISTRATORS" in pages["one"]


# what is no second plan ------------------------------------------------------------------------------------------------------------
UNDONE = {
    "reversed with the new answer": lambda w, a, first: w.remit(_reversed(first) + a, "20260505"),
    "reversed before": lambda w, a, first: (w.remit(_reversed(first), "20260420"), w.remit(a, "20260505")),
    "withheld before": lambda w, a, first: (_withheld(w, "20260420", first[CODE][0], PCN), w.remit(a, "20260505")),
}
WAYS = [(x, y) for x in UNDONE for y in ("paid", "the deductible") if (x, y) != ("withheld before", "the deductible")]      # (nothing paid, nothing withheld)


@pytest.mark.parametrize("name", [k for k in REASONS if k != "PR-200"])
@pytest.mark.parametrize("undone,had", WAYS)
def test_an_insurer_that_takes_its_first_answer_back_has_one_plan(tmp_path, undone, had, name, kind):
    """It paid as the payer that pays first, took that back and refuses the visit as second payer: one plan that has changed its mind. Its refusal is
    the work it would be under claim status 1. It was on no list, and the takeback was none either, since the answer after it is the work."""
    why, remark = REASONS[name]
    first, got = {"paid": PAID, "the deductible": DEDUCTIBLE}[had], {}
    for status in ("1", "2"):
        w = _world(tmp_path / status, kind)
        w.remit(_answer(paid=first, codes=ONE, ctl="PQ1"), "20260402")
        UNDONE[undone](w, _answer(why, remark, status=status, ctl="PQ2", codes=ONE), first)
        det = w.run("r9", TODAY)
        assert not det._two_plans_facts()["second"]
        got[status] = sorted((f["signal"], f["work_state"], f["state_rule"], f["shortfall_cents"], f["appeal_deadline"], *(
            _plain(x) for x in (p["verdict"]["sentence"], p["next_step"]["action"], *p["next_step"]["steps"])))
            for f in _mine(w) for p in (story.explain(w.store.conn, f["finding_id"], today=TODAY),))
    assert got["2"] == got["1"]
    if name in FEW:
        assert [x[1] for x in got["2"] if x[0] != "TAKEBACK"] == ["work_now"]


def test_an_insurer_named_beside_another_first_payer_has_one_plan(tmp_path, kind):
    """Another insurer answered as the payer that pays first too: which plan the second answer is of is not known, and nothing is read apart."""
    w = _world(tmp_path / "w", kind)
    w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ0"), "20260401", *HUMANA)
    w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402")
    w.remit(_second("CO*16", "MA04"), "20260505")
    assert not w.run("r9", TODAY)._two_plans_facts()["second"]


@pytest.mark.parametrize("payer", [("KY MEDICARE TEST", "15102"), ANTHEM], ids=["Medicare", "another insurer"])
def test_medicare_has_no_second_plan(tmp_path, payer, kind):
    w = _world(tmp_path / "w", kind)
    w.remit(usual("99214", "210.00", "130.00", 1), "20260303", *payer)
    w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402", *payer)
    w.remit(_second("CO*16", "MA04"), "20260505", *payer)
    assert bool(w.run("r9", TODAY)._two_plans_facts()["second"]) == (payer is ANTHEM)


@pytest.mark.parametrize("cents", ["0.00", "26.00"], ids=["a refusal", "a payment"])
def test_the_second_plans_reversal_leaves_the_first_plans_deductible_standing(tmp_path, cents, kind):
    """Both answers carry the visit's whole charge, so the second plan's reversal read as the first plan's too: the share it had left was gone, and what the
    second plan refused after it was on no list."""
    was = _line(cents, "CAS*CO*16*210.00~" if cents == "0.00" else SHARE_PAID[1])
    back = _back(cents, "CAS*CO*16*210.00~" if cents == "0.00" else SHARE_PAID[1])
    got = _twice(tmp_path, kind, lambda w, other: (w.remit(_answer(paid=DEDUCTIBLE, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(was, "20260505"),
                                                   w.remit(back + _line(*REFUSED, ctl="PQ3"), "20260601")))
    told = {k: _told(w) for k, w in got.items()}
    assert told["two plans"] == told["two insurers"]
    assert [x[2:5] for x in told["two plans"] if x[2] != "done"] == [("work_now", "open", 13000)]


# the checks beside the list --------------------------------------------------------------------------------------------------------
def test_a_visit_another_insurer_paid_first_is_not_closed_by_that_payment(tmp_path, kind):
    """A second insurer refuses the visit's share as a copy; the first insurer's payment on its own claim number is what left that share, never what pays it."""
    got = {}
    for name, other in (("two insurers", HUMANA), ("two plans", ANTHEM)):
        w = _world(tmp_path / name.replace(" ", "_"), kind)
        w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402", *other)
        w.remit(_second("OA*18"), "20260505")
        w.run("r9", TODAY)
        f, = _mine(w)
        from remitwatch import states
        fx = states.facts_of(w.store.conn, [f], today=TODAY)[f["finding_id"]]
        got[name] = (f["work_state"], f["state_rule"], once.visit_paid_elsewhere(fx, lambda *a, **k: a))
    assert got["two plans"] == got["two insurers"] == ("work_now", "open", None)


def test_the_weekly_check_does_not_take_the_first_plans_payment_for_the_shares(tmp_path, kind):
    """The self-audit's test of a listing that wastes time: money that came for the item since. The first plan paid again after the refusal."""
    got = {}
    for name, w in _twice(tmp_path, kind, lambda w, other: (
            w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ1"), "20260402", *other), w.remit(_second("CO*16", "MA04"), "20260505"),
            w.remit(_answer(paid=FIRST, codes=ONE, ctl="PQ2"), "20260601", *other))).items():
        items = [f for f in _mine(w) if f["work_state"] == "work_now"]
        got[name] = [selfcheck.later_payments(w.store.conn, [dict(f)])[f["finding_id"]]["total"] for f in items]
    assert got["two plans"] == got["two insurers"] == [0]
