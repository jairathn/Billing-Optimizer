"""
A second payer that has only the first payer's old answer (30 Dec 2026).

Medicare refuses a visit and sends the claim on. The supplement answers $0, for nothing was left to pay. Weeks later Medicare pays the
visit after all, leaves a share, and sends nothing on. Nobody asks the supplement again: its $0 read as its answer to that share, whatever
its day, and the share was on no list. An answer speaks only for what was left when it was given; what the first payer has left since is
open, and the second payer has to get the new remittance (Detector._snb_old_answer, second_payer.new_answer_needed).

On the way, whose money a posting in EMA is: the share of a pathology's other half (another claim of the day, with a share of its own), and
the first payer's own payment under another entry of EMA's payer list, had both stood for the second payer's.

Every row is invented. EMA's reports go through the real readers and the posting ledger, the Detector runs as the cycle runs it, and each
story runs on the server's file store, the compact in-memory store a serverless run works on, and that store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import actions, detect, states, story
from remitwatch import selfcheck as sc
from tests import ema_fixtures as F
from tests.test_837_sends import send
from tests.test_deductible_with_a_second_insurer import whole_claim_answer
from tests.test_detect_second_payer_more import MED835, NEXT, S, SUP, SVC, _env, ema_claim, ema_medicare, first_payer, late, patient_paid, w  # noqa: F401
from tests.test_ema_wiring import _remark, adj, charge, pay, remit
from tests.test_fx_837 import clm837
from tests.test_second_payer_read_by_hand import item, said, state
from tests.test_words_second_payers import second_835

D = dt.date
P = F.PAYERS
TODAY = "2026-07-10"
OPEN = "COALESCE(stale, 0) = 0 AND work_state IN ('work_now', 'waiting', 'cant_check')"
REFUSED = [(S, "99213", 150, 0, [("CO", "97", 150)])]
PAID = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
LEFT_8 = [(S, "99213", 150, 32, [("CO", "45", 110), ("PR", "2", 8)], {"allowed_cents": 4000})]
NOTHING = {"OA-23": [("OA", "23", 150)], "CO-45": [("CO", "45", 150)], "CO-96": [("CO", "96", 150)], "OA-96": [("OA", "96", 150)],
           "PR-204": [("PR", "204", 150)], "OA-23 CO-97": [("OA", "23", 100), ("CO", "97", 50)]}


def medicare(w, on, lines, *, status="1", k=0, **kw):
    """Medicare's answer of claim 8 of that day (k = 0: the one whose payment EMA posts); status 22 takes one back."""
    return first_payer(w, 8, paid_on=on, payer=MED835, trace=F.check_no(208 + k) if k else None, lines=lines, status=status, **kw)


def back(lines):
    """Those lines with every amount turned round, as a reversal gives them."""
    return [(svc, code, -charge_, -paid, [(g, c, -a) for g, c, a in adj_]) for svc, code, charge_, paid, adj_, *_x in lines]


def supplement(w, on, *adj_, paid=0, status="2", k=1, code="99213", charge_=150, payer=SUP):
    return second_835(w, k, on, [(S, code, charge_, paid, list(adj_))], status=status, payer=payer)


def posting(on, cents=0, *, k=1, cpt="99213", payer=SUP, check=None):
    """EMA's posting of the supplement's k-th remittance (or of a check no remittance on file has)."""
    return pay(F.link_no(8), check or F.check_no(700 + k), cents, cpt=cpt, svc=SVC, posted=on, payer=payer, patient=2, secondary=SUP, primary=P["medicare"])


def in_ema(*more, paid=72, co45=60, ends=D(2026, 7, 8)):
    return ema_medicare(8, posted=D(2026, 5, 3), paid=paid, co45=co45) + list(more) + [late(ends)]


def one(w):
    """The only open item, whatever its kind: the share is on the lists once."""
    got = w.items(OPEN)
    assert len(got) == 1 and got[0]["signal"] == "SECONDARY_NOT_BILLED", ([(f["signal"], f["work_state"]) for f in got], w.wiring())
    return got[0]


def none(w):
    got = w.items(OPEN)
    assert not got, [(f["signal"], f["work_state"], f["state_rule"], f["shortfall_cents"]) for f in got]


def agrees(w, *cents, today=TODAY):
    """The weekly self-audit reads the same by its own rules: these shares and no other are money still to recover, listed while their items
    are there, and gaps once they are taken away."""
    lines = lambda got: sorted(c for lst in ("listed", "gap", "held") for _k, _cat, c, _how in got[lst])        # noqa: E731
    got = w.audit(today)
    assert lines(got) == sorted(cents) and not got["gap"], got
    w.conn.execute("DELETE FROM findings WHERE signal = 'SECONDARY_NOT_BILLED'")
    w.conn.commit()
    got = w.audit(today)
    assert sorted(c for _k, _cat, c, _how in got["gap"]) == sorted(cents), got


# ============================================================ a $0 answer to the refusal
@pytest.mark.parametrize("status,why", [("1", "OA-23"), ("3", "OA-23"), ("4", "OA-23")] + [("2", x) for x in NOTHING])
@pytest.mark.parametrize("posted", [None, D(2026, 4, 12), D(2026, 5, 6)], ids=["not posted", "posted at once", "posted after Medicare paid"])
def test_a_zero_answer_to_the_refusal_is_no_answer_to_the_share_left_since(w, status, why, posted):
    """Whatever claim status and reason the supplement gave, and whenever EMA posted it: a remittance of Apr 10 cannot answer a payment of May 1."""
    medicare(w, "2026-03-20", REFUSED, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", *NOTHING[why], status=status)
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema(*([posting(posted)] if posted else [])))
    w.run(TODAY)
    f = one(w)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    verdict, action, steps, title, basis = said(w, TODAY)
    assert action.startswith(f"Send {MED835}'s new remittance to {SUP.title()} and ask it to process the coinsurance ($18.00) again") \
        or action.startswith(f"Send {MED835}'s new remittance to {SUP} and ask it to process the coinsurance ($18.00) again"), action
    assert "it answered on Apr 10, 2026, before" in action and "its remittance of Apr 10, 2026 paid $0" in basis, (action, basis)
    assert "answered before this payment came" in title and "never billed" not in title + verdict + action, title
    assert "the first payer's refusal, which that remittance replaces" in steps, steps
    assert f["hint"].endswith("new remittance") or "Ask" in f["hint"], f["hint"]
    agrees(w, 1800)


@pytest.mark.parametrize("group,carc", [("CO", "129"), ("OA", "18"), ("CO", "18"), ("OA", "B13")])
def test_a_copy_refused_since_is_no_answer_to_the_share_either(w, group, carc):
    """Medicare pays at last, and the supplement takes the claim that says so for a copy. Its old $0 was to the refusal: the share is still unasked, and the
    row was closed as answered (1 Jan 2027: one of six services of a visit, the other five paid)."""
    medicare(w, "2026-03-20", REFUSED, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", *NOTHING["OA-23"], k=1)
    medicare(w, "2026-05-01", PAID)
    supplement(w, "2026-05-20", (group, carc, 150), k=2)
    w.load(in_ema())
    w.run(TODAY)
    got = w.items(OPEN)
    assert [(f["carc"], f["work_state"], f["state_rule"], f["shortfall_cents"]) for f in got] == [(carc, "work_now", "open", 1800)], \
        [(f["signal"], f["carc"], f["work_state"], f["state_rule"]) for f in w.items("1=1")]
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    out = story.explain(w.conn, got[0]["finding_id"], today=TODAY)
    w.conn.row_factory = was
    step = out["next_step"]
    assert step["action"].startswith(f"Ask {SUP} to process the claim again with {MED835}'s remittance of May 1, 2026"), step["action"]
    assert f"{MED835} first refused this service on Mar 20, 2026, then paid $72.00 on May 1, 2026 and left $18.00" in got[0]["state_basis"], got[0]["state_basis"]
    assert ("no duplicate" in step["action"]) is (carc != "129") and "Read the reason" not in step["action"], step["action"]


@pytest.mark.parametrize("posted", ["the difference", "the whole new payment"])
def test_a_first_payment_put_right_since_is_told_as_it_stands(w, posted):
    """Medicare paid $70.00 and left $20.00, then put the claim right: that payment undone, $72.00 paid, $18.00 left. EMA holds the $70.00 and then the $2.00
    between the two, and the page of the supplement's refusal said that Medicare "paid its $2.00 as first payer" (1 Jan 2027: two rows of one visit)."""
    was = [(S, "99213", 150, 70, [("CO", "45", 60), ("PR", "2", 20)], {"allowed_cents": 9000})]
    medicare(w, "2026-03-20", was, k=1)
    medicare(w, "2026-05-01", back(was), status="22", k=2)
    medicare(w, "2026-05-01", PAID)
    supplement(w, "2026-05-20", ("OA", "250", 150), k=3)
    def put(check, cents, on):
        return pay(F.link_no(8), F.check_no(check), cents, cpt="99213", svc=SVC, posted=on, payer=P["medicare"], patient=2, secondary=SUP, primary=P["medicare"])
    whole = posted != "the difference"
    w.load(in_ema(put(209, 70, D(2026, 3, 25)), *([put(210, -70, D(2026, 5, 3))] if whole else []), paid=72 if whole else 2))
    w.run(TODAY)
    f, = w.items("COALESCE(stale, 0) = 0 AND carc = '250'")
    was_, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    said_ = story.explain(w.conn, f["finding_id"], today=TODAY)["verdict"]["sentence"]
    w.conn.row_factory = was_
    assert "paid its $72.00 as first payer, and this is the part it left" in said_ and "$2.00" not in said_, said_
    assert ("paid $70.00 on" in said_ and "took it back" in said_) is whole, said_


@pytest.mark.parametrize("case", ["two payments", "one payment", "another sum", "another service", "another payer"])
def test_only_two_payments_that_make_up_the_standing_answer_are_told_as_one(case):
    """What is left of one payment that was taken back in part is no second payment, nor are two sums that no answer on file explains."""
    row = {"line_key": "L1", "claim_key": "C1", "status": "1", "date": "2026-05-01", "svc": S, "code": "99214" if case == "another service" else "99213", "ocode": None,
           "paid": 7200 if case != "another sum" else 7100, "payer": "TESTCARE", "cfi": "CI", "adj": [], "cadj": [], "reversed_by": None}
    fx = {"item": {"line_key": "L1", "service_date": S, "procedure_code": "99213"}, "r835": {"rows": [row]}, "ema": {"lines": []}}
    group = states.row_group(row)[0]
    gone = {"n": 0, "kind": "back", "cents": 7000, "group": group, "payer": group, "date": "2026-03-20", "back_on": "2026-05-01"}
    left = {"n": 0 if case == "one payment" else 1, "kind": "first", "cents": 200, "group": group if case != "another payer" else "Cigna", "payer": group, "date": "2026-05-01"}
    by = {"back": [dict(gone)], "first": [dict(left)]}
    states._put_right(fx, by)
    told = {k: [m["cents"] for m in v] for k, v in by.items()}
    assert told == ({"back": [], "first": [7200]} if case == "two payments" else {"back": [7000], "first": [200]}), told


def test_nothing_left_said_of_the_share_itself_still_closes_the_copy(w):
    """The control: the supplement said nothing was left after Medicare had left the $18.00, and refuses only a second copy of that claim."""
    medicare(w, "2026-04-01", PAID)
    supplement(w, "2026-04-20", *NOTHING["OA-23"], k=1)
    supplement(w, "2026-05-20", ("CO", "129", 150), k=2)
    w.load(in_ema())
    w.run(TODAY)
    assert not [f for f in w.items("COALESCE(stale, 0) = 0 AND work_state = 'work_now' AND carc = '129'")], [(f["signal"], f["state_rule"]) for f in w.items("1=1")]


@pytest.mark.parametrize("payer,named", [(SUP, False), ("ROCK VALLEY MEDICARE SUPPLEMENT", True)])
def test_the_page_names_the_company_the_old_answer_came_from(w, payer, named):
    """EMA lists the supplement by one company's name, and its remittance carries another's: that one has the claim, so the page names it."""
    medicare(w, "2026-03-20", REFUSED, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", *NOTHING["OA-23"], payer=payer)
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema())
    w.run(TODAY)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    verdict, _action, steps, _title, _basis = said(w, TODAY)
    assert ("That answer came from ROCK VALLEY MEDICARE SUPPLEMENT." in verdict) is named, verdict
    assert ("take the claim number from that remittance and ask ROCK VALLEY MEDICARE SUPPLEMENT first" in steps) is named, steps
    assert "came from" not in verdict + steps or named, (verdict, steps)


@pytest.mark.parametrize("other", [5, 9])
@pytest.mark.parametrize("status", ["1", "2", "4"])
def test_beside_a_claim_another_second_payer_refused_as_a_whole(w, status, other):
    """The same share in a store that also holds a claim whose second payer refused it whole, naming no service: each is listed. The step that reads
    second payers' shares kept its list of refusals under a name it used again for such a claim, and stopped there, with every share after it (found
    on the practice's own data, 30 Dec 2026)."""
    first_payer(w, other)
    whole_claim_answer(w, [("CO", "16", 150)], n=other, trace=300)
    medicare(w, "2026-03-20", REFUSED, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", *NOTHING["OA-23"], status=status)
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema(*ema_claim(other, patient=1)))
    w.run(TODAY)
    got = sorted((f["signal"], f["work_state"], f["shortfall_cents"]) for f in w.items(OPEN))
    assert got == [("CLAIM_DENIED_UNPAID", "work_now", 3000), ("SECONDARY_NOT_BILLED", "work_now", 1800)], got


@pytest.mark.parametrize("on,paid", [("2026-05-20", 0), ("2026-05-20", 18), ("2026-05-01", 0)])
def test_an_answer_since_the_payment_answers_it(w, on, paid):
    """The supplement answered the refusal, and then the payment (Medicare sent the new answer on, or somebody billed it): nothing is open. Its answer
    shows that it saw the share: $132 was settled before it, and its own contract takes off the rest. One that says that nothing was left
    went by the refusal again (tests/test_an_answer_that_read_the_old_remittance.py)."""
    medicare(w, "2026-03-20", REFUSED, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", ("OA", "23", 150))
    medicare(w, "2026-05-01", PAID)
    supplement(w, on, ("OA", "23", 132), *([] if paid else [("CO", "45", 18)]), paid=paid, k=2)
    w.load(in_ema(*([posting(D(2026, 5, 22), paid, k=2)] if paid else [])))
    w.run(TODAY)
    none(w)
    assert w.wiring().get("snb_second_answered_835") == 1, w.wiring()
    agrees(w)


WANTS_THE_FIRST = {"PR-22": ([("PR", "22", 150)], ["MA01"]), "CO-22": ([("CO", "22", 150)], ["N598"]), "CO-16 other insurance": ([("CO", "16", 150)], ["N245"]),
                   "CO-252 the other plan's answer": ([("CO", "252", 150)], ["MA04"]), "CO-16 said of the claim": ([("CO", "16", 150)], ["N245"]),
                   "CO-16 returned": ([("CO", "16", 150)], ["MA130"])}


@pytest.mark.parametrize("status", ["1", "2", "4"])
@pytest.mark.parametrize("why", list(WANTS_THE_FIRST))
@pytest.mark.parametrize("paid", [72, 0], ids=["Medicare paid", "all on the deductible"])
def test_a_refusal_that_only_wanted_the_first_payers_answer_is_no_answer_to_its_share(w, paid, why, status):
    """The claim went to the second insurer first, which refused it: another plan pays first. Then Medicare processed the visit. The refusal is overtaken, and
    what Medicare left was never asked of the second insurer: about $220 of a surgery was on no list for that (30 Dec 2026)."""
    reasons, remarks = WANTS_THE_FIRST[why]
    tk = second_835(w, 1, "2026-04-10", [(S, "99213", 150, 0, reasons)], status=status, payer=SUP)
    for code in remarks:
        _remark(w.s, tk, code)
    if why == "CO-16 said of the claim":
        w.conn.execute("UPDATE remarks SET line_key = NULL, level = 'claim' WHERE transaction_key = ?", (tk,))
        w.conn.commit()
    left = 18 if paid else 90
    medicare(w, "2026-05-01", PAID if paid else [(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})])
    w.load(in_ema(posting(D(2026, 4, 12)), paid=paid))
    w.run(TODAY)
    f = one(w)
    assert state(w) == ("work_now", "second_needs_new_answer", left * 100), (w.snb(), w.wiring())
    verdict, action, steps, title, basis = said(w, TODAY)
    assert action.startswith("Send ") and " the claim again as second payer, with " in action and "it refused the claim on Apr 10, 2026, before " in action, action
    assert "refused the claim before that answer came" in title and "refused the claim on Apr 10, 2026, before " in basis, (title, basis)
    assert "refused the claim on Apr 10, 2026" in verdict and "had not answered yet" in steps, (verdict, steps)
    assert "never billed" not in title + verdict + action + steps and "old answer" not in title + verdict + action + steps, (title, verdict, action, steps)
    assert json.loads(f["evidence"])["second_before"]["too_early"], f["evidence"]
    # the weekly self-audit counts it once, whichever kind it goes by (a second payer's refusal is a kind of its own), and misses it without the item
    lines = lambda lst: [int(x["cents"]) for x in sc.audit_lists(w.conn, lst, limit=100) if x["category"] in (*NEXT, "second_payer_denied")]     # noqa: E731
    for listed, gap in (([left * 100], []), ([], [left * 100])):
        sc.self_audit(w.conn, today=TODAY, force=True)
        assert (lines("listed"), lines("gap")) == (listed, gap), (why, status)
        w.conn.execute("DELETE FROM findings WHERE signal = 'SECONDARY_NOT_BILLED'")
        w.conn.commit()


@pytest.mark.parametrize("status", ["1", "4"])
def test_the_refusal_stays_where_the_share_is_on_no_list(w, status):
    """The claim file shows that the plan was asked as the second payer, and EMA names no second insurer, so the share is not listed by itself: what the
    refusal's item says of it is all a biller gets."""
    tk = second_835(w, 1, "2026-04-10", [(S, "99213", 150, 0, [("CO", "16", 150)])], status=status, payer=SUP)
    _remark(w.s, tk, "N245")
    send(w.s, w.tmp, [clm837(F.claim_id(8), [("99213", 150.0, "20260302")], payer=(SUP, "TML01"), resp="S")], "20260325")
    medicare(w, "2026-05-01", [(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})])
    w.load(ema_medicare(8, posted=D(2026, 5, 3), paid=0, second=None) + [posting(D(2026, 4, 12)), late(D(2026, 7, 8))])
    w.run(TODAY)
    f, = w.items(OPEN)
    assert f["signal"] in ("DENIED_MISSING_INFO", "CLAIM_DENIED_UNPAID") and (f["work_state"], f["shortfall_cents"]) == ("work_now", 9000), (f["state_rule"], f["state_basis"])


def test_medicare_as_the_second_payer_gets_a_new_claim(w):
    """Medicare was asked first and refused; the other plan has answered since. Original Medicare takes no corrected claim, so no page sends it one."""
    tk = second_835(w, 1, "2026-04-10", [(S, "99213", 150, 0, [("CO", "22", 150)])], status="2", payer=MED835)
    _remark(w.s, tk, "N598")
    first_payer(w, 8, paid_on="2026-05-01", payer="BLUE CROSS TEST", lines=[(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})])
    w.load(ema_claim(8, second=F.PAYERS["medicare"], posted=D(2026, 5, 3), paid=0, co45=60) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    f = one(w)
    assert (f["state_rule"], f["shortfall_cents"]) == ("second_needs_new_answer", 9000), (f["state_rule"], f["state_basis"])
    _verdict, action, steps, _title, _basis = said(w, TODAY)
    assert " the claim again as second payer, with " in action and "a new electronic claim that names it as second payer" in steps, (action, steps)
    assert "It takes no corrected claims." in steps and "a corrected claim" not in action + steps, (action, steps)


@pytest.mark.parametrize("group, carc, remark", [("PR", "22", ""), ("CO", "16", "MA130")])
def test_a_claim_refused_whole_is_overtaken_service_by_service(w, group, carc, remark):
    """Two services refused on one claim before Medicare had answered either: both shares are listed, and nothing is left of the refusal."""
    tk = second_835(w, 1, "2026-04-10", [(S, "99213", 150, 0, [(group, carc, 150)]), (S, "17110", 140, 0, [(group, carc, 140)])], status="4", payer=SUP)
    if remark:
        _remark(w.s, tk, remark)
    medicare(w, "2026-05-01", [(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000}),
                               (S, "17110", 140, 0, [("CO", "45", 70), ("PR", "1", 70)], {"allowed_cents": 7000})])
    w.load(in_ema(*ema_medicare(8, posted=D(2026, 5, 3), paid=0, co45=70, cpt="17110", amount=140), posting(D(2026, 4, 12)), posting(D(2026, 4, 12), cpt="17110"), paid=0))
    w.run(TODAY)
    assert sorted((f["signal"], f["procedure_code"], f["shortfall_cents"]) for f in w.items(OPEN)) == [("SECONDARY_NOT_BILLED", "17110", 7000), ("SECONDARY_NOT_BILLED", "99213", 9000)]


@pytest.mark.parametrize("why", [[("PR", "204", 150)], [("OA", "27", 150)], [("OA", "23", 132), ("PR", "1", 18)], [("OA", "23", 132), ("CO", "45", 18)], [("CO", "22", 140)]],
                         ids=["not in its plan", "no cover that day", "its own deductible", "nothing left to pay", "part of it paid"])
@pytest.mark.parametrize("wanted_it_before", [False, True])
def test_an_answer_of_the_days_before_medicares_payment_date_is_to_that_very_share(w, why, wanted_it_before):
    """Medicare sends a claim on when it decides it and pays days later: the supplement's answer can come before the date on Medicare's
    remittance. With no earlier answer of Medicare's there is no old share it could be about, whatever it had refused before that."""
    if wanted_it_before:
        supplement(w, "2026-04-10", ("PR", "22", 150), k=2)
    supplement(w, "2026-04-28", *why, paid=10 if sum(x[2] for x in why) == 140 else 0)
    medicare(w, "2026-05-01", PAID, status="19", crossover=SUP)
    w.load(in_ema(*([posting(D(2026, 4, 30), 10)] if sum(x[2] for x in why) == 140 else [])))
    w.run(TODAY)
    none(w)
    agrees(w)


@pytest.mark.parametrize("how", ["its own deductible", "paid it", "paid all but a little"])
def test_a_share_it_has_dealt_with_already_stays_answered(w, how):
    """Medicare took its answer back and gave the same one again: the supplement has paid that share, put it on its own deductible, or paid what
    its rules give, and nobody asks again."""
    medicare(w, "2026-03-20", PAID, status="19", crossover=SUP, k=1)
    paid = {"its own deductible": 0, "paid it": 18, "paid all but a little": 16.8}[how]
    supplement(w, "2026-04-10", ("OA", "23", 132), *([("PR", "1", 18)] if not paid else []), *([("CO", "45", 1.2)] if paid == 16.8 else []), paid=paid)
    medicare(w, "2026-04-06", back(PAID), status="22", k=2)
    medicare(w, "2026-04-06", REFUSED, k=3)
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema(*([posting(D(2026, 4, 12), paid)] if paid else [])))
    w.run(TODAY)
    none(w)
    agrees(w)


# ============================================================ the share grew after its answer
def grew(w, *, on_file=True, posted=D(2026, 4, 12)):
    """Medicare paid $32 and left $8, the supplement paid the $8, and Medicare then allowed more: it left $18."""
    medicare(w, "2026-03-20", LEFT_8, status="19", crossover=SUP, k=1)
    if on_file:
        supplement(w, "2026-04-10", ("OA", "23", 142), paid=8)
    medicare(w, "2026-05-01", back(LEFT_8), status="22", k=2)
    medicare(w, "2026-05-01", PAID)
    return posting(posted, 8, check=None if on_file else "PAPER-8")


@pytest.mark.parametrize("on_file,posted", [(True, D(2026, 4, 12)), (True, D(2026, 5, 6)), (False, D(2026, 4, 12))],
                         ids=["its remittance on file", "posted after the new answer", "in EMA alone"])
def test_what_the_first_payer_left_since_is_asked_and_no_more(w, on_file, posted):
    mine = grew(w, on_file=on_file, posted=posted)
    w.load(in_ema(mine))
    w.run(TODAY)
    f = one(w)
    assert state(w) == ("work_now", "second_needs_new_answer", 1000), (w.snb(), w.wiring())
    verdict, action, steps, title, basis = said(w, TODAY)
    assert "ask it to process the coinsurance ($10.00) again" in action and "never billed" not in title + verdict, (action, title)
    assert "was to the $8.00" in basis and "leaves more" in basis, basis
    assert "its answer was to the $8.00" in steps and "refusal" not in steps, steps
    before = json.loads(f["evidence"])["second_before"]
    assert (before["paid"], before["known"], before["back"], before["source"]) == (800, 800, False, "835" if on_file else "production"), before
    agrees(w, 1000)


def test_a_payment_in_ema_alone_posted_after_the_new_answer_answers_it(w):
    """No remittance of the supplement's is on file, and EMA posted its $8 days after Medicare's new answer: nobody can say it is the old one's."""
    w.load(in_ema(grew(w, on_file=False, posted=D(2026, 5, 6))))
    w.run(TODAY)
    none(w)
    assert w.wiring().get("snb_other_paid_ema") == 1, w.wiring()
    agrees(w)


@pytest.mark.parametrize("held,left", [(8, 1000), (12, 600), (18, None)])
def test_what_it_holds_on_the_claims_other_lines_pays_this_one(w, held, left):
    """Medicare had put the year's deductible on the lesion ($30 of it), and the supplement paid it there. Its new answer moved that part to the
    visit it had refused: what the supplement holds beyond the lesion's new share is off the visit's."""
    lesion = [(S, "17000", 60, 0, [("CO", "45", 20), ("PR", "1", 40)], {"allowed_cents": 4000})]
    now = [(S, "17000", 60, held, [("CO", "45", 20), ("PR", "1", 40 - held)], {"allowed_cents": 4000})]
    medicare(w, "2026-03-20", REFUSED + lesion, status="19", crossover=SUP, k=1)
    second_835(w, 1, "2026-04-10", [(S, "99213", 150, 0, [("OA", "23", 150)]), (S, "17000", 60, 40, [("OA", "23", 20)])], payer=SUP)
    medicare(w, "2026-05-01", back(REFUSED + lesion), status="22", k=2)
    medicare(w, "2026-05-01", PAID + now)
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"], svc=SVC, cpt="17000")
    w.load(in_ema(charge(F.link_no(8), amount=60, **kk), adj(F.link_no(8), "CO-45", 20, posted=D(2026, 3, 22), contractual=True, payer=P["medicare"], **kk),
                  pay(F.link_no(8), F.check_no(108), held, posted=D(2026, 5, 3), payer=P["medicare"], **kk),
                  posting(D(2026, 4, 12), 40, cpt="17000"), posting(D(2026, 4, 12))))
    w.run(TODAY)
    assert state(w, "99213") == (left and ("work_now", "second_needs_new_answer", left)), (w.snb(), w.wiring())
    agrees(w, *([left] if left else []))


@pytest.mark.parametrize("how", ["reversed", "kept back"])
def test_a_share_it_paid_and_took_back_is_open_in_full(w, how):
    """Medicare took its payment back, and so did the supplement. Medicare has paid the visit again since: all of its share is owed once more."""
    medicare(w, "2026-03-20", PAID, status="19", crossover=SUP, k=1)
    paid = [(S, "99213", 150, 18, [("OA", "23", 132)])]
    second_835(w, 1, "2026-04-01", paid, payer=SUP)
    medicare(w, "2026-04-06", back(PAID), status="22", k=2)
    medicare(w, "2026-04-06", REFUSED, k=3)
    if how == "reversed":
        second_835(w, 2, "2026-04-20", back(paid), status="22", payer=SUP)
    else:
        tk = remit(w.s, trace=F.check_no(702), paid_on="2026-04-20", payer=SUP, claims=[
            {"pcn": F.claim_id(60), "last": "OTHER", "first": "ECHO", "lines": [("2026-03-05", "99212", 90, 30, [("CO", "45", 60)])]}])
        w.conn.execute("INSERT INTO plb (transaction_key, reason_code, reference, amount_cents) VALUES (?, 'WO', ?, 1800)", (tk, F.claim_id(8)))
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema(posting(D(2026, 4, 3), 18), posting(D(2026, 4, 22), -18, k=2)))
    w.run(TODAY)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    _verdict, _action, steps, _title, basis = said(w, TODAY)
    assert "paid this share and took it back, and" in basis and "it took its payment back" in steps, (basis, steps)
    agrees(w, 1800)


def test_an_old_remittance_posted_late_is_no_answer_about_the_claims_other_lines_either(w):
    """The supplement paid the lesion's share and $0 of the refused visit on one remittance of April. EMA posted it after Medicare paid the visit in
    May: it did not "answer the claim and leave this line out"."""
    lesion = [(S, "17000", 60, 30, [("CO", "45", 20), ("PR", "2", 10)], {"allowed_cents": 4000})]
    medicare(w, "2026-03-20", REFUSED + lesion, status="19", crossover=SUP, k=1)
    second_835(w, 1, "2026-04-10", [(S, "99213", 150, 0, [("OA", "23", 150)]), (S, "17000", 60, 10, [("OA", "23", 50)])], payer=SUP)
    medicare(w, "2026-05-01", PAID)
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"], svc=SVC, cpt="17000")
    w.load(in_ema(charge(F.link_no(8), amount=60, **kk), adj(F.link_no(8), "CO-45", 20, posted=D(2026, 3, 22), contractual=True, payer=P["medicare"], **kk),
                  pay(F.link_no(8), F.check_no(209), 30, posted=D(2026, 3, 22), payer=P["medicare"], **kk),
                  posting(D(2026, 5, 6), 10, cpt="17000"), posting(D(2026, 5, 6))))
    w.run(TODAY)
    assert state(w, "99213") == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    agrees(w, 1800)


# ============================================================ what was asked before, and what is left
def test_of_two_lesions_the_one_left_since_is_asked(w):
    """Medicare left $18 of one lesion and refused the other; the supplement paid the $18. Medicare has paid the second one since."""
    first = (S, "17110", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000, "modifiers": '["59"]'})
    copy = (S, "17110", 150, 0, [("OA", "18", 150)], {"modifiers": '["XS"]'})
    medicare(w, "2026-03-20", [first, copy], status="19", crossover=SUP, k=1)
    second_835(w, 1, "2026-04-10", [(S, "17110", 150, 18, [("OA", "23", 132)], {"modifiers": '["59"]'}), (S, "17110", 150, 0, [("OA", "23", 150)], {"modifiers": '["XS"]'})], payer=SUP)
    medicare(w, "2026-05-01", [(*first[:5], {"allowed_cents": 9000, "modifiers": '["XS"]'})])
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"], svc=SVC, cpt="17110")
    w.load([charge(F.link_no(8), amount=300, units=2, **kk), adj(F.link_no(8), "CO-45", 120, posted=D(2026, 5, 3), contractual=True, payer=P["medicare"], **kk),
            pay(F.link_no(8), F.check_no(209), 72, posted=D(2026, 3, 22), payer=P["medicare"], **kk),
            pay(F.link_no(8), F.check_no(108), 72, posted=D(2026, 5, 3), payer=P["medicare"], **kk),
            posting(D(2026, 4, 12), 18, cpt="17110"), late(D(2026, 7, 8))])
    w.run(TODAY)
    assert state(w, "17110") == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    agrees(w, 1800)


def test_a_deductible_that_grew_is_asked_for_what_it_grew_by(w):
    """Medicare put all of its price on the deductible, $40, and the supplement answered that. Its new price is $90, all on the deductible again."""
    whole = lambda left: [(S, "99213", 150, 0, [("CO", "45", 150 - left), ("PR", "1", left)], {"allowed_cents": left * 100})]       # noqa: E731
    medicare(w, "2026-03-20", whole(40), status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", ("OA", "23", 110), ("PR", "1", 40))
    medicare(w, "2026-05-01", back(whole(40)), status="22", k=2)
    medicare(w, "2026-05-01", whole(90))
    w.load(in_ema(paid=0))
    w.run(TODAY)
    assert state(w) == ("work_now", "second_needs_new_answer", 5000), (w.snb(), w.wiring())
    _verdict, action, _steps, title, basis = said(w, TODAY)
    assert "deductible ($50.00)" in action and "was to the $40.00" in basis, (action, basis)
    assert "$50.00 left" in title and "answered before this payment came" in title, title
    agrees(w, 5000)


def test_the_patients_own_part_of_the_old_share_is_no_payment_of_the_new_one(w):
    """The supplement put the $8 on the patient, who paid it. What Medicare has left since, $10 more, is still asked of the supplement."""
    medicare(w, "2026-03-20", LEFT_8, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", ("OA", "23", 142), ("PR", "2", 8))
    medicare(w, "2026-05-01", back(LEFT_8), status="22", k=2)
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema(F.production_row(link=None, cpt="99213", pat_paid=8, patient=2, svc=SVC, posted=D(2026, 4, 25), payer="Patient")))
    w.run(TODAY)
    assert state(w) == ("work_now", "second_needs_new_answer", 1000), (w.snb(), w.wiring())
    agrees(w, 1000)


@pytest.mark.parametrize("reaches", [True, False])
def test_a_claim_forwarded_again_waits_its_usual_time_and_is_then_asked_for_its_answer(w, reaches):
    """Medicare sent its new answer on as well. The supplement gets its usual time, and is then asked for its answer to it: its old $0 is none."""
    medicare(w, "2026-03-20", REFUSED, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", ("OA", "23", 150))
    medicare(w, "2026-05-01", PAID, status="19", crossover=SUP)
    w.load(in_ema(posting(D(2026, 5, 6)), ends=D(2026, 7, 8) if reaches else D(2026, 5, 20)))
    w.run("2026-05-20")
    none(w)
    assert w.wiring().get("snb_crossover_wait") == 1, w.wiring()
    w.run(TODAY)
    assert state(w) == (("work_now", "open", 1800) if reaches else ("cant_check", "cant_check_files_end", 1800)), (w.snb(), w.wiring())
    verdict, action, _steps, title, _basis = said(w, TODAY)
    assert "never billed" not in title and "crossed over to" in title, title
    assert not reaches or action.startswith("Ask TEST MEDIGAP LIFE"), action
    assert not reaches or "answer of Apr 10, 2026 came before that and does not settle it." in verdict, verdict
    agrees(w, 1800)


def test_another_plans_old_answer_is_no_answer_of_the_second_payer(w):
    """Another plan answered the $8 in April with $0. The supplement EMA lists was never asked: "never billed", for the whole share."""
    medicare(w, "2026-03-20", LEFT_8, status="1", k=1)
    second_835(w, 1, "2026-04-10", [(S, "99213", 150, 0, [("CO", "45", 150)])], status="1", payer="HOLLOWAY MUTUAL")
    medicare(w, "2026-05-01", back(LEFT_8), status="22", k=2)
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema())
    w.run(TODAY)
    f = item(w)
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 1800) and f["title"].endswith("is on file and was never billed"), (f["title"], w.wiring())
    assert "second_before" not in json.loads(f["evidence"])
    agrees(w, 1800)


# ============================================================ whose money a posting in EMA is
@pytest.mark.parametrize("answered, cents, says", [(True, 700, "paid $28.00 on Jun 1, 2026 and left $7.00"), (False, 2100, "paid $84.00 in all by Jun 1, 2026 and left $21.00")],
                         ids=["the first share answered", "neither share answered"])
def test_the_page_names_what_each_remittance_paid(w, answered, cents, says):
    """Two lesions, paid ten weeks apart. The remittance the page sends to the supplement paid $28.00, and the page said $84.00 of that day: a
    biller who held it beside the remittance found another amount (30 Dec 2026, two pages of the practice's list)."""
    first = (S, "17250", 100, 56, [("CO", "45", 30), ("PR", "2", 14)], {"allowed_cents": 7000})
    medicare(w, "2026-04-01", [first, (S, "17250", 100, 0, [("OA", "18", 100)], {"modifiers": '["59"]'})], k=1)
    if answered:
        supplement(w, "2026-04-20", ("OA", "23", 86), paid=14, code="17250", charge_=100)
    medicare(w, "2026-06-01", [(S, "17250", 100, 28, [("CO", "45", 65), ("PR", "2", 7)], {"allowed_cents": 3500, "modifiers": '["59"]'})])
    both = dict(cpt="17250", svc=SVC, patient=2, primary=P["medicare"], secondary=SUP)
    w.load([charge(F.link_no(8), "17250", 200, svc=SVC, posted=D(2026, 3, 12), patient=2, primary=P["medicare"], secondary=SUP),
            pay(F.link_no(8), F.check_no(209), 56, posted=D(2026, 4, 3), payer=P["medicare"], **both), pay(F.link_no(8), F.check_no(208), 28, posted=D(2026, 6, 3), payer=P["medicare"], **both),
            adj(F.link_no(8), "CO-45", 95, "17250", svc=SVC, posted=D(2026, 6, 3), patient=2, primary=P["medicare"], secondary=SUP, payer=P["medicare"]),
            *([posting(D(2026, 4, 22), 14, cpt="17250")] if answered else []), late(D(2026, 7, 8))])
    w.run(TODAY)
    f = one(w)
    assert f["shortfall_cents"] == cents, (f["shortfall_cents"], f["state_rule"], w.wiring())
    verdict, action, steps, title, basis = said(w, TODAY, "17250")
    assert says in verdict, (verdict, action)
    assert "$84.00 on Jun 1" not in " ".join([verdict, action, steps, title, basis]), (verdict, action, steps)


def two_halves(w, *, second="IN MEDICARE TEST", supplement_on=9):
    """A pathology of one day: the technical part on claim 8 to one Medicare contractor, the professional part on claim 9 to another, each with an
    $18.00 share. The supplement has paid the share of `supplement_on`."""
    slide = [(S, "88305", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
    first_payer(w, 8, paid_on="2026-05-01", payer="KY MEDICARE TEST", lines=[(*slide[0][:5], {**slide[0][5], "modifiers": '["TC"]'})])
    first_payer(w, 9, paid_on="2026-05-01", payer=second, lines=[(*slide[0][:5], {**slide[0][5], "modifiers": '["26"]'})])
    ema = [r for n, payer in ((8, "Medicare of Kentucky - J15"), (9, "Medicare of Indiana - J8"))
           for r in ema_medicare(n, posted=D(2026, 5, 3), cpt="88305")]
    return ema + [pay(F.link_no(supplement_on), "PAPER-9", 18, cpt="88305", svc=SVC, posted=D(2026, 5, 20), payer=SUP, patient=2, secondary=SUP,
                      primary=P["medicare"]), late(D(2026, 7, 8))]


@pytest.mark.parametrize("paid,open_", [(9, 8), (8, 9)])
def test_the_share_of_a_pathologys_other_half_is_not_this_ones(w, paid, open_):
    w.load(two_halves(w, supplement_on=paid))
    w.run(TODAY)
    got = [(f["patient_control_number"][:9], f["shortfall_cents"]) for f in w.items(OPEN + " AND signal = 'SECONDARY_NOT_BILLED'")]
    assert got == [(F.bill_id(open_), 1800)], (got, w.wiring())
    agrees(w, 1800)


def test_the_supplements_own_claim_that_ema_keeps_apart_answers_the_share(w):
    """EMA holds a second claim of the visit for the supplement alone, and its payment there: that is the share's."""
    medicare(w, "2026-05-01", PAID)
    kk = dict(patient=2, secondary=None, primary=SUP, svc=SVC)
    w.load(in_ema(charge(F.link_no(9), **kk), pay(F.link_no(9), "PAPER-9", 18, posted=D(2026, 5, 20), payer=SUP, **kk),
                  adj(F.link_no(9), "CO-45", 132, posted=D(2026, 5, 20), contractual=True, payer=SUP, **kk)))
    w.run(TODAY)
    assert item(w) is None, (w.snb(), w.wiring())
    assert w.wiring().get("snb_other_paid_ema") == 1, w.wiring()
    agrees(w)


def test_what_is_over_on_the_other_half_pays_this_one(w):
    """The supplement paid both halves' shares on one of the two claims: the credit there is this one's payment."""
    rows = two_halves(w)
    w.load(rows + [pay(F.link_no(9), "PAPER-10", 18, cpt="88305", svc=SVC, posted=D(2026, 5, 21), payer=SUP, patient=2, secondary=SUP, primary=P["medicare"])])
    w.run(TODAY)
    assert not w.items(OPEN + " AND signal = 'SECONDARY_NOT_BILLED'"), (w.snb(), w.wiring())
    agrees(w)


# ============================================================ what the old answer said, and how long there is
@pytest.mark.parametrize("why", ["27", "109", "31"])
def test_a_plan_that_said_the_claim_was_not_its_to_pay_is_asked_about_the_cover_first(w, why):
    """The new remittance alone changes nothing of "coverage terminated"."""
    medicare(w, "2026-03-20", REFUSED, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", ("CO", why, 150))
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema(posting(D(2026, 4, 12))))
    w.run(TODAY)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    _verdict, action, steps, _title, basis = said(w, TODAY)
    assert action.startswith("Check first whether TEST MEDIGAP LIFE covered the patient on Mar 2, 2026: its answer of Apr 10, 2026 refused the claim with "
                             f"CO-{why} ("), action
    assert "If it did, send it" in action and "It did not: bill the plan that covered that day" in steps, (action, steps)
    assert "Check whether it covered the patient that day. If so, send" in basis, basis
    agrees(w, 1800)


@pytest.mark.parametrize("payer", [SUP, "HOLLOWAY MUTUAL"], ids=["the payer on file", "another plan"])
@pytest.mark.parametrize("why,status", [("27", "2"), ("31", "2"), ("50", "2"), ("16", "2"), ("27", "4")])
def test_a_refusal_that_is_work_itself_holds_the_share_alone(w, why, status, payer):
    """It refused the $8 left by then for a reason of its own. That refusal is an item, worth the share as it stands now: no second one beside it."""
    medicare(w, "2026-03-20", LEFT_8, status="19", crossover=payer, k=1)
    supplement(w, "2026-04-10", ("CO", why, 150), status=status, payer=payer)
    medicare(w, "2026-05-01", back(LEFT_8), status="22", k=2)
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema())
    w.run(TODAY)
    got = w.items(OPEN)
    assert [(f["signal"] != "SECONDARY_NOT_BILLED", f["shortfall_cents"]) for f in got] == [(True, 1800)], ([dict(f) for f in got], w.wiring())


def test_a_refusal_medicares_new_payment_closed_leaves_the_whole_share_to_ask(w):
    """It refused the $8 as if it paid first (claim status 1), and Medicare's new payment closed that refusal's item: all $18 is asked again."""
    medicare(w, "2026-03-20", LEFT_8, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-10", ("CO", "50", 150), status="1")
    medicare(w, "2026-05-01", back(LEFT_8), status="22", k=2)
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema())
    w.run(TODAY)
    f = one(w)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    assert "Say that MEDICARE TEST REGION had left it less to pay then" in said(w, TODAY)[2], (f["title"], said(w, TODAY))


@pytest.mark.parametrize("second,last,again", [("BLUE CROSS TEST", "2028-04-10", True), (SUP, "2027-03-02", False)])
def test_an_insurer_that_has_answered_is_dated_by_its_own_limit_to_look_again(w, second, last, again):
    """It had the claim in time: where its manual says how long it looks at an answer again, that is the last day, else a first claim's limit."""
    listed = P["bcbs"] if again else SUP
    medicare(w, "2026-03-20", REFUSED, status="19", crossover=second, k=1)
    supplement(w, "2026-04-10", ("OA", "23", 150), payer=second)
    medicare(w, "2026-05-01", PAID)
    w.load(ema_medicare(8, posted=D(2026, 5, 3), second=listed) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    f = item(w)
    assert f is not None and (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "second_needs_new_answer", 1800), w.wiring()
    assert f["appeal_deadline"] == last, f["deadline_basis"]
    assert ("limit to look at an answer again, counted from its answer of 2026-04-10" in f["deadline_basis"]) is again, f["deadline_basis"]
    steps = said(w, TODAY)[2]
    assert ("its limit to look at an answer again" in steps) is again and ("its filing limit" in steps) is not again, steps
    agrees(w, 1800)
    assert w.conn.execute("SELECT deadline FROM selfcheck_audit_items WHERE list = 'gap' AND category = 'secondary_not_billed'").fetchone()[0] == last


def test_a_share_a_person_sent_again_waits_for_the_new_answer(w):
    """Marked Sent, it waits: the old $0 is no answer to it. The supplement's payment then closes it, with the new money alone as recovered."""
    mine = grew(w)
    w.load(in_ema(mine))
    w.run(TODAY)
    fid = item(w)["finding_id"]
    actions.apply_status(w.conn, fid, "appealed", "sent with the new remittance", actor="Biller One", at="2026-07-10T15:00:00+00:00")
    w.conn.commit()
    w.run("2026-07-12")
    f = item(w)
    assert (f["finding_id"], f["work_state"], f["shortfall_cents"]) == (fid, "waiting", 1000), (f["state_rule"], f["state_basis"])
    supplement(w, "2026-07-30", ("OA", "23", 132), paid=18, k=2)
    w.load([posting(D(2026, 8, 3), 10, k=2), late(D(2026, 8, 10))])
    w.run("2026-08-12")
    got = w.items(f"finding_id = '{fid}'")[0]
    assert (got["work_state"], got["status"]) == ("done", "resolved"), (got["state_rule"], got["state_basis"], got["recovered_cents"])


def test_the_first_payers_own_payment_under_another_entry_of_emas_list_is_no_second_payers(w):
    """EMA lists the patient's plan under one name and posted the first payer's check under another: that money is the first payer's own."""
    first_payer(w, 8, paid_on="2026-05-01", payer="BLUE CROSS TEST", lines=PAID)
    kk = dict(patient=2, secondary=SUP, primary=P["commercial"], svc=SVC, posted=D(2026, 5, 3))
    w.load([charge(F.link_no(8), **kk), pay(F.link_no(8), F.check_no(108), 72, payer=P["bcbs"], **kk),
            adj(F.link_no(8), "CO-45", 60, contractual=True, payer=P["bcbs"], **kk), late(D(2026, 7, 8))])
    w.run(TODAY)
    f = item(w)
    assert f is not None, w.wiring()
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 1800) and f["title"].endswith("is on file and was never billed"), f["title"]
    agrees(w, 1800)


# ============================================================ an item the release before made on the very same rows
@pytest.mark.parametrize("how,why", [("its remittance", "835"), ("as if it paid first", "835"), ("its whole claim", "835"), ("its remittance and EMA", "835"),
                                     ("EMA paid", "other_paid_ema"), ("EMA answered", "second_answered_ema"), ("the patient", "patient_paid")])
def test_an_answered_share_an_older_rule_had_listed_leaves_by_name(w, how, why):
    """A release reads the same rows better: the second payer, or the patient, had long paid the share its item asks for. The item leaves and says why. It
    came back as one that left without a reason, a row for money that is paid (1 Jan 2027, found by the rerun of an earlier day)."""
    medicare(w, "2026-05-01", PAID)
    w.load(in_ema(ends=D(2026, 7, 7)))
    w.run("2026-07-09")
    f = one(w)
    if "remittance" in how or how == "as if it paid first":
        supplement(w, "2026-05-15", ("OA", "23", 132), paid=18, status="1" if "first" in how else "2")
    elif how == "its whole claim":
        whole_claim_answer(w, [("OA", "23", 132)], on="2026-05-15", status="2", paid=18, payer=SUP, trace=701)
    w.load([patient_paid(8, 1800, posted=D(2026, 6, 1), secondary=SUP)] * (how == "the patient")
           + [posting(D(2026, 5, 20), 18)] * (how in ("EMA paid", "its remittance and EMA"))
           + [adj(F.link_no(8), "CO-27", 18, cpt="99213", svc=SVC, posted=D(2026, 5, 20), payer=SUP, patient=2, secondary=SUP, primary=P["medicare"])]
           * (how == "EMA answered") + [late(D(2026, 7, 8))])
    sc._save_facts(w.conn)              # (the release before had read these rows too, and listed the share all the same)
    w.conn.commit()
    det = w.run(TODAY)
    assert not [x for x in w.items(OPEN) if x["signal"] == "SECONDARY_NOT_BILLED"], w.wiring()       # (a remittance EMA did not post is an item of its own)
    name = "snb_" + {"835": "second_answered_835"}.get(why, why)
    assert det.retired.get(f["finding_id"]) == name and w.wiring().get(name) == 1, (det.retired, w.wiring())
    checks = json.loads(w.conn.execute("SELECT checks FROM selfcheck_runs ORDER BY at DESC, rowid DESC LIMIT 1").fetchone()[0])
    assert checks["vanished"] == "ok" and w.conn.execute("SELECT COUNT(*) FROM selfcheck_offenders WHERE check_id IN ('vanished', 'left_record')").fetchone()[0] == 0


# ============================================================ one insurer under two names of EMA's payer list
@pytest.mark.parametrize("where", ["the claim", "a second claim"])
@pytest.mark.parametrize("taken,left", [(18, 1800), (0, None)], ids=["taken back", "stands"])
def test_a_payment_taken_back_under_the_insurers_other_name_is_gone(w, where, taken, left):
    """Medicare put the visit's share on the patient, Humana paid it as second, and EMA posted that under its Medicare Advantage name. Medicare undid its
    answer, Humana took the payment back, which EMA posted under Humana's plain name, and then Medicare paid after all and left a share again. The payment and its
    takeback were added up apart, so the share read as paid (September 30, 2026, run again: $86.73 that Humana's like paid three months later)."""
    second, as_ma = "HUMANA TEST", "HUMANA MEDICARE ADVANTAGE TEST"
    medicare(w, "2026-03-20", PAID, k=1)
    supplement(w, "2026-04-10", ("OA", "23", 132), paid=18, payer=second, k=1)
    if taken:
        medicare(w, "2026-04-20", back(PAID), status="22", k=2)
        medicare(w, "2026-04-20", REFUSED, k=2)
        second_835(w, 2, "2026-04-28", [(S, "99213", -150, -18, [("OA", "23", -132)])], status="22", payer=second)
    medicare(w, "2026-05-01", PAID)
    link = 8 if where == "the claim" else 9
    kk = dict(cpt="99213", svc=SVC, patient=2, secondary=second, primary=P["medicare"])
    w.load([*ema_medicare(8, second=second, posted=D(2026, 5, 3)), *([charge(F.link_no(9), **kk)] if link == 9 else []),
            pay(F.link_no(link), F.check_no(701), 18, posted=D(2026, 4, 12), payer=as_ma, **kk),
            *([pay(F.link_no(link), F.check_no(702), -taken, posted=D(2026, 4, 30), payer=second, **kk)] if taken else []), late(D(2026, 7, 8))])
    w.run(TODAY)
    got = [(f["work_state"], f["state_rule"], f["shortfall_cents"]) for f in w.items(OPEN) if f["signal"] == "SECONDARY_NOT_BILLED"]
    assert got == ([("work_now", "second_needs_new_answer", left)] if left else []), (got, w.wiring())


@pytest.mark.parametrize("paid,want", [
    ({"Humana Medicare Advantage": 1800, "Humana": -1800}, {}), ({"Humana Medicare Advantage": 1800, "Humana": -500}, {"Humana Medicare Advantage": 1300}),
    ({"Humana": 500, "Humana Medicare Advantage": 1800, "Aetna": -1800}, {"Humana": 500, "Humana Medicare Advantage": 1800}),
    ({"Medicare Supplement carriers": 900, "Humana": -900}, {"Medicare Supplement carriers": 900}), ({None: 700, "Humana": -700}, {None: 700}), ({}, {})])
def test_one_insurers_payments_and_takebacks_are_added_up_together(paid, want):
    """By company: a takeback stands against that company's payment alone, whatever name EMA posted either under."""
    assert {g: c for g, c in detect.one_insurers_net(paid).items() if c} == want
