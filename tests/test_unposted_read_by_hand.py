"""
The hand read of 29 Dec 2026 of every open "Post the payment" item (REMIT_NOT_POSTED, ema_checks.unposted_remits, C4 with
its claim-by-claim reading K8): 43 items, each read against its remittance, EMA's lines and EMA's ledger. Most were right.
Eight asked billers to post money that is not there, and a few were right with a page that misled. Each is a rule here.

  1. The payer reversed a claim for less than it had paid. A supplement paid $160.40; months later it reversed the claim
     and paid it again, both at $131.50. A reversal undoes the payment as the payer then holds it, so the payer held only
     $131.50 as paid by then: the other $28.90 had gone back to it before, on no remittance (a refund). EMA shows just
     that: $160.40 posted and $28.90 taken out by a person, $131.50 in all, what the payer's newest answer pays. The item
     said "post $28.90". Only where one payment stood, the payer paid the claim again after the reversal, and EMA's money
     from the payer on the claim is exactly what the newest answer pays.
  2. The remittance's claims add up to more than its check. An indemnity plan pays a fixed $120.00 a visit: $71.35 to the
     practice, its whole discounted price, and the rest to the patient (the line says so with reason 100). The check is
     $71.35, and EMA posted $71.35. The item said "$48.65 short". What a remittance's claims pay beyond its check, with
     its provider-level entries counted, never came with it: it is never money to post.
  3. The deposit is not the claims' sum. The payer kept part of a payment (or all of it) for another claim: the page sent
     the biller to the bank for an amount that was never deposited. It now says what the deposit is, and which claim the
     payer kept the rest for.
  4. EMA has nothing open on the claim. The payment was never posted and the claim was closed by a write-off: posting the
     money alone would leave the claim in credit. The page now says how much of the write-off to take back with it.
  5. The same money out twice. EMA posted a payment in full, a person took part of it out under the same check, and then
     the payer's own takeback was posted under its own check. The page said "post it line by line as the 835 shows",
     though the whole check had been posted. It now names the entry to reverse.
  6. EMA has no claim for the payment. The page now says so, so that the biller looks for the visit first.
  7. EMA's Production report is too old to judge a payment by. The items it listed before stayed on record as an earlier
     release had made them, so none of the above reached them until the next report. They are now judged again as of that
     report's own day; nothing new is listed by it.

Every row is invented (tests/ema_fixtures.py and the builders of tests/test_guard_unposted_claims.py); both store kinds run
the same detection.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import ema_checks as ec
from remitwatch.detect import _fid
from tests import ema_fixtures as F
from tests.test_guard_unposted_claims import (_env, charge, kind, later, ln, load, pairs, pay, remit, run,  # noqa: F401
                                              summary, unposted, world)
from tests.test_unposted_list_fixes import _drawer, listed, said

D = dt.date
P = F.PAYERS
SUPP = "SUPPLEMENT TEST CO"
SUPP_IN_EMA = "Supplement Test Co"
SUPP_WHO = {"primary": P["medicare"], "secondary": SUPP_IN_EMA}
INDEMNITY = "TESTCARE LIFE"
INDEMNITY_IN_EMA = "Testcare Life"
LATE = "2026-11-10"
CHECK = F.check_no(1)


def as_second(paid: float, *, status: str = "2", code: str = "88312", lines: bool = True, more=(), pcn: str | None = None) -> dict:
    """One answer of the supplement on claim 3: `paid` on `code` (with `more` lines), or for the claim alone (`lines` False)."""
    back = -1 if status == "22" else 1
    one = {"pcn": pcn or F.claim_id(3), "status": status}
    if not lines:
        return dict(one, lines=[dict(ln(code, back * 300, 0))], paid=paid)
    return dict(one, lines=[ln(code, back * 300, paid, [("OA", "23", back * 300 - paid)]), *more])


def second_in_ema(check, dollars, on, code="88312"):
    return pay(F.link_no(3), check, dollars, cpt=code, posted=on, payer=SUPP_IN_EMA, **SUPP_WHO)


def supplement(store, *answers, extra=(), paid=160.40, first=None) -> str:
    """Medicare paid claim 3 on Mar 20. The supplement's check of Apr 2 paid it `paid`; `answers`: its later remittances,
    [(day, [claims])]. Returns that first check's key."""
    remit(store, trace="MCR0000033", paid_on="2026-03-20", payer="MEDICARE OF KENTUCKY",
          claims=[{"pcn": F.claim_id(3), "status": "1", "lines": [ln("88312", 300, 80, [("PR", "2", 160.40), ("CO", "45", 59.60)])]}])
    tk = remit(store, trace=CHECK, paid_on="2026-04-02", payer=SUPP, claims=[first or as_second(paid)])
    for i, (on, claims) in enumerate(answers):
        remit(store, trace=F.check_no(20 + i), paid_on=on, payer=SUPP, claims=claims)
    return tk


def supplements_ema(*entries, until=D(2026, 11, 5)) -> list:
    """EMA's rows of claim 3: the charge, Medicare's payment and the supplement's `entries` [(check, dollars, day)]."""
    return [charge(F.link_no(3), cpt="88312", amount=300, **SUPP_WHO),
            pay(F.link_no(3), "MCR0000033", 80, cpt="88312", posted=D(2026, 3, 24), payer=P["medicare"], contractual=59.60, **SUPP_WHO),
            *[second_in_ema(*e) for e in entries], later(posted=until)]


# ------------------------------------------------------------------- 1. a payment the payer reversed for less than it had paid
def test_what_went_back_before_the_payer_reversed_the_claim_is_not_money_to_post(world, tmp_path):
    """The supplement paid $160.40 on Apr 2 and EMA posted it. A person took $28.90 out in June. In September the supplement
    reversed the claim for $131.50 and paid $131.50 again, on one remittance: it held only $131.50 as paid by then, and
    that is what EMA holds. The item said EMA was $28.90 short; there is nothing to post."""
    store, lg = world
    tk = supplement(store, ("2026-09-10", [as_second(-131.50, status="22"), as_second(131.50)]))
    load(store, lg, tmp_path, supplements_ema((CHECK, 160.40, D(2026, 4, 6)), (CHECK, -28.90, D(2026, 6, 15))), pairs(3))
    run(store, today=LATE)
    assert listed(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["n"], s["short_n"], s["accounted_cents"]) == (0, 0, 2890), s
    # and the weekly self-audit reads the payment the same
    assert ec.payment_shortfalls(store.conn, [{"tk": tk, "paid_on": "2026-04-02"}]) == {tk: 0}


def test_the_item_a_person_took_out_leaves_with_its_reason_once_the_payer_says_so(world, tmp_path):
    """Before the supplement's answer of September the same entry is a check first (a person reversed $28.90 and no 835 took
    it back). When that answer comes in, the item leaves with the rule that took it off, never kept as vanished."""
    store, lg = world
    tk = supplement(store)
    load(store, lg, tmp_path, supplements_ema((CHECK, 160.40, D(2026, 4, 6)), (CHECK, -28.90, D(2026, 6, 15)),
                                              until=D(2026, 7, 20)), pairs(3))
    run(store, today="2026-07-25")
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_backed_out", 2890)], said(store, tk)
    remit(store, trace=F.check_no(20), paid_on="2026-07-22", payer=SUPP, claims=[as_second(-131.50, status="22"), as_second(131.50)])
    det = run(store, today="2026-07-26")
    assert listed(store, tk) == [], said(store, tk)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_explained", det.retired


def test_the_same_where_the_reversal_and_the_new_answer_name_no_service(world, tmp_path):
    """The supplement paid $141.30 for the claim's one service on Apr 2. On its check of May 6, which also pays another
    claim $17.20, it reversed $70.65 of the claim and paid $70.65 again, naming no service. EMA posted the -$70.65 under
    that check and not the $70.65. EMA holds $70.65 from the supplement, which is what its newest answer pays: nothing to post
    on the check of May 6, which read '$70.65 short'."""
    store, lg = world
    first = supplement(store, paid=141.30)
    tk = remit(store, trace=F.check_no(21), paid_on="2026-05-06", payer=SUPP,
               claims=[as_second(-70.65, status="22", lines=False), as_second(70.65, lines=False),
                       {"pcn": F.claim_id(1), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1], "status": "2",
                        "lines": [ln("99213", 150, 17.20, [("OA", "23", 132.80)])]}])
    who = dict(patient=1, primary=P["medicare"], secondary=SUPP_IN_EMA)
    rows = supplements_ema((CHECK, 141.30, D(2026, 4, 6)), (F.check_no(21), -70.65, D(2026, 6, 15))) + [
        charge(F.link_no(1), **who), pay(F.link_no(1), F.check_no(21), 17.20, posted=D(2026, 5, 9), payer=SUPP_IN_EMA, **who)]
    load(store, lg, tmp_path, rows, pairs(3) + pairs(1, patient=1))
    run(store, today=LATE)
    assert listed(store, tk) == [] and listed(store, first) == [], (said(store, tk), said(store, first))
    assert summary(store)["accounted_cents"] == 7065, summary(store)


KEEPS = {
    # the whole payment was reversed: the payer's own takeback, and a person's entry beside it, are two entries
    "the reversal names all of the payment": (
        [("2026-09-10", [as_second(-160.40, status="22"), as_second(131.50)])],
        [(CHECK, 160.40, D(2026, 4, 6)), (CHECK, -28.90, D(2026, 6, 15)), (F.check_no(20), -28.90, D(2026, 9, 14))], 2890),
    # EMA took out more than had gone back: what it holds is not what the newest answer pays
    "ema holds less than the newest answer pays": (
        [("2026-09-10", [as_second(-131.50, status="22"), as_second(131.50)])],
        [(CHECK, 160.40, D(2026, 4, 6)), (CHECK, -50.00, D(2026, 6, 15))], 5000),
    # the payer took part back and paid nothing again: that part alone is gone
    "nothing is paid again": (
        [("2026-09-10", [as_second(-131.50, status="22")])],
        [(CHECK, 160.40, D(2026, 4, 6)), (CHECK, -28.90, D(2026, 6, 15)), (F.check_no(20), -131.50, D(2026, 9, 14))], 2890),
    # the reversal came first: what it undid is no payment that stood
    "the payment came after the reversal": (
        [("2026-03-28", [as_second(-131.50, status="22"), as_second(131.50)])],
        [(CHECK, 160.40, D(2026, 4, 6)), (CHECK, -28.90, D(2026, 6, 15)), (F.check_no(20), 0, D(2026, 3, 30))], 2890),
}


@pytest.mark.parametrize("name", sorted(KEEPS))
def test_a_payment_ema_lacks_stays_where_the_payers_reversal_says_nothing_of_it(world, tmp_path, name):
    """Each case is one step away from the rule above, and the money EMA lacks stays listed, to the cent."""
    store, lg = world
    answers, entries, cents = KEEPS[name]
    tk = supplement(store, *answers)
    load(store, lg, tmp_path, supplements_ema(*[e for e in entries if e[1]]), pairs(3))
    run(store, today=LATE)
    assert [f["shortfall_cents"] for f in listed(store, tk)] == [cents], said(store, tk)


def test_a_payment_of_two_services_only_one_of_which_was_reversed_stays(world, tmp_path):
    """The supplement paid $131.50 on 88312 and $28.90 on 88305, $160.40 in all. It reversed the 88312 alone and paid it
    again. A person had taken the 88305's $28.90 out of EMA: the reversal never spoke of that service, so its money is
    still the practice's, and the item stays."""
    store, lg = world
    two = as_second(131.50, more=[ln("88305", 90, 28.90, [("OA", "23", 61.10)])])
    tk = supplement(store, ("2026-09-10", [as_second(-131.50, status="22"), as_second(131.50)]), first=two)
    rows = supplements_ema((CHECK, 131.50, D(2026, 4, 6)), (CHECK, 28.90, D(2026, 4, 6), "88305"),
                           (CHECK, -28.90, D(2026, 6, 15), "88305"))
    rows.append(charge(F.link_no(3), cpt="88305", amount=90, **SUPP_WHO))
    load(store, lg, tmp_path, rows, pairs(3))
    run(store, today=LATE)
    assert [f["shortfall_cents"] for f in listed(store, tk)] == [2890], said(store, tk)


def test_a_payment_of_two_services_reversed_with_no_service_named_stays(world, tmp_path):
    """The same two services, and a reversal of $131.50 that names no service: it may be the 88312 alone, so it proves
    nothing of the 88305's $28.90. The item stays."""
    store, lg = world
    two = as_second(131.50, more=[ln("88305", 90, 28.90, [("OA", "23", 61.10)])])
    tk = supplement(store, ("2026-09-10", [as_second(-131.50, status="22", lines=False), as_second(131.50, lines=False)]), first=two)
    rows = supplements_ema((CHECK, 131.50, D(2026, 4, 6)), (CHECK, 28.90, D(2026, 4, 6), "88305"),
                           (CHECK, -28.90, D(2026, 6, 15), "88305"))
    rows.append(charge(F.link_no(3), cpt="88305", amount=90, **SUPP_WHO))
    load(store, lg, tmp_path, rows, pairs(3))
    run(store, today=LATE)
    assert [f["shortfall_cents"] for f in listed(store, tk)] == [2890], said(store, tk)


def test_a_reversal_beside_two_payments_that_both_stand_proves_nothing(world, tmp_path):
    """The supplement paid the claim $160.40 and, a week later, $40.00 more. Its reversal of $131.50 is neither payment's, so
    nobody can say which one it undid: a person's $28.90 entry under the first check stays listed."""
    store, lg = world
    tk = supplement(store, ("2026-04-09", [as_second(40.00)]),
                    ("2026-09-10", [as_second(-131.50, status="22"), as_second(131.50)]))
    load(store, lg, tmp_path, supplements_ema((CHECK, 160.40, D(2026, 4, 6)), (F.check_no(20), 40.00, D(2026, 4, 13)),
                                              (CHECK, -28.90, D(2026, 6, 15))), pairs(3))
    run(store, today=LATE)
    assert [f["shortfall_cents"] for f in listed(store, tk)] == [2890], said(store, tk)


# ------------------------------------------------------------------- 2. the claims add up to more than the check
def indemnity(store, *, claims=1, check=71.35, plb=(), code="99213") -> str:
    """The indemnity plan's remittance of Mar 20: $120.00 a claim (the patient's part of it said with reason 100), and a check
    of `check` for all of it."""
    cl = []
    for n in range(1, claims + 1):
        last, first = F.x12_name(n - 1)
        cl.append({"pcn": F.claim_id(n), "last": last, "first": first,
                   "lines": [ln(code, 150, 120.00, [("CO", "45", 78.65), ("CO", "100", -48.65)])]})
    return remit(store, trace=CHECK, paid_on="2026-03-20", payer=INDEMNITY, claims=cl, deposit=check, plb=plb)


def indemnity_ema(*posted, claims=1) -> list:
    rows = [charge(F.link_no(n), patient=n - 1, primary=INDEMNITY_IN_EMA) for n in range(1, claims + 1)]
    return rows + [pay(F.link_no(n), CHECK, dollars, posted=D(2026, 3, 24), payer=INDEMNITY_IN_EMA, patient=n - 1,
                       primary=INDEMNITY_IN_EMA) for n, dollars in posted] + [later()]


def test_what_a_remittance_pays_beyond_its_check_is_never_money_to_post(world, tmp_path):
    """The plan's remittance says it paid $120.00 on the visit. Its check is $71.35, the practice's whole price: the line says
    with reason 100 that $48.65 went to the patient. EMA posted the $71.35. The item said '$48.65 short'; that money
    never came."""
    store, lg = world
    tk = indemnity(store)
    load(store, lg, tmp_path, indemnity_ema((1, 71.35)), pairs(1))
    run(store)
    assert listed(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["n"], s["short_n"], s["accounted_cents"]) == (0, 0, 4865), s
    assert ec.payment_shortfalls(store.conn, [{"tk": tk, "paid_on": "2026-03-20"}]) == {tk: 0}


def test_such_a_payment_ema_never_posted_is_listed_for_what_the_check_brought(world, tmp_path):
    """The same remittance, and EMA posted nothing of it. The item asks for the $71.35 the check brought, never the $120.00
    the claim names, and the page's action, its deposit and the list agree."""
    store, lg = world
    tk = indemnity(store)
    load(store, lg, tmp_path, indemnity_ema(), pairs(1))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 7135)], said(store, tk)
    page = _drawer(store, got[0], "2026-05-03")
    assert "$71.35" in page["text"] and "$120.00" in page["text"] and "$48.65" in page["text"], page["text"]
    assert "never came" in page["text"], page["text"]
    assert ec.payment_shortfalls(store.conn, [{"tk": tk, "paid_on": "2026-03-20"}]) == {tk: 7135}


def test_what_ema_lacks_of_the_check_itself_stays_listed(world, tmp_path):
    """EMA posted $50.00 of the $71.35 the check brought: $21.35 is still to post, not the $70.00 the claim's figure says."""
    store, lg = world
    tk = indemnity(store)
    load(store, lg, tmp_path, indemnity_ema((1, 50.00)), pairs(1))
    run(store)
    assert [f["shortfall_cents"] for f in listed(store, tk)] == [2135], said(store, tk)


def test_a_check_less_than_its_claims_by_a_provider_level_entry_is_read_as_before(world, tmp_path):
    """The check is $71.35 because the payer took a $48.65 fee for the whole deposit, not a part that never came: the entry
    explains the difference, so nothing is 'beyond the check', and the fee rule reads it as it did."""
    store, lg = world
    tk = indemnity(store, plb=[("CS", "FEE", 48.65)])
    load(store, lg, tmp_path, indemnity_ema(), pairs(1))
    run(store)
    assert [f["shortfall_cents"] for f in listed(store, tk)] == [12000], said(store, tk)


def test_two_claims_beyond_their_check_ask_only_for_what_came(world, tmp_path):
    """Two visits at $120.00 each and one check of $142.70. EMA posted neither: the item asks for $142.70, and the page says that
    the claims add up to $97.30 more than the check."""
    store, lg = world
    tk = indemnity(store, claims=2, check=142.70)
    load(store, lg, tmp_path, indemnity_ema(claims=2), pairs(1) + pairs(2, patient=1))
    run(store)
    got = listed(store, tk)
    assert [f["shortfall_cents"] for f in got] == [14270], said(store, tk)
    page = _drawer(store, got[0], "2026-05-03")
    assert "$97.30" in page["text"] and "$142.70" in page["text"], page["text"]


def test_a_remittance_that_moved_no_money_is_still_asked_for(world, tmp_path):
    """A remittance that reports $120.00 paid and moves no money at all (a $0 deposit) is a payment that never arrived: ask the
    plan for it, as before."""
    store, lg = world
    tk = indemnity(store, check=0)
    load(store, lg, tmp_path, indemnity_ema(), pairs(1))
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("payment_never_arrived", 12000)], said(store, tk)


# ------------------------------------------------------------------- 3. the deposit is not the claims' sum
def kept_for_another(store, kept: float) -> str:
    """The plan's check of Mar 20 pays claims 1 and 2, $96.00 and $54.00, less `kept`, taken back for claim 7 (paid $90.00 a
    year before)."""
    remit(store, trace="OLD0000007", paid_on="2025-03-20", claims=[
        {"pcn": F.claim_id(7), "last": F.x12_name(2)[0], "first": F.x12_name(2)[1],
         "lines": [ln("17110", 200, 90.00, [("CO", "45", 110)], svc="2025-03-03")]}])
    return remit(store, trace=CHECK, paid_on="2026-03-20", plb=[("WO", F.claim_id(7), kept)], claims=[
        {"pcn": F.claim_id(1), "lines": [ln("99213", 150, 96.00, [("CO", "45", 54)])]},
        {"pcn": F.claim_id(2), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1], "lines": [ln("99212", 100, 54.00, [("CO", "45", 46)])]}])


def test_the_page_names_the_deposit_and_the_claim_the_payer_kept_money_for(world, tmp_path):
    """$150.00 was paid and $90.00 of it kept back for claim 7: the bank got $60.00. The page said to find a deposit of
    $150.00. It now says $60.00, and that the payer kept $90.00 for claim 7."""
    store, lg = world
    tk = kept_for_another(store, 90.00)
    load(store, lg, tmp_path, [charge(F.link_no(1)), charge(F.link_no(2), cpt="99212", amount=100, patient=1), later()],
         pairs(1) + pairs(2, patient=1))
    run(store)
    got = listed(store, tk)
    assert [f["shortfall_cents"] for f in got] == [15000], said(store, tk)
    text = _drawer(store, got[0], "2026-05-03")["text"]
    assert "Find the deposit of $60.00 on the bank statement" in text, text
    assert f"kept $90.00 of this payment back for claim {F.claim_id(7)} (17110, service Mar 3, 2025)" in text, text
    assert "for that date and amount" not in text, text


def test_the_page_says_so_where_the_payer_kept_all_of_it(world, tmp_path):
    """The payer kept the whole $150.00 for claim 7, so there is no deposit to look for at all."""
    store, lg = world
    tk = kept_for_another(store, 150.00)
    load(store, lg, tmp_path, [charge(F.link_no(1)), charge(F.link_no(2), cpt="99212", amount=100, patient=1), later()],
         pairs(1) + pairs(2, patient=1))
    run(store)
    got = listed(store, tk)
    assert [f["shortfall_cents"] for f in got] == [15000], said(store, tk)
    text = _drawer(store, got[0], "2026-05-03")["text"]
    assert "No deposit came with it" in text and "Find the deposit" not in text, text
    assert f"claim {F.claim_id(7)}" in text, text
    assert "never arrived" not in text and "reissue" not in text, text


def test_a_payment_whose_deposit_is_its_claims_sum_reads_as_before(world, tmp_path):
    store, lg = world
    tk = remit(store, trace=CHECK, paid_on="2026-03-20", claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 96, [("CO", "45", 54)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    text = _drawer(store, listed(store, tk)[0], "2026-05-03")["text"]
    assert "Find the deposit on the bank statement (or the payer's portal) for that date and amount." in text, text
    assert "kept" not in text and "write-off" not in text and "open on this claim" not in text, text


# ------------------------------------------------------------------- 4. EMA has nothing open on the claim
def closed_claim(store, lg, tmp_path, off: float, **kw) -> dict:
    """The plan paid claim 1 $96.00 and EMA never posted it; EMA wrote `off` of the $150.00 charge off."""
    tk = remit(store, trace=CHECK, paid_on="2026-03-20", claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 96, [("CO", "45", 54)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1)),
                               F.production_row(link=F.link_no(1), cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 4, 20),
                                                payer=P["bcbs"], contractual=off, group="CO", reason="45"),
                               *kw.get("more", ()), later()], pairs(1))
    run(store)
    got = listed(store, tk)
    assert [f["shortfall_cents"] for f in got] == [9600], said(store, tk)
    return _drawer(store, got[0], "2026-05-03")


def test_a_payment_of_a_claim_ema_closed_says_to_take_the_write_off_back(world, tmp_path):
    """EMA wrote the whole $150.00 off, so nothing is open. Posting the $96.00 alone would leave the claim $96.00 in credit: the
    page says to take $96.00 of the write-off back as it is posted."""
    text = closed_claim(*world, tmp_path, 150.00)["text"]
    assert "EMA shows nothing open on this claim" in text, text
    assert "take back $96.00 of the write-off" in text, text
    assert "or the claim goes into credit" in text, text


def test_a_payment_of_a_claim_partly_open_says_how_much_to_take_back(world, tmp_path):
    """EMA wrote $110.00 off and leaves $40.00 open: $56.00 of the write-off has to come back with the $96.00."""
    text = closed_claim(*world, tmp_path, 110.00)["text"]
    assert "EMA shows only $40.00 open on this claim" in text and "take back $56.00 of the write-off" in text, text


def test_a_payment_of_a_claim_that_is_open_says_nothing_of_a_write_off(world, tmp_path):
    """EMA wrote off only the contractual $54.00: the $96.00 is open, and the page is as it was."""
    text = closed_claim(*world, tmp_path, 54.00)["text"]
    assert "open on this claim" not in text and "write-off" not in text, text


def test_a_claim_closed_by_other_money_is_looked_at_first(world, tmp_path):
    """The patient paid the $96.00 themselves, and nothing beyond the contractual was written off: no write-off can come back.
    The page says to see what closed the claim before posting."""
    more = [F.production_row(link=F.link_no(1), cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 4, 20), payer=P["bcbs"], pat_paid=96.00)]
    text = closed_claim(*world, tmp_path, 54.00, more=more)["text"]
    assert "EMA shows nothing open on this claim" in text and "see what closed it" in text, text
    assert "take back" not in text, text


# ------------------------------------------------------------------- 5. the same money taken out twice
def test_money_taken_out_twice_names_the_entry_to_reverse(world, tmp_path):
    """The supplement paid $160.40, then reversed it whole and paid $28.90: $131.50 back. EMA posted the check in full, posted
    that takeback under the supplement's own check, and on Sep 21 a person took the same $131.50 out once more under the
    first check. EMA is $131.50 short, but nothing has to be posted from the first check: the entry of Sep 21 has to be
    reversed. The page named the remittance's lines to post."""
    store, lg = world
    tk = supplement(store, ("2026-08-10", [as_second(-160.40, status="22"), as_second(28.90)]))
    load(store, lg, tmp_path, supplements_ema((CHECK, 160.40, D(2026, 4, 6)), (F.check_no(20), -131.50, D(2026, 8, 14)),
                                              (CHECK, -131.50, D(2026, 9, 21))), pairs(3))
    run(store, today=LATE)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 13150)], said(store, tk)
    page = _drawer(store, got[0], LATE)
    text = page["text"]
    assert text.startswith("Fix a posting in EMA: $131.50 of SUPPLEMENT TEST CO's payment of Apr 2, 2026"), text
    assert "taken out twice" in text, text
    assert "Reverse the entry of Sep 21, 2026 (88312 $131.50)" in text, text
    assert "Aug 14, 2026" in text, text
    assert "line by line as the 835 shows" not in text and "Find the deposit" not in text, text
    assert "as you post" not in text and "before you post" not in text, text        # nothing new is posted here
    assert "taken out twice" in page["sentence"], page["sentence"]
    assert "twice" in got[0]["hint"], got[0]["hint"]


def test_money_taken_out_twice_and_written_off_names_the_write_off_too(world, tmp_path):
    """The same, and the person wrote the $131.50 off as they took it out: with the entry reversed, the write-off has to come
    back too, or the claim goes into credit."""
    store, lg = world
    tk = supplement(store, ("2026-08-10", [as_second(-160.40, status="22"), as_second(28.90)]))
    rows = supplements_ema((CHECK, 160.40, D(2026, 4, 6)), (F.check_no(20), -131.50, D(2026, 8, 14)), (CHECK, -131.50, D(2026, 9, 21)))
    rows.append(F.production_row(link=F.link_no(3), cpt="88312", svc=D(2026, 3, 2), posted=D(2026, 9, 21), payer=SUPP_IN_EMA, contractual=263.00,
                                 group="CO", reason="45", **SUPP_WHO))
    load(store, lg, tmp_path, rows, pairs(3))
    run(store, today=LATE)
    text = _drawer(store, listed(store, tk)[0], LATE)["text"]
    assert "EMA shows nothing open on this claim: take back $131.50 of the write-off there as you reverse it, or the claim goes into credit." in text, text


def test_a_payers_takeback_ema_never_posted_is_not_the_same_money_twice(world, tmp_path):
    """The same reversal, but EMA never posted the supplement's own takeback: a person's $131.50 under the first check is that
    takeback, posted under the wrong number. EMA holds $28.90, the newest answer: nothing is short."""
    store, lg = world
    tk = supplement(store, ("2026-08-10", [as_second(-160.40, status="22"), as_second(28.90)]))
    load(store, lg, tmp_path, supplements_ema((CHECK, 160.40, D(2026, 4, 6)), (CHECK, -131.50, D(2026, 9, 21))), pairs(3))
    run(store, today=LATE)
    assert listed(store, tk) == [], said(store, tk)


# ------------------------------------------------------------------- 6. a payment EMA has no claim for
def test_a_payment_with_no_claim_in_ema_says_to_find_the_visit_first(world, tmp_path):
    """The plan's check pays claim 5, and no report of EMA names it. The page said only to post each line under the trace. It now
    says that EMA's reports hold no claim for it, with the claim, its code and its day."""
    store, lg = world
    tk = remit(store, trace=CHECK, paid_on="2026-03-20", claims=[
        {"pcn": F.claim_id(5), "last": F.x12_name(2)[0], "first": F.x12_name(2)[1], "lines": [ln("99213", 150, 96, [("CO", "45", 54)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    got = listed(store, tk)
    assert [f["shortfall_cents"] for f in got] == [9600], said(store, tk)
    text = _drawer(store, got[0], "2026-05-03")["text"]
    assert f"claim {F.claim_id(5)} (99213, service Mar 2, 2026)".lower() in text.lower(), text
    assert "RemitWatch finds no EMA claim for it" in text, text


# ------------------------------------------------------------------- 7. EMA's report is too old to judge by
OLD = "2026-12-20"          # more than 14 days after the report's last day


def test_a_rule_that_changed_corrects_an_item_while_emas_report_is_old(world, tmp_path, monkeypatch):
    """An earlier release listed the supplement's $28.90 on a fresh report. The report is 45 days old when today's rules run:
    they judge the payment as of the report's own day, find that EMA held just what the supplement's newest answer pays,
    and the item leaves with that reason. It stayed until the next report."""
    store, lg = world
    tk = supplement(store, ("2026-09-10", [as_second(-131.50, status="22"), as_second(131.50)]))
    load(store, lg, tmp_path, supplements_ema((CHECK, 160.40, D(2026, 4, 6)), (CHECK, -28.90, D(2026, 6, 15))), pairs(3))
    with monkeypatch.context() as m:
        m.setattr(ec, "_holds_the_newest_answer", lambda *a: False)
        run(store, today=LATE)
    assert [f["shortfall_cents"] for f in listed(store, tk)] == [2890], said(store, tk)
    det = run(store, today=OLD)
    assert listed(store, tk) == [], said(store, tk)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_explained", det.retired


def test_an_item_carried_while_the_report_is_old_gets_todays_words_and_keeps_a_persons_work(world, tmp_path):
    """The $150.00 of which the plan kept $90.00 back, listed by an earlier release that did not name the deposit, with a
    person's note and "Started". While EMA's report is old the item keeps its amount, the note and the status, says how old
    the report is, and now names the deposit."""
    store, lg = world
    tk = kept_for_another(store, 90.00)
    load(store, lg, tmp_path, [charge(F.link_no(1)), charge(F.link_no(2), cpt="99212", amount=100, patient=1), later()],
         pairs(1) + pairs(2, patient=1))
    run(store)
    c = store.conn
    fid = _fid("REMIT_NOT_POSTED", tk)
    c.execute("UPDATE findings SET evidence = json_remove(evidence, '$.kept_back'), hint = 'an older hint', notes = 'asked the bank', "
              "status = 'in_progress' WHERE finding_id = ?", (fid,))
    c.commit()
    run(store, today="2026-07-01")
    got = listed(store, tk)
    assert [(f["shortfall_cents"], f["notes"], f["status"]) for f in got] == [(15000, "asked the bank", "in_progress")], said(store, tk)
    assert got[0]["hint"] != "an older hint", got[0]["hint"]
    assert "May 1, 2026" in got[0]["state_basis"], got[0]["state_basis"]
    text = _drawer(store, got[0], "2026-07-01")["text"]
    assert "Find the deposit of $60.00 on the bank statement" in text, text
    assert summary(store)["fresh"] is False and summary(store)["n"] == 0, summary(store)


def test_an_old_report_lists_no_payment_that_was_not_on_record(world, tmp_path):
    """The same payment, and the first run comes when the report is already old: EMA may have posted it since, so nothing is
    listed."""
    store, lg = world
    tk = kept_for_another(store, 90.00)
    load(store, lg, tmp_path, [charge(F.link_no(1)), charge(F.link_no(2), cpt="99212", amount=100, patient=1), later()],
         pairs(1) + pairs(2, patient=1))
    run(store, today="2026-07-01")
    assert unposted(store, tk) == [], said(store, tk)
