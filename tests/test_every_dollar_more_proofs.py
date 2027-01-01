"""The site's own check of every dollar: reasons that need no item, each found on 1 January 2027 by reading, one by one, what the check still called
nobody's money. Each is proved by the rows, and each has its counterpart that stays money nobody holds. Invented data only."""
import pytest

from remitwatch import every_dollar as ed
from tests import ema_fixtures as F
from tests.test_every_dollar import (C1, C2, DAY, MEDICARE, PAYER, SECOND, TODAY, claim, decided, ema, files_until, gap, item, ln, look, other_procedure,
                                     person, plan_price, remit, send, store, usual)  # noqa: F401

BIG, LATER = "40", "2026-06-20"          # (the files end on the day of the look: a claim sent ten days before it is not answered yet)


def left(a) -> list:
    return sorted((g["part"], g["code"], g["cents"]) for g in a["gap_lines"])


# -------------------------------------------------------------------------------------- what an insurer put on the patient beside what it allowed
@pytest.mark.parametrize("put", [4000, 0])
def test_a_copay_put_on_the_patient_as_not_covered_is_no_short_payment(store, put):
    """Anthem allowed $11.00 of its $51.00 and put $40.00 on the patient under PR-96: its price, and the patient's part of it."""
    tk = remit(store, claim(C1, ln(charge=20000, paid=1100, adj=[("CO", "45", 20000 - 1100 - put), *([("PR", "96", put)] if put else [])], allowed=1100)))
    plan_price(store, f"{tk}-0-0", 5100)
    store.conn.execute("UPDATE imap_lines SET per_cents = 1100")
    assert [x for x in left(look(store)) if x[0] == "short"] == ([] if put else [("short", "99213", 4000)])


# --------------------------------------------------------------------------------------------------------------------- a later procedure's price
@pytest.mark.parametrize("first", ["says_a_later_one", "gives_its_price"])
def test_an_answer_given_again_with_other_words_is_the_later_procedures_price_still(store, first):
    """The insurer paid a flap as a later procedure of the day (CO-59), then gave the same payment again and called the cut another thing."""
    cut = [("CO", "59", 37000)] if first == "says_a_later_one" else [("CO", "45", 37000)]
    remit(store, claim(C1, ln("14041", 70000, 33000, cut, svc=DAY, allowed=33000)))
    remit(store, claim(C1, ln("14041", -70000, -33000, [(g, r, -a) for g, r, a in cut], svc=DAY), st="22"),
          claim(C1, ln("14041", 70000, 33000, [("CO", "102", 37000)], svc=DAY, allowed=33000)), on="2026-03-01")
    other_procedure(store, paid=80000)
    a = look(store)
    assert [x for x in left(a) if x[1] == "14041"] == ([] if first == "says_a_later_one" else [("refused", "14041", 37000)])


@pytest.mark.parametrize("charge, right", [(72000, True), (200000, False)])
def test_no_price_of_an_insurer_is_above_the_charge(store, charge, right):
    """Its usual price is $800.00 and the charge was $720.00: half of the charge is a later procedure's half."""
    tk = remit(store, claim(C1, ln("14041", charge, 36000, [("CO", "45", charge - 36000)], svc=DAY, allowed=36000)))
    plan_price(store, f"{tk}-0-0", 80000)
    store.conn.execute("UPDATE imap_lines SET per_cents = 36000")
    other_procedure(store, paid=90000)
    short = [x for x in left(look(store)) if x[1] == "14041"]
    assert short == ([] if right else [("short", "14041", 44000)])


# ------------------------------------------------------------------------------------------------- a second insurer whose payment only EMA holds
@pytest.mark.parametrize("paper, balance, want", [(1000, 0, []), (0, 0, [("share_unasked", "99213", 3000)]), (1000, 2000, [("share_unasked", "99213", 2000)])],
                         ids=["paid_its_part_and_closed", "closed_with_no_payment", "paid_a_part_and_open"])
def test_a_second_insurer_that_paid_its_part_on_paper_closed_the_share(store, paper, balance, want):
    remit(store, claim(C1, ln(paid=8000, adj=[("CO", "45", 9000), ("PR", "3", 3000)], allowed=11000)))
    ema(store, 1, ins_paid=8000 + paper, balance=balance, second=SECOND)
    store.conn.execute("UPDATE ema_lines SET ins_paid_no835 = ?", (paper,))
    assert left(look(store)) == want


# ---------------------------------------------------------------------------------------------------------------------- billed again since
@pytest.mark.parametrize("payer", [PAYER, MEDICARE], ids=["the_same_insurer", "the_one_that_pays_first"])
@pytest.mark.parametrize("on, freq, waits", [(LATER, "7", True), (LATER, "1", True), (LATER, "8", False), ("2026-02-20", "7", False), ("2026-01-20", "1", False)],
                         ids=["corrected", "new", "a_void", "long_ago", "before_the_refusal"])
def test_a_refused_service_billed_again_waits_for_the_new_answer(store, payer, on, freq, waits):
    remit(store, claim(C1, ln(adj=[("PI", "252", 20000)])))
    send(store, C1, ("99213", 20000), on=on, freq=freq, payer=payer)
    files_until(store, TODAY)
    a = look(store)
    assert (("refused", "not_due") in a["proved"]) == waits and ([x for x in left(a) if x[0] == "refused"] == []) == (waits or freq == "8"), a["proved"]


def test_another_service_of_the_bill_sent_again_is_not_this_one(store):
    remit(store, claim(C1, ln(adj=[("PI", "252", 20000)])))
    send(store, C1, ("17000", 9000), on=LATER, freq="7")
    files_until(store, TODAY)
    assert ("refused", "99213", 20000) in left(look(store))


# ------------------------------------------------------------------------------------------------------- billed again under another code
@pytest.mark.parametrize("code, on, paid, mine, settled", [
    ("99214", "2026-04-01", 9000, False, True), ("99214", "2026-04-01", 0, False, False), ("99214", "2026-01-20", 9000, False, False),
    ("17000", "2026-04-01", 9000, False, False), ("99214", "2026-04-01", 9000, True, False)],
    ids=["paid_since", "refused_too", "paid_before", "another_kind_of_service", "the_first_code_still_on_the_claim"])
def test_a_visit_billed_again_under_another_code_that_was_paid_is_settled(store, code, on, paid, mine, settled):
    """An audio-video visit code the insurer does not take, billed again as an office visit and paid."""
    remit(store, claim(C1, ln("98006", 17000, 0, [("CO", "45", 17000)])))
    again = ln(code, 17000, paid, [("CO", "45", 17000 - paid)] if paid else [("CO", "97", 17000)], allowed=paid or None)
    remit(store, claim(F.claim_id(1, sub=2), again, *([ln("98006", 17000, 0, [("CO", "45", 17000)])] if mine else [])), on=on)
    a = look(store)
    assert ((("refused", "another_bill") in a["proved"]), "98006" in [x[1] for x in left(a)]) == (settled, not settled), (a["proved"], left(a))


# ------------------------------------------------------------------------------------------------------- a claim refused whole, an add-on
@pytest.mark.parametrize("st, why, goes", [("4", ("CO", "129"), True), ("4", ("CO", "16"), False), ("1", ("CO", "129"), False)],
                         ids=["the_same_reason", "another_reason", "a_claim_answered_line_by_line"])
def test_a_claim_refused_whole_is_one_claim_to_send_again(store, st, why, goes):
    """Both lines refused with the claim under one reason, the list holds one of them: sending the claim again asks for both."""
    remit(store, claim(C1, ln("96574", 40000, 0, [("CO", "129", 40000)]), ln("J7345", 60000, 0, [(*why, 60000)]), st=st, cfi="BL"))
    item(store, C1, "J7345", state="cant_check")
    a = look(store)
    assert left(a) == ([] if goes else [("refused", "96574", 40000)])
    assert a["open"].get(("refused", "cant_check"), [0, 0])[1] == (100000 if goes else 60000), a["open"]


@pytest.mark.parametrize("visit, held", [([("OA", "109", 15000)], True), (None, False)], ids=["the_visit_refused", "the_visit_paid"])
def test_the_add_on_goes_with_the_visit_beside_it(store, visit, held):
    for i in range(30):                 # an insurer that pays the add-on: its refusal is no policy
        remit(store, claim(F.claim_id(200 + i), ln("G2211", 2000, 1500, [("CO", "45", 500)], allowed=1500)))
    line = ln("99214", 15000, 0, visit) if visit else ln("99214", 15000, 9000, [("CO", "45", 6000)], allowed=9000)
    remit(store, claim(C1, line, ln("G2211", 2000, 0, [("OA", "109", 2000)])))
    item(store, C1, "99214")
    assert left(look(store)) == ([] if held else [("refused", "G2211", 2000)])


@pytest.mark.parametrize("n, st, named", [(10, "1", True), (30, "1", False), (30, "4", True)], ids=["few", "enough_for_the_question", "answers_that_are_no_answer"])
def test_an_add_on_at_an_insurer_that_answered_too_few_to_ask_about(store, n, st, named):
    """The owner's question on G2211 is asked per insurer and year once it has answered 25; until then its refusals are named as what they are."""
    for i in range(n):
        remit(store, claim(F.claim_id(200 + i), ln("G2211", 2000, 1500 if i % 2 else 0, [("CO", "45", 500) if i % 2 else ("CO", "97", 2000)],
                                                  allowed=1500 if i % 2 else None), st=st))
    remit(store, claim(C1, ln("99214", 15000, 9000, [("CO", "45", 6000)], allowed=9000), ln("G2211", 2000, 0, [("CO", "170", 2000)])))
    a = look(store)
    assert ("refused", "few_answers") in a["proved"] if named else ("refused", "few_answers") not in a["proved"], a["proved"]
    assert (C1[:9] in {str(g["bill"]) for g in a["gap_lines"]}) == (not named)


@pytest.mark.parametrize("mods, proved", [("25", True), ("57", False)])
def test_an_add_on_only_ema_shows_refused_is_read_beside_the_visit_we_sent(store, mods, proved):
    """EMA's line names no claim number and no remittance is on file: the claim files say that the visit went out with modifier 25."""
    c = store.conn
    ema(store, 1, "G2211", charges=2000, answers=1, balance=0, bill=None, group="Humana Medicare Advantage")
    ema(store, 1, "99214", charges=15000, ins_paid=9000, balance=0, bill=None, group="Humana Medicare Advantage")
    c.execute("UPDATE ema_lines SET bill = NULL, claim_id = NULL, payer_kind = 'medicare_advantage', person = 77")
    c.execute("UPDATE ema_lines SET denial_first_posted = '2026-02-01', balance = 2000 WHERE cpt = 'G2211'")
    send(store, C1, ("99214", 15000), ("G2211", 2000))
    c.execute("UPDATE claims_837 SET person_key = 77")
    c.execute("UPDATE lines_837 SET modifiers = ? WHERE procedure_code = '99214'", (mods,))
    c.commit()
    a = look(store)
    assert (("refused_on_paper", "visit_with_25") in a["proved"]) == proved, (a["proved"], left(a))


# --------------------------------------------------------------------------------------------------- a claim nobody answered, by its visit
@pytest.mark.parametrize("verdict, reason", [("waiting", "not_due"), ("status_only", None)])
def test_a_visit_and_the_claim_we_sent_for_it_are_one_service(store, verdict, reason):
    """EMA's visit names no claim number, the claim files tie the two: the service is judged once, under the claim's own number."""
    c = store.conn
    ema(store, 1, bill=None)
    c.execute("UPDATE ema_lines SET bill = NULL, claim_id = NULL, person = 77")
    send(store, C1, ("99213", 20000), on=LATER)
    c.execute("UPDATE claims_837 SET person_key = 77")
    decided(store, C1, verdict, services=None)
    a = look(store)
    assert a["no_answer"]["on_its_own_claim"][:2] == (1, 20000), a["no_answer"]
    assert {k: v[:2] for k, v in a["proved"].items()} == ({("no_answer", reason): (1, 20000)} if reason else {})
    assert [(g["part"], g["cents"]) for g in a["gap_lines"]] == ([] if reason else [("no_answer", 20000)])


def test_a_visit_nobody_sent_a_claim_for_is_judged_by_itself(store):
    ema(store, 1, bill=None)
    store.conn.execute("UPDATE ema_lines SET bill = NULL, claim_id = NULL, person = 77")
    store.conn.commit()
    a = look(store)
    assert "on_its_own_claim" not in a["no_answer"] and [(g["part"], g["cents"]) for g in a["gap_lines"]] == [("no_answer", 20000)]


# ------------------------------------------------------------------------------------------------------ whole claims, fixed benefits, small money
@pytest.mark.parametrize("billed", [False, True], ids=["a_code_nobody_billed", "a_code_we_billed"])
def test_a_whole_claims_answer_under_one_code_is_the_claims_answer(store, billed):
    """A supplement answers a copy of the claim with one line under 99199: no service of ours was refused."""
    remit(store, claim(C1, ln("99213", 12000, 8000, [("CO", "45", 4000)], allowed=8000), ln("17000", 8000, 5000, [("CO", "45", 3000)], allowed=5000)))
    if billed:
        send(store, C1, ("99199", 20000))
    remit(store, claim(C1, ln("99199", 20000, 0, [("OA", "18", 20000)]), st="2", cfi="15"), on="2026-03-01", payer=SECOND)
    assert ([x[1] for x in left(look(store))] == []) == (not billed)


def test_a_fixed_benefit_beyond_the_charge_is_counted_once(store):
    """A plan that pays a fixed benefit: $400.00 for a service charged $300.00 (121: $100.00 added), of which it paid the patient $100.00 (100)."""
    remit(store, claim(C1, ln("17000", 30000, 40000, [("OA", "121", -10000)], allowed=40000), cadj=[("OA", "100", 10000)], paid=30000, charge=30000))
    a = look(store)
    assert left(a) == [] and a["proved"] == {}, (left(a), a["proved"])


def test_a_service_paid_its_whole_charge_is_owed_nothing(store):
    """The reason that took the charge (97) and the one that gave it back (94) stand on one paid line."""
    remit(store, claim(C1, ln("99213", 17700, 17700, [("OA", "97", 17700), ("OA", "94", -17700)], allowed=17700)))
    assert left(look(store)) == []


@pytest.mark.parametrize("worth, named", [(99, True), (100, False)])
def test_what_is_worth_under_a_dollar_is_on_no_list_by_the_owners_floor(store, worth, named):
    usual(store, "J3301", worth)
    remit(store, claim(C1, ln("J3301", 1500, 0, [("CO", "16", 1500)])))
    a = look(store)
    assert (("refused", "under_a_dollar") in a["proved"]) == named and (left(a) == []) == named


def test_every_reason_has_its_words():
    assert {"few_answers", "under_a_dollar"} <= set(ed.PROVED) and all(isinstance(v, str) and v for v in ed.PROVED.values())


# ------------------------------------------------------------------------------------------------- the federal employees' plan and Medicare's fee
def the_plan_is(store, lk, lob):
    """The insurer map's product behind a line."""
    store.conn.execute("INSERT INTO imap_plans (plan_id, lob) SELECT c.plan_id, ? FROM imap_lines l JOIN imap_cells c ON c.cell_id = l.cell_id WHERE l.line_key = ?",
                       (lob, lk))
    store.conn.commit()


@pytest.mark.parametrize("lob, part, of, right", [("fep", 1, 1, True), ("fep", 0.5, 1, True), ("fep", 1, 0, True), ("fep", 0.85, 1, True), ("fep", 0.9, 1, False),
                                                  ("commercial", 1, 1, False)],
                         ids=["medicares_fee", "half_of_it", "the_other_states", "a_pas_part", "no_part_of_it", "another_plan"])
def test_the_federal_plan_pays_medicares_fee_for_its_retired_members(store, lob, part, of, right):
    """By law it pays no more than Medicare does for a member of 65 or older without Medicare's Part B, whatever its network's price is. Nineteen such
    payments stood in the check as short."""
    from remitwatch.mpfs import MPFS, medicare_amount
    fees = [medicare_amount("2026", state, "17311") for state in sorted(MPFS["2026"])]
    assert len(set(fees)) == 2 and min(fees) > 50000
    pay = round(fees[of] * part)
    tk = remit(store, claim(C1, ln("17311", 200000, pay, [("CO", "45", 200000 - pay)], allowed=pay)))
    plan_price(store, f"{tk}-0-0", 90000)
    the_plan_is(store, f"{tk}-0-0", lob)
    a = look(store)
    assert left(a) == ([] if right else [("short", "17311", 90000 - pay)]) and ("medicares_fee" in a["price"]) == right


def test_the_plans_part_for_a_pa_is_no_part_of_a_physicians(store):
    from remitwatch.mpfs import medicare_amount
    pay = round(medicare_amount("2026", "KY", "17311") * 0.85)
    tk = remit(store, claim(C1, ln("17311", 200000, pay, [("CO", "45", 200000 - pay)], allowed=pay)))
    plan_price(store, f"{tk}-0-0", 90000)
    the_plan_is(store, f"{tk}-0-0", "fep")
    npi = store.conn.execute("SELECT rendering_provider_npi FROM lines WHERE line_key = ?", (f"{tk}-0-0",)).fetchone()[0]
    store.conn.execute("INSERT INTO provider_tiers (npi, tier) VALUES (?, 'physician')", (npi,))
    store.conn.commit()
    assert left(look(store)) == [("short", "17311", 90000 - pay)]


# ----------------------------------------------------------------------------------------------------- the row on the day's dearer procedure
@pytest.mark.parametrize("where, right", [("the_first_answer", True), ("another_code", False), ("a_closed_question", False)])
def test_the_days_dearer_procedure_answered_twice_has_its_row_on_one_answer(store, where, right):
    """Humana paid a repair and a Mohs of one day at half each, and gave the repair's answer a second time. Its row stands on the first answer: the Mohs is
    rightly the later procedure all the same."""
    tk = remit(store, claim(C1, ln("17311", 100000, 30000, [("CO", "45", 70000)], svc=DAY, allowed=30000)))
    plan_price(store, f"{tk}-0-0", 60000)
    other_procedure(store, paid=35000)
    other_procedure(store, paid=35000)
    lk = store.conn.execute("SELECT line_key FROM lines WHERE procedure_code = '14040' ORDER BY rowid LIMIT 1").fetchone()[0]
    item(store, F.claim_id(7), "14040" if where != "another_code" else "12001", signal="UNDERPAID_VS_OWN_RATE", category="underpayment",
         line_key="gone" if where != "a_closed_question" else lk, expected_cents=70000)
    if where == "a_closed_question":
        store.conn.execute("UPDATE findings SET stale = 1")
        store.conn.commit()
        item(store, F.claim_id(5), "11102", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", line_key="another visit's", expected_cents=9000)
    assert ("17311" in [g["code"] for g in look(store)["gap_lines"]]) == (not right)
