"""
A line refused as a duplicate (OA-18, CO-18) of another line of its own claim is the second or third lesion of one code, never a
copy of a payment nobody knows (the read of the list against its raw rows, 24 Dec 2026).

The item names what became of the claim's other lines of that code, counts every one of them paid whatever its modifier, and
says what gets the line paid: the note shows separate sites, and a request sets the lines apart (59, XS or 76, or one line with
units): a reopening at Original Medicare, or a redetermination by its day, and a corrected claim at any other payer. A note that
shows one site ends it. A whole claim refused as a copy, or a claim that billed the code once, keeps the step it had. Every
claim, member number, name, amount and date here is invented; each test runs on the server's store file and on the compact
in-memory store.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import appeals, routes, states, story  # noqa: E402
from tests.review3.r3helpers import clm, sv  # noqa: E402
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_expected_amounts import DOS, KINDS, KY, World, _with_clinician, ev, usual  # noqa: E402
from tests.review3.r3helpers import NPI  # noqa: E402

HUMANA = {"payer": "HUMANA", "payer_id": "61101"}
PLANS = {"medicare": (KY, "MB", ("MEDICARE KENTUCKY", "15102")), "humana": (HUMANA, "16", ("HUMANA", "61101"))}
CLAIM, LAB = "CB0000951C017", "CB0000952C017"
MEMBER, WHO = "Z00000951", ("PATIENT951", "TEST")
CODE, PRICE = "17263", 200.0            # a destruction, $200.00 at both plans
TODAY = "2026-05-20"


def line(code: str, price: float, mods: str = "", share: float | None = None, reason: str = "", units: int = 1) -> str:
    """One answered line charged twice its price: allowed at `share` of it (a fifth on the patient), or refused for `reason`
    ('OA*18')."""
    charge = price * 2 * units
    if reason:
        return sv(code, f"{charge:.2f}", "0.00", units, f"CAS*{reason}*{charge:.2f}~", DOS, mods=mods)
    got = price * units * (1.0 if share is None else share)
    return sv(code, f"{charge:.2f}", f"{got * 0.8:.2f}", units, f"CAS*CO*45*{charge - got:.2f}~CAS*PR*2*{got * 0.2:.2f}~", DOS,
              allowed=f"{got:.2f}", mods=mods)


def answer(plan: str, claim: str, *lines: str, who: tuple = WHO, member: str = MEMBER) -> str:
    text = "".join(lines)
    charge, total = (sum(float(s.split("*")[i]) for s in text.split("~") if s.startswith("SVC*")) for i in (2, 3))
    return clm(claim, "1", f"{charge:.2f}", f"{total:.2f}", text, who=f"{who[0]}*{who[1]}****MI*{member}", payer_ctl="PC" + claim[4:9],
               dos=DOS).replace("*0.00*12*", f"*0.00*{PLANS[plan][1]}*", 1)


def sent(w: World, tmp_path, plan: str, claim: str, *lines: tuple, who: tuple = WHO, member: str = MEMBER, day: str = "20260403") -> None:
    """The claim as sent: lines of (code, price, modifiers[, units])."""
    rows = [(x[0], f"{x[1] * 2:.2f}", DOS, x[2]) for x in lines]
    text = _with_clinician(clm837(claim, rows, payer=PLANS[plan][2], member=member, who=who), NPI)
    send(w.store, tmp_path, [text], day)


def world(tmp_path, kind: str, plan: str, *pairs: tuple) -> World:
    """A store with the plan's price of each code: 25 patients with one line of it, and two with two lines paid on one day (a code
    never paid twice in a day is a charge posted twice, not a second lesion)."""
    w = World(tmp_path, kind)
    claims = []
    for i, (code, price) in enumerate(((CODE, PRICE),) + pairs):
        claims += usual(code, f"{price * 2:.2f}", f"{price:.2f}", 100 + 40 * i, payer_cfi=PLANS[plan][1])
        claims += [answer(plan, f"CB{130 + 40 * i + k:07d}C017", line(code, price), line(code, price, "76", 0.5), who=(f"TWICE{i}{k}", "TEST"),
                          member=f"Z{800 + 10 * i + k:08d}") for k in range(2)]
    w.remit(claims, "20260320", **PLANS[plan][0])
    return w


def the_item(w: World, code: str = CODE) -> dict:
    got = w.rows("patient_control_number=? AND procedure_code=? AND status='open'", CLAIM, code)
    assert [r["signal"] for r in got] == ["DENIED_DUPLICATE_UNPAID"], [(r["signal"], r["shortfall_cents"]) for r in got]
    return got[0]


def drawer(w: World, r: dict) -> dict:
    return story.explain(w.store.conn, r["finding_id"], today=TODAY)


def request(w: World, r: dict) -> str | None:
    x = drawer(w, r)
    st = {"work_state": r["work_state"], "rule": r["state_rule"], "deadline": r["appeal_deadline"], "deadline_basis": r["deadline_basis"]}
    f = dict(r, evidence=ev(r))
    return routes.request_for(w.store.conn, f, st, dict(x["next_step"], route=states.route_of({"item": f, "outcome": {}}, st)), TODAY)[0]


# ============================================================================================ 1. the third of three lesions
@pytest.mark.parametrize("kind", KINDS)
def test_the_third_of_three_lines_names_the_two_paid_and_asks_medicare_for_a_reopening(tmp_path, kind):
    """Medicare answered three destructions of one claim (one plain, two with 76) on two remittances: a 76 line refused as a copy,
    then the plain one at half and the other 76 in full. Two of the three are paid, whatever their modifiers; the third is
    worth half, and the way to it is the note and a reopening that adds 59 or XS, never a search for a first payment."""
    w = world(tmp_path, kind, "medicare")
    sent(w, tmp_path, "medicare", CLAIM, (CODE, PRICE, ""), (CODE, PRICE, "76"), (CODE, PRICE, "76"))
    w.remit([answer("medicare", CLAIM, line(CODE, PRICE, "76", reason="OA*18"))], "20260421", **KY)
    w.remit([answer("medicare", CLAIM, line(CODE, PRICE, "", 0.5), line(CODE, PRICE, "76"))], "20260422", **KY)
    w.run(today=TODAY)
    r = the_item(w)
    assert (r["shortfall_cents"], r["work_state"], r["appeal_deadline"]) == (10000, "work_now", "2026-08-24"), r["deadline_basis"]
    assert r["title"] == f"{CODE} refused as a copy of another line of its own claim (18)"
    assert "2 of 3 units" in r["hint"], r["hint"]
    nxt = drawer(w, r)["next_step"]
    said = " ".join([nxt["action"]] + nxt["steps"])
    for words in ("3 separate sites", "reopening", "modifier 59 (or XS)", "one line with 3 units", "write it off", "2 of the 3 are paid",
                  "$80.00 on Apr 22, 2026", "$160.00 on Apr 22, 2026", "redetermination", "by Aug 24, 2026"):
        assert words in said, (words, said)
    assert "find the first payment" not in said and "corrected claim" not in said, said
    assert "build_packet" not in nxt["buttons"] and "mark_sent" in nxt["buttons"]
    assert "reopening" in appeals.next_step(dict(r)) and "3 separate sites" in appeals.next_step(dict(r))
    assert request(w, r) == "medicare_reopening"
    w.store.close()


# ================================================================================================ 2. the plans' corrected claim
@pytest.mark.parametrize("kind", KINDS)
def test_at_a_plan_the_second_line_takes_a_corrected_claim_that_sets_the_two_apart(tmp_path, kind):
    """Two biopsies of one ear, both billed 59: the plan paid one at half and refused the other as its copy. 59 sets nothing
    apart then: XS in its place, or 76, or one line with 2 units, on a corrected claim."""
    w = world(tmp_path, kind, "humana", ("69100", 120.0), ("17311", 700.0))
    sent(w, tmp_path, "humana", CLAIM, ("17311", 700.0, ""), ("69100", 120.0, "59,RT"), ("69100", 120.0, "59,RT"))
    w.remit([answer("humana", CLAIM, line("17311", 700.0), line("69100", 120.0, "59:RT", 0.5), line("69100", 120.0, "59:RT", reason="OA*18"))],
            "20260421", **HUMANA)
    w.run(today=TODAY)
    r = the_item(w, "69100")
    assert (r["shortfall_cents"], r["work_state"], r["actionable"]) == (6000, "work_now", "correct_and_resubmit")
    assert "1 of 2 units" in r["hint"], r["hint"]
    nxt = drawer(w, r)["next_step"]
    said = " ".join([nxt["action"]] + nxt["steps"])
    for words in ("2 separate sites", "corrected claim", "put XS in place of 59 on this line, or add 76", "one line with 2 units", "write it off"):
        assert words in said, (words, said)
    assert "reopening" not in said and "first payment" not in said, said
    assert "corrected claim" in appeals.next_step(dict(r)) and request(w, r) == "corrected_claim"
    w.store.close()


@pytest.mark.parametrize("mods, how", [([], "add modifier 59 (or XS)"), (["76"], "add modifier 59 (or XS)"), (["59"], "put XS in place of 59 on this line, or add 76"),
                                       (["XS"], "add modifier 76"), (["59", "76"], "put XS in place of 59")])
def test_the_modifier_named_is_one_the_line_does_not_carry(mods, how):
    from remitwatch import twin_lines
    assert twin_lines.tell_apart({"lines": 2, "units": 2, "mods": mods}).startswith(how)


# ============================================================================================ 3. nothing else on file yet
@pytest.mark.parametrize("kind", KINDS)
def test_where_the_other_lines_have_no_answer_on_file_the_item_says_so(tmp_path, kind):
    """One of the claim's three 17263 was refused as a copy; the other two and a biopsy of that claim have no answer on file. The
    line counts at half (the claim's own other lesions come first), and the item says what is still open on the claim."""
    w = world(tmp_path, kind, "medicare", ("11102", 90.0))
    sent(w, tmp_path, "medicare", CLAIM, (CODE, PRICE, ""), (CODE, PRICE, "76"), (CODE, PRICE, "76"), ("11102", 90.0, "59"))
    w.remit([answer("medicare", CLAIM, line(CODE, PRICE, "76", reason="OA*18"))], "20260421", **KY)
    w.run(today=TODAY)
    r = the_item(w)
    assert r["shortfall_cents"] == 10000 and "not on file" in r["hint"], (r["shortfall_cents"], r["hint"])
    nxt = drawer(w, r)["next_step"]
    said = " ".join([nxt["action"]] + nxt["steps"])
    assert "3 more lines of this claim have no answer on file" in said and "are paid" not in said, said
    w.store.close()


# ===================================================================================================== 4. what is no twin
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("billed, why", [(2, "both lines of the claim refused as copies"), (1, "the claim billed the code once")])
def test_a_whole_claim_called_a_copy_keeps_the_search_for_its_first_payment(tmp_path, kind, billed, why):
    w = world(tmp_path, kind, "humana")
    mods = ["", "59"][:billed]
    sent(w, tmp_path, "humana", CLAIM, *[(CODE, PRICE, m) for m in mods])
    w.remit([answer("humana", CLAIM, *[line(CODE, PRICE, m, reason="OA*18") for m in mods])], "20260421", **HUMANA)
    w.run(today=TODAY)
    got = w.rows("patient_control_number=? AND status='open'", CLAIM)
    assert got and all(r["actionable"] == "review" for r in got if r["signal"] == "DENIED_DUPLICATE_UNPAID"), why
    r = got[0]
    assert "twin" not in ev(r), why
    if r["signal"] == "DENIED_DUPLICATE_UNPAID":
        assert "find the first payment" in drawer(w, r)["next_step"]["action"], why
        assert request(w, r) == "claim_status_or_reprocess"
    w.store.close()


# ================================================================================================ 5. the laboratory's proof
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("read, proves", [(2, True), (1, False)])
def test_the_pathology_of_the_day_proves_the_sites_where_it_read_as_many_specimens(tmp_path, kind, read, proves):
    """Two biopsies of one ear, one refused as the other's copy. The patient's pathology bill of that day read two specimens: the
    step names it as the proof. One specimen read proves nothing, and nothing is said of it."""
    w = world(tmp_path, kind, "humana", ("69100", 120.0), ("88305", 60.0))
    sent(w, tmp_path, "humana", CLAIM, ("69100", 120.0, "59,LT"), ("69100", 120.0, "59,LT"))
    w.remit([answer("humana", CLAIM, line("69100", 120.0, "59:LT"), line("69100", 120.0, "59:LT", reason="OA*18")),
             answer("humana", LAB, line("88305", 60.0, "", units=read))], "20260421", **HUMANA)
    w.run(today=TODAY)
    r = the_item(w, "69100")
    said = " ".join(drawer(w, r)["next_step"]["steps"])
    assert ("2 specimens" in said) is proves, said
    w.store.close()


# ========================================================================================= 6. a supplement's share, in EMA only
def _emas_view(shared: bool, other: int) -> tuple[dict, dict]:
    from remitwatch import twin_lines
    twin = {"lines": 2, "units": 2, "mods": [], "twins": [[]], "open": 0, "rest_open": 0,
            "paid": [{"date": "2026-04-22", "cents": 16000, "allowed": 20000, "units": 1, "mods": [], "claim": CLAIM, "share": 4000}]}
    f = {"finding_id": "f" * 24, "signal": twin_lines.SIGNAL, "category": "denial", "expected_cents": 7000, "shortfall_cents": 7000,
         "procedure_code": CODE, "patient_control_number": CLAIM, "service_date": "2026-04-01", "payment_date": "2026-04-21",
         "paid_cents": 0, "evidence": {twin_lines.KEY: twin}, "work_state": "work_now", "hint": "A copy of another line"}
    row = {"kind": "ema", "same": False, "posted": "2026-05-02", "check": "INV-7", "payer": "A supplement", "group": "A supplement", "cents": other,
           "link": "L1", "svc": "2026-04-01", "cpt": CODE}
    o = {"covered": True, "shared_line": shared, "link": "L1", "lines": [("L1", CODE, "2026-04-01")], "facility": 0, "paid_after_same": 0,
         "paid_after_other": other, "payments": [row], "as_of": "2026-05-10", "balance": 0, "paid_before": 0}
    return f, o


@pytest.mark.parametrize("shared", [False, True], ids=["a line of its own", "both lesions on one line"])
@pytest.mark.parametrize("other, told", [(4000, False), (9000, True)])
def test_a_supplements_payment_of_the_paid_lines_share_is_no_payment_of_the_refused_one(shared, other, told):
    """EMA holds a supplement's $40.00: the patient's share of the lesion Medicare paid. It says nothing of the refused one. A
    supplement's $90.00 is more than that share, and is still a question."""
    import sqlite3
    from remitwatch import ema_checks as ec
    f, o = _emas_view(shared, other)
    got = ec.paid_in_ema(sqlite3.connect(":memory:"), [f], {f["finding_id"]: o})
    assert (f["finding_id"] in got) is told, got


# ================================================================================================================ 7. the letter
@pytest.mark.parametrize("kind", KINDS)
def test_the_letter_says_separate_lesions_and_never_that_nothing_was_paid(tmp_path, kind):
    w = world(tmp_path, kind, "humana")
    sent(w, tmp_path, "humana", CLAIM, (CODE, PRICE, ""), (CODE, PRICE, ""))
    w.remit([answer("humana", CLAIM, line(CODE, PRICE), line(CODE, PRICE, reason="OA*18"))], "20260421", **HUMANA)
    w.run(today=TODAY)
    r = the_item(w)
    pkt = appeals.build_packet({"finding": dict(r, evidence=ev(r)), "remit": {}, "claim": {}, "lines": [], "adjustments": []})
    text = " ".join(str(v) for v in pkt.values())
    assert "2 separate lesions" in text and "no payment was ever issued" not in text, text[:1500]
    assert "59 (or XS)" in text, text[:3000]
    w.store.close()
