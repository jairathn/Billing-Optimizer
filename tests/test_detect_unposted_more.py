"""
Round 2 of the money-gaps work on payments EMA never posted, detection's side (C4, ema_checks.unposted_remits, with its
claim-by-claim reading K8, ema_checks._claims_unposted, and the self-check's vanished check for its items). Each case is
a way an 835 payment EMA never posted, in whole or in part, landed on no list while the weekly self-audit counted it
(plans/progress/money-gaps.md, the NP findings):

  NP1   C4 judged only the last 365 days, while the audit judges every payment in the span Production covers. C4 now
        judges from Production's first posting when that is older, never before 2025 (the audit's population).
  NP2   One check number carried by several standing 835s. EMA's check of the number is given to one of them (the
        ledger's trace_key), and C4 skipped every other one as "matched by a key no EMA check carries": a payer's check
        split over two 835s, or another payer's 835 under the same paper number, was on no list. One payer's 835s under
        one number are now judged as one check, claim by claim, and another payer's 835 under it as its own payment. A
        claim two of the check's 835s paid is read line by line.
  NP10  An 835 with no trace number: C4 never read it. It is now judged by its claims: listed when a claim EMA has a
        claim for lacks the money, counted (never listed) where no EMA claim is on file; copies of one such remittance
        are one payment.
  NP12  A large check EMA posted short by no more than max($1, 0.5%) of it was taken as posted in full, though a claim
        lacked $40 of a $10,000 check. Such a check is now read claim by claim (K8) and listed when claims lack more
        than $1, never for more than the check lacks; rounding pennies spread over its claims stay no item. So is a
        check split over several 835s (NP2): one of them EMA never posted left the list once the rest was posted.
  NP6   A payment one of whose claims is for a service before Production's service box was dropped whole, though its
        other claim EMA never posted is in the box. It is now judged on the claims Production covers, and what it paid on
        the others is counted apart (outside_box_n, outside_box_cents), never listed and never read as short.
  NP5   The self-check fingerprinted an item about a payment of several claims (no bill of its own) by the remittance feed
        as a whole: any new 835, about anything, let it leave as "new facts" when a rule stopped making it. It is now
        fingerprinted by the bills of the payment's own claims (and EMA's checks of it), versioned so the build's first
        run never excuses a fingerprint the build before stored.
  NP4a  C4 dropped a check posted short by less than $25 with no trace in its summary; it was counted next, and never
        listed. Every check posted short by more than $1 is listed now (the owner's decision of 22 Dec 2026).
  NP11  A payment item a person worked (in progress) left the lists, stale, by new facts alone. A worked item about a
        payment EMA did not post now leaves only by EMA posting it, its remittance superseded or a person's decision.
  N3    (the review of this branch) EMA's checks of an 835's own trace never show a split check's member, an 835 with no
        trace, or a payment judged on part of its claims posted in full, so such an item a person worked stayed on Work
        now after its money was posted. C4's own verdict, nothing left to post (unposted_explained), now lets it go;
        money C4 still sees missing but does not list (unposted_not_listed) keeps it. A payment on a number another
        payer's 835 carries, and one with a payer's bonus beside its claims, leave once posted too; one with no trace
        whose claims EMA no longer has on file stays, as nothing of it can be checked.
  N1    (the review of this branch) EMA filed another payer's payment under the first payer's name on a shared number:
        what EMA posted under the number on the claims only that payer's 835 paid is now its own. Its follow-up: so it is
        for every payer of the number, one with an EMA check of its own there too, and another payer's posting on a claim
        both paid is never read as its own.
  N2    (the review of this branch) Only an exact copy of a remittance with no trace was one payment: the same one sent
        again a day later, or an earlier version beside a fuller one, was listed twice, or read as the payer paying
        twice. A claim another 835 of the payer processed the same within 7 days is now the same money: a remittance with
        no trace is judged on its other claims only, and not at all when it has none.
  L1-L5 (the review of this branch, its lows) The drawer of a split check adds up when EMA holds some of its money on the
        check's other claims (L1). What EMA shows posted of a claim partly before Production's box is taken off once, so it
        never hides what another claim lacks (L2). $1 or less left after an offset is rounding, on no list (L3).
        A number a payer used for payments months apart is not called one check, and a trace of punctuation alone is no
        trace (L4). An older payment under the number, too old to be judged, keeps EMA's posting of its own claims, so a
        newer payment EMA never posted is listed (L5).
  G1-G3 (the release review of 22 Dec 2026) One check on several 835s, one of which takes money back: EMA's posting of the
        takeback read as money posted too much, and hid a payment EMA lacked on another 835 of the check (G1). What EMA
        holds beyond the whole check is read on the claims that hold it (G2). A claim on two versions of one remittance
        under one number was listed on both; it counts once (G3).
  K2    (the same review) The payer took a claim back on a remittance that pays another claim, and paid it again on a third,
        neither posted: the one takeback explained the other claim's money and the new payment both.
  C     (the same review) EMA filed one claim of the second payer under the first payer's name, and the name then stood for
        the second payer on its other claims too: the first payer's own posting there hid the second payer's share.
  K8    A claim the payer took back and paid again (often corrected, on one remittance) read as "paid the same lines twice":
        the money the correction added, never posted, was an overpayment to wait on. A payment the payer took back is not
        one of two: what EMA still holds of it, net of the takeback, is all that counts for the new one. And what EMA
        posted on a claim under a number no 835 carries stood for each payment of the claim: a line only one of them paid
        now holds that one's money alone.

Every row is invented (tests/ema_fixtures.py and the builders of tests/test_guard_unposted_claims.py); both store kinds
(the server's file store and the serverless compact image) run the same detection.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import ema_checks as ec
from remitwatch import selfcheck as sc
from tests import ema_fixtures as F
from tests.test_guard_unposted_claims import (_env, charge, kind, later, ln, load, pairs, pay, remit, run,  # noqa: F401
                                              summary, unposted, world)
from tests.test_unposted_list_fixes import _drawer, listed, said

P = F.PAYERS
# What the plan here (a commercial one) paid twice is its own to ask for (24 Dec 2026, tests/test_paid_too_much.py): done, on no list.
# Until then it waited for the plan to take it back, and then was a refund to decide.
ASKS = "insurer_has_to_ask"

D = dt.date


def got(store, tk):
    """What the lists show of this payment's item, with what the plan has to ask for (on no list of work, but counted in the insurers'
    total): (state rule, amount)."""
    on = {f["finding_id"] for f in listed(store, tk)}
    return [(f["state_rule"], f["shortfall_cents"]) for f in unposted(store, tk) if f["finding_id"] in on or f["state_rule"] == ASKS]


# ------------------------------------------------------------------------- NP1: every payment in Production's span
def _old_world(store, *, first_posted=D(2025, 3, 7), paid_on="2025-03-20", svc=D(2025, 3, 3)):
    """Production's first posting is `first_posted` (a check EMA posted for claim 1); EMA never posted claim 2's $90 paid
    on `paid_on` for a visit of `svc`. Production reaches 2026-05-01. Returns the unposted payment's key and EMA's rows."""
    s = svc.isoformat()
    remit(store, trace=F.check_no(1), paid_on=(first_posted - dt.timedelta(days=2)).isoformat(),
          claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 80, [("CO", "45", 70)], svc=s)]}])
    tk = remit(store, trace=F.check_no(2), paid_on=paid_on,
               claims=[{"pcn": F.claim_id(2), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1],
                        "lines": [ln("99213", 150, 90, [("CO", "45", 60)], svc=s)]}])
    rows = [charge(F.link_no(1), svc=svc), pay(F.link_no(1), F.check_no(1), 80, svc=svc, posted=first_posted),
            charge(F.link_no(2), svc=svc, patient=1), later()]
    return tk, rows, pairs(1) + [F.ar_row(claim=F.claim_id(2), link=F.link_no(2), patient=1, svc=svc, current=0,
                                          aging=D(2026, 4, 25))]


def test_a_payment_older_than_365_days_inside_productions_span_is_listed(world, tmp_path):
    """Production's first posting is 2025-03-07 and today is 2026-05-03. EMA never posted claim 2's $90, paid 2025-03-20:
    C4 looked back only 365 days and made no item, while the audit counted the $90 as a gap. Production holds EMA's
    postings from 2025-03-07 on, so its silence on this payment proves EMA never posted it: listed, post the payment."""
    store, lg = world
    tk, rows, ar = _old_world(store)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, tk) == [("post_payment", 9000)], said(store, tk)
    assert summary(store)["cents"] == 9000


def test_a_recent_payment_ema_never_posted_is_listed_as_before(world, tmp_path):
    """Control: the same payment paid 2026-03-20 (inside 365 days) is listed, as it always was."""
    store, lg = world
    tk, rows, ar = _old_world(store, paid_on="2026-03-20", svc=D(2026, 3, 2))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, tk) == [("post_payment", 9000)], said(store, tk)


def test_a_payment_paid_before_productions_first_posting_is_not_judged(world, tmp_path):
    """A payment paid before the first posting Production holds (2025-03-05, before 2025-03-07) and older than 365 days:
    EMA may have posted it before the report starts, so its silence proves nothing. No item (the audit counts it as money
    it cannot check)."""
    store, lg = world
    tk, rows, ar = _old_world(store, paid_on="2025-03-05")
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert unposted(store, tk) == [], said(store, tk)


def test_productions_span_never_reaches_before_2025(world, tmp_path):
    """Production's first posting is 2024-11-10. EMA never posted a payment of 2024-12-01: before the population the
    owner's gates measure (services from 2025 on), never judged. One of 2025-01-15 is."""
    store, lg = world
    tk, rows, ar = _old_world(store, first_posted=D(2024, 11, 10), paid_on="2024-12-01", svc=D(2024, 11, 20))
    tk2 = remit(store, trace="880000777", paid_on="2025-01-15",
                claims=[{"pcn": F.claim_id(3), "last": F.x12_name(2)[0], "first": F.x12_name(2)[1],
                         "lines": [ln("99213", 150, 70, [("CO", "45", 80)], svc="2025-01-06")]}])
    rows += [charge(F.link_no(3), svc=D(2025, 1, 6), patient=2)]
    ar += [F.ar_row(claim=F.claim_id(3), link=F.link_no(3), patient=2, svc=D(2025, 1, 6), current=0, aging=D(2026, 4, 25))]
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert unposted(store, tk) == [], said(store, tk)
    assert got(store, tk2) == [("post_payment", 7000)], said(store, tk2)


def test_c4s_floor_is_the_population_the_audit_measures():
    """C4's floor is the audit's: services from 2025 on (selfcheck.SERVICE_FROM)."""
    assert ec.UNPOSTED_FROM == sc.SERVICE_FROM


# ------------------------------------------------------------------------------ NP2: a check number on several 835s
SPLIT = F.check_no(5)


def _split(store, posted, *, amount2=80):
    """One payer's check split over two 835s under one number, both paid 2026-03-20: claim 1 $100, claim 2 `amount2`
    dollars (another patient). EMA posts `posted` ({claim: dollars}) under the number. Returns both keys, EMA's rows and
    the A/R pairs."""
    a = remit(store, trace=SPLIT, paid_on="2026-03-20",
              claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = remit(store, trace=SPLIT, paid_on="2026-03-20",
              claims=[{"pcn": F.claim_id(2), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1],
                       "lines": [ln("99213", 150, amount2, [("CO", "45", 150 - amount2)])]}])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later()]
    rows += [pay(F.link_no(n), SPLIT, d, patient=n - 1) for n, d in sorted(posted.items())]
    return a, b, rows, pairs(1) + pairs(2, patient=1)


def test_a_check_split_over_two_835s_ema_posted_one_of_lists_the_other(world, tmp_path):
    """The payer split one check over two 835s (claim 1 $100, claim 2 $80). EMA posted claim 1's $100 under the number,
    and the ledger gave the check to the first 835: the second was skipped and its $80 was on no list. Judged as one
    check, claim by claim: the second 835's $80 is not posted, and its item names claim 2."""
    store, lg = world
    a, b, rows, ar = _split(store, {1: 100})
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert listed(store, a) == [], said(store, a)
    assert got(store, b) == [("post_payment", 8000)], said(store, b)
    ev = json.loads(listed(store, b)[0]["evidence"])
    assert [m["claim"] for m in ev["missing_claims"]] == [F.claim_id(2)], ev
    assert ev["shared_check"] == {"remittances": 2, "paid_cents": 18000, "ema_posted_cents": 10000}, ev
    assert "one of 2 remittances under this number" in listed(store, b)[0]["title"]
    d = _drawer(store, listed(store, b)[0], "2026-05-03")
    assert d["expected"] == 8000, d
    assert "came on 2 remittances" in d["text"] and "$180.00" in d["text"] and "$100.00" in d["text"], d["text"]
    s = summary(store)
    assert (s["n"], s["cents"], s["over_n"]) == (1, 8000, 0), s


def test_a_split_check_whose_other_claim_ema_posted_lists_the_first(world, tmp_path):
    """The mirror: EMA posted claim 2's $80 under the number, and the ledger gave the check to the first 835 (claim 1,
    $100). The first read "$20 short" (under the $25 floor of the time, so dropped) and the second was skipped: claim 1's $100 was on
    no list. Now the first 835's $100 is listed."""
    store, lg = world
    a, b, rows, ar = _split(store, {2: 80})
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, a) == [("post_payment", 10000)], said(store, a)
    assert listed(store, b) == [], said(store, b)


def test_a_split_check_ema_posted_in_full_is_no_item_and_no_over_posting(world, tmp_path):
    """Control: EMA posted both claims under the number. No item, and no over-posting of $80 on the first 835 (it was
    counted as one, and could be set against another payment of the payer)."""
    store, lg = world
    a, b, rows, ar = _split(store, {1: 100, 2: 80})
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and said(store, b) == []
    s = summary(store)
    assert (s["n"], s["short_n"], s["over_n"], s["over_cents"]) == (0, 0, 0, 0), s


def test_a_split_check_whose_money_ema_put_on_the_other_claim_lists_only_what_the_check_lacks(world, tmp_path):
    """EMA posted $150 under the number: $120 on claim 1 and $30 on claim 2 (claim 1 over by $20, claim 2 short $50).
    The check lacks only $30 in all: claim 2's item is $30, never its whole $50 (the other $20 is a posting to move)."""
    store, lg = world
    a, b, rows, ar = _split(store, {1: 120, 2: 30})
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert listed(store, a) == [], said(store, a)
    assert got(store, b) == [("post_payment", 3000)], said(store, b)
    ev = json.loads(listed(store, b)[0]["evidence"])
    assert ev["shared_check"]["on_other_claims_cents"] == 2000, ev
    d = _drawer(store, listed(store, b)[0], "2026-05-03")
    assert d["expected"] == 3000 and "Only $30.00 is left to post" in d["text"], d["text"]


def test_the_drawer_of_a_split_check_posted_short_adds_up_when_some_of_its_money_is_on_another_claim(world, tmp_path):
    """L1 (the review of this branch). The same check: the second 835 paid $80, EMA holds $30 on its claim, and the item is
    $30. The drawer said "paid $80.00, and EMA holds $30.00 under it: $30.00 short", with $20 nowhere: the $20 EMA holds on
    the first 835's claim, more than it was paid. The sentence now names it, so the figures add up to the listed amount."""
    store, lg = world
    a, b, rows, ar = _split(store, {1: 120, 2: 30})
    load(store, lg, tmp_path, rows, ar)
    run(store)
    d = _drawer(store, listed(store, b)[0], "2026-05-03")
    assert "$50.00 less. Of that, EMA holds $20.00 on the claims of this check's other remittances" in d["text"], d["text"]
    assert "$30.00 short" in d["text"] and "EMA holds $30.00 under it: $30.00 short" not in d["text"], d["text"]


def test_a_split_check_whose_money_ema_put_on_the_other_claim_says_to_move_it_when_none_is_under_this_part(world, tmp_path):
    """EMA posted $150 under the number, all on claim 1 (paid $100): the check lacks $30, and $50 of claim 2's money sits on
    claim 1. Claim 2's item is $30, and its step says to move the $50 and post the $30 left, never to post all $80."""
    store, lg = world
    a, b, rows, ar = _split(store, {1: 150})
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert listed(store, a) == [], said(store, a)
    assert got(store, b) == [("post_payment", 3000)], said(store, b)
    f = listed(store, b)[0]
    assert "$30.00 of it not posted in EMA" in f["title"], f["title"]
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == 3000, d
    assert "EMA holds $50.00 of this remittance's money on the other remittances' claims" in d["text"], d["text"]
    assert "then post the $30.00 left" in d["text"], d["text"]


def _unread(store, n):
    """The link of claim `n`'s bill with its EMA claim is in conflict (two EMA claims vote for it): nothing shows what EMA
    holds of it, whatever was posted under the check."""
    store.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE bill = ?", (F.claim_id(n)[:-4],))
    store.conn.commit()


@pytest.mark.parametrize("posted", [{1: 60, 2: 140}, {2: 200}], ids=["posted_short", "all_on_the_other_claim"])
def test_a_split_check_lacks_what_ema_shows_missing_before_a_claim_nobody_can_read(world, tmp_path, posted):
    """NP2 beside the weekly self-audit (found by release 2's merge). One check on two 835s, claim 1 $100 and claim 2 $140,
    lacks $40 in all. EMA shows it missing on claim 1; claim 2's link with its EMA claim is in conflict, so nothing shows
    what EMA holds of its $140 (all of it, under the check). The largest came first: the item was on the second remittance,
    sending the biller to claim 2, while the audit counted claim 1's $40 a gap no item holds. Now what EMA shows missing
    comes first: the item is claim 1's."""
    store, lg = world
    a, b, rows, ar = _split(store, posted, amount2=140)
    load(store, lg, tmp_path, rows, ar)
    _unread(store, 2)
    run(store)
    assert got(store, a) == [("post_payment", 4000)] and said(store, b) == [], (said(store, a), said(store, b))
    ev = json.loads(listed(store, a)[0]["evidence"])
    assert [m["claim"] for m in ev["missing_claims"]] == [F.claim_id(1)], ev


def test_a_split_check_lacks_the_rest_on_the_claim_nobody_can_read(world, tmp_path):
    """The control: EMA posted $60 of claim 1's $100 and nothing else under the check. It lacks $180: claim 1's $40, and the
    other $140 on claim 2, which is still listed though nothing shows EMA's side of it."""
    store, lg = world
    a, b, rows, ar = _split(store, {1: 60}, amount2=140)
    load(store, lg, tmp_path, rows, ar)
    _unread(store, 2)
    run(store)
    assert got(store, a) == [("post_payment", 4000)] and got(store, b) == [("post_payment", 14000)], \
        (said(store, a), said(store, b))


def test_a_split_checks_every_claim_ema_shows_short_comes_before_one_nobody_can_read(world, tmp_path):
    """The first remittance paid claim 1 $100 and claim 3 $90, the second claim 2 $80. EMA posted $30 of claim 1, all of claim
    3 (its link in conflict: nothing shows it) and $20 of claim 2: the check lacks $130, $70 on claim 1 and $60 on claim 2.
    Each remittance's item is what EMA shows missing on it; claim 3's $90 takes nothing from the second one's $60."""
    store, lg = world
    a = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(1, 100), _cl(3, 90)])
    b = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(2, 80)])
    rows = [charge(F.link_no(n), patient=n - 1) for n in (1, 2, 3)] + [later()]
    rows += [pay(F.link_no(n), SPLIT, d, patient=n - 1) for n, d in ((1, 30), (2, 20), (3, 90))]
    load(store, lg, tmp_path, rows, [r for n in (1, 2, 3) for r in pairs(n, patient=n - 1)])
    _unread(store, 3)
    run(store)
    assert got(store, a) == [("post_payment", 7000)] and got(store, b) == [("post_payment", 6000)], \
        (said(store, a), said(store, b))


@pytest.mark.parametrize("on_2", [0, 20], ids=["posted_on_the_wrong_claim", "posted_short_too"])
@pytest.mark.parametrize("reported,in_ema", [(80, True), (80, False), (30, True), (30, False)],
                         ids=["80", "80_no_ema_claim", "30", "30_no_ema_claim"])
def test_what_a_copy_that_moved_no_money_reported_is_never_the_funded_checks_to_post(world, tmp_path, reported, in_ema, on_2):
    """A funded check paid claim 1 $100 and claim 2 $50. A 'NON' remittance of the payer under the same number, the same day,
    reports claim 3 (in EMA or not) paid `reported` dollars and moved no money. EMA posted $150 under the number, all on
    claim 1: claim 2's $50 is a posting to move. EMA never has to hold what the copy reported, so it leaves no room for claim 2's money to be
    called missing: no item on the funded check (it was listed at $30 when the copy reported $30, less than the $50 to
    move). With $20 on claim 2 as well and $100 on claim 1, the check is $30 short, and that is listed. The copy's own
    money is asked of the payer on its own item, as the self-audit reads the two (its NP8 (3))."""
    store, lg = world
    funded = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(1, 100), _cl(2, 50)])
    told = remit(store, trace=SPLIT, paid_on="2026-03-20", method="NON", deposit=0, claims=[_cl(3, reported)])
    known = (1, 2, 3) if in_ema else (1, 2)
    rows = [charge(F.link_no(n), patient=n - 1) for n in known] + [later()]
    rows += [pay(F.link_no(1), SPLIT, 100 if on_2 else 150)] + ([pay(F.link_no(2), SPLIT, on_2, patient=1)] if on_2 else [])
    load(store, lg, tmp_path, rows, [r for n in known for r in pairs(n, patient=n - 1)])
    run(store)
    assert got(store, told) == [("payment_never_arrived", reported * 100)], said(store, told)
    assert got(store, funded) == ([("post_payment", 3000)] if on_2 else []), said(store, funded)


def test_a_split_checks_item_leaves_on_purpose_once_ema_posts_the_rest(world, tmp_path):
    """The second 835's $80 was listed; then EMA posted it under the number. EMA's check of the number is the first 835's
    (the ledger's trace_key), so the self-check's own "EMA posted it" route cannot see it: the item leaves with the rule
    that took it off (the decision log's "Why did this change?"), never kept by the self-check as vanished."""
    from remitwatch.detect import _fid
    store, lg = world
    a, b, rows, ar = _split(store, {1: 100})
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, b) == [("post_payment", 8000)], said(store, b)
    rows += [pay(F.link_no(2), SPLIT, 80, patient=1, posted=D(2026, 5, 2)), later(posted=D(2026, 5, 3))]
    load(store, lg, tmp_path, rows)
    det = run(store, today="2026-05-04")
    assert listed(store, a) == [] and listed(store, b) == [], (said(store, a), said(store, b))
    assert det.retired.get(_fid("REMIT_NOT_POSTED", b)) == "unposted_explained", det.retired


def _large_split(store):
    """One payer's check of $20,000 on two 835s under one number: claim 1 $19,910 on the first, claim 2 $90 on the second."""
    a = remit(store, trace=SPLIT, paid_on="2026-03-20",
              claims=[{"pcn": F.claim_id(1), "lines": [ln("17311", 20000, 19910, [("CO", "45", 90)])]}])
    b = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(2, 90)])
    return a, b, [charge(F.link_no(1), cpt="17311", amount=20000), charge(F.link_no(2), patient=1), later()], pairs(1) + pairs(2, patient=1)


@pytest.mark.parametrize("worked", [True, False], ids=["worked", "nobody_worked"])
def test_a_small_remittance_of_a_large_split_check_stays_listed_once_the_large_one_is_posted(world, tmp_path, worked):
    """NP2 with NP12. EMA posted none of a $20,000 check split over two 835s: both are listed. Then EMA posted the $19,910 of
    the first. The $90 left is under 0.5% of the check, so the whole check read as posted in full and the second 835's
    item left, even one a biller was working, with its whole $90 never posted. A large check is rounding only when its
    claims say so (NP12): the $90 stays listed until it is posted."""
    store, lg = world
    a, b, rows, ar = _large_split(store)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert (got(store, a), got(store, b)) == ([("post_payment", 1991000)], [("post_payment", 9000)]), (said(store, a), said(store, b))
    fid = listed(store, b)[0]["finding_id"]
    if worked:
        _start(store, fid)
    rows += [pay(F.link_no(1), SPLIT, 19910, cpt="17311", posted=D(2026, 5, 2)), later(posted=D(2026, 5, 3))]
    load(store, lg, tmp_path, rows)
    run(store, today="2026-05-04")
    assert listed(store, a) == [] and [(f["finding_id"], f["shortfall_cents"]) for f in listed(store, b)] == [(fid, 9000)], \
        (said(store, a), said(store, b), _vanished(store))
    rows += [pay(F.link_no(2), SPLIT, 90, patient=1, posted=D(2026, 5, 4)), later(posted=D(2026, 5, 5))]
    load(store, lg, tmp_path, rows)
    run(store, today="2026-05-06")
    assert listed(store, a) == [] and listed(store, b) == [], (said(store, a), said(store, b), _vanished(store))


def test_a_claim_missing_from_the_large_remittance_of_a_split_check_is_listed(world, tmp_path):
    """The mirror: the large 835 of the split check also pays claim 3 $90, which EMA never posted. $90 is under 0.5% of what
    that 835 paid, so it read as posted in full. Listed as posted $90 short, naming claim 3."""
    store, lg = world
    a = remit(store, trace=SPLIT, paid_on="2026-03-20",
              claims=[{"pcn": F.claim_id(1), "lines": [ln("17311", 20000, 19800, [("CO", "45", 200)])]}, _cl(3, 90)])
    b = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(2, 110)])
    rows = [charge(F.link_no(1), cpt="17311", amount=20000), charge(F.link_no(2), patient=1), charge(F.link_no(3), patient=2), later(),
            pay(F.link_no(1), SPLIT, 19800, cpt="17311"), pay(F.link_no(2), SPLIT, 110, patient=1)]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1) + pairs(3, patient=2))
    run(store)
    assert got(store, a) == [("post_payment", 9000)] and said(store, b) == [], (said(store, a), said(store, b))
    f = listed(store, a)[0]
    assert "$90.00 short" in f["title"], f["title"]
    assert [(m["claim"], m["cents"]) for m in json.loads(f["evidence"])["missing_claims"]] == [(F.claim_id(3), 9000)], f["evidence"]
    assert _drawer(store, f, "2026-05-03")["expected"] == 9000


def test_pennies_spread_over_a_large_split_check_stay_rounding(world, tmp_path):
    """NP12's guard, on a split check: EMA posted each of 70 claims of $400 50 cents short, 60 on one 835 and 10 on the other:
    $35 short of $28,000, $30 of it on the first, all of it rounding on each claim. No item."""
    store, lg = world
    claims = [{"pcn": F.claim_id(n), "lines": [ln("99213", 500, 400, [("CO", "45", 100)])]} for n in range(1, 71)]
    a = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=claims[:60])
    b = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=claims[60:])
    rows = [later()] + [x for n in range(1, 71) for x in (charge(F.link_no(n), amount=500), pay(F.link_no(n), SPLIT, 399.50))]
    load(store, lg, tmp_path, rows, pairs(*range(1, 71)))
    run(store)
    assert said(store, a) == [] and said(store, b) == [], (said(store, a), said(store, b))
    s = summary(store)
    assert (s["n"], s["short_n"], s["over_n"], s["accounted_n"]) == (0, 0, 0, 0), s


def _two_payers(store, *, b_payer="AETNA", posted_b=None, b_claim=2, b_status="1", b_paid=70, b_on="2026-03-25"):
    """Payer A's paper check PAPER0001 pays claim 1 $100 on 2026-03-20; payer B's 835 carries the same number on `b_on`
    and pays claim `b_claim` `b_paid` dollars. EMA posts A's $100 under the number; `posted_b` is how it posts
    B's: (check number, EMA payer name) or None."""
    a = remit(store, trace="PAPER0001", paid_on="2026-03-20", method="CHK",
              claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    who = {} if b_claim == 1 else {"last": F.x12_name(1)[0], "first": F.x12_name(1)[1]}
    b = remit(store, trace="PAPER0001", paid_on=b_on, method="CHK", payer=b_payer,
              claims=[{"pcn": F.claim_id(b_claim), "status": b_status, **who,
                       "lines": [ln("99213", 150, b_paid, [("CO", "45", 150 - b_paid)])]}])
    patient = 0 if b_claim == 1 else 1
    rows = [charge(F.link_no(1)), later(), pay(F.link_no(1), "PAPER0001", 100, posted=D(2026, 3, 24))]
    if b_claim != 1:
        rows.append(charge(F.link_no(b_claim), patient=patient, primary="Aetna Test Plan"))
    if posted_b:
        chk, name = posted_b
        rows.append(pay(F.link_no(b_claim), chk, b_paid, patient=patient, payer=name, posted=D(2026, 3, 30),
                        primary=P["bcbs"] if b_claim == 1 else "Aetna Test Plan",
                        secondary="Aetna Test Plan" if b_claim == 1 else "None"))
    ar = pairs(1) + ([] if b_claim == 1 else pairs(b_claim, patient=patient))
    return a, b, rows, ar


def test_another_payers_835_under_the_same_paper_number_is_judged_as_its_own(world, tmp_path):
    """Two payers used one paper number. EMA posted only the first payer's check under it; the second payer's 835 was
    "matched" by the first payer's check and skipped. A check of another payer never posts it: its $70 is listed as not
    posted in EMA."""
    store, lg = world
    a, b, rows, ar = _two_payers(store)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert listed(store, a) == [], said(store, a)
    assert got(store, b) == [("post_payment", 7000)], said(store, b)
    assert "not posted in EMA" in listed(store, b)[0]["title"]


def test_another_payers_835_ema_posted_under_the_number_stays_posted(world, tmp_path):
    """Control: EMA posted the second payer's $70 under the same number, under its own name. Nothing to post."""
    store, lg = world
    a, b, rows, ar = _two_payers(store, posted_b=("PAPER0001", "Aetna Test Plan"))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and said(store, b) == []


def test_another_payers_835_ema_posted_under_the_number_with_a_name_of_a_third_group_stays_posted(world, tmp_path):
    """The fix's risk: EMA posted the second payer's $70 under the same number, under a payer name its rules put in a
    third group (a plan's administrator EMA names by the plan, say), and the ledger gave that check to the first payer's
    835 (the newer one). That check is no other 835's payer's: it is the second payer's posting. Nothing to post, never
    "not posted in EMA", and no over-posting on the first payer's check."""
    store, lg = world
    a, b, rows, ar = _two_payers(store, b_payer="TESTCARE ADMINISTRATORS", posted_b=("PAPER0001", P["commercial"]),
                                 b_on="2026-03-18")
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and said(store, b) == []
    assert summary(store)["over_n"] == 0, summary(store)


@pytest.mark.parametrize("b_on", ["2026-03-25", "2026-03-18"], ids=["newer", "older"])
def test_another_payers_835_ema_posted_under_the_number_with_the_first_payers_name_stays_posted(world, tmp_path, b_on):
    """N1 (the review of this branch). A plan's administrator (another payer group) paid claim 2 $70 on an 835 under the
    same paper number as the first payer's check for claim 1. EMA posted both under the number, filed under the first
    payer's plan name (the plan the administrator runs). The check of that name was counted the first payer's alone: the
    administrator's $70 was listed "not posted in EMA" and the first payer's check read $70 over-posted. EMA's postings
    under the number on a claim only the administrator's 835 paid are the administrator's: nothing to post, no
    over-posting."""
    store, lg = world
    a, b, rows, ar = _two_payers(store, b_payer="TESTCARE ADMINISTRATORS", posted_b=("PAPER0001", P["bcbs"]), b_on=b_on)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and said(store, b) == [], (said(store, a), said(store, b))
    s = summary(store)
    assert (s["over_n"], s["over_cents"], s["n"], s["short_n"]) == (0, 0, 0, 0), s


def test_another_payers_835_ema_posted_in_part_under_the_first_payers_name_lists_what_it_lacks(world, tmp_path):
    """N1's other side. EMA posted only $40 of the administrator's $70 on claim 2 under the number, filed under the first
    payer's name: $30 of it is not posted, and that is listed (never all $70, never the first payer's check as over)."""
    store, lg = world
    a, b, rows, ar = _two_payers(store, b_payer="TESTCARE ADMINISTRATORS")
    rows.append(pay(F.link_no(2), "PAPER0001", 40, patient=1, payer=P["bcbs"], posted=D(2026, 3, 30), primary="Aetna Test Plan",
                    secondary="None"))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [], said(store, a)
    assert got(store, b) == [("post_payment", 3000)], said(store, b)
    s = summary(store)
    assert (s["over_n"], s["over_cents"]) == (0, 0), s


def test_more_than_the_other_payer_paid_under_the_first_payers_name_stays_an_over_posting(world, tmp_path):
    """N1's guard. EMA posted $90 on claim 2 under the number, filed under the first payer's name, where the administrator
    paid $70: the administrator's 835 is posted (its $70), and the $20 EMA holds beyond any 835 of the number stays an
    over-posting, never moved to anyone as money posted."""
    store, lg = world
    a, b, rows, ar = _two_payers(store, b_payer="TESTCARE ADMINISTRATORS")
    rows.append(pay(F.link_no(2), "PAPER0001", 90, patient=1, payer=P["bcbs"], posted=D(2026, 3, 30), primary="Aetna Test Plan",
                    secondary="None"))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and said(store, b) == [], (said(store, a), said(store, b))
    s = summary(store)
    assert (s["over_n"], s["over_cents"], s["n"]) == (1, 2000, 0), s


def _shared_paper(store, a_claims, b_claims, posted, *, b_payer="AETNA", b_on="2026-03-25"):
    """Paper number PAPER0001 on two payers' 835s: the first payer pays `a_claims` ({claim: dollars}), the second `b_claims`.
    EMA posts `posted` under it: [(claim, dollars, EMA's payer name)]. Returns both keys, EMA's rows and the A/R pairs."""
    a = remit(store, trace="PAPER0001", paid_on="2026-03-20", method="CHK", claims=[_cl(n, d) for n, d in a_claims.items()])
    b = remit(store, trace="PAPER0001", paid_on=b_on, method="CHK", payer=b_payer, claims=[_cl(n, d) for n, d in b_claims.items()])
    rows, ar = _ema(*sorted({*a_claims, *b_claims}))
    return a, b, rows + [pay(F.link_no(n), "PAPER0001", d, patient=n - 1, payer=name, posted=D(2026, 3, 30)) for n, d, name in posted], ar


@pytest.mark.parametrize("b_payer,claim2,claim3,b_on", [
    ("AETNA", "Aetna Test Plan", P["bcbs"], "2026-03-25"),                      # its own name, and the first payer's
    ("TESTCARE ADMINISTRATORS", P["commercial"], P["bcbs"], "2026-03-25"),      # a third name, and the first payer's
    ("AETNA", "Aetna Test Plan", P["commercial"], "2026-03-18"),                # its own name, and a third
], ids=["own_and_first", "third_and_first", "own_and_third"])
def test_another_payers_payment_ema_filed_under_two_names_is_posted(world, tmp_path, b_payer, claim2, claim3, b_on):
    """N1's follow-up. The second payer's 835 paid claims 2 ($70) and 3 ($60); EMA posted both under the number, one under
    one payer name and one under another. The rule looked only at a payer with no EMA check of its own there: one claim
    under its own name was enough for the other to read "EMA posted $70.00, $60.00 short", with $60 over-posted on the
    first payer's check. What EMA posted on claims only its 835 paid is its own, whatever name it is under: nothing to
    post."""
    store, lg = world
    a, b, rows, ar = _shared_paper(store, {1: 100}, {2: 70, 3: 60}, [(1, 100, P["bcbs"]), (2, 70, claim2), (3, 60, claim3)],
                                   b_payer=b_payer, b_on=b_on)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and said(store, b) == [], (said(store, a), said(store, b))
    s = summary(store)
    assert (s["n"], s["short_n"], s["over_n"], s["over_cents"]) == (0, 0, 0, 0), s


def test_another_payers_payment_with_a_zero_row_under_its_own_name_is_posted(world, tmp_path):
    """N1's follow-up. EMA keeps a $0 row under the second payer's own name and posted its $70 under the first payer's: the $0
    row made it a payer with a check of its own, and the $70 read "EMA posted $0.00, $70.00 short". Nothing to post."""
    store, lg = world
    a, b, rows, ar = _shared_paper(store, {1: 100}, {2: 70}, [(1, 100, P["bcbs"]), (2, 0, "Aetna Test Plan"), (2, 70, P["bcbs"])])
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and said(store, b) == [], (said(store, a), said(store, b))
    assert (summary(store)["short_n"], summary(store)["over_n"]) == (0, 0), summary(store)


def test_the_second_payers_money_under_the_first_payers_name_never_hides_what_the_first_payers_check_lacks(world, tmp_path):
    """N1's follow-up, the money it hid. The first payer's check paid claims 1 ($100) and 4 ($50), and EMA never posted claim
    4. The second payer's claim 3 ($60) is posted under the first payer's name, its claim 2 under its own. The first
    payer's check read $10 over-posted, so claim 4's $50 was on no list. It is listed, and nothing of the second payer."""
    store, lg = world
    a, b, rows, ar = _shared_paper(store, {1: 100, 4: 50}, {2: 70, 3: 60},
                                   [(1, 100, P["bcbs"]), (2, 70, "Aetna Test Plan"), (3, 60, P["bcbs"])])
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, a) == [("post_payment", 5000)] and said(store, b) == [], (said(store, a), said(store, b))
    ev = json.loads(listed(store, a)[0]["evidence"])
    assert [(m["claim"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(4), 5000)], ev


def test_the_first_payers_posting_never_posts_a_second_payers_share_beside_a_claim_of_its_own(world, tmp_path):
    """N1's follow-up. The second payer's 835 paid claim 2 ($70) and $30 of claim 1, which the first payer's 835 paid $100
    under the same number. EMA posted claim 1's $100 and claim 2's $70, both under the first payer's name, and the $30 not
    at all. Claim 2's money made the first payer's check the second payer's too, and its $100 on claim 1 then read as the
    $30: no item. A claim both 835s paid keeps its postings with the payer whose check holds them: the $30 is listed."""
    store, lg = world
    a, b, rows, ar = _shared_paper(store, {1: 100}, {2: 70, 1: 30}, [(1, 100, P["bcbs"]), (2, 70, P["bcbs"])])
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and got(store, b) == [("post_payment", 3000)], (said(store, a), said(store, b))
    ev = json.loads(listed(store, b)[0]["evidence"])
    assert [(m["claim"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(1), 3000)], ev


@pytest.mark.parametrize("own", [True, False], ids=["on_its_own_835", "under_the_same_number"])
def test_a_second_payers_share_filed_in_the_first_payers_name_under_a_wrong_number_is_posted(world, tmp_path, own):
    """The last review of release 2 (22 Dec 2026). The second payer paid part of claims 1 and 2 under the paper number of a check of the
    first payer. EMA filed both in the first payer's name, claim 1's under a number typed wrong. What the first payer paid of claim 1 is
    posted under the number of its own 835, so the money under the wrong number is the second payer's: nothing to post (it was listed as
    never posted)."""
    store, lg = world
    both = dict(primary=P["bcbs"], secondary="Aetna Test Plan")
    number, first, second = (F.check_no(1), {1: 130, 2: 120}, {1: 45, 2: 35}) if own else ("PAPER0001", {1: 60}, {1: 60, 2: 60})
    a = remit(store, trace=number, paid_on="2026-03-20", method="CHK", claims=[_cl(n, d) for n, d in first.items()])
    rows = [later(), *(charge(F.link_no(n), patient=n - 1, **both) for n in (1, 2)), charge(F.link_no(3), patient=2)]
    if own:
        remit(store, trace="PAPER0001", paid_on="2026-03-21", method="CHK", claims=[_cl(3, 100)])
        rows.append(pay(F.link_no(3), "PAPER0001", 100, patient=2, payer=P["bcbs"], posted=D(2026, 3, 28)))
    b = remit(store, trace="PAPER0001", paid_on="2026-03-25", method="CHK", payer="AETNA", claims=[_cl(n, d, status="2") for n, d in second.items()])
    rows += [pay(F.link_no(n), number, d, patient=n - 1, payer=P["bcbs"], posted=D(2026, 3, 24), **both) for n, d in first.items()]
    rows += [pay(F.link_no(1), "PAPERB0001", second[1], payer=P["bcbs"], posted=D(2026, 4, 2), **both),
             pay(F.link_no(2), "PAPER0001", second[2], patient=1, payer=P["bcbs"], posted=D(2026, 4, 2), **both)]
    load(store, lg, tmp_path, rows, _ema(1, 2, 3)[1])
    run(store)
    assert said(store, a) == [] and said(store, b) == [], (said(store, a), said(store, b))


@pytest.mark.parametrize("own", [100, 40], ids=["more_than_the_share", "less"])
def test_a_paper_check_of_the_first_payers_own_never_posts_a_second_payers_share(world, tmp_path, own):
    """The same review. The second payer's claim 3 ($30) is posted in the first payer's name under the number both payers' checks
    carry. On claim 2, which it paid $60 of, EMA holds the first payer's $100 and another check of the first payer's that no 835
    carries. That check is no posting of the $60, which EMA lacks: it is listed."""
    store, lg = world
    both = dict(primary=P["bcbs"], secondary="Aetna Test Plan")
    a = remit(store, trace="PAPER0001", paid_on="2026-03-20", method="CHK", claims=[_cl(1, 100), _cl(2, 100)])
    b = remit(store, trace="PAPER0001", paid_on="2026-03-20", method="CHK", payer="AETNA", claims=[_cl(2, 60, status="2"), _cl(3, 30)])
    rows = [later(), charge(F.link_no(1)), charge(F.link_no(2), patient=1, **both), charge(F.link_no(3), patient=2, primary="Aetna Test Plan")]
    rows += [pay(F.link_no(n), "PAPER0001", d, patient=n - 1, payer=P["bcbs"], posted=D(2026, 3, 28)) for n, d in ((1, 100), (2, 100), (3, 30))]
    rows.append(pay(F.link_no(2), "PAPERB0001", own, patient=1, payer=P["bcbs"], posted=D(2026, 4, 5), **both))
    load(store, lg, tmp_path, rows, _ema(1, 2, 3)[1])
    run(store)
    assert said(store, a) == [] and got(store, b) == [("post_payment", 6000)], (said(store, a), said(store, b))


def test_another_payers_835_ema_posted_under_another_number_is_posted_elsewhere(world, tmp_path):
    """Control: EMA posted the second payer's $70 under a paper number no 835 carries. Posted, counted apart."""
    store, lg = world
    a, b, rows, ar = _two_payers(store, posted_b=("PAPERB0077", "Aetna Test Plan"))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and said(store, b) == []
    assert summary(store)["elsewhere_n"] == 1


def test_the_first_payers_posting_under_the_number_never_posts_a_second_payers_share_of_the_same_claim(world, tmp_path):
    """The first payer paid claim 1 $100 under paper number PAPER0001; the second payer (status 2) paid the same claim's
    $20 on an 835 that carries the same number. EMA posted only the first payer's money. Its posting on the claim is never
    the second payer's: the $20 is listed."""
    store, lg = world
    a, b, rows, ar = _two_payers(store, b_claim=1, b_status="2", b_paid=20)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert listed(store, a) == [], said(store, a)
    assert got(store, b) == [("post_payment", 2000)], said(store, b)


def test_a_second_payers_share_ema_posted_under_another_number_is_posted_whatever_the_first_payer_posted(world, tmp_path):
    """Control: the second payer's $20 on claim 1, EMA posted under a paper number no 835 carries; the first payer's $100
    on the same claim under the shared number. The second payer's payment is posted elsewhere, never spoiled by the first
    payer's posting under the number."""
    store, lg = world
    a, b, rows, ar = _two_payers(store, b_claim=1, b_status="2", b_paid=20, posted_b=("PAPERB0078", "Aetna Test Plan"))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and said(store, b) == []


@pytest.mark.parametrize("ema,want", [({"99213": 100}, (0, 8000)), ({"11102": 80}, (10000, 0)), ({"99213": 180}, (0, 0)),
                                      ({"99213": 100, "11102": 80}, (0, 0)), ({}, (10000, 8000))],
                         ids=["first_line", "second_line", "all_on_the_first_line", "both_lines", "none"])
def test_one_claim_paid_on_both_835s_of_a_check_is_read_line_by_line(world, tmp_path, ema, want):
    """NP2, one claim on both 835s of the check: $100 for its visit on one, $80 for its biopsy on the other. EMA posted the
    visit's $100 under the number, and each 835 read it as its own: the check lacked $80, and it was on no list. What EMA
    holds on a line only one of them paid is that one's. The 835 whose line EMA lacks is listed. Guard: all $180 posted on one
    line is the whole check, and nothing is listed."""
    store, lg = world
    a = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(1, 100)])
    b = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(1, 80, code="11102")])
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), later()]
    load(store, lg, tmp_path, rows + [pay(F.link_no(1), SPLIT, d, cpt=c) for c, d in sorted(ema.items())], pairs(1))
    run(store)
    assert tuple(sum(c for _r, c in got(store, tk)) for tk in (a, b)) == want, (said(store, a), said(store, b))
    for tk, cents, code in ((a, want[0], "99213"), (b, want[1], "11102")):
        if cents:
            f = listed(store, tk)[0]
            ev = json.loads(f["evidence"])
            assert [(m["claim"], m["codes"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(1), [code], cents)], ev
            assert _drawer(store, f, "2026-05-03")["expected"] == cents


def _placeholder(store, *when):
    """The payer's 835s under the placeholder number 000000, one for each day of `when` (claim 1 $100, claim 2 $80, claim 3
    $70, each for a service two weeks before). EMA posted every one under the number but the last."""
    tks, rows, ar = [], [later()], []
    for i, day in enumerate(when):
        n, paid, svc = i + 1, (100, 80, 70)[i], day - dt.timedelta(days=14)
        who = {} if n == 1 else {"last": F.x12_name(i)[0], "first": F.x12_name(i)[1]}
        tks.append(remit(store, trace="000000", paid_on=day.isoformat(),
                         claims=[{"pcn": F.claim_id(n), **who,
                                  "lines": [ln("99213", 150, paid, [("CO", "45", 150 - paid)], svc=svc.isoformat())]}]))
        rows.append(charge(F.link_no(n), patient=i, svc=svc))
        ar.append(F.ar_row(claim=F.claim_id(n), link=F.link_no(n), patient=i, svc=svc, current=0, aging=D(2026, 4, 25)))
        if n < len(when):
            rows.append(pay(F.link_no(n), "000000", paid, patient=i, svc=svc, posted=day + dt.timedelta(days=6)))
    return tks, rows, ar


def test_remittances_months_apart_under_one_number_are_not_called_one_check(world, tmp_path):
    """L4 (the review of this branch). The payer sent the placeholder number 000000 on three remittances of three months,
    and EMA never posted the last one's $70. Its item read "one of 3 remittances under this number", and its step "this
    check number came on 3 remittances", as if they were one check. The title now says the payer used the number on 3
    remittances; the step gives their first and last day, and says to find the deposit by its date and amount."""
    store, lg = world
    tks, rows, ar = _placeholder(store, D(2026, 1, 20), D(2026, 2, 17), D(2026, 3, 20))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert [got(store, tk) for tk in tks] == [[], [], [("post_payment", 7000)]], [said(store, tk) for tk in tks]
    f = listed(store, tks[2])[0]
    assert "(trace ending 0000, a number this payer used on 3 remittances)" in f["title"], f["title"]
    d = _drawer(store, f, "2026-05-03")
    assert "used this number on 3 remittances, from Jan 20, 2026 to Mar 20, 2026" in d["text"], d["text"]
    assert "by its date and amount" in d["text"] and "came on 3 remittances" not in d["text"], d["text"]
    assert d["expected"] == 7000 and "$250.00" in d["text"] and "$180.00" in d["text"], d["text"]


def test_remittances_of_one_week_under_one_number_are_still_called_one_check(world, tmp_path):
    """L4's guard: a check whose remittances come within a week of one another is still one check, in the words as before."""
    store, lg = world
    tks, rows, ar = _placeholder(store, D(2026, 3, 13), D(2026, 3, 20))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert [got(store, tk) for tk in tks] == [[], [("post_payment", 8000)]], [said(store, tk) for tk in tks]
    f = listed(store, tks[1])[0]
    assert "(trace ending 0000, one of 2 remittances under this number)" in f["title"], f["title"]
    d = _drawer(store, f, "2026-05-03")
    assert "came on 2 remittances" in d["text"] and "used this number" not in d["text"], d["text"]


def test_a_trace_of_punctuation_alone_is_no_trace_number(world, tmp_path):
    """L4: an 835 whose trace is "---" named no number to look for, and its title said so ("no trace number"), while the rest
    of its item treated it as a check with a number: listed for all it paid, "post it under that trace". It is judged as one
    with no trace (NP10): listed for claim 1, which EMA has a claim for, and the step says to find the deposit by its date."""
    store, lg = world
    tk = remit(store, trace="---", paid_on="2026-03-20", claims=[_cl(1, 90), _cl(2, 70)])
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    assert got(store, tk) == [("post_payment", 9000)], said(store, tk)
    f = listed(store, tk)[0]
    assert "(no trace number)" in f["title"], f["title"]
    d = _drawer(store, f, "2026-05-03")
    assert "the 835 carries no trace number" in d["text"] and "under that trace" not in d["text"], d["text"]
    assert "$70.00 on claims RemitWatch finds no EMA claim for" in d["text"], d["text"]
    s = summary(store)
    assert (s["n"], s["cents"], s["no_trace_n"], s["no_trace_cents"]) == (1, 9000, 1, 7000), s


@pytest.mark.parametrize("ema_posted_a", [False, True], ids=["ema_posted_neither", "ema_posted_the_first"])
def test_two_835s_whose_trace_is_the_same_punctuation_are_not_one_check(world, tmp_path, ema_posted_a):
    """L4's other half: two 835s with the trace "---" share no number, so they are not one check either. Each is listed for its
    own claim, with no word on a shared number. One EMA posted, under the "---" a person typed there, is not listed."""
    store, lg = world
    a = remit(store, trace="---", paid_on="2026-03-20", claims=[_cl(1, 90)])
    b = remit(store, trace="---", paid_on="2026-03-24", claims=[_cl(2, 70)])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later()]
    rows += [pay(F.link_no(1), "---", 90)] if ema_posted_a else []
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    assert (got(store, a), got(store, b)) == ([] if ema_posted_a else [("post_payment", 9000)], [("post_payment", 7000)]), \
        (said(store, a), said(store, b))
    for tk in (b,) if ema_posted_a else (a, b):
        f = listed(store, tk)[0]
        assert "remittances" not in f["title"] and "shared_check" not in json.loads(f["evidence"]), f["title"]


AGAIN = "880000555"


def _used_before(store, posted, *, first_payer="BLUE CROSS TEST", first_posted=100, newer=((2, 80),)):
    """The number 880000555 on a remittance of 2025-04-10 (claim 1, $100, for a service of 2025-03-24) and again on 2026-03-20,
    on one 835 for each (claim, dollars) of `newer`. EMA posted the first on 2025-04-15, the day of Production's first check,
    so the first 835 is older than the days C4 judges. `posted`: what EMA posted of the newer claims under the number.
    Returns the first 835, the newer ones, EMA's rows and the A/R's."""
    svc = D(2025, 3, 24)
    a = remit(store, trace=AGAIN, paid_on="2025-04-10", payer=first_payer,
              claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)], svc=svc.isoformat())]}])
    tks = [remit(store, trace=AGAIN, paid_on="2026-03-20", claims=[_cl(n, d)]) for n, d in newer]
    rows = [charge(F.link_no(1), svc=svc), later()] + [charge(F.link_no(n), patient=n - 1) for n, _d in newer]
    rows += [pay(F.link_no(1), AGAIN, first_posted, svc=svc, posted=D(2025, 4, 15),
                 payer=P["bcbs"] if first_payer == "BLUE CROSS TEST" else P["commercial"])]
    rows += [pay(F.link_no(n), AGAIN, d, patient=n - 1) for n, d in sorted(posted.items())]
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=svc, current=0, aging=D(2026, 4, 25))]
    for n, _d in newer:
        ar += pairs(n, patient=n - 1)
    return a, tks, rows, ar


@pytest.mark.parametrize("posted,listed_for", [(None, 8000), (50, 3000), (80, 0)], ids=["never_posted", "posted_short", "posted"])
def test_a_number_the_payer_used_before_the_days_judged_never_hides_the_newer_payment(world, tmp_path, posted, listed_for):
    """L5 (the review of this branch). The payer used one check number twice, a year apart. EMA posted the first payment's
    $100, and the ledger gives a number's check to its newest 835: the second payment ($80, never posted) read as posted with
    $20 too much, and was on no list, because the first 835 is too old to be judged and took no part. EMA's posting on the
    first one's claim is its own now. The second is listed for what EMA lacks, and its step says whose the $100 is."""
    store, lg = world
    a, (b,), rows, ar = _used_before(store, {2: posted} if posted else {})
    load(store, lg, tmp_path, rows, ar)
    assert ec._unposted_since(store.conn, "2026-05-03") == "2025-04-15"
    run(store)
    assert listed(store, a) == [] and got(store, b) == ([("post_payment", listed_for)] if listed_for else []), said(store, b)
    s = summary(store)
    assert (s["n"], s["short_n"], s["over_n"]) == (int(not posted), int(posted == 50), 0), s
    if not listed_for:
        return
    f = listed(store, b)[0]
    ev = json.loads(f["evidence"])
    assert ev["number_before"] == {"remittances": 1, "last": "2025-04-10", "cents": 10000}, ev
    assert ev["ema_posted_cents"] == (posted or 0) * 100 and [m["claim"] for m in ev["missing_claims"]] == [F.claim_id(2)], ev
    assert ("$30.00 short" if posted else "not posted in EMA") in f["title"], f["title"]
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == listed_for and "on its remittance of Apr 10, 2025. EMA holds $100.00 under the number for that payment, not " \
        "for this one" in d["text"], d["text"]


def test_another_payers_older_payment_under_the_number_never_hides_the_newer_one(world, tmp_path):
    """L5, across payers: the first payment under the number was another payer's. The ledger gives EMA's check of the number
    to that payer's 835, too old to be judged, so C4 skipped the newer payment as another payment of that trace: its $80 was
    on no list. It is listed as never posted."""
    store, lg = world
    a, (b,), rows, ar = _used_before(store, {}, first_payer="TESTCARE HEALTH")
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert listed(store, a) == [] and got(store, b) == [("post_payment", 8000)], (said(store, a), said(store, b))
    assert "not posted in EMA" in listed(store, b)[0]["title"], said(store, b)


def test_a_check_split_over_two_835s_under_a_number_used_before_is_judged_without_the_older_payment(world, tmp_path):
    """L5 with NP2: the number was used in 2025, then for one check on two 835s (claim 2 $80, claim 3 $70). EMA posted the
    first payment's $100 and claim 2's $80. The two 835s read as a $150 check with $180 under it: over-posted, so claim 3's $70
    was on no list. It is listed, and the step's figures leave the older payment's $100 out."""
    store, lg = world
    _a, (b, c), rows, ar = _used_before(store, {2: 80}, newer=((2, 80), (3, 70)))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert (got(store, b), got(store, c)) == ([], [("post_payment", 7000)]), (said(store, b), said(store, c))
    f = listed(store, c)[0]
    ev = json.loads(f["evidence"])
    assert ev["shared_check"] == {"remittances": 2, "paid_cents": 15000, "ema_posted_cents": 8000}, ev
    d = _drawer(store, f, "2026-05-03")
    assert "came on 2 remittances" in d["text"] and "on its remittance of Apr 10, 2025" in d["text"], d["text"]
    assert summary(store)["over_n"] == 0, summary(store)


def test_a_worked_payment_under_a_number_used_before_leaves_once_ema_posts_it(world, tmp_path):
    """L5 with N3: the biller works the second payment's item and posts its $80 under the number. EMA then holds $180 there,
    $100 of it the first payment's. The item leaves on purpose, posted in full, and nothing reads as over-posted."""
    from remitwatch.detect import _fid
    store, lg = world
    _a, (b,), rows, ar = _used_before(store, {})
    load(store, lg, tmp_path, rows, ar)
    run(store)
    _start(store, listed(store, b)[0]["finding_id"])
    load(store, lg, tmp_path, rows + [pay(F.link_no(2), AGAIN, 80, patient=1, posted=D(2026, 5, 2)), later(posted=D(2026, 5, 3))])
    det = run(store, today="2026-05-04")
    assert listed(store, b) == [] and det.retired.get(_fid("REMIT_NOT_POSTED", b)) == "unposted_explained", (said(store, b), det.retired)
    assert not _vanished(store).get("keys") and summary(store)["over_n"] == 0, (_vanished(store), summary(store))


@pytest.mark.parametrize("posted", [[100], [100, 100]], ids=["ema_holds_it_once", "ema_holds_both"])
def test_a_claim_paid_under_the_number_before_and_again_keeps_emas_posting_with_the_newer_payment(world, tmp_path, posted):
    """L5's guard: the older 835 under the number paid the very claim the newer one pays. Where EMA holds $100 once, nothing
    shows whose it is (one payment, sent again a year on): it stays the newer one's, and nothing is listed to post a second
    time. Where EMA holds both payments, the check read as posted $100 too much: it is not, and the older $100 is its own."""
    store, lg = world
    svc = D(2025, 3, 24)
    cl = {"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)], svc=svc.isoformat())]}
    a = remit(store, trace=AGAIN, paid_on="2025-04-10", claims=[cl])
    b = remit(store, trace=AGAIN, paid_on="2026-03-20", claims=[cl])
    rows = [pay(F.link_no(1), AGAIN, d, svc=svc, posted=on) for d, on in zip(posted, (D(2025, 4, 15), D(2026, 3, 31)))]
    load(store, lg, tmp_path, [charge(F.link_no(1), svc=svc), later()] + rows,
         [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=svc, current=0, aging=D(2026, 4, 25))])
    run(store)
    assert (said(store, a), said(store, b)) == ([], []), (said(store, a), said(store, b))
    s = summary(store)
    assert (s["over_n"], s["accounted_n"], s["short_n"]) == (0, 0, 0), s


# ----------------------------------------------------------------------------------- NP10: an 835 with no trace number
def _no_trace(store, trace="", *, claim=1, paid=90, method="ACH", deposit=None, paid_on="2026-03-20"):
    return remit(store, trace=trace, paid_on=paid_on, method=method, deposit=deposit,
                 claims=[{"pcn": F.claim_id(claim), "lines": [ln("99213", 150, paid, [("CO", "45", 150 - paid)])]}])


@pytest.mark.parametrize("trace", ["", None], ids=["empty", "null"])
def test_an_835_with_no_trace_ema_never_posted_is_listed_judged_by_its_claims(world, tmp_path, trace):
    """An 835 whose trace number is empty paid claim 1 $90, and EMA, which has the claim, never posted it. C4 read only
    835s with a trace, so it was on no list while the audit counted it. Judged by its claim: listed, and its step says to
    find the deposit by its date and amount, since there is no number to look for."""
    store, lg = world
    tk = _no_trace(store, trace)
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    assert got(store, tk) == [("post_payment", 9000)], said(store, tk)
    f = listed(store, tk)[0]
    assert "no trace number" in f["title"], f["title"]
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == 9000, d
    assert "for that date and amount" in d["text"] and "carries no trace number" in d["text"], d["text"]
    assert "under that trace" not in d["text"], d["text"]


def test_an_835_with_no_trace_ema_posted_under_a_paper_number_is_posted(world, tmp_path):
    """Control: EMA posted claim 1's $90 under a number no 835 carries. Posted elsewhere, no item."""
    store, lg = world
    tk = _no_trace(store)
    load(store, lg, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), "PAPER00090", 90), later()], pairs(1))
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["accounted_n"], s["short_n"], s["n"]) == (0, 0, 0), s
    assert summary(store)["elsewhere_n"] == 1


def test_an_835_with_no_trace_on_a_bill_with_no_ema_claim_is_counted_never_listed(world, tmp_path):
    """The claim it paid has no EMA claim on file: with no number and no claim in EMA, nothing shows EMA lacks it. Never
    listed, counted apart with its dollars (meta ema:unposted no_trace_n, no_trace_cents)."""
    store, lg = world
    tk = _no_trace(store, claim=7)
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["accounted_n"], s["short_n"], s["n"]) == (0, 0, 0), s
    s = summary(store)
    assert (s["no_trace_n"], s["no_trace_cents"], s["n"]) == (1, 9000, 0), s


def test_an_informational_835_with_no_trace_is_counted_never_listed(world, tmp_path):
    """A remittance with no trace that moved no money (NON): no number to ask the payer about and nothing to find in the
    bank. Never listed as a payment that never arrived; counted apart."""
    store, lg = world
    tk = _no_trace(store, method="NON", deposit=0)
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["accounted_n"], s["short_n"], s["n"]) == (0, 0, 0), s
    s = summary(store)
    assert (s["no_trace_n"], s["no_trace_cents"], s["unfunded_n"]) == (1, 9000, 0), s


def test_two_copies_of_one_remittance_with_no_trace_are_one_payment_to_post(world, tmp_path):
    """The payer sent the same remittance twice, with no trace number (the store hides a copy only by its trace). One
    payment of $90 to post, never two items for $180; the copy is counted apart."""
    store, lg = world
    tk = _no_trace(store)
    tk2 = _no_trace(store)
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    assert got(store, tk) + got(store, tk2) == [("post_payment", 9000)], (said(store, tk), said(store, tk2))
    s = summary(store)
    assert (s["no_trace_copy_n"], s["no_trace_copy_cents"], s["cents"]) == (1, 9000, 9000), s


def test_two_remittances_with_no_trace_that_pay_other_claims_are_two_payments(world, tmp_path):
    """Control: two remittances with no trace on the same day for the same amount, paying different claims, are two
    payments: both listed."""
    store, lg = world
    tk = _no_trace(store, claim=1)
    tk2 = remit(store, trace="", paid_on="2026-03-20",
                claims=[{"pcn": F.claim_id(2), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1],
                         "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later()], pairs(1) + pairs(2, patient=1))
    run(store)
    assert got(store, tk) == [("post_payment", 9000)] and got(store, tk2) == [("post_payment", 9000)], (said(store, tk), said(store, tk2))


def test_an_835_with_no_trace_is_listed_for_its_linked_claims_and_counts_the_rest(world, tmp_path):
    """One remittance with no trace pays claim 1 $90 (EMA has the claim, never posted) and claim 7 $40 (no EMA claim on
    file). Listed for the $90 the linked claim lacks; the $40 is counted apart, and the drawer says so. List and drawer
    show the same $90."""
    store, lg = world
    tk = remit(store, trace="", paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]},
                       {"pcn": F.claim_id(7), "last": F.x12_name(2)[0], "first": F.x12_name(2)[1],
                        "lines": [ln("99212", 90, 40, [("CO", "45", 50)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    assert got(store, tk) == [("post_payment", 9000)], said(store, tk)
    f = listed(store, tk)[0]
    ev = json.loads(f["evidence"])
    assert [(m["claim"], m["how"]) for m in ev["missing_claims"]] == [(F.claim_id(1), "short")], ev
    assert ev["no_trace_unlinked_cents"] == 4000 and ev["offset_cents"] == 0, ev
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == 9000, d
    assert "also paid $40.00 on claims RemitWatch finds no EMA claim for" in d["text"], d["text"]
    assert "with no trace number" in d["sentence"], d["sentence"]
    s = summary(store)
    assert (s["n"], s["cents"], s["no_trace_n"], s["no_trace_cents"]) == (1, 9000, 1, 4000), s


def test_an_835_with_no_trace_that_copies_one_ema_posted_is_no_item(world, tmp_path):
    """The payer sent a remittance with its trace, and the same remittance again with no trace. EMA posted it under the
    trace. The copy is counted apart, never judged: no item, and never read as the payer paying twice."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]}])
    tk2 = _no_trace(store)
    load(store, lg, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 90), later()], pairs(1))
    run(store)
    assert said(store, tk) == [] and said(store, tk2) == [], (said(store, tk), said(store, tk2))
    s = summary(store)
    assert (s["no_trace_copy_n"], s["no_trace_copy_cents"], s["twice_n"], s["n"]) == (1, 9000, 0, 0), s


@pytest.mark.parametrize("copy_on", ["2026-03-21", "2026-03-14"], ids=["day_after", "six_days_before"])
@pytest.mark.parametrize("posted", [False, True], ids=["never_posted", "posted"])
def test_a_redated_copy_with_no_trace_of_a_traced_835_is_one_payment(world, tmp_path, posted, copy_on):
    """N2 (the review of this branch). The payer sent a remittance with its trace on 03-20 and the same remittance again
    with no trace, dated 03-21 (or a copy with no trace came first, dated 03-14). Only an exact copy (same date) was
    caught: EMA posting neither listed the $90 twice, and EMA posting the traced one made the copy a false 'Overpaid
    $90.00 ... paid the same lines twice' item, which could lead a biller to refund money paid once. A remittance with
    no trace whose every claim a traced 835 of the payer paid the same, within 7 days, is a copy: counted apart, never
    judged."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]}])
    tk2 = _no_trace(store, paid_on=copy_on)
    rows = [charge(F.link_no(1)), later()] + ([pay(F.link_no(1), F.check_no(1), 90)] if posted else [])
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert said(store, tk2) == [], said(store, tk2)
    assert got(store, tk) == ([] if posted else [("post_payment", 9000)]), said(store, tk)
    s = summary(store)
    assert (s["no_trace_copy_n"], s["no_trace_copy_cents"], s["overpaid_n"], s["twice_n"]) == (1, 9000, 0, 0), s
    assert s["cents"] == (0 if posted else 9000), s


def test_an_earlier_version_with_no_trace_is_counted_beside_the_newer_one(world, tmp_path):
    """N2. The payer sent a remittance with no trace for claim 1 ($90), then a fuller version the same day for claims 1 and
    2 ($160), also with no trace. EMA posted neither: $250 was listed against $160 of money. A remittance with no trace
    whose every claim another 835 of the payer holds the same is a version of it (as the store hides a traced one): only
    the fuller one is judged."""
    store, lg = world
    v1 = _no_trace(store)
    v2 = remit(store, trace="", paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]},
                       {"pcn": F.claim_id(2), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1],
                        "lines": [ln("99213", 150, 70, [("CO", "45", 80)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later()], pairs(1) + pairs(2, patient=1))
    run(store)
    assert said(store, v1) == [], said(store, v1)
    assert got(store, v2) == [("post_payment", 16000)], said(store, v2)
    s = summary(store)
    assert (s["no_trace_copy_n"], s["no_trace_copy_cents"], s["cents"]) == (1, 9000, 16000), s


@pytest.mark.parametrize("worked", [False, True], ids=["nobody_worked", "worked"])
def test_an_item_on_an_earlier_version_with_no_trace_leaves_once_the_fuller_one_arrives(world, tmp_path, worked):
    """N2. Run 1 lists the remittance with no trace for claim 1 ($90). The fuller version for claims 1 and 2 ($160) arrives
    after it. The first one's item leaves on purpose (Detector.retired 'unposted_copy'; whoever worked it, as its money is
    the fuller one's item), so the lists show $160, never $250; the self-check never puts it back. What a person did on it
    is not lost: the fuller one's item is Started, with their note."""
    from remitwatch.detect import _fid
    store, lg = world
    v1 = _no_trace(store)
    rows, ar = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later()], pairs(1) + pairs(2, patient=1)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, v1) == [("post_payment", 9000)], said(store, v1)
    fid = listed(store, v1)[0]["finding_id"]
    if worked:
        _start(store, fid)
    v2 = remit(store, trace="", paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]},
                       {"pcn": F.claim_id(2), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1],
                        "lines": [ln("99213", 150, 70, [("CO", "45", 80)])]}])
    det = run(store, today="2026-05-04")
    assert said(store, v1) == [] and got(store, v2) == [("post_payment", 16000)], (said(store, v1), said(store, v2))
    assert det.retired.get(_fid("REMIT_NOT_POSTED", v1)) == "unposted_copy", det.retired
    van = _vanished(store)
    assert van["info"]["routes"] == ({"unposted_copy": 1} if worked else {"retired:unposted_copy": 1}), van
    assert not van.get("keys"), van
    new = listed(store, v2)[0]
    assert (new["status"], new["notes"]) == (("in_progress", "posting it") if worked else ("open", None)), (new["status"], new["notes"])


def _cl(n, paid, status="1", code="99213"):
    """One claim of `n` (its own patient) paid `paid` dollars of a $150 line."""
    sign = -1 if status == "22" else 1
    who = {} if n == 1 else {"last": F.x12_name(n - 1)[0], "first": F.x12_name(n - 1)[1]}
    return {"pcn": F.claim_id(n), "status": status, **who, "lines": [ln(code, sign * 150, paid, [("CO", "45", sign * 150 - paid)])]}


def _ema(*ns):
    """EMA's charges for claims `ns` (never posted), and the A/R rows that pair them."""
    return [charge(F.link_no(n), patient=n - 1) for n in ns] + [later()], [r for n in ns for r in pairs(n, patient=n - 1)]


@pytest.mark.parametrize("posted", [False, True], ids=["never_posted", "posted"])
def test_a_version_with_no_trace_that_adds_a_claim_is_judged_for_what_it_adds(world, tmp_path, posted):
    """N2, the other way round. A traced 835 of the payer paid claim 1 $90, and the remittance with no trace of the same day
    pays claim 1 $90 and claim 2 $70. EMA posting neither listed claim 1's $90 twice ($90 and $160, against $160 of money),
    and EMA posting the traced one read claim 1 as paid twice. Claim 1 is the traced 835's money: the one with no trace is
    judged for claim 2 alone. Its title names what it paid and its step the whole deposit, what the other 835 carries and
    where: nothing is posted twice."""
    store, lg = world
    a = remit(store, trace=F.check_no(1), paid_on="2026-03-20", claims=[_cl(1, 90)])
    tk = remit(store, trace="", paid_on="2026-03-20", claims=[_cl(1, 90), _cl(2, 70)])
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows + ([pay(F.link_no(1), F.check_no(1), 90)] if posted else []), ar)
    run(store)
    assert got(store, a) == ([] if posted else [("post_payment", 9000)]), said(store, a)
    assert got(store, tk) == [("post_payment", 7000)], said(store, tk)
    f = listed(store, tk)[0]
    assert f["title"].startswith("Paid $160.00") and "$70.00 of it not posted in EMA" in f["title"], f["title"]
    ev = json.loads(f["evidence"])
    assert [(m["claim"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(2), 7000)], ev
    assert ev["copied"] == {"claims": 1, "cents": 9000, "remittances": 1, "date": "2026-03-20", "trace_tail": F.check_no(1)[-4:]}, ev
    assert ev["claim_paid_cents"] - ev["copied"]["cents"] - ev["offset_cents"] == f["shortfall_cents"], ev
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == 7000, d
    assert "Find the deposit of $160.00" in d["text"], d["text"]
    assert ("also paid $90.00 on 1 claim that the payer's 835 of Mar 20, 2026 (trace ending " + F.check_no(1)[-4:]
            + ") paid the same") in d["text"], d["text"]
    s = summary(store)
    assert (s["cents"], s["no_trace_copy_n"], s["no_trace_copy_cents"], s["twice_n"], s["overpaid_n"], s["accounted_n"],
            s["offset_n"]) == (7000 if posted else 16000, 1, 9000, 0, 0, 0, 0), s


def test_two_versions_with_no_trace_that_each_add_a_claim_list_every_claim_once(world, tmp_path):
    """N2. Two remittances of the payer with no trace, the same day: one pays claims 1 ($90) and 2 ($70), the other claims 2
    ($70) and 3 ($60). $290 was listed against $220 of money. Claim 2 is one payment: the first is judged whole, the second
    for claim 3 alone, and its step names the other 835, which has no trace either."""
    store, lg = world
    a = remit(store, trace="", paid_on="2026-03-20", claims=[_cl(1, 90), _cl(2, 70)])
    b = remit(store, trace="", paid_on="2026-03-20", claims=[_cl(2, 70), _cl(3, 60)])
    rows, ar = _ema(1, 2, 3)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, a) == [("post_payment", 16000)] and got(store, b) == [("post_payment", 6000)], (said(store, a), said(store, b))
    d = _drawer(store, listed(store, b)[0], "2026-05-03")
    assert "that the payer's 835 of Mar 20, 2026, also with no trace number, paid the same" in d["text"], d["text"]
    s = summary(store)
    assert (s["cents"], s["no_trace_copy_n"], s["no_trace_copy_cents"]) == (22000, 1, 7000), s


def test_a_copy_with_no_trace_that_also_shows_a_denied_claim_is_still_one_payment(world, tmp_path):
    """N2. The copy with no trace, a day later, also shows claim 2 denied at $0. A denied claim is no money: the $90 is one
    payment, on the traced 835, never two."""
    store, lg = world
    a = remit(store, trace=F.check_no(1), paid_on="2026-03-20", claims=[_cl(1, 90)])
    b = remit(store, trace="", paid_on="2026-03-21", claims=[_cl(1, 90), _cl(2, 0, "4")])
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, a) == [("post_payment", 9000)] and said(store, b) == [], (said(store, a), said(store, b))


def test_a_copy_with_no_trace_under_another_spelling_of_the_payers_name_is_one_payment(world, tmp_path):
    """N2. The copy names the payer otherwise but carries its payer id: one payer (as K8 reads it), one payment."""
    store, lg = world
    a = remit(store, trace=F.check_no(1), paid_on="2026-03-20", claims=[_cl(1, 90)])
    b = remit(store, trace="", paid_on="2026-03-21", claims=[_cl(1, 90)], payer="BLUE CROSS TEST OF THE NORTH")
    store.conn.execute("UPDATE transactions SET payer_id = 'TESTPAYER1' WHERE transaction_key IN (?, ?)", (a, b))
    store.conn.commit()
    rows, ar = _ema(1)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, a) == [("post_payment", 9000)] and said(store, b) == [], (said(store, a), said(store, b))


def test_a_claim_the_payer_took_back_and_paid_again_with_no_trace_is_no_copy(world, tmp_path):
    """N2's guard. The payer paid claim 1 $90 (traced), took it back two days later, and paid it again three days after that
    on a remittance with no trace. The same claim and amount within 7 days, but the first payment is gone: the second is new
    money, never a copy. EMA posted none of it: listed for its $90."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-20", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(9), paid_on="2026-03-22", claims=[_cl(1, -90, "22")])
    b = remit(store, trace="", paid_on="2026-03-25", claims=[_cl(1, 90)])
    rows, ar = _ema(1)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, b) == [("post_payment", 9000)], said(store, b)
    assert summary(store)["no_trace_copy_n"] == 0, summary(store)


def test_a_reversal_and_correction_sent_again_with_no_trace_is_one_payment(world, tmp_path):
    """N2. A traced 835 takes claim 1's old $40 back and pays $90 on it; the payer sends the same remittance again a day
    later with no trace. The takeback is on both, so it is no later word on the payment: one payment of $50."""
    store, lg = world
    claims = [_cl(1, -40, "22"), _cl(1, 90)]
    a = remit(store, trace=F.check_no(1), paid_on="2026-03-20", claims=claims)
    b = remit(store, trace="", paid_on="2026-03-21", claims=claims)
    rows, ar = _ema(1)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, b) == [], said(store, b)
    s = summary(store)
    assert (s["no_trace_copy_n"], s["no_trace_copy_cents"], s["twice_n"]) == (1, 5000, 0), s


def test_two_halves_of_one_claim_with_no_trace_are_two_payments(world, tmp_path):
    """N2's guard. The payer split claim 1 over two remittances with no trace the same day: $45 on one line, $45 on another
    line. The same claim id and amount, but other lines: two payments, $90 to post, never one $45."""
    store, lg = world
    a = remit(store, trace="", paid_on="2026-03-20", claims=[_cl(1, 45)])
    b = remit(store, trace="", paid_on="2026-03-20", claims=[_cl(1, 45, code="11102")])
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert got(store, a) + got(store, b) == [("post_payment", 4500)] * 2, (said(store, a), said(store, b))
    assert summary(store)["no_trace_copy_n"] == 0, summary(store)


def test_a_claim_paid_another_amount_with_no_trace_is_judged_on_both_as_the_store_counts_traced_versions(world, tmp_path):
    """N2, where the fix stops. The review suggested to keep the newest of two remittances with no trace that share a claim.
    When the claim's amount differs ($90 on one, $95 on the other), nothing on file shows which one the payer meant, and
    leaving one out could hide real money. The store counts both of two traced versions that each hold something the other
    does not, and names them on the Data tab; so does this check: both are listed, for a person to find the one deposit."""
    store, lg = world
    a = remit(store, trace="", paid_on="2026-03-20", claims=[_cl(1, 90)])
    b = remit(store, trace="", paid_on="2026-03-20", claims=[_cl(1, 95), _cl(2, 70)])
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, a) == [("post_payment", 9000)] and got(store, b) == [("post_payment", 16500)], (said(store, a), said(store, b))


def test_a_payment_with_no_trace_beside_the_administrators_copy_that_moved_no_money_is_listed(world, tmp_path):
    """N2's guard. A plan's administrator reported claim 1 $90 paid on a traced remittance that moved no money (NON), and the
    payer's own remittance of the day paid it, with no trace. The one that moved the money is never the copy: its $90 is
    listed to post, and the other is the one counted as informational."""
    store, lg = world
    a = remit(store, trace=F.check_no(1), paid_on="2026-03-20", method="NON", deposit=0, claims=[_cl(1, 90)])
    b = remit(store, trace="", paid_on="2026-03-20", claims=[_cl(1, 90)])
    rows, ar = _ema(1)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, a) == [] and got(store, b) == [("post_payment", 9000)], (said(store, a), said(store, b))
    s = summary(store)
    assert (s["informational_n"], s["no_trace_copy_n"]) == (1, 0), s


def test_a_payment_with_no_trace_eight_days_after_a_traced_one_is_never_a_copy(world, tmp_path):
    """N2's guard: the window is 7 days. The same claim paid the same with no trace 8 days after a traced 835 is not read
    as a copy (nothing ties the two), and is judged as before."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-20",
          claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]}])
    _no_trace(store, paid_on="2026-03-28")
    load(store, lg, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 90), later()], pairs(1))
    run(store)
    assert summary(store)["no_trace_copy_n"] == 0, summary(store)


# -------------------------------------------------------------------- NP12: a check short by no more than its rounding
def _big(store, tmp_path, lg, posted, *, n=20, each=500, claim_paid=None):
    """One check of `n` claims each paid `each` dollars (claim_paid: {claim: dollars} where a claim paid other), and EMA's
    postings under it: posted {claim: dollars} where EMA holds other than what the claim paid. Returns the payment."""
    claim_paid = claim_paid or {}
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(k), "lines": [ln("99213", 800, claim_paid.get(k, each),
                                                          [("CO", "45", 800 - claim_paid.get(k, each))])]}
                       for k in range(1, n + 1)])
    rows = [charge(F.link_no(k), amount=800) for k in range(1, n + 1)]
    rows += [pay(F.link_no(k), F.check_no(1), posted.get(k, claim_paid.get(k, each))) for k in range(1, n + 1)
             if posted.get(k, claim_paid.get(k, each))]
    load(store, lg, tmp_path, rows + [later()], pairs(*range(1, n + 1)))
    run(store)
    return tk


def test_a_large_check_whose_claim_lacks_40_dollars_inside_the_rounding_is_listed(world, tmp_path):
    """A $10,000 check of 20 claims; EMA posted all of it but $40 of claim 3 (0.4% of the check, inside max($1, 0.5%)). C4
    took the check as posted in full, and the $40 was on no list. Read claim by claim, claim 3 lacks $40: listed as
    posted short, naming claim 3. List and drawer show the same $40."""
    store, lg = world
    tk = _big(store, tmp_path, lg, {3: 460})
    assert [a for _r, a in got(store, tk)] == [4000], said(store, tk)
    f = listed(store, tk)[0]
    ev = json.loads(f["evidence"])
    assert ev.get("short") and [(m["claim"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(3), 4000)], ev
    assert _drawer(store, f, "2026-05-03")["expected"] == 4000
    s = summary(store)
    assert (s["short_n"], s["short_cents"]) == (1, 4000), s


def test_a_large_check_inside_the_rounding_is_never_listed_for_more_than_it_lacks(world, tmp_path):
    """The same check, but EMA put $20 more than claim 5 paid on claim 5 and $60 less on claim 3: the check lacks $40.
    Listed for the $40 the check lacks, never the $60 claim 3 lacks (the other $20 is on claim 5, a posting to move)."""
    store, lg = world
    tk = _big(store, tmp_path, lg, {3: 440, 5: 520})
    assert [a for _r, a in got(store, tk)] == [4000], said(store, tk)


def test_a_10000_dollar_check_short_by_80_cents_is_no_item(world, tmp_path):
    """Guard: a $10,000 check EMA posted short by $0.80 is rounding, no item, as before."""
    store, lg = world
    tk = _big(store, tmp_path, lg, {3: 499.20})
    assert said(store, tk) == [], said(store, tk)


def test_pennies_short_on_many_claims_of_a_large_check_are_no_item(world, tmp_path):
    """Guard: a $20,000 check of 40 claims, each posted 75 cents short ($30 in all, inside the rounding). No claim lacks
    more than $1 (K8's floor for a claim), so it is rounding spread over the claims: no item."""
    store, lg = world
    tk = _big(store, tmp_path, lg, {k: 499.25 for k in range(1, 41)}, n=40)
    assert said(store, tk) == [], said(store, tk)


def test_a_large_check_short_by_its_fee_inside_the_rounding_is_no_item(world, tmp_path):
    """Guard: the check is $40 short on claim 3, and the $40 is the payment vendor's fee (a PLB CS naming no claim) taken
    from the deposit, which EMA posted. K8 reads it as the fee: no item, and nothing counted apart."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", plb=[("CS", "VENDOR FEE", 40)],
               claims=[{"pcn": F.claim_id(k), "lines": [ln("99213", 800, 500, [("CO", "45", 300)])]} for k in range(1, 21)])
    rows = [charge(F.link_no(k), amount=800) for k in range(1, 21)]
    rows += [pay(F.link_no(k), F.check_no(1), 460 if k == 3 else 500) for k in range(1, 21)]
    load(store, lg, tmp_path, rows + [later()], pairs(*range(1, 21)))
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["accounted_n"], s["short_n"], s["n"]) == (0, 0, 0), s


def test_a_large_check_inside_the_rounding_with_no_claims_on_file_is_no_item(world, tmp_path, monkeypatch):
    """Guard: the same check $40 short, but its claims are not on file (nothing to read claim by claim). With no claim
    showing money missing, a difference inside the rounding stays rounding: no item, as before. (Production is taken as
    covering the payment: a payment with no claims is covered only by an export by posted date.)"""
    monkeypatch.setattr(ec, "_remit_covered", lambda boxes, paid_on, svcs: "posted")
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(k), "lines": [ln("99213", 800, 500, [("CO", "45", 300)])]} for k in range(1, 21)])
    for table in ("adjustments", "lines", "claims"):
        store.conn.execute(f"DELETE FROM {table} WHERE transaction_key = ?", (tk,))
    store.conn.commit()
    rows = [charge(F.link_no(k), amount=800) for k in range(1, 21)]
    rows += [pay(F.link_no(k), F.check_no(1), 460 if k == 3 else 500) for k in range(1, 21)]
    load(store, lg, tmp_path, rows + [later()], pairs(*range(1, 21)))
    run(store)
    assert said(store, tk) == [], said(store, tk)


def test_a_large_check_inside_the_rounding_whose_claim_the_payer_paid_twice_is_an_overpayment(world, tmp_path):
    """The $9,540 check paid claim 3's $40 a second time: an earlier 835 of the payer paid the same line, and EMA holds
    that payment, so it posted nothing of claim 3 under this check ($40 short, inside the rounding). Read claim by claim
    it is no money to post but an overpayment, as on any other check: an 'Overpaid' item, never "post it"."""
    store, lg = world
    three = {"pcn": F.claim_id(3), "lines": [ln("99213", 800, 40, [("CO", "45", 760)])]}
    remit(store, trace=F.check_no(2), paid_on="2026-03-10", claims=[three])
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[three if k == 3 else {"pcn": F.claim_id(k), "lines": [ln("99213", 800, 500, [("CO", "45", 300)])]}
                       for k in range(1, 21)])
    rows = [charge(F.link_no(k), amount=800) for k in range(1, 21)]
    rows += [pay(F.link_no(3), F.check_no(2), 40, posted=D(2026, 3, 12))]
    rows += [pay(F.link_no(k), F.check_no(1), 500) for k in range(1, 21) if k != 3]
    load(store, lg, tmp_path, rows + [later()], pairs(*range(1, 21)))
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"], f["title"].split(" by ")[0]) for f in unposted(store, tk)] == \
        [(ASKS, 4000, "Overpaid $40.00")], said(store, tk)
    s = summary(store)
    assert (s["overpaid_n"], s["overpaid_cents"], s["short_n"], s["accounted_n"]) == (1, 4000, 0, 0), s


# ------------------------------------------------------------------- NP6: a payment one of whose claims Production covers
OLD = D(2024, 12, 18)


def _part(store, b_posted=None, a_posted_under_check=False):
    """One 835 paying claim 1 $90 for a service of 2024-12-18, before Production's box, and claim 2 $70 for one of
    2026-03-02, in it. EMA's Production holds only claim 2's service (its postings of claim 1, if any, are outside the
    report). b_posted: what EMA posted of claim 2 under the check. Returns the payment and EMA's rows."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)], svc=OLD.isoformat())]},
                       {"pcn": F.claim_id(2), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1],
                        "lines": [ln("99213", 150, 70, [("CO", "45", 80)])]}])
    rows = [charge(F.link_no(2), patient=1), later()]
    if b_posted:
        rows.append(pay(F.link_no(2), F.check_no(1), b_posted, patient=1))
    ar = pairs(2, patient=1) + [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=OLD, current=0, aging=D(2026, 4, 25))]
    return tk, rows, ar


def test_a_payment_ema_never_posted_with_one_claim_before_productions_box_is_listed_for_the_other(world, tmp_path):
    """EMA never posted the payment. Claim 1's service is before Production's box: the report cannot show EMA's postings
    of it, so the whole payment was dropped, and claim 2's $70 was on no list. It is now listed for the $70 Production can
    check, naming claim 2; claim 1's $90 is counted apart, never listed. List and drawer show the same $70."""
    store, lg = world
    tk, rows, ar = _part(store)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, tk) == [("post_payment", 7000)], said(store, tk)
    f = listed(store, tk)[0]
    ev = json.loads(f["evidence"])
    assert [m["claim"] for m in ev.get("missing_claims") or []] == [F.claim_id(2)], ev
    assert ev["outside_box"] == {"claims": 1, "cents": 9000}, ev
    assert "$70.00 of it not posted" in f["title"], f["title"]
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == 7000, d
    assert "$90.00 on 1 claim for services before" in d["text"], d["text"]
    s = summary(store)
    assert (s["n"], s["cents"], s["outside_box_n"], s["outside_box_cents"], s["offset_n"]) == (1, 7000, 1, 9000, 0), s


def test_a_payment_ema_posted_with_one_claim_before_productions_box_is_no_item(world, tmp_path):
    """EMA posted both claims under the check; its posting of claim 1 is outside the report. The check is never read as
    $90 short: no item. Claim 1's money is counted apart as money Production cannot check."""
    store, lg = world
    tk, rows, ar = _part(store, b_posted=70)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["short_n"], s["n"], s["outside_box_n"], s["outside_box_cents"]) == (0, 0, 1, 9000), s


def test_a_payment_ema_posted_short_on_the_claim_productions_box_covers_is_listed_short(world, tmp_path):
    """EMA posted $40 of claim 2's $70 under the check: posted short by $30 on the claim Production covers. Listed for
    the $30, never for claim 1's $90 that the report cannot show."""
    store, lg = world
    tk, rows, ar = _part(store, b_posted=40)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, tk) == [("post_payment", 3000)], said(store, tk)
    f = listed(store, tk)[0]
    assert "$30.00 short" in f["title"], f["title"]
    assert _drawer(store, f, "2026-05-03")["expected"] == 3000


def test_a_payment_whose_every_claim_is_before_productions_box_is_still_not_judged(world, tmp_path):
    """Control: a payment of claim 1 alone, before the box, is not judged (nothing Production can check), as before."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)], svc=OLD.isoformat())]}])
    load(store, lg, tmp_path, [charge(F.link_no(2), patient=1), later()], pairs(2, patient=1))
    run(store)
    assert said(store, tk) == [], said(store, tk)
    assert summary(store)["outside_box_n"] == 0


def test_a_payment_posted_short_beside_a_claim_before_productions_box_reconciles_in_the_drawer(world, tmp_path):
    """The drawer of the $30 short: the 835 paid $160, EMA holds $40 under it, and the $120 between is named to the cent:
    $90 on the claim the report cannot show, $30 short."""
    store, lg = world
    tk, rows, ar = _part(store, b_posted=40)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    d = _drawer(store, listed(store, tk)[0], "2026-05-03")
    assert "$120.00 less" in d["text"] and "$90.00 is on claims for services before EMA's Production report starts" in d["text"], d["text"]
    assert "$30.00 short" in d["text"] and "$90.00 on 1 claim for services before" in d["text"], d["text"]


def test_a_payment_beside_a_claim_before_productions_box_whose_covered_claim_ema_posted_elsewhere_is_no_item(world, tmp_path):
    """EMA posted claim 2's $70 under a paper number no 835 carries, and nothing under the 835's trace. Of what Production
    can check, nothing is left to post: claim 1's $90 (the report cannot show it, so it reads as missing claim by claim)
    never makes the item. No item; claim 2's $70 is counted as explained (posted under another number)."""
    store, lg = world
    tk, rows, ar = _part(store)
    load(store, lg, tmp_path, rows + [pay(F.link_no(2), "PAPER00070", 70, patient=1)], ar)
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["accounted_n"], s["accounted_cents"], s["outside_box_cents"]) == (1, 7000, 9000), s


def _edge(store, *, b_posted=None, a_posted=50):
    """One 835 paying claim 1 $90, $40 of it for a service of 2024-12-18, before Production's box, and $50 for one of
    2026-03-02, in it; and claim 2 $70 for 2026-03-02. EMA posted `a_posted` of claim 1's line in the box under the check, and
    `b_posted` of claim 2."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 40, [("CO", "45", 110)], svc=OLD.isoformat()),
                                                        ln("99212", 120, 50, [("CO", "45", 70)])]}, _cl(2, 70)])
    rows = [charge(F.link_no(1), cpt="99212", amount=120), charge(F.link_no(2), patient=1), later()]
    rows += [pay(F.link_no(1), F.check_no(1), a_posted, cpt="99212")] if a_posted else []
    rows += [pay(F.link_no(2), F.check_no(1), b_posted, patient=1)] if b_posted else []
    return tk, rows, pairs(1) + pairs(2, patient=1)


def test_what_ema_shows_posted_of_a_claim_partly_before_productions_box_never_hides_what_another_claim_lacks(world, tmp_path):
    """L2 (the review of this branch). Claim 1 has a service on each side of the box's first day, so Production covers it
    only in part, and EMA shows $50 of its $90 posted. Claim 2's $70 was never posted. The claim's whole $90 was taken off
    what the check lacks ($110), though $50 of it is in EMA's total already: $20 was left, under the $25 floor of the time, and claim
    2's $70 was on no list. Only the $40 the report cannot show is taken off: listed $70 short, and the figures add up."""
    store, lg = world
    tk, rows, ar = _edge(store)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, tk) == [("post_payment", 7000)], said(store, tk)
    f = listed(store, tk)[0]
    ev = json.loads(f["evidence"])
    assert ev["outside_box"] == {"claims": 1, "cents": 4000} and [m["claim"] for m in ev["missing_claims"]] == [F.claim_id(2)], ev
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == 7000 and "$110.00 less" in d["text"] and "$70.00 short" in d["text"], d["text"]
    assert "$40.00 is on claims for services before EMA's Production report starts" in d["text"], d["text"]
    s = summary(store)
    assert (s["short_cents"], s["outside_box_n"], s["outside_box_cents"], s["offset_n"]) == (7000, 1, 4000, 0), s


@pytest.mark.parametrize("a_posted,left", [(50, 4000), (90, 0)], ids=["the_line_in_the_box", "all_of_it_on_that_line"])
def test_a_check_ema_posted_beside_a_claim_partly_before_productions_box_is_no_item(world, tmp_path, a_posted, left):
    """L2's guard: claim 2 is posted in full, and claim 1's line in the box too. Nothing the report covers is missing: no
    item. The $40 it cannot show is counted apart, unless EMA shows the claim's whole $90 on the line in the box."""
    store, lg = world
    tk, rows, ar = _edge(store, a_posted=a_posted, b_posted=70)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert said(store, tk) == [], said(store, tk)
    s = summary(store)
    assert (s["n"], s["short_n"], s["outside_box_cents"]) == (0, 0, left), s


def test_a_claim_before_productions_box_with_no_ema_claim_never_hides_the_other_claim_of_a_payment_with_no_trace(world, tmp_path):
    """L2, on an 835 with no trace number: claim 1's $90 is for a service before the box, and no report holds an EMA claim
    for it. It was taken off twice (as money the report cannot show, then as money with no EMA claim on file), so claim 2's
    $70 was on no list. It is listed for the $70, and the $90 is counted once."""
    store, lg = world
    tk = remit(store, trace="", paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)], svc=OLD.isoformat())]}, _cl(2, 70)])
    load(store, lg, tmp_path, [charge(F.link_no(2), patient=1), later()], pairs(2, patient=1))
    run(store)
    assert got(store, tk) == [("post_payment", 7000)], said(store, tk)
    f = listed(store, tk)[0]
    ev = json.loads(f["evidence"])
    assert [m["claim"] for m in ev["missing_claims"]] == [F.claim_id(2)] and ev["outside_box"] == {"claims": 1, "cents": 9000}, ev
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == 7000 and "$90.00 on 1 claim for services before" in d["text"], d["text"]
    s = summary(store)
    assert (s["n"], s["cents"], s["outside_box_cents"], s["no_trace_n"], s["offset_n"]) == (1, 7000, 9000, 0, 0), s


# --------------------------------------------------- NP5 and NP11: the self-check's vanished check for a payment's item
def _two_claims(store, tmp_path, lg):
    """Run 1: EMA never posted a payment of two claims ($90 and $70): one item for the payment, naming no single bill."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99212", 120, 70, [("CO", "45", 50)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1)), charge(F.link_no(2), cpt="99212", amount=120), later()], pairs(1, 2))
    run(store)
    f = listed(store, tk)
    assert [(x["shortfall_cents"], x["patient_control_number"]) for x in f] == [(16000, None)], said(store, tk)
    return tk, f[0]["finding_id"]


def _vanished(store):
    return next(r for r in sc.meta_get(store.conn, sc.K_LAST)["checks"] if r["id"] == "vanished")


def _rule_stops(monkeypatch):
    """A rule that stops making the item with no route out (a release's change, a code bug): C4 lists nothing."""
    monkeypatch.setattr(ec, "unposted_remits", lambda conn, **kw: [])


def _other_835(store):
    """A new 835, about another patient's claim: new input for the feed, no new facts on the item's own claims."""
    remit(store, trace=F.check_no(8), paid_on="2026-04-28",
          claims=[{"pcn": F.claim_id(8), "last": F.x12_name(3)[0], "first": F.x12_name(3)[1],
                   "lines": [ln("99213", 150, 85, [("CO", "45", 65)])]}])


def _on_list(store, fid):
    return store.conn.execute("SELECT status, work_state, COALESCE(stale, 0) FROM findings WHERE finding_id = ?",
                              (fid,)).fetchone()


def test_a_payment_item_of_two_claims_is_kept_when_an_unrelated_835_arrives_and_its_rule_stops(world, tmp_path, monkeypatch):
    """NP5. The item's fingerprint was the whole remittance feed: an 835 about another patient made it "new facts", and
    the item left the lists with no reason when its rule stopped making it. Its own claims have no new facts: it is
    kept on Work now."""
    store, lg = world
    tk, fid = _two_claims(store, tmp_path, lg)
    _other_835(store)
    _rule_stops(monkeypatch)
    run(store)
    van = _vanished(store)
    assert tuple(_on_list(store, fid) or ()) == ("open", "work_now", 0), van
    assert not van["info"]["routes"].get("facts_changed"), van["info"]


def test_a_payment_item_of_two_claims_leaves_by_new_facts_on_its_own_claim(world, tmp_path, monkeypatch):
    """Control: a new 835 about one of the payment's own claims (the payer reversed claim 2) is new facts on the item's
    subject: an item nobody worked may leave by it, as before."""
    store, lg = world
    tk, fid = _two_claims(store, tmp_path, lg)
    remit(store, trace=F.check_no(9), paid_on="2026-04-28",
          claims=[{"pcn": F.claim_id(2), "status": "22", "lines": [ln("99212", -120, -70, [("CO", "45", -50)])]}])
    _rule_stops(monkeypatch)
    run(store)
    van = _vanished(store)
    assert van["info"]["routes"].get("facts_changed") == 1, van["info"]
    assert _on_list(store, fid) is None, _on_list(store, fid)


def test_the_first_run_of_the_build_never_excuses_a_feed_fingerprint_the_build_before_stored(world, tmp_path, monkeypatch):
    """NP5's versioning. The build before stored the payment item's fingerprint from the whole feed. This build's first
    run never compares it (its payment part has its own version): an unrelated 835 cannot let the item go on that run."""
    store, lg = world
    tk, fid = _two_claims(store, tmp_path, lg)
    store.conn.execute("UPDATE selfcheck_facts SET fp = 'feed-fingerprint' WHERE finding_id = ?", (fid,))
    sc.meta_set(store.conn, sc.K_FACTS_PAYMENT, "1")         # the build before's payment part
    store.conn.commit()
    _other_835(store)
    _rule_stops(monkeypatch)
    run(store)
    van = _vanished(store)
    assert tuple(_on_list(store, fid) or ()) == ("open", "work_now", 0), van
    assert not van["info"]["routes"].get("facts_changed"), van["info"]
    assert sc.meta_get(store.conn, sc.K_FACTS_PAYMENT) == sc.FACTS_PAYMENT_VERSION


def test_a_payment_item_a_person_worked_never_leaves_by_new_facts_alone(world, tmp_path, monkeypatch):
    """NP11. A biller started work on the payment's item (in progress). The payer then reversed claim 2 (new facts on its
    own claim) and the rule stopped making the item: detection keeps it as a stale row, on no list, and the self-check let
    it go by the new facts. A person's work is never overwritten by an automatic change: it is listed again."""
    store, lg = world
    tk, fid = _two_claims(store, tmp_path, lg)
    store.conn.execute("UPDATE findings SET status = 'in_progress' WHERE finding_id = ?", (fid,))
    store.conn.commit()
    remit(store, trace=F.check_no(9), paid_on="2026-04-28",
          claims=[{"pcn": F.claim_id(2), "status": "22", "lines": [ln("99212", -120, -70, [("CO", "45", -50)])]}])
    _rule_stops(monkeypatch)
    run(store)
    van = _vanished(store)
    status, state, stale = _on_list(store, fid)
    assert (status, stale) == ("in_progress", 0) and state in ("work_now", "waiting"), (status, state, stale, van["info"])
    assert not van["info"]["routes"].get("facts_changed"), van["info"]


def test_a_payment_item_a_person_worked_still_leaves_once_ema_posts_it(world, tmp_path):
    """Control for NP11: EMA posting the payment in full is a route of its own, worked or not: the item leaves the lists
    (C4 no longer lists it), never kept as work."""
    store, lg = world
    tk, fid = _two_claims(store, tmp_path, lg)
    store.conn.execute("UPDATE findings SET status = 'in_progress' WHERE finding_id = ?", (fid,))
    store.conn.commit()
    load(store, lg, tmp_path, [charge(F.link_no(1)), charge(F.link_no(2), cpt="99212", amount=120),
                               pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 5, 2)),
                               pay(F.link_no(2), F.check_no(1), 70, cpt="99212", posted=D(2026, 5, 2)), later(posted=D(2026, 5, 3))])
    run(store)
    assert listed(store, tk) == [], said(store, tk)
    assert not (_vanished(store).get("keys") or []), _vanished(store)


# ------------------------------------------- N3 (the review of this branch): a worked item leaves once its money is posted
def _start(store, fid, today="2026-05-03"):
    """A biller presses Started on the item (status in progress), as the drawer records it."""
    from remitwatch import actions
    assert actions.apply_status(store.conn, fid, "in_progress", "posting it", None, "Biller One", at=f"{today}T15:00:00+00:00")
    store.conn.commit()


def _taken_back_beside(store):
    """A check pays claim 1 $100, claim 2 $50 and claim 3 $30; the payer reversed claim 3 on a later 835. EMA posted claim
    1 only: the check reads $80 short, of which claim 3's $30 the payer took back (K8). Item: $50, claim 2."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]},
                       {"pcn": F.claim_id(2), "last": F.x12_name(1)[0], "first": F.x12_name(1)[1],
                        "lines": [ln("99213", 150, 50, [("CO", "45", 100)])]},
                       {"pcn": F.claim_id(3), "last": F.x12_name(2)[0], "first": F.x12_name(2)[1],
                        "lines": [ln("99212", 120, 30, [("CO", "45", 90)])]}])
    remit(store, trace=F.check_no(9), paid_on="2026-04-10",
          claims=[{"pcn": F.claim_id(3), "status": "22", "last": F.x12_name(2)[0], "first": F.x12_name(2)[1],
                   "lines": [ln("99212", -120, -30, [("CO", "45", -90)])]}])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), charge(F.link_no(3), cpt="99212", amount=120, patient=2),
            pay(F.link_no(1), F.check_no(1), 100), later()]
    return tk, rows, pairs(1) + pairs(2, patient=1) + pairs(3, patient=2)


def _worked_world(store, case):
    """Run 1's world for each kind of item EMA's checks of its own trace can never show posted in full: (the payment, EMA's
    rows, the A/R pairs, what the biller then posts in EMA: (link, check, dollars, patient), the amount listed)."""
    if case == "split":
        a, b, rows, ar = _split(store, {1: 100})
        return b, rows, ar, (2, SPLIT, 80, 1), 8000
    if case == "no_trace":
        return _no_trace(store), [charge(F.link_no(1)), later()], pairs(1), (1, "EFT0000777", 90, 0), 9000
    if case == "outside_box":
        tk, rows, ar = _part(store)
        return tk, rows, ar, (2, F.check_no(1), 70, 1), 7000
    tk, rows, ar = _taken_back_beside(store)
    return tk, rows, ar, (2, F.check_no(1), 50, 1), 5000


@pytest.mark.parametrize("case", ["split", "no_trace", "outside_box", "taken_back_beside"])
def test_a_worked_payment_item_leaves_once_ema_posts_what_it_lists(world, tmp_path, case):
    """N3. A biller set the item In progress, then posted its money in EMA: under the split check's number, under the
    deposit's own number for an 835 with no trace, the claim Production covers beside one before its box, or the claim
    left once the payer took the other back. EMA's checks of the 835's own trace never hold what all its claims paid, so
    the self-check's "EMA posted it" route could not see it, and NP11 blocked the new-facts route: the item stayed on Work
    now until a person closed it. C4 judged the payment and found nothing left to post by its own claims: the item leaves
    the lists, its person's status and notes kept, as a one-claim payment EMA posted does."""
    from remitwatch.detect import _fid
    store, lg = world
    tk, rows, ar, (link, chk, dollars, patient), cents = _worked_world(store, case)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, tk) == [("post_payment", cents)], said(store, tk)
    fid = listed(store, tk)[0]["finding_id"]
    _start(store, fid)
    rows += [pay(F.link_no(link), chk, dollars, patient=patient, posted=D(2026, 5, 2)), later(posted=D(2026, 5, 3))]
    load(store, lg, tmp_path, rows)
    det = run(store, today="2026-05-04")
    assert listed(store, tk) == [], said(store, tk)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_explained", det.retired
    van = _vanished(store)
    assert van["info"]["routes"] == {"unposted_explained": 1} and not van.get("keys"), van
    status, _state, stale = _on_list(store, fid)
    assert (status, stale) == ("in_progress", 1), (status, _state, stale)     # the person's status, kept off the lists
    logged = [tuple(r) for r in store.conn.execute("SELECT kind, rule FROM item_decisions WHERE finding_id = ? AND run_id = ?",
                                                   (fid, det.run_id))]
    assert ("stale", "detect:no_longer_listed") in logged, logged


@pytest.mark.parametrize("worked", [True, False], ids=["a_person_is_working_it", "nobody_worked_it"])
def test_a_payment_posted_only_in_part_stays_listed_for_the_rest(world, tmp_path, worked):
    """N3's guard. The biller posted $30 of claim 2's $50: the check is still $20 short. The item stays on the list for those
    $20, the person's status with it, whether or not anyone was working it. (Under the $25 floor of before, only an item a
    person was working stayed, at its old amount; one nobody worked left the list with $20 still to post.)"""
    from remitwatch.detect import _fid
    store, lg = world
    tk, rows, ar = _taken_back_beside(store)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    fid = listed(store, tk)[0]["finding_id"]
    if worked:
        _start(store, fid)
    rows += [pay(F.link_no(2), F.check_no(1), 30, patient=1, posted=D(2026, 5, 2)), later(posted=D(2026, 5, 3))]
    load(store, lg, tmp_path, rows)
    det = run(store, today="2026-05-04")
    assert [(f["finding_id"], f["status"], f["shortfall_cents"]) for f in listed(store, tk)] == [
        (fid, "in_progress" if worked else "open", 2000)], said(store, tk)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) is None, det.retired
    assert (summary(store)["short_n"], summary(store)["short_cents"]) == (1, 2000), summary(store)
    assert not _vanished(store)["info"]["routes"].get("unposted_explained"), _vanished(store)


def test_a_worked_payment_item_set_against_another_check_of_the_payer_stays(world, tmp_path):
    """N3's guard, NP11's own case. EMA then posted claim 1's $100 under the payer's other check of the next day, which reads
    over-posted by $100: C4 sets the two against each other (one payment posted under another of its numbers) and lists
    nothing. That is C4's reading of two checks, not EMA holding the money under this payment: the item a person is
    working stays until the person decides."""
    from remitwatch.detect import _fid
    store, lg = world
    tk = remit(store, trace=F.check_no(2), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    remit(store, trace=F.check_no(9), paid_on="2026-03-21",
          claims=[{"pcn": F.claim_id(2), "lines": [ln("99213", 150, 80, [("CO", "45", 70)])]}])
    rows = [charge(F.link_no(1)), charge(F.link_no(2)), pay(F.link_no(2), F.check_no(9), 80), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    assert got(store, tk) == [("post_payment", 10000)], said(store, tk)
    fid = listed(store, tk)[0]["finding_id"]
    _start(store, fid)
    rows += [pay(F.link_no(1), F.check_no(9), 100, posted=D(2026, 5, 2)), later(posted=D(2026, 5, 3))]
    load(store, lg, tmp_path, rows)
    det = run(store, today="2026-05-04")
    assert summary(store)["offset_cents"] == 10000, summary(store)
    assert [(f["finding_id"], f["status"]) for f in listed(store, tk)] == [(fid, "in_progress")], said(store, tk)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_not_listed", det.retired


def _two_payers_two_claims(store, b_payer, *, b_on="2026-03-25"):
    """_two_payers, with the second payer's 835 paying two claims ($70 on claim 2, $60 on claim 3): its item names no single
    bill. EMA posted only the first payer's $100 so far."""
    remit(store, trace="PAPER0001", paid_on="2026-03-20", method="CHK",
          claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 100, [("CO", "45", 50)])]}])
    b = remit(store, trace="PAPER0001", paid_on=b_on, method="CHK", payer=b_payer, claims=[_cl(2, 70), _cl(3, 60)])
    rows = [charge(F.link_no(1)), later(), pay(F.link_no(1), "PAPER0001", 100, posted=D(2026, 3, 24)),
            charge(F.link_no(2), patient=1, primary="Aetna Test Plan"), charge(F.link_no(3), patient=2, primary="Aetna Test Plan")]
    return b, rows, pairs(1) + pairs(2, patient=1) + pairs(3, patient=2)


@pytest.mark.parametrize("name,b_on", [("bcbs", "2026-03-25"), ("commercial", "2026-03-18")],
                         ids=["the_first_payers_name", "a_third_name"])
@pytest.mark.parametrize("claims", [1, 2])
@pytest.mark.parametrize("worked", [True, False], ids=["worked", "nobody_worked"])
def test_another_payers_payment_on_a_shared_number_leaves_once_ema_posts_it_under_another_name(world, tmp_path, worked, claims,
                                                                                               name, b_on):
    """N3, the kind the fix missed. The administrator's payment under the first payer's paper number was listed; the biller
    posted it, and EMA filed it under the first payer's plan name, or under a third name. EMA's check of the number is the
    first payer's 835's (the ledger's trace_key), so the self-check's "EMA posted it" route cannot see it, and C4 stopped
    listing it without saying why: worked or not, the item stayed on Work now. It leaves on purpose, posted in full."""
    from remitwatch.detect import _fid
    store, lg = world
    if claims == 1:
        _a, b, rows, ar = _two_payers(store, b_payer="TESTCARE ADMINISTRATORS", b_on=b_on)
    else:
        b, rows, ar = _two_payers_two_claims(store, "TESTCARE ADMINISTRATORS", b_on=b_on)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, b) == [("post_payment", 7000 if claims == 1 else 13000)], said(store, b)
    fid = listed(store, b)[0]["finding_id"]
    if worked:
        _start(store, fid)
    rows += [pay(F.link_no(n), "PAPER0001", d, patient=n - 1, payer=P[name], posted=D(2026, 5, 2), primary="Aetna Test Plan",
                 secondary="None") for n, d in ((2, 70), (3, 60))[:claims]] + [later(posted=D(2026, 5, 3))]
    load(store, lg, tmp_path, rows)
    det = run(store, today="2026-05-04")
    assert listed(store, b) == [], (said(store, b), _vanished(store))
    assert det.retired.get(_fid("REMIT_NOT_POSTED", b)) == "unposted_explained", det.retired
    assert not _vanished(store).get("keys"), _vanished(store)


def _bonus_beside(store):
    """The fund's check pays claim 1 $132, claim 2 $58 and its $27 bonus; EMA posted none of it."""
    from tests.test_unposted_list_fixes import FUND, bonus
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer=FUND,
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99214", 220, 132, [("CO", "45", 88)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 58, [("CO", "45", 92)])]}, bonus("QUALITYBONUS", 27)])
    return tk, [charge(F.link_no(1), cpt="99214", amount=220), charge(F.link_no(2)), later()], pairs(1, 2)


@pytest.mark.parametrize("second", [58, 0], ids=["both_claims", "one_claim"])
def test_a_worked_payment_item_with_a_bonus_beside_its_claims_leaves_once_ema_posts_the_claims(world, tmp_path, second):
    """N3, another kind. The item lists the claims' $190 and never the payer's $27 bonus (EMA posts no bonus to a claim).
    The biller posted the $190, but the self-check compared EMA's check with all $217 the 835 paid: the item stayed on Work
    now. It is posted once EMA holds the claims' money. Guard: with claim 1's $132 alone posted, claim 2's $58 is missing
    and the item stays, for that amount."""
    store, lg = world
    tk, rows, ar = _bonus_beside(store)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, tk) == [("post_payment", 19000)], said(store, tk)
    fid = listed(store, tk)[0]["finding_id"]
    _start(store, fid)
    rows += [pay(F.link_no(1), F.check_no(1), 132, cpt="99214", posted=D(2026, 5, 2)), later(posted=D(2026, 5, 3))]
    rows += [pay(F.link_no(2), F.check_no(1), second, posted=D(2026, 5, 2))] if second else []
    load(store, lg, tmp_path, rows)
    run(store, today="2026-05-04")
    assert [f["shortfall_cents"] for f in listed(store, tk)] == ([] if second else [5800]), (said(store, tk), _vanished(store))
    assert not _vanished(store).get("keys"), _vanished(store)
    assert _on_list(store, fid)[0] == "in_progress"
    assert _vanished(store)["info"]["routes"] == ({"posted_in_ema": 1} if second else {}), _vanished(store)


@pytest.mark.parametrize("worked", [True, False], ids=["worked", "nobody_worked"])
def test_a_worked_item_on_a_payment_with_no_trace_stays_when_its_claim_loses_its_ema_claim(world, tmp_path, monkeypatch, worked):
    """N3's guard. The 835 with no trace was listed for claim 1's $90, which EMA has a claim for. Then the link between the
    bill and its EMA claim no longer holds (two bills' payments on one EMA claim: a conflict), so C4 can check nothing of
    the payment: it counts the money apart (no_trace_cents) and lists nothing. That is not EMA holding the money: the item a
    person is working stays. One nobody worked leaves by the counter that names it, as a payment with no EMA claim does."""
    from remitwatch.detect import _fid
    store, lg = world
    tk = _no_trace(store)
    load(store, lg, tmp_path, [charge(F.link_no(1)), later()], pairs(1))
    run(store)
    assert got(store, tk) == [("post_payment", 9000)], said(store, tk)
    fid = listed(store, tk)[0]["finding_id"]
    if worked:
        _start(store, fid)
    judge = ec.unposted_remits

    def with_a_conflict(conn, **kw):
        conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE link = ?", (F.link_no(1),))
        return judge(conn, **kw)
    monkeypatch.setattr(ec, "unposted_remits", with_a_conflict)
    det = run(store, today="2026-05-04")
    assert (summary(store)["n"], summary(store)["no_trace_cents"]) == (0, 9000), summary(store)
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_not_listed", det.retired
    assert [f["finding_id"] for f in listed(store, tk)] == ([fid] if worked else []), (said(store, tk), _vanished(store))


# ------------------------------------- F7 (the review of release 3): a check posted a little short, once Production is old
@pytest.mark.parametrize("worked", [True, False], ids=["worked", "nobody_worked"])
def test_a_check_posted_a_little_short_stays_listed_when_production_turns_old(world, tmp_path, worked):
    """A $10,000 check EMA posted $40 short on claim 3 is on the list. Nobody pulls a new Production report, and it turns 15 days
    old: C4 judges nothing then, and the self-check said "EMA now holds it", because $40 is under half a percent of the check.
    EMA still lacks the $40, so the item stays, a biller's work on it too."""
    store, lg = world
    tk = _big(store, tmp_path, lg, {3: 460})
    assert got(store, tk) == [("post_payment", 4000)], said(store, tk)
    fid = listed(store, tk)[0]["finding_id"]
    if worked:
        _start(store, fid)
    for today in ("2026-05-18", "2026-05-19"):
        run(store, today=today)
        assert [(f["finding_id"], f["shortfall_cents"]) for f in listed(store, tk)] == [(fid, 4000)], (said(store, tk), _vanished(store))
        assert "posted_in_ema" not in _vanished(store)["info"]["routes"], _vanished(store)


def test_a_check_posted_but_for_pennies_on_every_claim_leaves_as_posted(world, tmp_path):
    """The mirror: a $20,000 check of 40 claims was never posted, and EMA then posts each claim 75 cents short ($30 in all). No
    claim lacks more than $1, so EMA holds the check: the item leaves, though the next analysis comes when Production is too old
    for a new payment to be judged, and compares no facts (the first of a new build). C4 judges it as of the report's own day."""
    store, lg = world
    tk = _big(store, tmp_path, lg, {k: 0 for k in range(1, 41)}, n=40)
    assert got(store, tk) == [("post_payment", 2_000_000)], said(store, tk)
    rows = [charge(F.link_no(k), amount=800) for k in range(1, 41)]
    rows += [pay(F.link_no(k), F.check_no(1), 499.25, posted=D(2026, 5, 2)) for k in range(1, 41)] + [later(posted=D(2026, 5, 3))]
    load(store, lg, tmp_path, rows)
    sc.meta_set(store.conn, sc.K_FACTS_VERSION, "an older build")
    store.conn.commit()
    run(store, today="2026-05-20")
    assert listed(store, tk) == [], (said(store, tk), _vanished(store))
    assert _vanished(store)["info"]["routes"] == {"retired:unposted_explained": 1}, _vanished(store)


# ------------------------------------------------------------------------- NP4 (a): a check posted short by a small amount
@pytest.mark.parametrize("posted,short", [(235, 1500), (248.99, 101), (249, 0), (249.5, 0)],
                         ids=["15_dollars", "a_dollar_and_a_cent", "a_dollar", "50_cents"])
def test_a_check_posted_short_by_more_than_a_dollar_is_listed(world, tmp_path, posted, short):
    """A check of two claims paid $500, and EMA posted less of claim 2's $250. More than $1 short, the rest is listed as money to
    post, as a check EMA never posted is (the owner's decision of 22 Dec 2026: "chasing even $1 is worth it"; under $25 it was
    counted and never listed). $1 or less is rounding."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 400, 250, [("CO", "45", 150)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 400, 250, [("CO", "45", 150)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1), amount=400), charge(F.link_no(2), amount=400),
                               pay(F.link_no(1), F.check_no(1), 250), pay(F.link_no(2), F.check_no(1), posted), later()], pairs(1, 2))
    run(store)
    assert got(store, tk) == ([("post_payment", short)] if short else []), said(store, tk)
    s = summary(store)
    assert (s["short_n"], s["short_cents"], s["n"]) == ((1, short, 0) if short else (0, 0, 0)), s


@pytest.mark.parametrize("held,left", [(99.40, 0), (98.50, 150)], ids=["60_cents", "1_dollar_50"])
def test_what_is_left_once_another_check_holds_the_rest_is_listed_above_a_dollar(world, tmp_path, held, left):
    """L3 (the review of this branch). EMA filed claim 1's $100 under the payer's next check, 60 cents short: rounding, on no list.
    $1.50 short, the $1.50 is listed (until the owner's decision of 22 Dec 2026 it was counted and never listed)."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", claims=[_cl(1, 100), _cl(3, 40)])
    tk2 = remit(store, trace=F.check_no(2), paid_on="2026-03-21", claims=[_cl(2, 80)])
    load(store, lg, tmp_path, [charge(F.link_no(1)), charge(F.link_no(2), patient=1), charge(F.link_no(3), patient=2),
                               pay(F.link_no(3), F.check_no(1), 40, patient=2), pay(F.link_no(2), F.check_no(2), 80, patient=1),
                               pay(F.link_no(1), F.check_no(2), held), later()],
         pairs(1) + pairs(2, patient=1) + pairs(3, patient=2))
    run(store)
    assert got(store, tk) == ([("post_payment", left)] if left else []) and said(store, tk2) == [], (said(store, tk), said(store, tk2))
    s = summary(store)
    assert (s["short_n"], s["short_cents"], s["offset_n"]) == ((1, left, 1) if left else (0, 0, 1)), s


# ------------------------ what EMA holds under the number on no claim it can be read on is an unreadable claim's money first
def _explained_beside_unread(store, how, *, split=False):
    """A check that paid claim 1 $110 and claim 2 $50. $20 of claim 1's is money nobody posts: with `how` "kept_back" the payer
    added it to the line and kept it back on the same remittance (a PLB WO), with "taken_back" it took it back a week later
    on a check so large that EMA's silence on it is inside its rounding. With `split`, claim 2 came on a second 835 of the
    check. Returns the keys of the two claims' remittances."""
    one = {"pcn": F.claim_id(1), "lines": [ln("99213", 150, 110, [("CO", "45", 60), ("CO", "45", -20)])]} if how == "kept_back" else \
        {"pcn": F.claim_id(1), "lines": [ln("99213", 150, 110, [("CO", "45", 40)])]}
    kept = dict(plb=[("WO", "RECOVERY 0001", 20)]) if how == "kept_back" else {}
    if split:
        a = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[one], **kept)
        b = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(2, 50)])
    else:
        a = b = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[one, _cl(2, 50)], **kept)
    if how == "taken_back":
        remit(store, trace=F.check_no(6), paid_on="2026-03-27", claims=[
            {"pcn": F.claim_id(1), "status": "22", "lines": [ln("99213", -150, -110, [("CO", "45", -40)])]},
            {"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90, [("CO", "45", 60)])]},
            {"pcn": F.claim_id(3), "last": F.x12_name(2)[0], "first": F.x12_name(2)[1],
             "lines": [ln("15275", 9000, 8000, [("CO", "45", 1000)])]}])
    return a, b


@pytest.mark.parametrize("split", [False, True], ids=["one_835", "two_835s"])
@pytest.mark.parametrize("how", ["kept_back", "taken_back"])
@pytest.mark.parametrize("on_2,left", [(50, 0), (30, 20), (0, 50)], ids=["posted_in_full", "posted_in_part", "never_posted"])
def test_money_another_claim_explains_is_never_to_post_on_a_claim_nobody_can_read(world, tmp_path, how, on_2, left, split):
    """The check is short in EMA by the $20 nobody posts and by what EMA lacks of claim 2's $50. Claim 2's link with its EMA
    claim is in conflict, so nothing shows EMA's side of it, and all of its $50 read as missing, up to what the check is
    short by: $20 to post on a claim EMA had posted in full. (Found when the owner's decision of 22 Dec 2026 took away the
    $25 floor that hid it; a real check did carry money this way.) What EMA holds under the number on no claim it can be
    read on is claim 2's money first: only what EMA lacks of it is listed."""
    store, lg = world
    a, b = _explained_beside_unread(store, how, split=split)
    rows = [charge(F.link_no(n), patient=n - 1) for n in (1, 2)] + [charge(F.link_no(3), cpt="15275", amount=9000, patient=2), later()]
    rows += [pay(F.link_no(1), SPLIT, 90)] + ([pay(F.link_no(2), SPLIT, on_2, patient=1)] if on_2 else [])
    if how == "taken_back":
        rows += [pay(F.link_no(3), F.check_no(6), 8000, cpt="15275", patient=2, posted=D(2026, 4, 1))]
    load(store, lg, tmp_path, rows, [r for n in (1, 2, 3) for r in pairs(n, patient=n - 1)])
    _unread(store, 2)
    run(store)
    assert got(store, b) == ([("post_payment", left * 100)] if left else []), (said(store, a), said(store, b))
    if split:
        assert got(store, a) == [], said(store, a)


@pytest.mark.parametrize("dollars", [20, 40], ids=["under_the_old_floor", "over_it"])
def test_a_payers_own_recovery_on_a_claim_nobody_can_read_is_never_to_post(world, tmp_path, dollars):
    """The payer added `dollars` to claim 1's line and kept the same back on the same remittance (P4): EMA's posting of the
    deposit is the whole payment. With claim 1's link in conflict, the $25 floor alone kept $20 off the list, and $40 was
    listed as money to post."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-20", plb=[("WO", "RECOVERY 0001", dollars)],
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 90 + dollars, [("CO", "45", 60), ("CO", "45", -dollars)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 90), later()], pairs(1))
    _unread(store, 1)
    run(store)
    assert got(store, tk) == [], said(store, tk)


# ----------------------------------------------- a payment the payer took back before it paid again was not paid twice (K8)
def _visit_biopsy(visit, biopsy, status="1"):
    """Claim 1 with a visit and a biopsy of $150 each, paid `visit` and `biopsy` dollars (a biopsy at $0 is denied); with
    status 22, the reversal of that answer."""
    sign = -1 if status == "22" else 1
    lines = [ln(code, sign * 150, sign * paid, [("CO", "45", sign * (150 - paid))] if paid else [("CO", "97", sign * 150)])
             for code, paid in (("99213", visit), ("11102", biopsy))]
    return {"pcn": F.claim_id(1), "status": status, "lines": lines}


@pytest.mark.parametrize("beside", [0, 120], ids=["alone", "beside_another_claim"])
def test_a_claim_reversed_and_paid_corrected_on_one_remittance_is_never_read_as_paid_twice(world, tmp_path, beside):
    """The payer paid the visit $90 and denied the biopsy. Later, on one remittance, it reversed the claim and paid it again
    corrected: the visit's $90 and the biopsy's $80. EMA posted the first payment and nothing of the second. The visit's $90
    stood on both answers and EMA held it, so the $80 read "Overpaid $80.00 ... the payer paid the same lines twice", an item
    to wait on or refund, and a won appeal's money was never listed to post. The payer took the first $90 back before it
    paid $90 again, so it paid the visit once, and the $80 is money to post."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_visit_biopsy(90, 0)])
    also = [_cl(2, beside)] if beside else []
    tk = remit(store, trace=F.check_no(2), paid_on="2026-03-28", claims=[_visit_biopsy(90, 0, "22"), _visit_biopsy(90, 80), *also])
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), charge(F.link_no(2), patient=1), later(),
            pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3))]
    rows += [pay(F.link_no(2), F.check_no(2), beside, patient=1, posted=D(2026, 3, 31))] if beside else []
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store)
    assert got(store, tk) == [("post_payment", 8000)], said(store, tk)
    s = summary(store)
    assert (s["twice_n"], s["overpaid_n"]) == (0, 0), s
    assert said(store, tk)[0][2] == "work_now" and "Overpaid" not in said(store, tk)[0][0], said(store, tk)
    d = _drawer(store, listed(store, tk)[0], "2026-05-03")
    assert d["expected"] == 8000 and "twice" not in d["text"], d["text"]


@pytest.mark.parametrize("takeback,want", [("under_its_check", [("post_payment", 9000)]), ("not_posted", [])])
def test_a_payment_taken_back_and_paid_again_is_money_to_post_only_when_ema_holds_the_takeback(world, tmp_path, takeback, want):
    """The payer paid a visit $90, took it back on a second remittance and paid it again on a third. EMA posted the first
    payment and the takeback: it holds $0 of the $90 the payer left there, and the third payment is to post (it read "paid
    the same lines twice"). With the takeback not posted either, EMA still holds the first $90: nothing is to post, and
    nothing was paid twice, so there is no refund to think about."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(2), paid_on="2026-03-10", claims=[_cl(1, -90, "22")])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    rows = [charge(F.link_no(1)), later(), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3))]
    if takeback == "under_its_check":
        rows.append(pay(F.link_no(1), F.check_no(2), -90, posted=D(2026, 3, 12)))
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert got(store, tk) == want, said(store, tk)
    s = summary(store)
    assert (s["twice_n"], s["overpaid_n"]) == (0, 0), s


@pytest.mark.parametrize("ema,lacks", [({"": -90}, 90), ({"PAPER1": -90}, 90), ({}, 0), ({"2": -40}, 40)],
                         ids=["no_number", "a_paper_number", "not_posted", "posted_in_part"])
def test_what_ema_still_holds_of_a_payment_the_payer_took_back_is_read_net_of_the_takeback(world, tmp_path, ema, lacks):
    """The claim by claim reading alone, which the weekly self-audit shares: what the third payment ($90) lacks is what EMA
    took back of the first one, whatever number the takeback stands under, and in part when EMA took back only a part."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(2), paid_on="2026-03-10", claims=[_cl(1, -90, "22")])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    rows = [charge(F.link_no(1)), later(), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3))]
    rows += [pay(F.link_no(1), F.check_no(2) if n == "2" else n, d, posted=D(2026, 3, 12)) for n, d in ema.items()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    j = ec._claims_unposted(store.conn, [{"tk": tk, "paid_on": "2026-03-20"}])[tk]
    assert (j["missing"], j["copy"], j["twice"], j["overpaid"]) == (lacks * 100, (90 - lacks) * 100, 0, 0), j


@pytest.mark.parametrize("case,want", [("corrected_twice", {3: 4000}), ("a_later_takeback_posted", {2: 8000, 4: 17000})])
def test_a_claim_the_payer_answered_many_times_lists_what_ema_lacks_to_the_dollar(world, tmp_path, case, want):
    """The payer answered one claim three or four times, and what EMA holds is read on whole remittances. "corrected_twice":
    EMA posted the first two answers ($130, then the same again: a day its report nets to $0) and not the third, which adds
    $40. "a_later_takeback_posted": EMA never posted the correction ($80 more), posted the takeback of all $170 after it, and
    never posted the last answer. It took the first $90 back with that takeback, so all $170 of the last one is to post."""
    store, lg = world
    first, more, undo = _visit_biopsy(90, 40), _visit_biopsy(90, 80), _visit_biopsy(90, 80, "22")
    took = [(F.check_no(1), "99213", 90)]
    if case == "corrected_twice":
        sent = [[first], [_visit_biopsy(90, 40, "22"), first], [_visit_biopsy(90, 40, "22"), more]]
        took += [(F.check_no(1), "11102", 40)] + [(F.check_no(2), c, sign * d) for c, d in (("99213", 90), ("11102", 40)) for sign in (-1, 1)]
    else:
        sent = [[_visit_biopsy(90, 0)], [_visit_biopsy(90, 0, "22"), more], [undo], [more]]
        took += [(F.check_no(3), "99213", -90), (F.check_no(3), "11102", -80)]
    days = [D(2026, 3, 4) + dt.timedelta(days=9 * i) for i in range(len(sent))]
    tks = [remit(store, trace=F.check_no(i + 1), paid_on=days[i].isoformat(), claims=cl) for i, cl in enumerate(sent)]
    on = {F.check_no(i + 1): d + dt.timedelta(days=2) for i, d in enumerate(days)}
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), later()]
    load(store, lg, tmp_path, rows + [pay(F.link_no(1), n, d, cpt=c, posted=on[n]) for n, c, d in took], pairs(1))
    run(store)
    lists = {i + 1: sum(c for _r, c in got(store, tk)) for i, tk in enumerate(tks) if got(store, tk)}
    assert lists == want and summary(store)["overpaid_n"] == 0, [said(store, tk) for tk in tks]


def test_two_payments_of_one_line_with_one_taken_back_are_still_paid_twice(world, tmp_path):
    """Guard: the payer paid the visit $90 twice, took one back and paid it again. It left $180 there, and EMA holds $90
    net: the third payment is still a line paid twice, whichever of the first two the takeback undid."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(4), paid_on="2026-03-05", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(2), paid_on="2026-03-10", claims=[_cl(1, -90, "22")])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    rows = [charge(F.link_no(1)), later(), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)),
            pay(F.link_no(1), F.check_no(4), 90, posted=D(2026, 3, 7)), pay(F.link_no(1), F.check_no(2), -90, posted=D(2026, 3, 12))]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert got(store, tk) == [(ASKS, 9000)], said(store, tk)


@pytest.mark.parametrize("case", ["reversed_before_both", "another_line_taken_back"])
def test_a_payment_made_twice_beside_a_takeback_of_other_money_is_still_an_overpayment(world, tmp_path, case):
    """Guard: a visit the payer paid $90 on two remittances, EMA holding one, is still paid twice when the claim's takeback
    was of other money: of an earlier payment, before both of them, or of the claim's biopsy alone."""
    store, lg = world
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), later()]
    if case == "reversed_before_both":
        remit(store, trace=F.check_no(4), paid_on="2026-02-01", claims=[_cl(1, 90)])
        remit(store, trace=F.check_no(5), paid_on="2026-02-10", claims=[_cl(1, -90, "22")])
        rows += [pay(F.link_no(1), F.check_no(4), 90, posted=D(2026, 2, 3)), pay(F.link_no(1), F.check_no(5), -90, posted=D(2026, 2, 12))]
        remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    else:
        remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_visit_biopsy(90, 40)])
        remit(store, trace=F.check_no(5), paid_on="2026-03-10", claims=[_cl(1, -40, "22", "11102")])
        rows += [pay(F.link_no(1), F.check_no(1), 40, cpt="11102", posted=D(2026, 3, 3)),
                 pay(F.link_no(1), F.check_no(5), -40, cpt="11102", posted=D(2026, 3, 12))]
    rows.append(pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)))
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    assert got(store, tk) == [(ASKS, 9000)], said(store, tk)
    s = summary(store)
    assert (s["twice_n"], s["twice_cents"], s["overpaid_n"]) == (1, 9000, 1), s


@pytest.mark.parametrize("took,ema_took,want", [(90, 0, {}), (90, 90, {"missing": 9000}), (40, 0, {"overpaid": 5000}), (90, 40, {"missing": 4000})],
                         ids=["all_of_it", "ema_posted_the_takeback", "a_part_of_it", "ema_posted_a_part_of_the_takeback"])
@pytest.mark.parametrize("before", [False, True], ids=["since_the_second", "between_the_two"])
def test_a_payment_whose_twin_the_payer_recouped_was_never_paid_twice(world, tmp_path, took, ema_took, want, before):
    """The payer paid the visit $90 twice, EMA holding the first, and recouped one of the two on another check (PLB WO naming the
    claim). The second was called an overpayment to refund, after the payer had already taken it back: the practice would have
    paid it back twice. What the payer did not take is still paid twice, and what EMA took back of the first is to post."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    on = "2026-03-10" if before else "2026-03-28"
    remit(store, trace=F.check_no(4), paid_on=on, claims=[_cl(2, 120)], plb=[("WO", F.claim_id(1), took)])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later(), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)),
            pay(F.link_no(2), F.check_no(4), 120, patient=1, posted=D(2026, 3, 30))]
    if ema_took:
        rows.append(pay(F.link_no(1), F.check_no(4), -ema_took, posted=D(2026, 3, 30)))
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    lists = [("overpaid" if r == ASKS else "missing", c) for r, c in got(store, tk)]
    assert lists == list(want.items()), said(store, tk)
    j = ec._claims_unposted(store.conn, [{"tk": tk, "paid_on": "2026-03-20"}])[tk]       # the weekly self-audit's own reading
    assert (j["missing"], j["overpaid"]) == (want.get("missing", 0), want.get("overpaid", 0)), j
    assert j["kept"] + j["taken_back"] == 9000 and j["taken_back"] == took * 100 - want.get("missing", 0), j


def test_a_difference_the_payer_paid_and_took_back_again_is_no_refund(world, tmp_path):
    """The payer paid a claim's two services $90 and $80, answered it again for less, then once more in full with only the
    difference, $30, in the money (its lines say $90 and $80, the claim what was paid before). Later it recouped $30 naming the
    claim. EMA holds the first payment: nothing is to post, and nothing is owed back."""
    store, lg = world
    full = _visit_biopsy(90, 80)
    remit(store, trace=F.check_no(1), paid_on="2026-01-05", claims=[full])
    remit(store, trace=F.check_no(2), paid_on="2026-02-20", claims=[dict(_visit_biopsy(75, 65), paid=0, claim_adj=[("CO", "B13", 140)])])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-10", claims=[dict(full, paid=30, claim_adj=[("CO", "B13", 140)])])
    remit(store, trace=F.check_no(4), paid_on="2026-03-28", claims=[_cl(2, 120)], plb=[("WO", F.claim_id(1), 30)])
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), charge(F.link_no(2), patient=1), later(),
            pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 1, 7)), pay(F.link_no(1), F.check_no(1), 80, cpt="11102", posted=D(2026, 1, 7)),
            pay(F.link_no(2), F.check_no(4), 120, patient=1, posted=D(2026, 3, 30))]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    assert got(store, tk) == [], said(store, tk)
    assert summary(store)["overpaid_n"] == 0, summary(store)


def test_what_the_payer_recouped_of_one_service_hides_nothing_of_another(world, tmp_path):
    """The payer paid a visit $90 and a biopsy $80 on one remittance and the visit's $90 on an earlier one, then recouped $40
    naming the claim. EMA holds the first payment alone: $50 of the visit is paid twice, and all of the biopsy's $80 is to post."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_visit_biopsy(90, 80)])
    remit(store, trace=F.check_no(4), paid_on="2026-03-28", claims=[_cl(2, 120)], plb=[("WO", F.claim_id(1), 40)])
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), charge(F.link_no(2), patient=1), later(),
            pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)), pay(F.link_no(2), F.check_no(4), 120, patient=1, posted=D(2026, 3, 30))]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    j = ec._claims_unposted(store.conn, [{"tk": tk, "paid_on": "2026-03-20"}])[tk]
    assert (j["missing"], j["overpaid"], j["taken_back"]) == (8000, 5000, 4000), j


def test_an_older_takeback_in_ema_is_not_the_one_of_the_payment_recouped_since(world, tmp_path):
    """Before the two payments of $90 the payer had paid the visit once and reversed it, both posted in EMA. The recoupment
    since took one of the two back, and EMA has not posted it: nothing is to post and nothing is owed. The older takeback in
    EMA is the older payment's, never this one's."""
    store, lg = world
    remit(store, trace=F.check_no(6), paid_on="2026-01-05", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(5), paid_on="2026-01-20", claims=[_cl(1, -90, "22")])
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(4), paid_on="2026-03-28", claims=[_cl(2, 120)], plb=[("WO", F.claim_id(1), 90)])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later(), pay(F.link_no(1), F.check_no(6), 90, posted=D(2026, 1, 7)),
            pay(F.link_no(1), F.check_no(5), -90, posted=D(2026, 1, 22)), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)),
            pay(F.link_no(2), F.check_no(4), 120, patient=1, posted=D(2026, 3, 30))]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    assert got(store, tk) == [] and summary(store)["overpaid_n"] == 0, said(store, tk)


def test_an_older_takeback_a_person_posted_late_is_not_the_one_of_the_payment_recouped_since(world, tmp_path):
    """The same, the older takeback posted in EMA only after the next payment had come (a person posts a takeback late): it is
    still the older payment's. It was read as the recoupment's own posting, and $90 the payer had already taken back was
    asked to be posted."""
    store, lg = world
    remit(store, trace=F.check_no(6), paid_on="2026-01-05", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(5), paid_on="2026-02-20", claims=[_cl(1, -90, "22")])
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(4), paid_on="2026-03-28", claims=[_cl(2, 120)], plb=[("WO", F.claim_id(1), 90)])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later(), pay(F.link_no(1), F.check_no(6), 90, posted=D(2026, 1, 7)),
            pay(F.link_no(1), F.check_no(5), -90, posted=D(2026, 3, 4)), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)),
            pay(F.link_no(2), F.check_no(4), 120, patient=1, posted=D(2026, 3, 30))]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    assert got(store, tk) == [] and summary(store)["overpaid_n"] == 0, said(store, tk)


@pytest.mark.parametrize("with_it", [False, True], ids=["on_another_remittance", "beside_the_recoupment"])
def test_the_takeback_of_another_service_is_not_the_one_of_the_payment_recouped_since(world, tmp_path, with_it):
    """The payer paid a visit $90 and a biopsy $80 and took the biopsy back, which EMA posted. It recouped the visit's $90 naming
    the claim (on the remittance that took the biopsy back, or later), which EMA has not posted, and paid the visit again. The
    payer left $90 and EMA holds $90: nothing is to post."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_visit_biopsy(90, 80)])
    back, took = _cl(1, -80, "22", code="11102"), [("WO", F.claim_id(1), 90)]
    remit(store, trace=F.check_no(5), paid_on="2026-03-10", claims=[_cl(2, 200), back], plb=took if with_it else ())
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    if not with_it:
        remit(store, trace=F.check_no(4), paid_on="2026-03-28", claims=[_cl(2, 120)], plb=took)
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), charge(F.link_no(2), patient=1), later(),
            pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)), pay(F.link_no(1), F.check_no(1), 80, cpt="11102", posted=D(2026, 3, 3)),
            pay(F.link_no(1), F.check_no(5), -80, cpt="11102", posted=D(2026, 3, 12)), pay(F.link_no(2), F.check_no(5), 200, patient=1, posted=D(2026, 3, 12))]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    assert got(store, tk) == [], said(store, tk)
    j = ec._claims_unposted(store.conn, [{"tk": tk, "paid_on": "2026-03-20"}])[tk]
    assert (j["missing"], j["overpaid"], j["taken_back"]) == (0, 0, 9000), j


def test_a_recoupments_posting_is_its_own_where_its_remittance_also_reversed_a_refusal_of_the_visit(world, tmp_path):
    """The payer paid the visit $90 and refused a copy of it as a duplicate. On one remittance it then took that refusal back ($0)
    and recouped the $90, which EMA posted there; later it paid the visit again. EMA holds nothing of the $90 the payer left: it is
    to post. (The remittance reversed the same visit too, so the posting read as the reversal's, and the $90 was on no list.)"""
    store, lg = world
    refused, undone = ({"pcn": F.claim_id(1), "status": st, "lines": [ln("99213", c, 0, [("CO", "18", c)])]} for st, c in (("1", 150), ("22", -150)))
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(2), paid_on="2026-03-05", claims=[refused])
    remit(store, trace=F.check_no(4), paid_on="2026-03-10", claims=[_cl(2, 120), undone], plb=[("WO", F.claim_id(1), 90)])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later(), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)),
            pay(F.link_no(1), F.check_no(4), -90, posted=D(2026, 3, 12)), pay(F.link_no(2), F.check_no(4), 120, patient=1, posted=D(2026, 3, 12))]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    j = ec._claims_unposted(store.conn, [{"tk": tk, "paid_on": "2026-03-20"}])[tk]
    assert (j["missing"], j["overpaid"], j["taken_back"]) == (9000, 0, 0), j
    assert got(store, tk) == [("post_payment", 9000)], said(store, tk)


@pytest.mark.parametrize("hand", [D(2026, 3, 30), D(2026, 3, 22)], ids=["after the recoupment", "before it"])
def test_a_takeback_a_person_posted_by_hand_leaves_the_money_to_post_whatever_its_day(world, tmp_path, hand):
    """EMA took the visit's $90 back under a number no 835 carries: EMA holds nothing of the $90 the payer left, so it is to post, on
    whatever day the person posted it (one posted before the recoupment's own day hid the $90)."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-20", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(4), paid_on="2026-03-28", claims=[_cl(2, 120)], plb=[("WO", F.claim_id(1), 90)])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later(), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)),
            pay(F.link_no(1), "HAND-1", -90, posted=hand), pay(F.link_no(2), F.check_no(4), 120, patient=1, posted=D(2026, 3, 30))]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    j = ec._claims_unposted(store.conn, [{"tk": tk, "paid_on": "2026-03-20"}])[tk]
    assert (j["missing"], j["taken_back"]) == (9000, 0) and got(store, tk) == [("post_payment", 9000)], j


@pytest.mark.parametrize("held", [False, True], ids=["ema lacks both", "ema holds the last"])
def test_one_recoupment_explains_one_of_two_payments_made_again(world, tmp_path, held):
    """The payer paid the visit $90 three times and recouped it once: $180 stands. EMA holds the first alone: one $90 is paid
    twice and is listed once (each of the other two took the recoupment as its own, so it was on no list). Where EMA holds the
    last one too, it holds all the payer left, and nothing is to send back or to post."""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-01", claims=[_cl(1, 90)])
    second = remit(store, trace=F.check_no(3), paid_on="2026-03-10", claims=[_cl(1, 90)])
    third = remit(store, trace=F.check_no(5), paid_on="2026-03-20", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(4), paid_on="2026-03-28", claims=[_cl(2, 120)], plb=[("WO", F.claim_id(1), 90)])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), later(), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3)),
            pay(F.link_no(2), F.check_no(4), 120, patient=1, posted=D(2026, 3, 30))]
    if held:
        rows.append(pay(F.link_no(1), F.check_no(5), 90, posted=D(2026, 3, 22)))
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    lists = [("overpaid" if r == ASKS else "missing", c) for tk in (second, third) for r, c in got(store, tk)]
    assert lists == ([] if held else [("overpaid", 9000)]), (said(store, second), said(store, third))


# A payment made again whose twin the payer recouped: what is to post is what the payer left on the line and EMA does not hold, as sums
# (ema_checks._held_since), however the payer recovered the money and however EMA's takeback was posted (the readers of 23 Dec 2026: a
# takeback was told by its day and its number, and money to post left the list without a word). {case: (remittances: (check, day, what each
# paid on the claim's codes, what its PLB took of the claim), EMA's postings on the claim: (check or a number no 835 carries, dollars, code, the
# payer where it is another), what is listed of which)}
V, B = "99213", "11102"
ONE, TWO = (1, "2026-03-01", {V: 90}, ()), (3, "2026-03-20", {V: 90}, ())
MADE_AGAIN = {
    "recovered over two checks": ([ONE, TWO, (4, "2026-03-28", {}, [("WO", 50)]), (6, "2026-04-05", {}, [("WO", 40)])],
                                  [(1, 90, V), (4, -50, V), (6, -40, V)], {3: [("post_payment", 9000)]}),
    "recovered in part over two checks": ([ONE, TWO, (4, "2026-03-28", {}, [("WO", 50)]), (6, "2026-04-05", {}, [("WO", 30)])],
                                          [(1, 90, V), (4, -50, V), (6, -30, V)], {3: [("post_payment", 8000)]}),
    "carried to a later check, posted where it was announced": (
        [ONE, TWO, (4, "2026-03-28", {}, [("WO", 90), ("FB", -90)]), (6, "2026-04-05", {}, [("FB", 90)])], [(1, 90, V), (4, -90, V)], {3: [("post_payment", 9000)]}),
    "carried in part, each check posted at what it took": (
        [ONE, TWO, (4, "2026-03-28", {}, [("WO", 90), ("FB", -40)]), (6, "2026-04-05", {}, [("FB", 40)])],
        [(1, 90, V), (4, -50, V), (6, -40, V)], {3: [("post_payment", 9000)]}),
    "posted under another check of the payer": ([ONE, TWO, (8, "2026-03-24", {}, ()), (4, "2026-03-28", {}, [("WO", 90)])], [(1, 90, V), (8, -90, V)],
                                                {3: [("post_payment", 9000)]}),
    "posted under this payment's own check, alone": ([ONE, (3, "2026-03-20", {V: 90}, [("WO", 90)])], [(1, 90, V), (3, -90, V)], {3: [("post_payment", 9000)]}),
    "three payments, two recoupments, the second posted": (
        [ONE, (2, "2026-03-10", {V: 90}, ()), TWO, (4, "2026-03-28", {}, [("WO", 90)]), (6, "2026-04-05", {}, [("WO", 90)])], [(1, 90, V), (6, -90, V)],
        {3: [("post_payment", 9000)]}),
    "the same, ema holding the first two": (
        [ONE, (2, "2026-03-10", {V: 90}, ()), TWO, (4, "2026-03-28", {}, [("WO", 90)]), (6, "2026-04-05", {}, [("WO", 90)])],
        [(1, 90, V), (2, 90, V), (6, -90, V)], {1: [], 2: [], 3: []}),
    "another service's part of the recoupment posted": ([(1, "2026-03-01", {V: 90, B: 80}, ()), TWO, (4, "2026-03-28", {}, [("WO", 170)])],
                                                        [(1, 90, V), (1, 80, B), (4, -80, B)], {1: [], 3: []}),
    "each of the two recouped in part or in full, a part of it posted": (
        [ONE, TWO, (4, "2026-03-28", {}, [("WO", 90)]), (6, "2026-04-05", {}, [("WO", 40)])], [(1, 90, V), (4, -60, V)], {3: [("post_payment", 2000)]}),
    "a part of it posted by hand": ([ONE, TWO, (4, "2026-03-28", {}, [("WO", 90)])], [(1, 90, V), (4, -90, V), ("HAND-2", 50, V)], {3: [("post_payment", 4000)]}),
    "the recoupment posted on the claim's other line": ([(1, "2026-03-01", {V: 90, B: 80}, ()), TWO, (4, "2026-03-28", {}, [("WO", 90)])],
                                                        [(1, 90, V), (1, 80, B), (4, -90, B)], {1: [], 3: [("post_payment", 9000)]}),
    "the second insurer's share on the line": ([ONE, TWO, (4, "2026-03-28", {}, [("WO", 90)]), (12, "2026-04-02", {V: 20}, (), "TESTCARE HEALTH")],
                                               [(1, 90, V), (4, -90, V), (12, 20, V, "commercial")], {3: [("post_payment", 9000)]}),
    "the last of three posted in part": ([ONE, (2, "2026-03-10", {V: 90}, ()), TWO, (4, "2026-03-28", {}, [("WO", 90)])], [(1, 90, V), (3, 50, V)],
                                         {2: [(ASKS, 4000)], 3: []}),
    "the last of three withheld on its own check": ([ONE, (2, "2026-03-10", {V: 90}, ()), (3, "2026-03-20", {V: 90}, [("J1", 90)]),
                                                     (4, "2026-03-28", {}, [("WO", 90)])], [(1, 90, V)], {2: [], 3: []}),
    "the last of three reversed by the payer, one more recouped": (
        [ONE, (2, "2026-03-10", {V: 90}, ()), TWO, (5, "2026-03-25", {V: -90}, ()), (4, "2026-03-28", {}, [("WO", 90)])], [(1, 90, V)], {2: []}),
    "the same, the recoupment posted": (
        [ONE, (2, "2026-03-10", {V: 90}, ()), TWO, (5, "2026-03-25", {V: -90}, ()), (4, "2026-03-28", {}, [("WO", 90)])], [(1, 90, V), (4, -90, V)],
        {2: [], 3: [("post_payment", 9000)]}),
    "the last of three reversed by the payer, a part of another recouped and posted": (
        [ONE, (2, "2026-03-10", {V: 90}, ()), TWO, (5, "2026-03-25", {V: -90}, ()), (4, "2026-03-28", {}, [("WO", 40)])], [(1, 90, V), (4, -40, V)],
        {2: [(ASKS, 5000)], 3: [("post_payment", 9000)]}),
    "the first of three reversed by the payer, the recoupment posted": (
        [ONE, (5, "2026-03-05", {V: -90}, ()), (2, "2026-03-10", {V: 90}, ()), TWO, (4, "2026-03-28", {}, [("WO", 90)])],
        [(1, 90, V), (5, -90, V), (2, 90, V), (4, -90, V)], {1: [], 2: [], 3: [("post_payment", 9000)]}),
    "the same, the recoupment not posted": (
        [ONE, (5, "2026-03-05", {V: -90}, ()), (2, "2026-03-10", {V: 90}, ()), TWO, (4, "2026-03-28", {}, [("WO", 90)])],
        [(1, 90, V), (5, -90, V), (2, 90, V)], {1: [], 2: [], 3: []}),
    "the same, the first and its reversal left out": (
        [ONE, (5, "2026-03-05", {V: -90}, ()), (2, "2026-03-10", {V: 90}, ()), TWO, (4, "2026-03-28", {}, [("WO", 90)])],
        [(2, 90, V), (4, -90, V)], {1: [("post_payment", 9000)], 2: [], 3: []}),
}


@pytest.mark.parametrize("case", MADE_AGAIN)
def test_what_the_payer_left_of_a_payment_made_again_is_listed_as_far_as_ema_lacks_it(world, tmp_path, case):
    store, lg = world
    sends, books, want = MADE_AGAIN[case]
    tks, days, rows = {}, {}, [charge(F.link_no(1))] + [charge(F.link_no(1), cpt=B)] * any(B in x[2] for x in sends) + [later()]
    for n, day, paid, plb, *second in sends:
        days[n] = on = D.fromisoformat(day)
        claim = {"pcn": F.claim_id(1), "status": "22" if min(paid.values(), default=0) < 0 else "2" if second else "1",
                 "lines": [ln(c, 150 if d > 0 else -150, d, [("CO", "45", 150 - d if d > 0 else -150 - d)]) for c, d in paid.items()]}
        if not paid:        # a recoupment's check pays another patient's visit, of a day and a code of its own
            last, first = F.x12_name(2)
            claim = {"pcn": F.claim_id(9), "last": last, "first": first, "lines": [ln("99212", 90, 50, [("CO", "45", 40)], svc=day)]}
            rows += [charge(F.link_no(9), "99212", 90, patient=2, svc=on), pay(F.link_no(9), F.check_no(n), 50, "99212", patient=2, svc=on, posted=on)]
        tks[n] = remit(store, trace=F.check_no(n), paid_on=day, claims=[claim], plb=[(why, F.claim_id(1), d) for why, d in plb],
                       payer=(second or ["BLUE CROSS TEST"])[0])
    rows += [pay(F.link_no(1), F.check_no(n) if isinstance(n, int) else n, d, cpt=c, posted=days.get(n, D(2026, 4, 2)), payer=F.PAYERS[(by or ["bcbs"])[0]])
             for n, d, c, *by in books]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    # (EMA's claim is known to be the bill's: where it is not, any payment reads as not posted)
    assert store.conn.execute("SELECT conflict FROM ema_link_map WHERE link = ?", (F.link_no(1),)).fetchone()[0] == 0
    assert {n: got(store, tks[n]) for n in want} == want, {n: said(store, t) for n, t in tks.items()}
    judged = ec._claims_unposted(store.conn, [{"tk": tks[n], "paid_on": str(days[n])} for n in want])       # the weekly self-audit's own reading
    both = {n: [sum(c for r, c in on if (r == "post_payment") is post) for post in (True, False)] for n, on in want.items()}
    if case == "recovered in part over two checks":
        both[3][1] = 1000       # EMA holds $10 the payer paid twice, beside the $80 to post: one item, of what is to do first
    assert {n: [judged[tks[n]]["missing"], judged[tks[n]]["overpaid"]] for n in want} == both, judged


@pytest.mark.parametrize("which", ["the first", "the last"])
def test_a_remittance_short_on_another_claim_still_holds_the_visit_it_posted(world, tmp_path, which):
    """The payer paid the visit $90 again, EMA holding it already, and the remittance of the payment EMA holds also paid another patient $70 EMA
    never posted. That remittance is judged itself, and what EMA holds of it was not seen: the visit's second payment was asked to be posted
    too. With a third payment and one recoupment, EMA holding the first and the last, it holds all the payer left of the visit."""
    store, lg = world
    both = [_cl(1, 90), _cl(2, 70)]
    sends = [(1, "2026-03-01", both), (3, "2026-03-20", [_cl(1, 90)])] if which == "the first" else \
        [(1, "2026-03-01", [_cl(1, 90)]), (2, "2026-03-10", [_cl(1, 90)]), (3, "2026-03-20", both)]
    tks = {n: remit(store, trace=F.check_no(n), paid_on=day, claims=claims) for n, day, claims in sends}
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), charge(F.link_no(3), patient=2), later(), pay(F.link_no(1), F.check_no(1), 90, posted=D(2026, 3, 3))]
    if which == "the last":
        remit(store, trace=F.check_no(4), paid_on="2026-03-28", claims=[_cl(3, 120)], plb=[("WO", F.claim_id(1), 90)])
        rows += [pay(F.link_no(1), F.check_no(3), 90, posted=D(2026, 3, 22)), pay(F.link_no(3), F.check_no(4), 120, patient=2, posted=D(2026, 3, 30))]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1) + pairs(3, patient=2))
    run(store)
    want = {1: [("post_payment", 7000)], 3: [(ASKS, 9000)]} if which == "the first" else {2: [], 3: [("post_payment", 7000)]}
    assert {n: got(store, tks[n]) for n in want} == want, {n: said(store, t) for n, t in tks.items()}


# ------------------------- a posting under a number no 835 carries, on a line only another payment of the claim paid (K8)
@pytest.mark.parametrize("first", ["no_trace", "traced"])
@pytest.mark.parametrize("ema,want", [({"99213": 90}, 8000), ({"99213": 90, "11102": 80}, 0), ({"99213": 170}, 0), ({}, 8000)],
                         ids=["the_first_alone", "both", "both_on_one_line", "neither"])
def test_what_ema_posted_under_a_deposits_number_holds_the_payment_that_paid_the_line(world, tmp_path, first, ema, want):
    """The payer paid a visit's $90 on one remittance and the claim's biopsy, $80, on another. EMA posted the visit's money
    under the deposit's own number, a number no 835 carries. That posting stood for each payment of the claim, whatever line
    it was on, so the $80 EMA never posted read as posted under another number and was on no list. A line only the first
    payment paid now holds the first payment's money, up to what it paid there. Guard: all $170 posted, on both lines or on
    one, is both payments, and with nothing posted both are listed."""
    store, lg = world
    a = remit(store, trace="" if first == "no_trace" else F.check_no(1), paid_on="2026-03-20", claims=[_cl(1, 90)])
    b = remit(store, trace=F.check_no(2), paid_on="2026-03-24", claims=[_cl(1, 80, code="11102")])
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), later()]
    load(store, lg, tmp_path, rows + [pay(F.link_no(1), "DEP00001", d, cpt=c) for c, d in sorted(ema.items())], pairs(1))
    run(store)
    assert sum(c for _r, c in got(store, b)) == want, (said(store, a), said(store, b))
    assert sum(c for _r, c in got(store, a)) == (0 if ema else 9000), (said(store, a), said(store, b))


def test_a_posting_under_a_deposits_number_still_holds_a_payment_whose_own_line_ema_put_elsewhere(world, tmp_path):
    """Guard: the first payment is posted under its own number, so what EMA holds under the deposit's number is not its
    money. The second payment's $80 for the biopsy, which EMA put on the visit's line, is posted. Only the $60 it paid on
    another claim, which EMA holds nowhere, is listed."""
    store, lg = world
    a = remit(store, trace=F.check_no(1), paid_on="2026-03-20", claims=[_cl(1, 90)])
    b = remit(store, trace=F.check_no(2), paid_on="2026-03-24", claims=[_cl(1, 80, code="11102"), _cl(2, 60)])
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), charge(F.link_no(2), patient=1), later(),
            pay(F.link_no(1), F.check_no(1), 90), pay(F.link_no(1), "DEP00001", 80)]
    load(store, lg, tmp_path, rows, pairs(1) + pairs(2, patient=1))
    run(store)
    assert said(store, a) == [] and got(store, b) == [("post_payment", 6000)], (said(store, a), said(store, b))
    ev = json.loads(listed(store, b)[0]["evidence"])
    assert [(m["claim"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(2), 6000)], ev


def test_a_payment_the_payer_took_back_lends_its_posting_under_a_deposits_number_to_the_new_one(world, tmp_path):
    """Guard, the claim by claim reading alone: the payer paid the visit $90, took it back, and paid the biopsy $80 instead.
    EMA posted $85 of the first payment under the deposit's number and never posted the takeback, so it holds more than the
    payer left on the claim: the $80 is not missing. Only a payment that still stands keeps a posting on its own line for
    itself. (A posting of the exact $90 is set aside with the takeback: _unfiled_reversals.)"""
    store, lg = world
    remit(store, trace=F.check_no(1), paid_on="2026-03-20", claims=[_cl(1, 90)])
    remit(store, trace=F.check_no(2), paid_on="2026-03-24", claims=[_cl(1, -90, "22")])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-03-27", claims=[_cl(1, 80, code="11102")])
    rows = [charge(F.link_no(1)), charge(F.link_no(1), cpt="11102"), later(), pay(F.link_no(1), "DEP00001", 85)]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    j = ec._claims_unposted(store.conn, [{"tk": tk, "paid_on": "2026-03-27"}])[tk]
    assert (j["missing"], j["elsewhere"]) == (0, 8000), j


# ------------- one check on two 835s, one of which takes money back (the release review of 22 Dec 2026, G1)
OLDER = F.check_no(1)


def _two_parts(store, a, b, posted, *, older=(), plb=(), b_on="2026-03-20"):
    """One payer's check on two 835s under one number (SPLIT): `a` and `b` are their claims, [(claim, dollars)] with dollars
    below 0 for a takeback. `older`: [(claim, dollars)] the payer paid on an earlier check, which EMA posted. EMA holds
    `posted` ([(claim, dollars)]) under the split check's number. Returns both keys, EMA's rows and the A/R pairs."""
    if older:
        remit(store, trace=OLDER, paid_on="2026-03-05", claims=[_cl(n, d) for n, d in older])
    parts = [[_cl(n, d, "22" if d < 0 else "1") for n, d in part] for part in (a, b)]
    ta = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=parts[0])
    tb = remit(store, trace=SPLIT, paid_on=b_on, claims=parts[1], plb=plb)
    rows, ar = _ema(*sorted({n for n, _d in (*a, *b, *older)}))
    rows += [pay(F.link_no(n), OLDER, d, patient=n - 1, posted=D(2026, 3, 9)) for n, d in older]
    rows += [pay(F.link_no(n), SPLIT, d, patient=n - 1) for n, d in posted]
    return ta, tb, rows, ar


@pytest.mark.parametrize("a,b,older,posted,plb,want", [
    ([(1, 100)], [(2, -100)], [(2, 100)], [(2, -100)], (), 100),
    ([(1, 100)], [(2, -50)], [(2, 50)], [(2, -50)], (), 100),
    ([(1, 100)], [(2, -100)], [(2, 100)], [(2, -100)], [("FB", SPLIT, -100)], 100),
    ([(1, 100), (3, 60)], [(4, 40), (2, -90)], [(2, 90)], [(1, 100), (4, 40), (2, -90)], (), 60),
    ([(1, 100)], [(2, -50)], [(2, 50)], [], (), 100),
    ([(1, 100)], [(2, -100)], [(2, 100)], [], (), 100),
], ids=["as_large_as_the_payment", "smaller", "carried_forward", "beside_a_payment", "not_posted", "not_posted_as_large"])
def test_a_takeback_on_one_835_of_a_check_never_hides_what_ema_lacks_of_the_other(world, tmp_path, a, b, older, posted, plb, want):
    """G1. The payer sent one check on two 835s: the first pays claim 1 $100, the second takes back an older payment of
    claim 2, which EMA posted. EMA never posted claim 1's $100. EMA's posting of the takeback, exact, read as money posted
    too much and was set off against claim 1's: nothing was listed, though one check's claims on one 835 list it. Each 835
    of the check is now compared, signed, with what EMA holds of its own claims, and its takeback is never offered to the
    other one, posted or not (posting claim 1's payment is work either way). The step says to post it, not to move it."""
    store, lg = world
    ta, tb, rows, ar = _two_parts(store, a, b, posted, older=older, plb=plb)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, ta) == [("post_payment", want * 100)] and listed(store, tb) == [], (said(store, ta), said(store, tb))
    f = listed(store, ta)[0]
    ev = json.loads(f["evidence"])
    lacks = max(a, key=lambda c: c[0]) if len(a) > 1 else a[0]
    assert [(m["claim"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(lacks[0]), lacks[1] * 100)], ev
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == want * 100 and "move that" not in d["text"], d["text"]


@pytest.mark.parametrize("posted,want", [([], 3000), ([(1, -100)], 13000), ([(1, 130)], 0), ([(1, -100), (1, 130)], 0), ([(1, 30)], 0)],
                         ids=["neither", "the_takeback", "the_payment", "both", "both_as_one_sum"])
def test_a_claim_taken_back_on_one_835_of_a_check_and_paid_again_on_the_other(world, tmp_path, posted, want):
    """G1. The payer corrected claim 1 from $100 to $130, and the check came on two 835s: one pays $130 (and claim 3's $60,
    which EMA posted), the other takes the $100 back. With neither posted, EMA holds the older $100 and lacks $30; with the
    takeback alone posted it lacks the whole $130, of which only $30 was listed. The step names the takeback left to post
    beside the payment, never money to move."""
    store, lg = world
    ta, tb, rows, ar = _two_parts(store, [(1, 130), (3, 60)], [(1, -100)], [*posted, (3, 60)], older=[(1, 100)])
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert sum(c for _r, c in got(store, ta)) == want and listed(store, tb) == [], (said(store, ta), said(store, tb))
    if not want:
        return
    d = _drawer(store, listed(store, ta)[0], "2026-05-03")
    assert d["expected"] == want and "move that" not in d["text"], d["text"]
    assert ("took money back on another remittance of this check for the same claim" in d["text"]) == (want == 3000), d["text"]
    assert ("so $100.00 is off the amount listed here" in d["text"]) == (want == 3000), d["text"]
    if want == 3000:
        # the figures reconcile to the cent: $190 paid, $60 held, $100 taken back beside, $30 to post
        assert "$130.00 less" in d["text"] and "$30.00 short" in d["text"], d["text"]


def test_a_payment_and_a_takeback_of_one_claim_on_two_835s_of_a_check_never_posted_name_the_takeback(world, tmp_path):
    """G1, the same with nothing posted under the number: the first 835 pays claim 1 $100, the second takes back its older
    $50. EMA lacks $50 of the claim: the item is $50 of the $100, and its step says that the other $50 is the takeback on
    the check's other remittance, which EMA has not posted either."""
    store, lg = world
    ta, tb, rows, ar = _two_parts(store, [(1, 100)], [(1, -50)], [], older=[(1, 50)])
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, ta) == [("post_payment", 5000)] and listed(store, tb) == [], (said(store, ta), said(store, tb))
    d = _drawer(store, listed(store, ta)[0], "2026-05-03")
    assert "took money back on another remittance of this check for the same claim" in d["text"], d["text"]
    assert "so $50.00 is off the amount listed here" in d["text"], d["text"]
    assert "move that" not in d["text"] and d["expected"] == 5000, d["text"]


@pytest.mark.parametrize("posted,want", [([(1, 60), (4, -90), (2, 80)], 4000), ([(1, 100), (4, -90), (2, 80)], 5000),
                                         ([(1, 100), (3, 50), (4, -90), (2, 80)], 0)],
                         ids=["a_claim_short", "a_claim_never_posted", "all_posted"])
def test_an_835_of_a_check_that_pays_and_takes_back_is_judged_on_both(world, tmp_path, posted, want):
    """G1. The first 835 of the check pays claims 1 ($100) and 3 ($50) and takes back claim 4's older $90 (net $60); the
    second pays claim 2 $80. EMA posted the takeback and claim 2, but a claim of the first 835 short or not at all. What
    EMA held of the first 835 was read as its payments alone, without the takeback: $60 or more against a net of $60, so it
    read as posted in full. The same claims on one 835 list what the claim lacks."""
    store, lg = world
    a = [(1, 100), (3, 50), (4, -90)] if want != 4000 else [(1, 100), (4, -90)]
    ta, tb, rows, ar = _two_parts(store, a, [(2, 80)], posted, older=[(4, 90)])
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert sum(c for _r, c in got(store, ta)) == want and listed(store, tb) == [], (said(store, ta), said(store, tb))
    assert summary(store)["over_n"] == 0, summary(store)


def test_a_listed_payment_stays_when_the_check_s_takeback_835_arrives(world, tmp_path):
    """G1, over two days. EMA never posted claim 1's $100: it is listed. Then the check's second 835 arrives, a takeback of
    claim 2's older $100, and EMA posts it. The item left the list though nothing of claim 1 was posted. It stays, open or
    being worked."""
    store, lg = world
    remit(store, trace=OLDER, paid_on="2026-03-05", claims=[_cl(2, 100)])
    ta = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(1, 100)])
    rows, ar = _ema(1, 2)
    rows.append(pay(F.link_no(2), OLDER, 100, patient=1, posted=D(2026, 3, 9)))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    fid = listed(store, ta)[0]["finding_id"]
    remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(2, -100, "22")])
    rows += [pay(F.link_no(2), SPLIT, -100, patient=1, posted=D(2026, 5, 2)), later(posted=D(2026, 5, 3))]
    load(store, lg, tmp_path, rows)
    run(store, today="2026-05-04")
    assert [(f["finding_id"], f["shortfall_cents"]) for f in listed(store, ta)] == [(fid, 10000)], said(store, ta)


@pytest.mark.parametrize("posted,want", [([], 15000), ([(1, 100)], 5000), ([(2, -100)], 15000), ([(1, 100), (2, -100)], 5000),
                                         ([(3, 50), (2, -100)], 10000), ([(1, 100), (3, 50)], 0), ([(1, 100), (3, 50), (2, -100)], 0)],
                         ids=["none", "claim_1", "the_takeback", "claim_1_and_the_takeback", "claim_3_and_the_takeback",
                              "all_but_the_takeback", "all"])
def test_a_takeback_of_a_claim_no_ema_claim_is_linked_to_is_read_from_the_check_s_total(world, tmp_path, posted, want):
    """G1, where RemitWatch has no EMA claim on file for claim 3 (paid $50 on the first 835, beside claim 1's $100) nor for
    claim 2 (its older $100 taken back on the second): only the check's total in EMA shows what of them is posted. Money
    EMA lacks is listed, posted money is not."""
    store, lg = world
    ta, tb, rows, ar = _two_parts(store, [(1, 100), (3, 50)], [(2, -100)], posted, older=[(2, 100)])
    load(store, lg, tmp_path, rows, ar)
    for n in (2, 3):
        _unread(store, n)
    run(store)
    assert sum(c for _r, c in got(store, ta)) == want and listed(store, tb) == [], (said(store, ta), said(store, tb))


# ------------- what EMA holds too much under a check of two 835s sits on one of them (the same review, G2)
NEXT = F.check_no(2)


def _then_another(store, a, b, *, claim, cents=60, older=(), b_on="2026-03-20", pcn=None):
    """The split check of _two_parts, and a later check of the payer that pays `cents` dollars more on `claim` (its biopsy
    line, under the claim id of claim `pcn` when given). Returns the three keys, EMA's charges and the A/R pairs."""
    ta, tb, rows, ar = _two_parts(store, a, b, [], older=older, b_on=b_on)
    x = _cl(claim, cents, code="11102")
    if pcn:
        x["pcn"] = F.claim_id(pcn)
        rows.append(charge(F.link_no(pcn), cpt="11102", patient=claim - 1))
        ar += pairs(pcn, patient=claim - 1)
    else:
        rows.append(charge(F.link_no(claim), cpt="11102", patient=claim - 1))
    ts = remit(store, trace=NEXT, paid_on="2026-04-05", claims=[x])
    return ta, tb, ts, rows, ar


@pytest.mark.parametrize("b_on", ["2026-03-20", "2026-03-21"], ids=["same_day", "a_day_later"])
@pytest.mark.parametrize("claim,posted,want", [
    (2, (2, 60, "11102"), 0), (1, (1, 60, "11102"), 0), (1, (2, 80, "99213"), 6000), (2, (1, 100, "99213"), 6000)],
    ids=["its_own_on_the_second", "its_own_on_the_first", "the_second_twice", "the_first_twice"])
def test_what_ema_holds_too_much_under_a_split_check_is_read_where_it_sits(world, tmp_path, b_on, claim, posted, want):
    """G2. A check on two 835s pays claim 1 $100 and claim 2 $80, both posted, and a later check pays $60 more on one of the
    two claims. EMA holds more under the split check's number than the check paid. Where that is the later check's $60 on
    its own claim, the money is posted, under a wrong number: with the second 835 dated a day later it read as never posted.
    Where it is the other claim's payment posted twice, the later check's $60 is not posted: put on the first 835 whatever
    claim holds it, it hid the $60."""
    store, lg = world
    ta, tb, ts, rows, ar = _then_another(store, [(1, 100)], [(2, 80)], claim=claim, b_on=b_on)
    rows += [pay(F.link_no(1), SPLIT, 100), pay(F.link_no(2), SPLIT, 80, patient=1)]
    n, cents, code = posted
    rows.append(pay(F.link_no(n), SPLIT, cents, patient=n - 1, cpt=code, posted=D(2026, 4, 9)))
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, ts) == ([("post_payment", want)] if want else []), said(store, ts)
    assert listed(store, ta) == listed(store, tb) == [], (said(store, ta), said(store, tb))


@pytest.mark.parametrize("b_on", ["2026-03-20", "2026-03-22"], ids=["same_day", "two_days_later"])
def test_a_later_check_ema_posted_on_its_own_claim_under_a_split_check_s_number_is_posted(world, tmp_path, b_on):
    """G2. The same, the later check paying another claim of claim 2's patient, which neither 835 of the split check paid.
    EMA posted it under the split check's number. Dated two days apart, the two 835s made it read as never posted."""
    store, lg = world
    ta, tb, ts, rows, ar = _then_another(store, [(1, 100)], [(2, 80)], claim=2, pcn=4, b_on=b_on)
    rows += [pay(F.link_no(1), SPLIT, 100), pay(F.link_no(2), SPLIT, 80, patient=1),
             pay(F.link_no(4), SPLIT, 60, patient=1, cpt="11102", posted=D(2026, 4, 9))]
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert [listed(store, t) for t in (ta, tb, ts)] == [[], [], []], [said(store, t) for t in (ta, tb, ts)]


@pytest.mark.parametrize("b_on", ["2026-03-20", "2026-03-21"], ids=["same_day", "a_day_later"])
def test_a_takeback_ema_never_posted_on_a_split_check_hides_no_other_patient_s_payment(world, tmp_path, b_on):
    """G2. The check's first 835 pays claim 1 $100, posted; its second takes back claim 2's older $100, never posted. A later
    check pays $60 more on claim 1, never posted either. The takeback says nothing of claim 1: the $60 is listed. EMA's
    posting of claim 1 under the number read as money outside the second 835's claims, so its takeback hid the $60."""
    store, lg = world
    ta, tb, ts, rows, ar = _then_another(store, [(1, 100)], [(2, -100)], claim=1, older=[(2, 100)], b_on=b_on)
    load(store, lg, tmp_path, rows + [pay(F.link_no(1), SPLIT, 100)], ar)
    run(store)
    assert got(store, ts) == [("post_payment", 6000)], said(store, ts)
    assert listed(store, ta) == listed(store, tb) == [], (said(store, ta), said(store, tb))


@pytest.mark.parametrize("b_on", ["2026-03-20", "2026-03-27", "2026-04-10"], ids=["same_day", "a_week_later", "weeks_later"])
def test_two_takebacks_under_one_number_are_each_read_on_their_own_claims(world, tmp_path, b_on):
    """G2. Two remittances under one number only take money back: claim 1's older $50 and claim 2's older $100. EMA posted
    neither. A later check pays claim 1 $120 more, never posted: EMA lacks $70 of claim 1, the $120 less the $50 it still
    holds. Both takebacks were one sum of $150, and it hid the whole $120."""
    store, lg = world
    ta, tb, ts, rows, ar = _then_another(store, [(1, -50)], [(2, -100)], claim=1, cents=120, older=[(1, 50), (2, 100)], b_on=b_on)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert sum(c for _r, c in got(store, ts)) == 7000, said(store, ts)
    assert listed(store, ta) == listed(store, tb) == [], (said(store, ta), said(store, tb))


@pytest.mark.parametrize("again,posted,want", [
    (100, [(1, 100), (4, 40), (1, -100), (2, 50)], {2: 10000}), (130, [(1, 100), (4, 40), (1, -100), (2, 50)], {2: 13000}),
    (100, [(4, 40), (1, -100), (2, 50), (1, 100)], {2: 10000}), (100, [(1, 100), (1, -100), (2, 50)], {0: 4000, 2: 10000}),
    (130, [(1, 100), (4, 40), (2, 50)], {2: 3000}), (100, [(1, 100), (4, 40), (1, -100), (2, 50), (1, 100)], {})],
    ids=["the_last_payment", "the_last_corrected", "one_of_the_two", "and_claim_4", "nor_the_takeback", "all_posted"])
def test_a_claim_one_check_paid_took_back_and_paid_again_is_paid_twice_over(world, tmp_path, again, posted, want):
    """G1, one check on three 835s: the first pays claim 1 $100 (and claim 4 $40), the second takes the $100 back (and pays
    claim 2 $50), the third pays claim 1 again. EMA's $100 for one of the two payments counted for both, so what it lacks
    of the other was on no list, or only in part. The payment made first holds EMA's money first."""
    store, lg = world
    days = ("2026-03-20", "2026-03-21", "2026-03-22")
    parts = ([_cl(1, 100), _cl(4, 40)], [_cl(1, -100, "22"), _cl(2, 50)], [_cl(1, again)])
    tks = [remit(store, trace=SPLIT, paid_on=on, claims=c) for on, c in zip(days, parts)]
    rows, ar = _ema(1, 2, 4)
    load(store, lg, tmp_path, rows + [pay(F.link_no(n), SPLIT, d, patient=n - 1) for n, d in posted], ar)
    run(store)
    listed_ = {i: sum(c for _r, c in got(store, tk)) for i, tk in enumerate(tks) if got(store, tk)}
    assert listed_ == want, [said(store, tk) for tk in tks]


@pytest.mark.parametrize("first,again,posted,want", [
    (45, 80, [], 8000), (100, 100, [], 10000), (100, 100, [(1, 100), (1, -100)], 10000), (45, 80, [(1, 45)], 3500)],
    ids=["nothing_posted", "equal_amounts", "both_posted", "only_the_first_posted"])
def test_a_takeback_that_nets_its_own_check_is_never_set_off_against_a_later_check(world, tmp_path, first, again, posted, want):
    """The last review of release 2 (22 Dec 2026). One check pays claim 1 on one 835 and takes it back on another; a later
    check pays the claim again, and EMA never posted that one. With neither of the first two posted, EMA is square on the
    first check, but the takeback was offered to the later one as money EMA posted too much: the payment lost that much of its
    amount, all of it where the two were equal. Only a takeback whose payment EMA did post is still set off against it."""
    store, lg = world
    a, b = (remit(store, trace=SPLIT, paid_on="2026-03-17", claims=[_cl(1, d, "22" if d < 0 else "1")]) for d in (first, -first))
    late = remit(store, trace=NEXT, paid_on="2026-03-24", claims=[_cl(1, again)])
    rows, ar = _ema(1)
    load(store, lg, tmp_path, rows + _posts(*posted), ar)
    run(store)
    assert got(store, late) == [("post_payment", want)], said(store, late)
    assert listed(store, a) == listed(store, b) == [], (said(store, a), said(store, b))


def test_the_step_names_what_ema_holds_of_a_payment_it_posted_short(world, tmp_path):
    """The same review. EMA posted $100.00 of the first $165.00, so that is what it still holds of it, not the $165.00 the payer
    took back."""
    store, lg = world
    remit(store, trace=OLDER, paid_on="2026-03-05", claims=[_cl(1, 165)])
    remit(store, trace=SPLIT, paid_on="2026-03-12", claims=[_cl(1, -165, "22"), _cl(2, 300)])
    again = remit(store, trace=NEXT, paid_on="2026-03-19", claims=[_cl(1, 165)])
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows + _posts((1, 100), check=OLDER), ar)
    run(store)
    words = _drawer(store, listed(store, again)[0], "2026-05-03")["text"]
    assert f"EMA still holds $100.00 of the payer's earlier payment of claim {F.claim_id(1)}." in words, words


def test_the_step_never_calls_what_is_left_of_a_takeback_the_takeback(world, tmp_path):
    """The same review. EMA holds $130.00 for claim 1 from an older check. This check came on three 835s: it takes the $130.00 back, pays
    the claim $100.00 again, and pays claim 2 $50.00; none is posted. The step of the $50.00 said the payer took back $30.00 of other
    claims, a figure no remittance shows: $30.00 is what EMA shows beyond what the payer left there."""
    store, lg = world
    remit(store, trace=OLDER, paid_on="2026-03-05", claims=[_cl(1, 130)])
    for claim in (_cl(1, -130, "22"), _cl(1, 100)):
        remit(store, trace=SPLIT, paid_on="2026-03-17", claims=[claim])
    last = remit(store, trace=SPLIT, paid_on="2026-03-17", claims=[_cl(2, 50)])
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows + _posts((1, 130), check=OLDER), ar)
    run(store)
    words = _drawer(store, listed(store, last)[0], "2026-05-03")["text"]
    assert "EMA still shows $30.00 more there than the payer left" in words and "took back $30.00" not in words, words


@pytest.mark.parametrize("b_on", ["2026-03-17", "2026-03-18"], ids=["the_same_day", "a_day_later"])
@pytest.mark.parametrize("cents,beside", [(100, 0), (150, 0), (100, 250)], ids=["as_large", "larger", "the_later_check_pays_too"])
def test_a_later_takeback_of_one_835_s_claim_hides_no_payment_of_the_other_one(world, tmp_path, b_on, cents, beside):
    """The same review. One check on two 835s: the first pays claim 2 $100, which EMA posted; the second pays another patient's
    claim 1, which EMA never posted. A later check takes claim 2's $100 back, not posted either. EMA's row of the check names
    one of its 835s, so claim 2's postings read as the second one's story too, and the takeback was set off against claim 1's
    payment: it was on no list, or listed for less."""
    store, lg = world
    a = remit(store, trace=SPLIT, paid_on="2026-03-17", claims=[_cl(2, 100)])
    b = remit(store, trace=SPLIT, paid_on=b_on, claims=[_cl(1, cents)])
    late = remit(store, trace=NEXT, paid_on="2026-03-24", claims=[_cl(2, -100, "22")] + ([_cl(3, beside)] if beside else []))
    rows, ar = _ema(1, 2, 3)
    load(store, lg, tmp_path, rows + _posts((2, 100)) + (_posts((3, beside), check=NEXT) if beside else []), ar)
    run(store)
    assert got(store, b) == [("post_payment", cents * 100)], (said(store, a), said(store, b), said(store, late))
    assert listed(store, a) == listed(store, late) == [], (said(store, a), said(store, late))


@pytest.mark.parametrize("one_check", [True, False], ids=["on_two_835s_of_one_check", "on_two_checks"])
@pytest.mark.parametrize("again,posted,want", [(100, [-100], 10000), (130, [-100], 13000), (100, [-100, 100], None), (100, [], None),
                                               (130, [], 3000)],
                         ids=["only_the_takeback", "only_the_takeback_corrected", "both", "neither", "neither_corrected"])
def test_a_claim_taken_back_and_paid_again_on_one_remittance_lacks_the_payment_ema_left_out(world, tmp_path, one_check, again, posted, want):
    """The same review. A remittance takes claim 1's $100 back and pays it again. EMA posted the older payment and the takeback,
    never the new payment, so it holds $0 of the claim while the payer paid it. The two came to $0 on that remittance, so what
    it left on the claim read as nothing to post: the $100 was on no list (a corrected $130 was). With neither posted, EMA
    still holds the older $100, and only what the new payment adds is to post."""
    store, lg = world
    under = SPLIT if one_check else OLDER
    older = remit(store, trace=under, paid_on="2026-03-16" if one_check else "2026-03-05", claims=[_cl(1, 100)])
    tk = remit(store, trace=SPLIT, paid_on="2026-03-17", claims=[_cl(1, -100, "22"), _cl(1, again)])
    rows, ar = _ema(1)
    load(store, lg, tmp_path, rows + _posts((1, 100), check=under) + [pay(F.link_no(1), SPLIT, d, posted=D(2026, 4, 21 + i))
                                                                     for i, d in enumerate(posted)], ar)
    run(store)
    assert got(store, tk) == ([("post_payment", want)] if want else []) and listed(store, older) == [], (said(store, older), said(store, tk))


@pytest.mark.parametrize("second", ["2026-03-17", "2026-03-19"], ids=["the_same_day", "two_days_later"])
@pytest.mark.parametrize("posted,first", [([], []), ([(2, -100)], [("post_payment", 10000)])], ids=["nothing_posted", "the_takeback_posted"])
def test_a_remittance_that_came_to_nothing_never_stands_for_one_that_paid(world, tmp_path, second, posted, first):
    """The last review of release 2, G3's guard. One 835 of a number pays claim 1 $100 out of what it takes back of claim 2, so
    no money moves; another 835 of the number pays claim 1 $100. The second one's money came, and is listed: read as a copy of
    the first, it was on no list. The first is listed too once EMA posted its takeback alone."""
    store, lg = world
    older = remit(store, trace=OLDER, paid_on="2026-03-05", claims=[_cl(2, 100)])
    nothing = remit(store, trace=SPLIT, paid_on="2026-03-17", claims=[_cl(1, 100), _cl(2, -100, "22")])
    paid = remit(store, trace=SPLIT, paid_on=second, claims=[_cl(1, 100)])
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows + _posts((2, 100), check=OLDER) + _posts(*posted), ar)
    run(store)
    assert got(store, paid) == [("post_payment", 10000)], (said(store, nothing), said(store, paid))
    assert got(store, nothing) == first and listed(store, older) == [], (said(store, nothing), said(store, older))


@pytest.mark.parametrize("again", [100, 130], ids=["the_same_amount", "corrected"])
def test_a_payment_the_payer_took_back_since_is_never_to_post(world, tmp_path, again):
    """The same review. A remittance takes claim 1's $100 back and pays it again; EMA posted the takeback alone. A later 835 then
    recovers that second payment (a WO in its PLB), which EMA has not posted either. The payer left nothing on the claim and EMA
    holds nothing there: nothing is to post. The $100 was listed."""
    store, lg = world
    older = remit(store, trace=OLDER, paid_on="2026-03-05", claims=[_cl(1, 100)])
    tk = remit(store, trace=SPLIT, paid_on="2026-03-17", claims=[_cl(1, -100, "22"), _cl(1, again)])
    late = remit(store, trace=NEXT, paid_on="2026-03-24", claims=[_cl(2, 200)], plb=[("WO", F.claim_id(1), again)])
    store.conn.execute("UPDATE transactions SET payment_amount_cents = ? WHERE transaction_key = ?", ((200 - again) * 100, late))
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows + _posts((1, 100), check=OLDER) + _posts((1, -100)) + _posts((2, 200), check=NEXT), ar)
    run(store)
    assert store.conn.execute("SELECT SUM(taken_cents) FROM ledger_taken WHERE line_key LIKE ?", (tk + "-%",)).fetchone()[0] == again * 100
    assert listed(store, tk) == listed(store, older) == listed(store, late) == [], (said(store, tk), said(store, older), said(store, late))


def test_a_takeback_ema_posted_counts_for_the_older_payment_whatever_the_remittance_came_to(world, tmp_path):
    """The same review. An older check pays claim 1 $100 and claim 2 $50; EMA posted neither. A later remittance takes claim 1
    back and pays it again, $0 in all: EMA posted its takeback, and the payment under a number typed wrong. EMA holds $0 of the
    $100 and the $50, so $150 is to post. With the two judged together, the takeback EMA posted was not seen beside the older
    payment, and the claim's $100 was on no list."""
    store, lg = world
    older = remit(store, trace=OLDER, paid_on="2026-03-05", claims=[_cl(1, 100), _cl(2, 50)])
    tk = remit(store, trace=NEXT, paid_on="2026-03-17", claims=[_cl(1, -100, "22"), _cl(1, 100)])
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows + _posts((1, -100), check=NEXT) + _posts((1, 100), check=F.check_no(77)), ar)
    run(store)
    assert got(store, older) == [("post_payment", 15000)] and listed(store, tk) == [], (said(store, older), said(store, tk))


# ------------------------------------------------ G3 (the release review of 22 Dec 2026): two versions of one remittance
def _versions(store, *claims, on=("2026-03-20", "2026-03-21")) -> list[str]:
    """A payer's remittance sent more than once under one number (SPLIT), each version with `claims` of its own. The store
    keeps two standing that share a date when each holds something the other lacks, and any two of different dates."""
    return [remit(store, trace=SPLIT, paid_on=d, claims=c) for d, c in zip(on, claims)]


def _posts(*what, check=SPLIT):
    """EMA's postings under the number: (claim, dollars), in order."""
    return [pay(F.link_no(n), check, d, patient=n - 1) for n, d in what]


@pytest.mark.parametrize("second", ["2026-03-20", "2026-03-21"], ids=["the_same_day", "a_day_later"])
@pytest.mark.parametrize("posted,want", [
    ([], (15000, 8000)), ([(1, 100)], (5000, 8000)), ([(2, 50)], (10000, 8000)), ([(3, 80)], (15000, None)),
    ([(1, 100), (2, 50)], (None, 8000)), ([(1, 100), (2, 50), (2, 50)], (None, 8000)), ([(1, 100), (2, 50), (3, 80)], (None, None)),
    ([(1, 100), (2, 50), (2, 50), (3, 80)], (None, None))],
    ids=["none", "claim_1", "claim_2", "claim_3", "claims_1_and_2", "claim_2_for_each_version", "all", "all_and_claim_2_again"])
def test_a_claim_on_two_versions_of_one_remittance_is_listed_once(world, tmp_path, second, posted, want):
    """G3. Version 1 pays claim 1 $100 and claim 2 $50, version 2 claim 2 $50 and claim 3 $80, under one number. Both were
    listed for claim 2, so $280 was listed where EMA lacks $230. Claim 2 is one payment, version 1's. EMA's posting of it
    for each version is no money of claim 3's."""
    store, lg = world
    v1, v2 = _versions(store, [_cl(1, 100), _cl(2, 50)], [_cl(2, 50), _cl(3, 80)], on=("2026-03-20", second))
    rows, ar = _ema(1, 2, 3)
    load(store, lg, tmp_path, rows + _posts(*posted), ar)
    run(store)
    listed_ = tuple(sum(c for _r, c in got(store, tk)) or None for tk in (v1, v2))
    assert listed_ == want, (said(store, v1), said(store, v2))
    s = summary(store)
    assert (s["trace_copy_n"], s["trace_copy_cents"], s["no_trace_copy_n"], s["over_n"]) == (1, 5000, 0, 0), s


@pytest.mark.parametrize("posted,want", [([], 16000), ([(1, 90)], 7000), ([(1, 90), (2, 70)], None), ([(1, 90), (2, 70)] * 2, None)],
                         ids=["none", "claim_1", "all", "all_for_each_version"])
def test_a_remittance_sent_again_under_its_own_number_is_listed_once(world, tmp_path, posted, want):
    """G3. The payer sent the whole remittance ($90 for claim 1, $70 for claim 2) again three days later under the same
    number: $320 was listed for $160, or $140 for the $70 EMA lacks. Another check of the payer for the same patient, which
    EMA never posted, stays listed even where EMA posted the remittance once for each version."""
    store, lg = world
    a, b = _versions(store, [_cl(1, 90), _cl(2, 70)], [_cl(1, 90), _cl(2, 70)], on=("2026-03-20", "2026-03-23"))
    other = remit(store, trace=NEXT, paid_on="2026-03-28", claims=[dict(_cl(2, 60), pcn=F.claim_id(4))])
    rows = [charge(F.link_no(1)), charge(F.link_no(2), patient=1), charge(F.link_no(4), patient=1), later()]
    load(store, lg, tmp_path, rows + _posts(*posted), pairs(1) + pairs(2, 4, patient=1))
    run(store)
    assert listed(store, a) == [], said(store, a)
    assert [c for _r, c in got(store, b)] == ([want] if want else []), said(store, b)
    assert got(store, other) == [("post_payment", 6000)], said(store, other)
    assert "remittances" not in "".join(t for t, *_x in said(store, b)), said(store, b)


@pytest.mark.parametrize("worked", [False, True], ids=["nobody_worked", "worked"])
def test_an_item_on_an_earlier_version_under_the_same_number_leaves_once_the_newer_one_arrives(world, tmp_path, worked):
    """G3. Run 1 lists the remittance ($160). The payer sends it again three days later under the same number. The first
    one's item leaves on purpose, and what a person did on it comes to the newer one's item."""
    from remitwatch.detect import _fid
    store, lg = world
    a = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(1, 90), _cl(2, 70)])
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert got(store, a) == [("post_payment", 16000)], said(store, a)
    if worked:
        _start(store, listed(store, a)[0]["finding_id"])
    b = remit(store, trace=SPLIT, paid_on="2026-03-23", claims=[_cl(1, 90), _cl(2, 70)])
    det = run(store, today="2026-05-04")
    assert said(store, a) == [] and got(store, b) == [("post_payment", 16000)], (said(store, a), said(store, b))
    assert det.retired.get(_fid("REMIT_NOT_POSTED", a)) == "unposted_copy", det.retired
    van = _vanished(store)
    assert van["info"]["routes"] == ({"unposted_copy": 1} if worked else {"retired:unposted_copy": 1}) and not van.get("keys"), van
    new = listed(store, b)[0]
    assert (new["status"], new["notes"]) == (("in_progress", "posting it") if worked else ("open", None)), (new["status"], new["notes"])


@pytest.mark.parametrize("fuller", ["neither", "the_first"])
def test_a_line_emas_posting_of_one_version_leaves_open_is_listed_in_full(world, tmp_path, fuller):
    """G3. Claim 1's two lines ($50 and $80) are on both versions, and EMA posted only the $50 line. The other version's
    $50 line is no second payment that would explain part of the $80, also where the ledger matched EMA's check to it (the
    newer one) while the first, with claim 2 besides, is the version that counts."""
    store, lg = world
    two = {"pcn": F.claim_id(1), "lines": [ln("99213", 150, 50, [("CO", "45", 100)]), ln("11102", 200, 80, [("CO", "45", 120)])]}
    a, b = _versions(store, [two] + ([_cl(2, 70)] if fuller == "the_first" else []), [two], on=("2026-03-20", "2026-03-23"))
    rows, ar = _ema(1, 2)
    load(store, lg, tmp_path, rows + [charge(F.link_no(1), cpt="11102", amount=200)] +
         _posts((1, 50), *([(2, 70)] if fuller == "the_first" else [])), ar)
    assert store.conn.execute("SELECT trace_key FROM ema_checks WHERE check_no = ?", (SPLIT,)).fetchall()[0][0] == b
    run(store)
    kept, left = (a, b) if fuller == "the_first" else (b, a)
    assert listed(store, left) == [] and got(store, kept) == [("post_payment", 8000)], (said(store, a), said(store, b))


@pytest.mark.parametrize("case", ["taken_back_between", "another_claim_number"])
def test_a_claim_one_check_paid_twice_is_no_version_of_one_remittance(world, tmp_path, case):
    """G3's guard. The payer paid claim 1 $100 on two remittances of one number and one day, and took it back on a third
    one that day; or answered it under two claim numbers of its own. Those are two payments, each to post."""
    store, lg = world
    between = case == "taken_back_between"
    a = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[dict(_cl(1, 100), icn="ICN-1"), _cl(4, 40)])
    c = remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[dict(_cl(1, 100), icn="ICN-1" if between else "ICN-2"), _cl(3, 80)])
    if between:
        remit(store, trace=SPLIT, paid_on="2026-03-20", claims=[_cl(1, -100, "22"), _cl(2, 50)])
    rows, ar = _ema(1, 2, 3, 4)
    load(store, lg, tmp_path, rows + (_posts((1, 100), (4, 40), (1, -100), (2, 50), (3, 80)) if between else []), ar)
    run(store)
    listed_ = sorted(cents for tk in (a, c) for _r, cents in got(store, tk))
    assert listed_ == ([10000] if between else [14000, 18000]), (said(store, a), said(store, c))
    assert summary(store)["trace_copy_n"] == 0, summary(store)


@pytest.mark.parametrize("second", ["2026-03-20", "2026-03-21"], ids=["the_same_day", "a_day_later"])
@pytest.mark.parametrize("case,posted,want", [
    ("paid_and_taken_back", [], (8000, 6000)), ("paid_and_taken_back", [(1, 60), (1, -60), (3, 80)], (None, 6000)),
    ("paid_twice_and_taken_back_once", [], (14000, None)), ("an_older_payment_taken_back", [], (8000, None)),
    ("the_whole_claim_sent_again", [], (8000, None))],
    ids=["nothing_posted", "the_first_posted", "one_still_stands", "the_takeback_is_of_an_older_one", "sent_again_whole"])
def test_a_payment_a_remittance_took_back_itself_is_no_version_of_a_later_one(world, tmp_path, second, case, posted, want):
    """The last review of release 2 (22 Dec 2026), G3's guard. One 835 of a check pays claim 1 $60 and takes it back itself (and
    pays claim 3 $80); another 835 of the check pays claim 1 $60. That is the payment made again, not a version of one the
    payer undid: read as a copy, the $60 was on no list. It is still one payment on two remittances where the first 835 holds
    another $60 that stands, where its takeback is of an older payment, or where the second carries the takeback too."""
    store, lg = world
    if case == "an_older_payment_taken_back":
        remit(store, trace=OLDER, paid_on="2026-03-05", claims=[_cl(1, 60)])
    first = [_cl(1, 60), _cl(1, -60, "22"), _cl(3, 80)] + ([_cl(1, 60)] if case == "paid_twice_and_taken_back_once" else [])
    v1, v2 = _versions(store, first, first[:2] if case == "the_whole_claim_sent_again" else [_cl(1, 60)], on=("2026-03-20", second))
    rows, ar = _ema(1, 3)
    load(store, lg, tmp_path, rows + (_posts((1, 60), check=OLDER) if case == "an_older_payment_taken_back" else []) + _posts(*posted), ar)
    run(store)
    listed_ = tuple(sum(c for _r, c in got(store, tk)) or None for tk in (v1, v2))
    assert listed_ == want, (said(store, v1), said(store, v2))


def test_two_versions_that_share_a_takeback_count_it_once(world, tmp_path):
    """G3. Both versions take $100 of claim 1 back; one also pays claim 2 $50, the other claim 3 $80. EMA posted the
    takeback once, and claim 3. The $50 is listed in full, and its step says which takeback not to post again."""
    store, lg = world
    older = remit(store, trace=OLDER, paid_on="2026-03-05", claims=[_cl(1, 100)])
    v1, v2 = _versions(store, [_cl(1, -100, "22"), _cl(2, 50)], [_cl(1, -100, "22"), _cl(3, 80)])
    rows, ar = _ema(1, 2, 3)
    load(store, lg, tmp_path, rows + _posts((1, 100), check=OLDER) + _posts((3, 80), (1, -100)), ar)
    run(store)
    assert listed(store, older) == listed(store, v2) == [] and got(store, v1) == [("post_payment", 5000)], (
        said(store, v1), said(store, v2))
    d = _drawer(store, listed(store, v1)[0], "2026-05-03")
    assert ("The 835 also took back $100.00 on 1 claim that the payer's 835 of Mar 21, 2026 (trace ending 0005) took back the "
            "same. That is one takeback on two remittances") in d["text"], d["text"]


def test_the_step_of_a_second_version_says_what_the_other_one_carries(world, tmp_path):
    """G3's words. Version 2 pays claims 2 ($50) and 4 ($40), as version 1 does, and claim 3 ($80 and $30); EMA posted only
    the $30. The figures add up to the cent: $200 paid, $30 held, $90 on the other version, $80 to post."""
    store, lg = world
    third = {"pcn": F.claim_id(3), "last": F.x12_name(2)[0], "first": F.x12_name(2)[1],
             "lines": [ln("99213", 150, 80, [("CO", "45", 70)]), ln("11102", 200, 30, [("CO", "45", 170)])]}
    v1, v2 = _versions(store, [_cl(1, 150), _cl(2, 50), _cl(4, 40)], [_cl(2, 50), _cl(4, 40), third])
    rows, ar = _ema(1, 2, 3, 4)
    load(store, lg, tmp_path, rows + [charge(F.link_no(3), cpt="11102", amount=200, patient=2),
                                      pay(F.link_no(3), SPLIT, 30, cpt="11102", patient=2)], ar)
    run(store)
    assert got(store, v1) == [("post_payment", 24000)] and got(store, v2) == [("post_payment", 8000)], (said(store, v1), said(store, v2))
    assert "Paid $200.00 by" in said(store, v2)[0][0] and "EMA posted $30.00, $80.00 short" in said(store, v2)[0][0], said(store, v2)
    d = _drawer(store, listed(store, v2)[0], "2026-05-03")
    assert d["expected"] == 8000 and "it paid $200.00 on Mar 21, 2026" in d["text"], d["text"]
    assert ("EMA holds $30.00 under it, $170.00 less. Of that, $90.00 is on claims another remittance under this number paid the "
            "same: $80.00 short.") in d["text"], d["text"]
    assert ("The 835 also paid $90.00 on 2 claims that the payer's 835 of Mar 20, 2026 (trace ending 0005) paid the same. That is "
            "one payment on two remittances, so it is not in this item: do not post it twice.") in d["text"], d["text"]
    assert "together they paid $350.00, and EMA holds $30.00 under the number" in d["text"], d["text"]


# --------- C (the release review of 22 Dec 2026): a payer's name lent on one claim is lent on that claim only
@pytest.mark.parametrize("posted_as", ["the_first_payers_name", "its_own_name"])
def test_the_first_payers_own_posting_on_paper_never_posts_the_second_payers_share_of_another_claim(world, tmp_path, posted_as):
    """C. The second payer's 835 paid its share of claims 2 ($70) and 3 ($60) under a number the first payer's 835 carries
    too. EMA filed claim 2's $70 under the first payer's name. On claim 3 EMA holds the first payer's own $60, which it paid
    first, under a paper number no 835 carries. The name on claim 2 made that $60 the second payer's, so the $60 EMA lacks
    was on no list. It is listed, as it is where EMA filed claim 2 under the second payer's own name."""
    store, lg = world
    a = remit(store, trace="PAPER0001", paid_on="2026-03-20", method="CHK", claims=[_cl(1, 100)])
    b = remit(store, trace="PAPER0001", paid_on="2026-03-25", method="CHK", payer="AETNA", claims=[_cl(2, 70, "2"), _cl(3, 60, "2")])
    rows, ar = _ema(1, 2, 3)
    name = P["bcbs"] if posted_as == "the_first_payers_name" else "Aetna Test Plan"
    load(store, lg, tmp_path, rows + [
        pay(F.link_no(1), "PAPER0001", 100, posted=D(2026, 3, 24)),
        pay(F.link_no(2), "PAPER0001", 70, patient=1, payer=name, posted=D(2026, 3, 30), primary=P["bcbs"], secondary="Aetna Test Plan"),
        pay(F.link_no(3), "PAPER0777", 60, patient=2, posted=D(2026, 3, 24), primary=P["bcbs"], secondary="Aetna Test Plan")], ar)
    run(store)
    assert said(store, a) == [] and got(store, b) == [("post_payment", 6000)], (said(store, a), said(store, b))
    ev = json.loads(listed(store, b)[0]["evidence"])
    assert [(m["claim"], m["cents"]) for m in ev["missing_claims"]] == [(F.claim_id(3), 6000)], ev


# ------------- K2 (the release review of 22 Dec 2026): a takeback EMA has not posted explains money once
def _two(n, a, b, st="1"):
    """Claim n of two lines (99213 and 11102), paid `a` and `b`."""
    d = _cl(n, 0, st)
    d["lines"] = [ln(code, 300, x, [("CO", "45", 300 - x)] if x >= 0 else ()) for code, x in (("99213", a), ("11102", b))]
    return d


def _paid_again(store, second, third, *, first=((1, 45, 120),), third_on="2026-03-24"):
    """The first payment pays claims of two lines (EMA posted it). The second remittance takes them back and pays `second`;
    the third pays `third` ({claim: (99213, 11102)}). Returns the three keys, EMA's rows (the first payment posted) and the
    A/R pairs."""
    a = remit(store, trace=OLDER, paid_on="2026-03-10", claims=[_two(*c) for c in first])
    b = remit(store, trace=SPLIT, paid_on="2026-03-17", claims=[_two(n, -x, -y, "22") for n, x, y in first] + [_cl(n, d) for n, d in second.items()])
    c = remit(store, trace=NEXT, paid_on=third_on, claims=[_two(n, x, y) for n, (x, y) in third.items()])
    rows, ar = _ema(1, 2, 3)
    rows += [charge(F.link_no(n), cpt="11102", amount=300, patient=n - 1) for n, _x, _y in first]
    return a, b, c, rows + _posts_two(*first, check=OLDER, on=D(2026, 3, 14)), ar


def _posts_two(*what, check, on=D(2026, 4, 20)):
    return [pay(F.link_no(n), check, d, cpt=code, patient=n - 1, posted=on) for n, x, y in what for code, d in (("99213", x), ("11102", y))]


@pytest.mark.parametrize("third_on", ["2026-03-17", "2026-03-24"], ids=["the_same_day", "a_week_later"])
@pytest.mark.parametrize("posted,want_b,want_c", [("neither", 13000, 16000), ("both_claims", None, 16000), ("the_takeback", 29500, 16000),
                                                  ("claim_3", None, None), ("everything", None, None)])
def test_a_claim_paid_again_is_listed_beside_the_takeback_that_nets_another_claim(world, tmp_path, third_on, posted, want_b, want_c):
    """K2. The payer paid claim 1 $165 (EMA posted it), took it back on a remittance that pays claim 3 $295 (a $130 deposit),
    and paid claim 1 again, $160, on a third remittance. EMA posted neither of the two, so it lacks $290. The takeback came
    off the $295, and EMA's $165 also stood for the $160: only $130 was listed. Each remittance is now listed for its own
    deposit. Once EMA holds claim 3's $295 without the takeback, it lacks nothing in all, and nothing is listed."""
    store, lg = world
    a, b, c, rows, ar = _paid_again(store, {3: 295}, {1: (40, 120)}, third_on=third_on)
    if posted in ("both_claims", "the_takeback", "everything"):
        rows += _posts_two((1, -45, -120), check=SPLIT)
    if posted in ("both_claims", "claim_3", "everything"):
        rows += _posts((3, 295))
    if posted == "everything":
        rows += _posts_two((1, 40, 120), check=NEXT)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    assert listed(store, a) == [], said(store, a)
    assert [sum(x for _r, x in got(store, tk)) or None for tk in (b, c)] == [want_b, want_c], (said(store, b), said(store, c))


@pytest.mark.parametrize("case,second,third,first,want", [
    ("the_same_again", {3: 295}, {1: (45, 120)}, ((1, 45, 120),), (13000, 16500)),
    ("more_than_before", {3: 295}, {1: (45, 200)}, ((1, 45, 120),), (13000, 24500)),
    ("a_smaller_other_payment", {3: 100}, {1: (40, 120)}, ((1, 45, 120),), (None, 9500)),
    ("a_deposit_of_nothing", {3: 165}, {1: (45, 120)}, ((1, 45, 120),), (None, 16500)),
    ("two_claims_paid_again", {3: 200}, {1: (40, 120), 2: (30, 70)}, ((1, 45, 120), (2, 30, 70)), (None, 19500)),
    ("one_claim_never_paid_again", {3: 200}, {1: (40, 120)}, ((1, 45, 120), (2, 30, 70)), (None, 9500)),
    ("the_takeback_alone", {}, {1: (40, 120)}, ((1, 45, 120),), (None, None))])
def test_an_unposted_takeback_explains_money_once_whatever_the_amounts(world, tmp_path, case, second, third, first, want):
    """K2, on more amounts. What is listed is what EMA lacks in all, to the cent: the payer's three remittances less the
    first payment EMA holds. The takeback comes off its own remittance's payments first, and what is left of EMA's first
    posting then holds the payment made again. A takeback that nets nothing leaves it held, as before. The weekly self-audit
    reads the last payment the same, to the cent, though it asks about that payment alone (payment_shortfalls)."""
    store, lg = world
    a, b, c, rows, ar = _paid_again(store, second, third, first=first)
    load(store, lg, tmp_path, rows, ar)
    run(store)
    lacks = sum(second.values()) - sum(x + y for _n, x, y in first) + sum(x + y for x, y in third.values())
    assert sum(w or 0 for w in want) == max(0, lacks) * 100
    assert listed(store, a) == [], said(store, a)
    assert tuple(sum(x for _r, x in got(store, tk)) or None for tk in (b, c)) == want, (said(store, b), said(store, c))
    bills: dict = {}
    assert ec.payment_shortfalls(store.conn, [{"tk": c, "paid_on": "2026-03-24"}], bills=bills) == {c: want[1] or 0}
    paid = sum(x + y for x, y in third.values()) * 100
    assert [sum(v[i] for v in bills[c].values()) for i in (0, 1)] == [want[1] or 0, paid - (want[1] or 0)], bills


def test_the_step_of_a_claim_paid_again_names_the_takeback_ema_lacks(world, tmp_path):
    """K2's words. EMA still shows the first payment on the claim, so the step says why the new one is no second payment, and
    which takeback to post with it."""
    store, lg = world
    a, b, c, rows, ar = _paid_again(store, {3: 295}, {1: (40, 120)})
    load(store, lg, tmp_path, rows, ar)
    run(store)
    f = listed(store, c)[0]
    d = _drawer(store, f, "2026-05-03")
    assert d["expected"] == 16000 and (f"EMA still holds $165.00 of the payer's earlier payment of claim {F.claim_id(1)}. The payer took that "
                                       "back on its 835 of Mar 17, 2026 (trace ending 0005), which EMA has not posted: post that takeback too, "
                                       "so the claim does not show as paid twice.") in d["text"], d["text"]
    assert "EMA still holds" not in _drawer(store, listed(store, b)[0], "2026-05-03")["text"]
