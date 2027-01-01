"""
What makes a line refused as a copy a second lesion, condition by condition (rules 2.29, 1 Jan 2027).

tests/test_twin_lines.py and tests/test_a_second_lesion_medicare_called_a_copy.py run whole remittances through the analysis. Here the rule is asked
directly, on answers written by hand, so that every condition of it is held by a case that would come out otherwise without it: which lines are the
same service, what the claim file billed, which answers were paid, whose they are, and what is only the payer's own payment said again.

Every code, amount, day and number here is invented.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from remitwatch import states, twin_lines

CODE, OTHER, DAY, MAIN, FUND = "17263", "17262", "2026-04-02", "Medicare KY", "A miners' fund"
BILL, PCN, AGAIN = "AA00BBBBB", "AA00BBBBBC017", "AA00BBBBBC018"


def said(key, paid=0, *, charge=200_00, allowed=None, copy=False, claim="c1", pcn=PCN, code=CODE, original=None, day=DAY, mods=("79",), status="1", payer=MAIN,
         units=1, on="2026-04-21", gone=False, share=0):
    """One answered line: paid, refused as a copy (copy=True), or refused or put on the patient otherwise."""
    return {"line_key": key, "claim_key": claim, "patient_control_number": pcn, "procedure_code": code, "original_procedure_code": original, "service_date": day,
            "modifiers_list": list(mods), "charge_cents": charge, "paid_cents": paid, "allowed_cents": (paid + share) if allowed is None else allowed,
            "claim_status_code": status, "payer": payer, "units": units, "payment_date": on, "gone": gone,
            "adj": [("OA", "18", charge)] if copy else [("PR", "1", share)] if share else []}


def billed(*lines, key="s1", made="2026-04-03", pcn=PCN):
    """A claim file of the claim: (code, charge[, units[, modifiers[, day[, number]]]]) a line."""
    out = []
    for i, x in enumerate(lines, 1):
        code, charge, units, mods, day, number = (list(x) + [1, ["79"], DAY, ""][len(x) - 2:])
        out.append((i, code, list(mods), units, day, charge, number))
    return pcn, key, (made, out)


def ask(*rows, sends=(), numbers=None, once=(), copies=(), of="r", code=CODE):
    """twin_lines.find on the line `of`, with these answers to the bill, these claim files and these line numbers."""
    files = {}
    for pcn, key, one in sends:
        files.setdefault(pcn, {})[key] = one
    det = SimpleNamespace(once_codes=set(once), answer_copies=set(copies), adj={x["line_key"]: x["adj"] for x in rows}, conn=None, lines=list(rows),
                          _twin_lines={"answers": {BILL: list(rows)}, "sends": files, "numbers": dict(numbers or {})},
                          _who_answered=lambda x: (x["payer"], None, False), billed_units_of=lambda x: x["units"], _gone=lambda x: x["gone"])
    return twin_lines.find(det, next(x for x in rows if x["line_key"] == of), code)


TWO = [billed((CODE, 200_00), (CODE, 200_00))]
R = said("r", copy=True)
PAID = said("p", 80_00)
APART = said("p", 80_00, claim="c2", on="2026-05-02")           # the payment came on another remittance


def test_the_plain_case():
    """Two lines billed, one paid, one refused as a copy."""
    t = ask(R, PAID, sends=TWO)
    assert (t["lines"], t["units"], [(p["line"], p["cents"]) for p in t["paid"]], t["open"], t.get("every")) == (2, 2, [("p", 80_00)], 0, None), t


@pytest.mark.parametrize("rows, kw", [
    ([R, APART], dict(sends=[billed((CODE, 200_00))])),                                                                      # one line billed
    ([R, PAID], dict(sends=TWO, once={CODE})),                                                                               # a code paid once a day, however often billed
    ([R, PAID], dict(sends=TWO, code=None)),
    ([R, APART], dict(sends=[billed((CODE, 200_00), (OTHER, 200_00))])),                                                     # the other line is another code
    ([R, APART], dict(sends=[billed((CODE, 200_00), (CODE, 200_00, 1, ["26"]))])),                                           # ... the doctor's part alone
    ([R, APART], dict(sends=[billed((CODE, 200_00), (CODE, 200_00, 1, ["79"], "2026-04-09"))])),                             # ... another day
    ([R, said("r2", copy=True)], dict(sends=TWO)),                                                                           # both refused as copies: a whole claim sent twice
    ([R, said("r2", copy=True, claim="c2", on="2026-05-02")], dict(sends=TWO)),                                              # ... on two remittances, nothing paid
    ([R, PAID], dict(sends=[billed((CODE, 200_00, 1, ["79"], DAY, "10000001"), (CODE, 200_00, 1, ["79"], DAY, "10000002"))],
                     numbers={"r": "10000001", "p": "10000001"})),                                                           # it names the very line that was paid
    ([R, said("p", 80_00, claim="c0", pcn=AGAIN)], dict(sends=[billed((CODE, 200_00, 1, ["79"], DAY, "10000001"), (CODE, 200_00, 1, ["79"], DAY, "10000002"))],
                                                       numbers={"r": "10000001", "p": "10000001"})),                         # ... on the claim before, by our own number
    ([R, PAID], dict(sends=TWO, numbers={"r": "1", "p": "1"})),                                                              # ... by the payer's own count, on one claim
    ([said("r", copy=True, charge=80_00), PAID], dict(sends=TWO)),                                                           # its own payment said again
], ids=["one line billed", "a code paid once", "no code", "another code", "a part of it", "another day", "all refused at once", "all refused, one after the other",
        "names the paid line", "names the paid line of the claim before", "the payer's own count", "the payment said again"])
def test_no_second_lesion(rows, kw):
    assert ask(*rows, **kw) is None


@pytest.mark.parametrize("rows, kw, lines, paid", [
    # no claim file: the answer's own lines say what was billed
    ([R, PAID], {}, 2, ["p"]),
    ([said("r", copy=True, units=2), said("p", 80_00, units=3)], {}, 2, ["p"]),
    # a claim file that bills the code on fewer lines than the answer
    ([R, PAID], dict(sends=[billed((CODE, 400_00, 2))]), 2, ["p"]),
    # the payer names it by its own count: on another claim number the same count tells nothing
    ([R, said("p", 80_00, claim="c0", pcn=AGAIN)], dict(sends=TWO, numbers={"r": "1", "p": "1"}), 2, ["p"]),
    ([R, PAID], dict(sends=TWO, numbers={"p": "1"}), 2, ["p"]),
    # a lesion billed at what the first was paid is one the claim billed
    ([said("r", copy=True, charge=80_00), PAID], dict(sends=[billed((CODE, 200_00), (CODE, 80_00))]), 2, ["p"]),
    # the payer charged to the other line what another insurer paid, or what nobody paid
    ([said("r", copy=True, charge=80_00), said("p", 90_00), said("f", 80_00, payer=FUND, status="2", claim="c3")], dict(sends=TWO), 2, ["p"]),
    # the answer renames the code: billed as this one, answered under another
    ([said("r", copy=True, code=OTHER, original=CODE), PAID], dict(sends=TWO), 2, ["p"]),
    # three billed, one paid, one refused otherwise: one is paid, and the other has an answer of its own
    ([R, PAID, said("n")], dict(sends=[billed(*[(CODE, 200_00)] * 3)]), 3, ["p"]),
], ids=["no claim file", "no claim file, more units", "a file with fewer lines", "a count on another claim", "one number only", "billed at what was paid",
        "another insurer's payment", "answered under another code", "three lines"])
def test_a_second_lesion(rows, kw, lines, paid):
    t = ask(*rows, **kw)
    assert t is not None and (t["lines"], [p["line"] for p in t["paid"]], t.get("every")) == (lines, paid, None), t


@pytest.mark.parametrize("beside, paid, open_", [
    (said("p", 80_00, payer=FUND), [], 0),                                        # another insurer's payment is none of this payer's
    (said("p", 20_00, status="2"), [], 0),                                        # nor one it gave as the second insurer
    (said("p", 80_00, gone=True), [], 0),                                         # nor one it took back
    (said("p"), [], 0),                                                           # nor a line it refused for another reason
    (said("p", 80_00, day="2026-04-09"), [], 1),                                  # nor one of another day
    (said("p", 80_00, mods=("26",)), [], 1),                                      # nor of the doctor's part alone
    (said("p", share=100_00), ["p"], 0),                                          # all of it the patient's share is an answer
], ids=["another insurer", "as second insurer", "taken back", "refused", "another day", "a part", "the patient's share"])
def test_which_answers_count_for_the_other_lesion(beside, paid, open_):
    t = ask(R, beside, sends=TWO)
    assert t is not None and ([p["line"] for p in t["paid"]], t["open"]) == (paid, open_), t


def test_what_the_record_keeps_of_the_paid_line():
    """What it paid, what it allowed and what of that it left to the patient: deductible, coinsurance and copay alone."""
    paid = dict(PAID, allowed_cents=100_00, units=2, adj=[("PR", "2", 20_00), ("CO", "45", 100_00), ("PR", "96", 5_00), ("CO", "1", 3_00)])
    assert ask(R, paid, sends=TWO)["paid"] == [{"date": "2026-04-21", "cents": 80_00, "allowed": 100_00, "units": 2, "mods": ["79"], "claim": PCN, "line": "p", "share": 20_00}]


FOUR = [billed(*[(CODE, 200_00)] * 4)]


@pytest.mark.parametrize("rows, kw, want", [
    # two lines with numbers of our own, each its own: the refusal names the line nobody paid
    ([R, PAID], dict(sends=[billed((CODE, 200_00, 1, ["79"], DAY, "10000001"), (CODE, 200_00, 1, ["79"], DAY, "10000002"))], numbers={"r": "10000002", "p": "10000001"}), (["p"], 0)),
    # refused twice, on two remittances, with the other line paid between them: still the second lesion
    ([R, APART, said("r2", copy=True, claim="c3", on="2026-06-01")], dict(sends=TWO), (["p"], 0)),
    # the claim before was refused as a copy too: a refusal of another claim number is none of this claim's
    ([R, said("r2", copy=True, claim="c0", pcn=AGAIN)], dict(sends=TWO), ([], 1)),
    # a copy the insurer prints as allowed in full is no payment
    ([R, said("r2", copy=True, allowed=200_00)], dict(sends=[billed(*[(CODE, 200_00)] * 3)]), ([], 1)),
    # a paid line of another code is none of this one's
    ([R, said("x", 80_00, code=OTHER)], dict(sends=TWO), ([], 1)),
    # four billed: one refused as a copy, one paid, one refused otherwise, and one not answered yet
    ([R, PAID, said("n")], dict(sends=FOUR), (["p"], 1)),
    # ... the one refused otherwise stands on another remittance: it may be one of the three answered here
    ([R, PAID, said("n", claim="c9")], dict(sends=FOUR), (["p"], 2)),
], ids=["each its own number", "refused twice", "the claim before", "a copy printed as allowed", "another code's payment", "one not answered", "another remittance"])
def test_what_became_of_the_other_lesions(rows, kw, want):
    t = ask(*rows, **kw)
    assert t is not None and ([p["line"] for p in t["paid"]], t["open"]) == want, t


def test_a_claim_refused_whole_as_a_copy_is_no_second_lesion_though_one_before_it_was_paid():
    """Every line of this claim is a copy: of a claim before it, which the payer paid."""
    assert ask(R, said("r2", copy=True), said("p", 80_00, claim="c0", pcn=AGAIN, on="2026-04-10"), sends=TWO) is None


def test_a_copy_of_an_answer_is_read_once():
    """The same remittance loaded from a second file (answer_copies) is no second payment."""
    three = [billed(*[(CODE, 200_00)] * 3)]
    assert [p["line"] for p in ask(R, PAID, said("p2", 80_00, claim="c9"), sends=three)["paid"]] == ["p", "p2"]
    assert [p["line"] for p in ask(R, PAID, said("p2", 80_00, claim="c9"), sends=three, copies={"p2"})["paid"]] == ["p"]


def test_as_many_lines_paid_as_billed_says_so():
    """This line is among those paid since: nothing of it is open (`every`), and the record keeps one line less than the claim billed."""
    t = ask(R, PAID, said("p2", 80_00, claim="c2", on="2026-05-09"), sends=TWO)
    assert t["every"] is True and [p["line"] for p in t["paid"]] == ["p"], t


def test_lines_charged_nothing_are_no_lines_of_the_claim():
    """Without a claim file the answer's own lines are counted, those with a charge: a line of $0.00 beside one real line is no second lesion."""
    assert ask(R, said("z", charge=0), sends=()) is None
    assert ask(R, said("z", charge=0), PAID, sends=())["lines"] == 2


def test_an_answer_in_parts_is_not_counted_as_lines_billed():
    """The claim billed one line of two units. The payer answers it again with one line for what it paid and one for the write-down: no second lesion."""
    first = said("p", 80_00, charge=200_00, claim="c0", on="2026-04-10")
    again = said("r", copy=True, charge=80_00, claim="c1"), said("w", charge=120_00, claim="c1")
    assert ask(first, *again, sends=[billed((CODE, 200_00, 2))]) is None
    assert ask(first, *again, sends=[billed((CODE, 200_00, 2))], of="w") is None


@pytest.mark.parametrize("charge, mine, charged, again", [
    (80_00, [said("p", 80_00)], {200_00}, True),
    (80_00, [said("p", 80_00)], {200_00, 80_00}, False),                          # the claim billed a line at that charge
    (80_00, [said("p", 90_00)], {200_00}, False),                                 # nothing was paid at that amount
    (80_00, [said("p", 80_00, charge=80_00)], {200_00}, False),                   # a line paid its whole charge: charged as billed
    (80_00, [said("p", 80_00, payer=FUND)], {200_00}, False),                     # another insurer's payment
    (0, [said("p", 0)], {200_00}, False),                                         # a line charged nothing says nothing again
    (80_00, [], set(), False),
], ids=["said again", "billed so", "another amount", "paid whole", "another insurer", "no charge", "nothing paid"])
def test_a_payment_said_again(charge, mine, charged, again):
    det = SimpleNamespace(_who_answered=lambda x: (x["payer"], None, False))
    assert twin_lines._said_again(det, said("r", copy=True, charge=charge), mine, charged) is again


@pytest.mark.parametrize("rows, units", [
    ([], 0),
    ([("Medicare KY", "CGS", 1), ("Medicare KY", "CGS", 2)], 3),                                       # one payer's payments add up
    ([("Medicare KY", "CGS", 2), ("Anthem / BCBS", "ANTHEM", 2)], 2),                                  # two payers pay parts of the same units
    ([("Medicare KY", "CGS", 1), ("Anthem / BCBS", "ANTHEM", 3)], 3),
    ([("Medicare Supplement carriers", "ONE LIFE", 1), ("Medicare Supplement carriers", "TWO LIFE", 1)], 1),   # one group, two companies
    ([("Medicare Supplement carriers", "ONE LIFE", 1), ("Medicare Supplement carriers", "ONE LIFE", 1)], 2),
    ([("Anthem / BCBS", "ANTHEM", 1), ("Anthem / BCBS", "ANTHEM BCBS KY", 1)], 2),                     # one company under two names
    ([("Medicare KY", "CGS", None), ("Medicare KY", "CGS", 0)], 2),                                    # no units printed: one each
    ([("Medicare KY", "CGS", -2)], 2),
], ids=["none", "one payer", "two payers", "the one that paid more", "two supplements", "one supplement", "one company, two names", "no units", "a minus"])
def test_the_units_of_one_payer(monkeypatch, rows, units):
    monkeypatch.setattr(states, "row_group", lambda x: (x["g"], None))
    assert states._units_of_one([{"g": g, "payer": p, "units": n} for g, p, n in rows]) == units
