"""
The group an insurer files an answer under changes nothing that a biller does about it.

An answer that decides nothing (another insurer pays first, the patient has to answer, a paper is missing) comes under CO from one
insurer and under PR from the next. The rules read PR as the patient's own money in many places, and each place that forgot the exception was a
visit on no list, or on it twice (30 Dec 2026: a visit a second plan refused so was listed for both plans). So every situation here runs twice,
once under each group, and has to come out the same: the items, their states and amounts, and every sentence of their pages. Two differences are
allowed, because under PR the remittance puts the amount on the patient: who pays when the patient never answers, and the words for a visit
the patient has paid whole, which is settled either way.

Invented patients, claims and amounts only. Each situation runs on the server's store and on the compact one.
"""
from __future__ import annotations

import datetime as dt
import re

import pytest

from remitwatch import ema_ledger, ema_reports, every_dollar, selfcheck, story
from tests import ema_fixtures as F
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, usual, who
from tests.test_states import adj, charge, later, load, pay, patient_pay

PCN, NEXT, ELSEWHERE = "CB0000900C017", "CB0000900C024", "CB0000901C017"
VISIT = (("99214", "210.00"), ("17110", "140.00"))
HUMANA = ("HUMANA", "61101")
TODAY = "2026-06-20"

PAID = {"99214": ("130.00", "130.00", "CAS*CO*45*80.00~"), "17110": ("90.00", "90.00", "CAS*CO*45*50.00~")}
DEDUCTIBLE = {"99214": ("0.00", "130.00", "CAS*CO*45*80.00~CAS*PR*1*130.00~"), "17110": ("0.00", "90.00", "CAS*CO*45*50.00~CAS*PR*1*90.00~")}
FIRST = {"99214": ("104.00", "130.00", "CAS*CO*45*80.00~CAS*PR*2*26.00~"), "17110": ("72.00", "90.00", "CAS*CO*45*50.00~CAS*PR*2*18.00~")}


def _answer(why: str = "", remark: str = "", *, pcn: str = PCN, status: str = "1", ctl: str = "PW1", codes: tuple = VISIT, paid: dict | None = None,
            contract: bool = False, allows: str = "", on_claim: bool = False, bare: bool = False, prior: dict | None = None) -> list[str]:
    """One answer to the visit: every line refused for `why` ("CO*50"), but those of `paid` ({code: (paid, allowed, CAS segments)}).
    contract: the insurer's price stands first, and only the rest is refused. allows: what a refused line says it allowed all the same (AMT*B6),
    the whole charge ("charge") or the insurer's price ("price"). on_claim: the reason stands on the claim, and its lines say nothing. bare: the
    claim has no lines at all. prior: what another insurer's answer took off first (OA-23), {code: dollars}, and only the rest is refused."""
    rmk, body, total, got = f"LQ*HE*{remark}~" if remark else "", "", 0.0, 0.0
    for code, billed in codes:
        total += float(billed)
        if paid and code in paid:
            cents, allowed, cas = paid[code]
            got += float(cents)
            body += sv(code, billed, cents, 1, cas, "20260310", allowed=allowed)
            continue
        off = prior[code] if prior else (contract if isinstance(contract, dict) else {"99214": 80.0, "17110": 50.0})[code] if contract else 0.0
        cas = (f"CAS*{'OA*23' if prior else 'CO*45'}*{off:.2f}~" if off else "") + f"CAS*{why}*{float(billed) - off:.2f}~"
        body += sv(code, billed, "0.00", 1, "" if on_claim else cas, "20260310", **({"allowed": billed if allows == "charge" else PAID[code][1]} if allows else {})) + rmk
    return [clm(pcn, status, f"{total:.2f}", f"{got:.2f}", "" if bare else body, who=who(900), payer_ctl=ctl, dos="20260310",
                claim_cas=f"CAS*{why}*{total:.2f}~" + (f"MOA***{remark}~" if bare and remark else "") if on_claim or bare else "")]


def _taken_back() -> list[str]:
    body = "".join(sv(code, f"-{billed}", f"-{PAID[code][0]}", 1, "", "20260310") for code, billed in VISIT)
    return [clm(PCN, "22", "-350.00", "-220.00", body, who=who(900), payer_ctl="PW1", dos="20260310")]


SHARE = {"99214": ("26.00", "26.00", "CAS*OA*23*184.00~"), "17110": ("18.00", "18.00", "CAS*OA*23*122.00~")}
PART = {"99214": 184.0, "17110": 122.0}          # what the first insurer's payment and reduction took off, of which the second is told (OA-23)


def _share_taken_back() -> list[str]:
    body = "".join(sv(code, f"-{billed}", f"-{SHARE[code][0]}", 1, "", "20260310") for code, billed in VISIT)
    return [clm(PCN, "22", "-350.00", "-44.00", body, who=who(900), payer_ctl="PW1", dos="20260310")]


def _seen(w: World, day: str) -> None:
    w.run("r0", day)


# what happened around the answer (`a` gives it, under the group being tried)
SITUATIONS = {
    "alone": lambda w, a: w.remit(a(), "20260405"),
    "the whole claim": lambda w, a: w.remit(a(status="4"), "20260405"),
    "the whole claim, its reason on the claim": lambda w, a: w.remit(a(status="4", on_claim=True), "20260405"),
    "the whole claim, its reason on the claim and its price on the lines": lambda w, a: w.remit(a(status="4", on_claim=True, allows="price"), "20260405"),
    "as second payer, its reason on the claim": lambda w, a: (w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260402", *HUMANA), w.remit(a(status="2", on_claim=True), "20260505")),
    "beside a line it paid": lambda w, a: w.remit(a(paid={"17110": PAID["17110"]}), "20260405"),
    "after its contract's part": lambda w, a: w.remit(a(contract=True), "20260405"),
    "after its contract's part, at a price below its usual one": lambda w, a: w.remit(a(contract={"99214": 95.0, "17110": 60.0}), "20260405"),
    "after its contract's part, at a price above its usual one": lambda w, a: w.remit(a(contract={"99214": 65.0, "17110": 35.0}), "20260405"),
    "the whole claim, after its contract's part, at a price below its usual one": lambda w, a: w.remit(a(contract={"99214": 95.0, "17110": 60.0}, status="4"), "20260405"),
    "of a visit it had paid, after its contract's part, at a price below its usual one": lambda w, a: (
        w.remit(_answer(paid=PAID), "20260320"), w.remit(_taken_back() + a(contract={"99214": 95.0, "17110": 60.0}, ctl="PW2"), "20260405")),
    "with the whole charge as its allowed amount": lambda w, a: w.remit(a(allows="charge"), "20260405"),
    "with its price as its allowed amount": lambda w, a: w.remit(a(allows="price"), "20260405"),
    "the whole claim, with its price as its allowed amount": lambda w, a: w.remit(a(allows="price", status="4"), "20260405"),
    "after its contract's part, with its price as its allowed amount": lambda w, a: w.remit(a(allows="price", contract=True), "20260405"),
    "beside a line it paid, with the whole charge as its allowed amount": lambda w, a: w.remit(a(allows="charge", paid={"17110": PAID["17110"]}), "20260405"),
    "as first payer after another one paid, with the whole charge as its allowed amount": lambda w, a: (
        w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260402", *HUMANA), w.remit(a(allows="charge"), "20260505")),
    "of a visit it had paid, with the whole charge as its allowed amount": lambda w, a: (
        w.remit(_answer(paid=PAID), "20260320"), w.remit(_taken_back() + a(allows="charge", ctl="PW2"), "20260405")),
    "with the whole charge as its allowed amount, then paid": lambda w, a: (w.remit(a(allows="charge"), "20260405"), w.remit(_answer(paid=PAID, ctl="PW2"), "20260505")),
    "as second payer": lambda w, a: (w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260402", *HUMANA), w.remit(a(status="2"), "20260505")),
    "as second payer, under the next number": lambda w, a: (w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260402", *HUMANA), w.remit(a(pcn=NEXT, status="2"), "20260505")),
    "as first payer after another one paid": lambda w, a: (w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260402", *HUMANA), w.remit(a(), "20260505")),
    "after the first payer left it to the patient": lambda w, a: (w.remit(_answer(paid=DEDUCTIBLE, ctl="PQ1"), "20260402", *HUMANA), w.remit(a(status="2"), "20260505")),
    "before the first payer's payment": lambda w, a: (w.remit(a(), "20260405"), w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260505", *HUMANA)),
    "then paid": lambda w, a: (w.remit(a(), "20260405"), w.remit(_answer(paid=PAID, ctl="PW2"), "20260505")),
    "listed, then paid": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"), w.remit(_answer(paid=PAID, ctl="PW2"), "20260505")),
    "listed, then paid under the next number": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"), w.remit(_answer(paid=PAID, pcn=NEXT, ctl="PW2"), "20260505")),
    "listed, then the patient's deductible": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"), w.remit(_answer(paid=DEDUCTIBLE, ctl="PW2"), "20260505")),
    "then refused for another reason": lambda w, a: (w.remit(a(), "20260405"), w.remit(_answer("CO*50", "N115", ctl="PW2"), "20260505")),
    "listed, then refused for another reason": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"), w.remit(_answer("CO*50", "N115", ctl="PW2"), "20260505")),
    "then refused as a duplicate": lambda w, a: (w.remit(a(), "20260405"), w.remit(_answer("OA*18", "N522", ctl="PW2"), "20260505")),
    "after another reason": lambda w, a: (w.remit(_answer("CO*50", "N115", ctl="PW0"), "20260320"), w.remit(a(), "20260405")),
    "after another reason that was listed": lambda w, a: (w.remit(_answer("CO*50", "N115", ctl="PW0"), "20260320"), _seen(w, "2026-04-01"), w.remit(a(), "20260405")),
    "after its whole refusal": lambda w, a: (w.remit(_answer("CO*16", "N290", status="4", ctl="PW0"), "20260320"), w.remit(a(), "20260405")),
    "after its whole refusal that was listed": lambda w, a: (w.remit(_answer("CO*16", "N290", status="4", ctl="PW0"), "20260320"), _seen(w, "2026-04-01"), w.remit(a(), "20260405")),
    "the whole claim, after its whole refusal": lambda w, a: (w.remit(_answer("CO*16", "N290", status="4", ctl="PW0"), "20260320"), _seen(w, "2026-04-01"),
                                                             w.remit(a(status="4"), "20260405")),
    "twice": lambda w, a: (w.remit(a(), "20260405"), w.remit(a(ctl="PW2"), "20260505")),
    "listed, then once more": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"), w.remit(a(ctl="PW2"), "20260505")),
    "after another plan's whole refusal": lambda w, a: (w.remit(_answer("CO*109", status="4", ctl="PQ1"), "20260402", *HUMANA), w.remit(a(), "20260505")),
    "after another plan's whole refusal that was listed": lambda w, a: (w.remit(_answer("CO*109", status="4", ctl="PQ1"), "20260402", *HUMANA), _seen(w, "2026-04-20"),
                                                                        w.remit(a(), "20260505")),
    "listed, then another plan refuses it": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"), w.remit(_answer("CO*50", "N115", ctl="PQ2"), "20260505", *HUMANA)),
    "listed, then another plan pays it": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"), w.remit(_answer(paid=PAID, ctl="PQ2"), "20260505", *HUMANA)),
    "listed, then the visit under another number": lambda w, a: (w.remit(_answer("CO*50", "N115", codes=VISIT[:1]), "20260405"), _seen(w, "2026-04-20"),
                                                                 w.remit(a(pcn=ELSEWHERE, ctl="PW2", codes=VISIT[:1]), "20260505")),
    "of a visit it had paid": lambda w, a: (w.remit(_answer(paid=PAID), "20260320"), w.remit(_taken_back() + a(ctl="PW2"), "20260405")),
    "then the next payer paid a share and took it back": lambda w, a: (w.remit(a(ctl="PQ1"), "20260320", *HUMANA), w.remit(_answer(paid=SHARE, status="2"), "20260402"),
                                                                       w.remit(_share_taken_back(), "20260505")),
    "of a visit it had paid, then the next payer took its share back": lambda w, a: (
        w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260320", *HUMANA), w.remit(_answer(paid=SHARE, status="2"), "20260402"), w.remit(a(ctl="PQ2"), "20260415", *HUMANA),
        w.remit(_share_taken_back(), "20260505")),
    "of a visit it had paid, listed before": lambda w, a: (w.remit(_answer(paid=PAID), "20260320"), _seen(w, "2026-04-01"), w.remit(_taken_back() + a(ctl="PW2"), "20260405")),
    "a claim with no lines": lambda w, a: w.remit(a(bare=True, status="4"), "20260405"),
    "beside another insurer's part whose answer is not on file": lambda w, a: w.remit(a(prior=PART), "20260405"),
    "as second payer, after the first one's part": lambda w, a: (w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260402", *HUMANA), w.remit(a(status="2", prior=PART), "20260505")),
    "as first payer, after another one's part": lambda w, a: (w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260402", *HUMANA), w.remit(a(prior=PART), "20260505")),
    "of a share it had paid and took back": lambda w, a: (w.remit(_answer(paid=FIRST, ctl="PQ1"), "20260320", *HUMANA), w.remit(_answer(paid=SHARE, status="2"), "20260402"),
                                                          w.remit(_share_taken_back() + a(ctl="PW2", status="2", prior=PART), "20260505")),
    "after the patient's deductible": lambda w, a: (w.remit(_answer(paid=DEDUCTIBLE), "20260320"), w.remit(a(ctl="PW2"), "20260405")),
    "after the service was left to the patient for good": lambda w, a: (w.remit(_answer("PR*204"), "20260320"), w.remit(a(ctl="PW2"), "20260405")),
    "listed, then left to the patient for good": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"), w.remit(_answer("PR*204", ctl="PW2"), "20260505")),
    "then another plan refuses the whole claim": lambda w, a: (w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer("CO*16", "N290", status="4"), "20260505")),
    "then another plan refuses the whole claim and pays it": lambda w, a: (
        w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer("CO*16", "N290", status="4"), "20260505"), _seen(w, "2026-05-10"),
        w.remit(_answer(paid=PAID, ctl="PW2"), "20260601")),
    "then another plan refuses the whole claim and pays a little": lambda w, a: (
        w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer("CO*16", "N290", status="4"), "20260505"), _seen(w, "2026-05-10"),
        w.remit(_answer(paid=SHARE, status="2", ctl="PW2"), "20260601")),
    "listed, then another plan refuses the whole claim": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"),
                                                                       w.remit(_answer("CO*16", "N290", status="4", ctl="PQ2"), "20260505", *HUMANA)),
    "listed, then refused whole": lambda w, a: (w.remit(a(), "20260405"), _seen(w, "2026-04-20"), w.remit(_answer("CO*16", "N290", status="4", ctl="PW2"), "20260505")),
    "then the next plan wants the first one's answer": lambda w, a: (w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer("CO*16", "MA04"), "20260505")),
    "then the second payer wants the first one's answer": lambda w, a: (w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer("CO*16", "MA04", status="2"), "20260505")),
    "then the next plan says another one pays first": lambda w, a: (w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer("CO*22"), "20260505")),
    "then the next plan had no coverage": lambda w, a: (w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer("PR*27"), "20260505")),
    "then the next plan leaves it to the patient": lambda w, a: (w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer("PR*204"), "20260505")),
    "then the second payer leaves it to the patient": lambda w, a: (w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer("PR*204", status="2"), "20260505")),
    "then the next plan leaves a deductible": lambda w, a: (w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer(paid=DEDUCTIBLE), "20260505")),
    "then the second payer leaves a deductible": lambda w, a: (w.remit(a(ctl="PQ1"), "20260402", *HUMANA), w.remit(_answer(paid=DEDUCTIBLE, status="2"), "20260505")),
    "after another plan left it to the patient": lambda w, a: (w.remit(_answer("PR*204", ctl="PQ1"), "20260402", *HUMANA), w.remit(a(), "20260505")),
    "after another plan left it to the patient, its contract's part first": lambda w, a: (
        w.remit(_answer("PR*204", ctl="PQ1"), "20260402", *HUMANA), w.remit(a(contract=True), "20260505")),
    "as second payer after another plan left it to the patient": lambda w, a: (w.remit(_answer("PR*204", ctl="PQ1"), "20260402", *HUMANA), w.remit(a(status="2"), "20260505")),
}


def _pages(w: World) -> dict:
    """{item: (its state and amounts, every sentence of its page and of its row in the list)}, the group's name taken out of the words."""
    out = {}
    for r in w.rows("substr(patient_control_number,1,9) IN (?,?)", PCN[:9], ELSEWHERE[:9]):
        page = story.explain(w.store.conn, r["finding_id"], today=TODAY)
        page = page.get("explain", page)
        n = page["next_step"]
        words = [r["title"], r["state_basis"] or "", page["verdict"]["sentence"], n["action"], *n["steps"], story.list_line(r, n, TODAY),
                 *(f"the visit's money: {k} {v}" for k, v in page["story"]["balance"].items() if k != "checks"),
                 # (two reasons EMA posted on one day stand in the order of their codes)
                 *sorted(f"on {x['date']}: {x['text'].replace('PR-', 'CO-')}" for x in page["story"]["rows"])]
        if r["state_rule"] in ("settled_by_patient", "moved_to_patient"):
            assert n["action"].startswith("Nothing to do: Settled by the patient"), n["action"]
            r["state_rule"], words = "the patient paid it", [r["title"]]
        out[r["signal"], r["procedure_code"] or "", r["payer_group"], r["patient_control_number"]] = (
            tuple(r[k] for k in ("carc", "rarc", "shortfall_cents", "work_state", "state_rule", "appeal_deadline", "actionable", "recovered_cents")),
            # (a write-off's pattern is named by the reason EMA wrote the money off with: its own CO-45 where the refusal's is a PR with no amount)
            [re.sub(r"Accept this pattern \(.*?\)", "", x.replace("PR-", "CO-")) for x in [r["hint"] or "", *words] if not x.startswith("They do not answer: ")],
            [x for x in words if x.startswith("They do not answer: ")])
    return out


def _account(w: World) -> dict:
    """What the money account says of the store: where every dollar went, in what state the open ones are held, what is proved, what nobody works.
    (Which of two plans' items on one service it names as the holder is by chance.)"""
    a = every_dollar.account(w.store.conn, TODAY)
    assert a["checks"] == {}, a["checks"]
    co = lambda x: x.replace("PR-", "CO-") if isinstance(x, str) else x     # noqa: E731
    return {"gap": sorted(sorted((k, str(co(v))) for k, v in g.items()) for g in a["gap"]),
            **{part: {tuple(map(co, k)) if isinstance(k, tuple) else k: v for k, v in a[part].items()} for part in ("places", "open", "proved_by")}}


def _audit(w: World) -> dict:
    """What the weekly self-audit says of the store: its figures for each kind of money, and each line it looked for, with whether an item holds it."""
    c = w.store.conn
    a = selfcheck.self_audit(c, today=TODAY, force=True)
    aid = c.execute("SELECT audit_id FROM selfcheck_audits ORDER BY today DESC, at DESC LIMIT 1").fetchone()[0]
    lines = c.execute("SELECT list, key, category, cents, deadline, finding_id IS NOT NULL FROM selfcheck_audit_items WHERE audit_id = ?", (aid,)).fetchall()
    lines = sorted((which, key if "|" in key else "", *rest) for which, key, *rest in lines)        # (an item's own id differs with its file)
    return {"figures": re.sub(r"\bPR-", "CO-", str(a["rows"])), "coverage": a["coverage"], "precision": a["precision"], "lines": lines}


def _unlisted(w: World) -> tuple[dict, dict]:
    """The same two reports had no item held any of it: what each of them would say was missed."""
    w.store.conn.execute("DELETE FROM findings")
    w.store.conn.commit()
    return _account(w), _audit(w)


REASONS = pytest.mark.parametrize("carc,remark,kind", [("22", "", "file"), ("227", "N179", "compact"), ("16", "MA04", "compact"), ("A1", "N480", "file"),
                                                       ("19", "N668", "compact"), ("32", "N375", "file")],
                                  ids=["another insurer first", "the patient has to answer", "whose payment came first", "the other insurer's EOB",
                                       "a work injury", "the form for a dependent"])


def _same(got: dict) -> None:
    assert got["CO"]
    assert {k: v[:2] for k, v in got["PR"].items()} == {k: v[:2] for k, v in got["CO"].items()}


@REASONS
@pytest.mark.parametrize("name", list(SITUATIONS))
def test_the_same_answer_under_either_group_is_the_same_work(tmp_path, name, carc, remark, kind):
    got, money, audit, none = {}, {}, {}, {}
    for group in ("CO", "PR"):
        (tmp_path / group).mkdir()
        w = World(tmp_path / group, kind)
        w.remit(usual("99214", "210.00", "130.00", 1) + usual("17110", "140.00", "90.00", 200), "20260301")
        SITUATIONS[name](w, lambda **kw: _answer(f"{group}*{carc}", remark, **kw))  # noqa: B023
        w.run("r9", TODAY)
        got[group], money[group], audit[group], none[group] = _pages(w), _account(w), _audit(w), _unlisted(w)
        w.store.close()
    _same(got)
    assert money["PR"] == money["CO"]
    assert audit["PR"] == audit["CO"]
    assert none["PR"] == none["CO"]
    # the last resort is the one thing the group decides, and only where the patient's silence is what holds the claim
    for group, page in got.items():
        for _state, _words, silent in page.values():
            assert all(("bill the patient" in x) == (group == "PR") for x in silent) and (not silent or carc in ("227", "19", "32")), silent


# two plans of one insurer: the first plan's answer, then the second's on the claim that was sent on to it, under its next number or the same one
SECOND_PLAN = {f"after its {what}, under {how}": (first, pcn) for what, first in (("deductible", DEDUCTIBLE), ("payment", FIRST))
               for how, pcn in (("the next number", NEXT), ("the same number", PCN))}


@REASONS
@pytest.mark.parametrize("name", list(SECOND_PLAN))
def test_one_insurers_second_plan_is_read_alike(tmp_path, name, carc, remark, kind):
    """The share the patient's second plan with an insurer refuses is an item under either group, and both reports read it alike."""
    got, money, audit, none = {}, {}, {}, {}
    first, pcn = SECOND_PLAN[name]
    for group in ("CO", "PR"):
        (tmp_path / group).mkdir()
        w = World(tmp_path / group, kind)
        w.remit(usual("99214", "210.00", "130.00", 1) + usual("17110", "140.00", "90.00", 200), "20260301")
        w.remit(_answer(paid=first), "20260320")
        w.remit(_answer(f"{group}*{carc}", remark, pcn=pcn, status="2", ctl="PW2"), "20260505")
        w.run("r9", TODAY)
        got[group], money[group], audit[group], none[group] = _pages(w), _account(w), _audit(w), _unlisted(w)
        w.store.close()
    assert got["CO"] and {k: v[:2] for k, v in got["PR"].items()} == {k: v[:2] for k, v in got["CO"].items()}
    assert (money["PR"], audit["PR"], none["PR"]) == (money["CO"], audit["CO"], none["CO"])


@REASONS
def test_a_g2211_is_asked_for_or_left_out_alike(tmp_path, carc, remark, kind):
    """The add-on G2211 is pursued on its own only where the insurer usually pays it and the answer wants something corrected. The visit beside it was paid."""
    got, money, audit, none = {}, {}, {}, {}
    for group in ("CO", "PR"):
        (tmp_path / group).mkdir()
        w = World(tmp_path / group, kind)
        w.remit(usual("G2211", "40.00", "16.00", 300, n=14) + usual("99214", "210.00", "130.00", 1), "20260301")
        for status, claim, day in (("1", PCN, "20260405"), ("4", ELSEWHERE, "20260406")):
            w.remit(_answer(f"{group}*{carc}", remark, pcn=claim, status=status, ctl=f"PW{status}", codes=(("99214", "210.00"), ("G2211", "40.00")),
                            paid={"99214": PAID["99214"]} if status == "1" else None), day)
        w.run("r9", TODAY)
        got[group], money[group], audit[group], none[group] = _pages(w), _account(w), _audit(w), _unlisted(w)
        w.store.close()
    _same(got)
    assert money["PR"] == money["CO"]
    assert audit["PR"] == audit["CO"]
    assert none["PR"] == none["CO"]


# what EMA's own reports hold of the refused visit ---------------------------------------------------------------------------------
LINK, SERVED, NAME = F.link_no(900), dt.date(2026, 3, 10), "TEST, PATIENT900"
ANSWERED, SINCE = dt.date(2026, 4, 7), dt.date(2026, 5, 12)
OTHER = F.PAYERS["commercial"]
OF = dict(patient=NAME, svc=SERVED)


def _each(make) -> list[dict]:
    return [r for code, amount in VISIT for r in make(code, float(amount))]


def _ar(code: str, amount: float, **kw) -> dict:
    return F.ar_row(**{**dict(claim=PCN, link=LINK, svc=SERVED, cpt=code, current=amount, aging=dt.date(2026, 6, 14), patient=NAME, status="Denied"), **kw})


# {what EMA shows: (the status of its lines, its postings after the insurer's $0 answer, its A/R)}
IN_EMA = {
    "open with the insurer": ("Payment Pending", lambda c, m: [], lambda c, m: [_ar(c, m, status="Payment Pending")]),
    "denied": ("Denied", lambda c, m: [], lambda c, m: [_ar(c, m)]),
    "on the patient": ("Resolved/Paid", lambda c, m: [], lambda c, m: [_ar(c, m, party="Patient", coverage="Self-Pay", claim=None, link=None, status="-")]),
    "paid by the patient": ("Resolved/Paid", lambda c, m: [patient_pay(m, c, posted=SINCE, **OF)], None),
    "paid in part by the patient": ("Resolved/Paid", lambda c, m: [patient_pay(m / 2, c, posted=SINCE, **OF)],
                                    lambda c, m: [_ar(c, m / 2, party="Patient", coverage="Self-Pay", claim=None, link=None, status="-")]),
    "written off by a person": ("Resolved/Other", lambda c, m: [adj(LINK, None, m, c, posted=SINCE, **OF)], None),
    "written off with the answer": ("Resolved/Other", lambda c, m: [adj(LINK, "CO-45", m, c, posted=ANSWERED, contractual=True, **OF)], None),
    "paid by a check with no remittance": ("Resolved/Paid", lambda c, m: [pay(LINK, F.check_no(77), m * 0.6, c, posted=SINCE, **OF),
                                                                           adj(LINK, "CO-45", m * 0.4, c, posted=SINCE, contractual=True, **OF)], None),
    "moved to another insurer": ("Payment Pending", lambda c, m: [], lambda c, m: [_ar(c, m, claim=None, link=None, status="-", primary=OTHER)]),
    "sent again as a corrected claim": ("Payment Pending", lambda c, m: [], lambda c, m: [_ar(c, m, status="Payment Pending",
                                                                                              action="Corrected Claim Submission Electronic")]),
    "appealed": ("Denied", lambda c, m: [], lambda c, m: [_ar(c, m, action="Initial Appeal Electronic")]),
    "with a second insurer": ("Denied", lambda c, m: [], lambda c, m: [_ar(c, m, secondary=OTHER)]),
    "gone from the A/R": ("Resolved/Other", lambda c, m: [], lambda c, m: []),
}


@REASONS
@pytest.mark.parametrize("posted", ["with no reason", "under its reason"])
@pytest.mark.parametrize("name", list(IN_EMA))
def test_the_same_answer_under_either_group_is_the_same_work_beside_what_ema_shows(tmp_path, name, posted, carc, remark, kind):
    """EMA posts such an answer as a $0 payment, often with no reason, else under the remittance's own group."""
    status, more, ar = IN_EMA[name]
    got, money, audit, none = {}, {}, {}, {}
    for group in ("CO", "PR"):
        (tmp_path / group).mkdir()
        w = World(tmp_path / group, kind)
        ema_reports.ensure_schema(w.store.conn)
        lg = ema_ledger.Ledger.open(str(tmp_path / group / "ema_ledger.sqlite"))
        w.remit(usual("99214", "210.00", "130.00", 1) + usual("17110", "140.00", "90.00", 200), "20260301")
        w.remit(_answer(f"{group}*{carc}", remark), "20260405")
        zero = dict(posted=ANSWERED, reason=f"{group}-{carc}") if posted == "under its reason" else dict(posted=ANSWERED)
        rows = _each(lambda c, m: [charge(LINK, c, m, status=status, **OF), pay(LINK, f"TRACE{w.n:09d}", 0, c, status=status, **zero, **OF), *more(c, m)])  # noqa: B023
        load(w.store, lg, tmp_path / group, [*rows, later(posted=dt.date(2026, 6, 15))],
             [*_each(ar), F.ar_row(aging=dt.date(2026, 6, 14), patient=2, svc=dt.date(2026, 3, 2), claim=F.claim_id(5), link=F.link_no(5))] if ar else None)
        w.run("r9", TODAY)
        got[group], money[group], audit[group], none[group] = _pages(w), _account(w), _audit(w), _unlisted(w)
        lg.close()
        w.store.close()
    _same(got)
    assert money["PR"] == money["CO"]
    assert audit["PR"] == audit["CO"]
    assert none["PR"] == none["CO"]


# the answer among others, each posted in EMA with its check, and what was done between them: {name: (the remittances in their order, what EMA's
# reports hold besides, its A/R)}
REFUSED = lambda **kw: _answer("CO*50", "N115", ctl="PW0", **kw)        # noqa: E731
APRIL, MAY = dt.date(2026, 4, 14), dt.date(2026, 5, 12)
BEHIND = {"primary": OTHER, "secondary": F.PAYERS["bcbs"]}              # the insurer whose answer it is comes second in EMA
AMONG_OTHERS = {
    "after a refusal a person wrote off": (lambda a: [(REFUSED(), "20260320"), (a(ctl="PW2"), "20260505")], lambda c, m: [adj(LINK, None, m, c, posted=APRIL, **OF)], None),
    "after a refusal the patient paid": (lambda a: [(REFUSED(), "20260320"), (a(ctl="PW2"), "20260505")], lambda c, m: [patient_pay(m, c, posted=APRIL, **OF)], None),
    "before a refusal the patient paid half of": (lambda a: [(a(ctl="PW0"), "20260320"), (_answer("CO*50", "N115", ctl="PW2"), "20260505")], lambda c, m: [
        patient_pay(m / 2, c, posted=APRIL, **OF), adj(LINK, None, m / 2, c, posted=MAY, **OF)], None),
    "again, after an appeal": (lambda a: [(a(), "20260405"), (a(), "20260505")], lambda c, m: [], lambda c, m: [_ar(c, m, action="Initial Appeal Electronic")]),
    "again, after a corrected claim": (lambda a: [(a(), "20260405"), (a(ctl="PW2"), "20260505")], lambda c, m: [],
                                       lambda c, m: [_ar(c, m, action="Corrected Claim Submission Electronic")]),
    "as second payer, again, after a payment by paper check": (lambda a: [(_answer("CO*16", "MA04", status="2"), "20260405"), (a(ctl="PW2", status="2"), "20260505")], lambda c, m: [
        pay(LINK, F.check_no(77), m * 0.5, c, posted=dt.date(2026, 3, 25), payer=OTHER, **BEHIND, **OF)], lambda c, m: [_ar(c, m / 2, coverage="Secondary", **BEHIND)]),
    "as second payer, after a payment by paper check": (lambda a: [(a(status="2"), "20260505")], lambda c, m: [
        pay(LINK, F.check_no(77), m * 0.5, c, posted=dt.date(2026, 3, 25), payer=OTHER, **BEHIND, **OF)], lambda c, m: [_ar(c, m / 2, coverage="Secondary", **BEHIND)]),
    "then another insurer refuses the whole claim": (lambda a: [(a(ctl="PQ1"), "20260402", *HUMANA), (_answer("CO*16", "N290", status="4"), "20260505")], lambda c, m: [],
                                                     lambda c, m: [_ar(c, m)]),
    "then another insurer refuses the whole claim, as the second payer": (
        lambda a: [(a(ctl="PQ1"), "20260402", *HUMANA), (_answer("CO*16", "N290", status="4"), "20260505")], lambda c, m: [],
        lambda c, m: [_ar(c, m, coverage="Secondary", **BEHIND)]),
    "then another insurer refuses the whole claim, and a check pays a part": (
        lambda a: [(a(ctl="PQ1"), "20260402", *HUMANA), (_answer("CO*16", "N290", status="4"), "20260505")],
        lambda c, m: [pay(LINK, F.check_no(78), m * 0.2, c, posted=dt.date(2026, 6, 2), **OF)], None),
    "after a payment the insurer took back": (lambda a: [(_answer(paid=PAID), "20260320"), (_taken_back() + a(ctl="PW2"), "20260505")], lambda c, m: [], lambda c, m: [_ar(c, m)]),
}


@REASONS
@pytest.mark.parametrize("name", list(AMONG_OTHERS))
def test_the_same_answer_under_either_group_is_the_same_work_among_others(tmp_path, name, carc, remark, kind):
    remits, more, ar = AMONG_OTHERS[name]
    got, money, audit, none = {}, {}, {}, {}
    for group in ("CO", "PR"):
        (tmp_path / group).mkdir()
        w = World(tmp_path / group, kind)
        ema_reports.ensure_schema(w.store.conn)
        lg = ema_ledger.Ledger.open(str(tmp_path / group / "ema_ledger.sqlite"))
        w.remit(usual("99214", "210.00", "130.00", 1) + usual("17110", "140.00", "90.00", 200), "20260301")
        first = BEHIND if ar and _each(ar)[0:1] and _each(ar)[0]["Coverage Type"] == "Secondary" else {}
        rows = _each(lambda c, m: [charge(LINK, c, m, **first, **OF)])  # noqa: B023
        for claims, on, *who_ in remits(lambda **kw: _answer(f"{group}*{carc}", remark, **kw)):  # noqa: B023
            w.remit(claims, on, *who_)
            posted = dt.datetime.strptime(on, "%Y%m%d").date() + dt.timedelta(days=2)
            rows += _each(lambda c, m: [pay(LINK, f"TRACE{w.n:09d}", float(PAID[c][0]) if claims == _answer(paid=PAID) else 0, c, posted=posted,  # noqa: B023
                                            **{**first, **({"payer": OTHER} if who_ else {})}, **OF)])
        rows += _each(more)
        load(w.store, lg, tmp_path / group, [*rows, later(posted=dt.date(2026, 6, 15))],
             [*_each(ar), F.ar_row(aging=dt.date(2026, 6, 14), patient=2, svc=dt.date(2026, 3, 2), claim=F.claim_id(5), link=F.link_no(5))] if ar else None)
        w.run("r9", TODAY)
        got[group], money[group], audit[group], none[group] = _pages(w), _account(w), _audit(w), _unlisted(w)
        lg.close()
        w.store.close()
    _same(got)
    assert money["PR"] == money["CO"]
    assert audit["PR"] == audit["CO"]
    assert none["PR"] == none["CO"]


# {when the answer came: the insurers' answers (its own by `a`), each with its day, who gave it and what EMA posted of it for the visit's two services}
CREDITS = {
    "it had paid before": lambda a: [(_answer(paid=FIRST), "20260320", (), (104, 72)), (a(ctl="PW2"), "20260405", (), (0, 0))],
    "it had paid before, its reason on the claim": lambda a: [(_answer(paid=FIRST), "20260320", (), (104, 72)), (a(ctl="PW2", on_claim=True), "20260405", (), (0, 0))],
    "it had paid before, the whole claim": lambda a: [(_answer(paid=FIRST), "20260320", (), (104, 72)), (a(ctl="PW2", status="4"), "20260405", (), (0, 0))],
    "it had left a deductible": lambda a: [(_answer(paid=DEDUCTIBLE), "20260320", (), (0, 0)), (a(ctl="PW2"), "20260405", (), (0, 0))],
    "another insurer paid since": lambda a: [(a(), "20260320", (), (0, 0)), (_answer(paid=FIRST, ctl="PQ1"), "20260405", HUMANA, (104, 72))],
    "as second payer": lambda a: [(_answer(paid=FIRST, ctl="PQ1"), "20260320", HUMANA, (104, 72)), (a(status="2"), "20260405", (), (0, 0))],
    "as second payer, its reason on the claim": lambda a: [(_answer(paid=FIRST, ctl="PQ1"), "20260320", HUMANA, (104, 72)),
                                                           (a(status="2", on_claim=True), "20260405", (), (0, 0))],
    "a second insurer, refused first, had paid the share": lambda a: [(a(), "20260320", (), (0, 0)), (_answer(paid=SHARE, ctl="PQ1", status="2"), "20260405", HUMANA, (26, 18))],
}


@pytest.mark.parametrize("over", [24, 200], ids=["a little more", "far more"])
@pytest.mark.parametrize("carc,remark", [("22", ""), ("227", "N179"), ("A1", "N480")])
@pytest.mark.parametrize("name", list(CREDITS))
def test_whose_money_is_over_is_read_alike(tmp_path, name, carc, remark, over):
    """The patient paid more than the insurer that paid left them. Whose money that is does not turn on the group a later refusal of the insurer's is
    filed under: read as the patient's whole bill, it made the insurer the one that paid too much (30 Dec 2026)."""
    got = {}
    for group in ("CO", "PR"):
        (tmp_path / group).mkdir()
        w = World(tmp_path / group, "file" if over == 24 else "compact")
        ema_reports.ensure_schema(w.store.conn)
        lg = ema_ledger.Ledger.open(str(tmp_path / group / "ema_ledger.sqlite"))
        w.remit(usual("99214", "210.00", "130.00", 1) + usual("17110", "140.00", "90.00", 200), "20260301")
        rows = []
        for claims, day, payer, cents in CREDITS[name](lambda **kw: _answer(f"{group}*{carc}", remark, **kw)):  # noqa: B023
            w.remit(claims, day, *payer)
            on = dt.date(int(day[:4]), int(day[4:6]), int(day[6:]))
            rows += [pay(LINK, f"TRACE{w.n:09d}", c, code, posted=on, payer="Humana" if payer else F.PAYERS["bcbs"], **OF) for (code, _m), c in zip(VISIT, cents)]
        for (code, billed), off, share in zip(VISIT, (80, 50), (26 + over, 18)):
            rows += [charge(LINK, code, float(billed), status="Resolved/Paid", **OF), adj(LINK, "CO-45", off, code, posted=dt.date(2026, 4, 6), contractual=True, **OF),
                     patient_pay(share, code, posted=SINCE, **OF)]
        load(w.store, lg, tmp_path / group, [*rows, later(posted=dt.date(2026, 6, 15))], None)
        w.run("r9", TODAY)
        items = {(r["signal"], r["procedure_code"], r["payer_group"]): tuple(str(r[k]).replace("PR-", "CO-") for k in (
            "work_state", "state_rule", "shortfall_cents", "title", "state_basis")) for r in w.rows("ema_link = ? OR substr(patient_control_number,1,9) = ?", LINK, PCN[:9])}
        got[group] = items, _account(w), _audit(w)
        lg.close()
        w.store.close()
    assert got["PR"] == got["CO"]


# the checks that read the whole archive ---------------------------------------------------------------------------------------------
def _twins(tmp_path, kind, remits) -> dict:
    """{group: the store of the same remittances with that group}: `remits(w, group)` files them."""
    got = {}
    for group in ("CO", "PR"):
        (tmp_path / group).mkdir()
        w = got[group] = World(tmp_path / group, kind)
        remits(w, group)
    return got


@REASONS
def test_the_insurers_record_of_later_payments_counts_the_answer_alike(tmp_path, carc, remark, kind):
    """Six visits refused so, four of them paid since: 4 of 6 for the reason, by which the list ranks the next one. The two groups' records were
    not the same: the patient's group had none (30 Dec 2026)."""
    def remits(w, group):
        for n in range(6):
            pcn = f"CB000091{n}C017"
            w.remit(_answer(f"{group}*{carc}", remark, pcn=pcn, codes=VISIT[:1]), "20260405")
            if n < 4:
                w.remit(_answer(paid=PAID, pcn=pcn, ctl="PW2", codes=VISIT[:1]), "20260505")
        w.remit(usual("99213", "200.00", "90.00", 300, n=1), "20260901")
    from remitwatch import selfcheck
    got = {}
    for group, w in _twins(tmp_path, kind, remits).items():
        rates = selfcheck.recovery_rates(w.store.conn, save=False)
        got[group] = {level: {k: (v["n"], v["paid_n"], v["denied_cents"], v["paid_cents"], v["median_days"]) for k, v in rates["levels"][level].items()} for level in rates["levels"]}
        w.store.close()
    assert got["PR"] == got["CO"]
    assert got["PR"]["r"][carc][:2] == (6, 4)


def test_a_visit_left_to_the_patient_is_no_refusal_in_the_insurers_record(tmp_path):
    """A deductible, a service the plan leaves to the patient for good, and a question beside a copay: none of them is a refusal of the practice's."""
    from remitwatch import selfcheck
    w = World(tmp_path, "file")
    for n, cas in enumerate(("CAS*PR*1*210.00~", "CAS*PR*204*210.00~", "CAS*PR*227*180.00**3*30.00~")):
        w.remit([clm(f"CB000092{n}C017", "1", "210.00", "0.00", sv("99214", "210.00", "0.00", 1, cas, "20260310"), who=who(900 + n), payer_ctl=f"PX{n}", dos="20260310")], "20260405")
    w.remit(usual("99213", "200.00", "90.00", 300, n=1), "20260901")
    assert selfcheck.recovery_rates(w.store.conn, save=False)["cases"] == 0
    w.store.close()
