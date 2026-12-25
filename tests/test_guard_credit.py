"""
Credit balances: the list's amount and the payer named (sweep 3, the judged list of 3 Dec 2026).

  M1  A credit part of which is a takeback EMA never posted is listed at the rest, the money owed back: EMA's credit less
      the takeback (the amount the item's words and its next step already use). It was listed at EMA's whole credit.
  M2  The payer named as the one that paid too much is never one whose money EMA holds exactly as its own 835s do: the
      first payer whose newest answer, its standing payments after every reversal and recoupment, and EMA's postings all
      agree overpaid nothing. Where exactly one other insurer holds money on the claim, more than the share the first
      payer left on the patient, that insurer is named; Medicare's 60-day clock runs only when a Medicare payer is named.
      The supplement crossovers of the judged list: Medicare reversed and paid again at a corrected amount, the
      supplement paid the share twice and took part of it back, and the item named Medicare, at EMA's whole credit, with
      Medicare's 60 days.
  M3  A payment its payer took back in full is held no more: the 835s' sizing (once.credit_by_835) never counts it.
  N1-N4 (#674) The payer a credit names brings its own payer group, kind and clock: Medicare's 60 days run only where
      traditional Medicare is named, a carrier of a group of many is named by its name, and a credit made only of
      takebacks EMA never posted says so ('nothing is owed back') and runs no clock. N5: Medicare's 60 days stand where
      Medicare holds money its own 835s do not clear, even beside a larger holder.
  O1-O5 (#675) A payer's takebacks EMA never posted explain a credit only up to what EMA still holds of that payer's money
      beyond what its 835s leave it: a reversal recouped later, part of it booked under the recoupment's check (O1), or
      under another check an 835 carries (O5), is still to post only in part, and the drawer's balance line says the same
      amount; a reversal or recoupment of a payment EMA never posted explains none of the credit (O2, O3), the proof says
      why. A refund the practice sent, posted under a number no 835 carries, is no takeback EMA booked (O4): the payer
      may have recovered the same money twice, and the reversal stays all still to post.
  P1-P6 (#676) A credit the patient alone overpaid goes back to the patient: refund them (or, if they agree, apply it to
      another balance they owe), beside what they paid against their share (the share every PR line of the 835s sets);
      no payer is asked, called or recouping, and no payer's deadline or card. A credit both overpaid splits into each
      part, refunded to whoever paid it (the payer's card asks only its part). A part within the dollar goes with the
      other one; a payer's part a takeback EMA never posted took back leaves the credit the patient's.
  Since 24 Dec 2026 whose money it is decides what is done (remitwatch.refunds): an insurer's own (commercial plans and
      supplements) is that insurer's to ask for, so nothing is sent, no card asks for it and no day runs; Medicare's,
      Medicaid's, other government plans' and a patient's own go back. tests/test_paid_too_much.py holds those rules; the
      cards and the split of a refund are held here with a Medicaid plan as the payer.

Controls: Medicare's money in EMA above its own 835s is Medicare's only as far as that; two other insurers holding money,
neither named alone; a supplement holding no more than the share is never named; no takeback left unposted keeps EMA's
credit as the amount. Medicare is cleared only when its newest answers, reversals, standing payments and EMA's postings
all agree, a reversal read by the money it takes back: one restating a line Medicare paid nothing on, or a negative line
that took a payment back in full, never stops the clearing, and one sent without the amount of a line Medicare paid leaves
both payments standing, Medicare named; and even then its naming and 60 days stand where nobody else can be named safely: no other insurer holds
money, another Medicare payer does, the plan EMA registers as primary does, or a plan beside Medicare holds more than
twice the share and not a whole number of shares (it paid as a primary plan would: Medicare Secondary Payer). Every patient, claim, payer and amount is invented (tests/ema_fixtures.py and the builders of
tests/test_guard_unposted_claims.py); each test runs on the server's file store and on the compact in-memory image the
serverless site builds.
"""
from __future__ import annotations

import sqlite3
import datetime as dt
import json

from tests import ema_fixtures as F
from tests.test_guard_ci import brief, credit_claim, credit_item, items
from tests.test_guard_unposted_claims import _env, charge, kind, ln, load, pay, remit, run, world  # noqa: F401

D = dt.date
MEDICARE_835, MEDICARE_EMA = "MEDICARE OF KENTUCKY", "Medicare of Kentucky - J15"
SUPP_835, SUPP_EMA = "SUPPLEMENT TEST LIFE", "Supplement Test Life"
OTHER_EMA = "Testcare Health"


def _day(svc, n):
    return svc + dt.timedelta(days=n)


def supp_recoup(store, trace, day, ref, dollars):
    """A recoupment by the supplement (PLB WO naming the claim) on a check that pays another patient's claim."""
    remit(store, trace=trace, paid_on=day.isoformat(), payer=SUPP_835, plb=[("WO", ref, dollars)],
          claims=[{"pcn": F.claim_id(9), "last": "OTHERPATIENT", "status": "2",
                   "lines": [ln("99212", 90, 18, [("OA", "23", 72)], svc=day.isoformat())]}])


def crossover(store, *, n, svc, ema_medicare_again=0.0, other_paid=0.0, contractual=400, supp_again=True, unposted=20.0):
    """Mohs 17311 billed $1,000.00. Medicare paid $400.00 (CO-45 $500.00, coinsurance PR-2 $100.00) and crossed the claim
    over; 150 days later one remittance reversed that answer and paid it again at the corrected amount, $480.00 (CO-45
    $400.00, PR-2 $120.00): $80.00 net. The supplement (none of its own answers on file, as with the judged list's
    carriers) paid the first share ($100.00), then the corrected share ($120.00), and took the first back by a recoupment
    naming the claim, which EMA posted; then (supp_again) it paid the corrected share again ($120.00) and took `unposted`
    of it back by a recoupment EMA never posted. EMA holds Medicare's $480.00, the supplement's $240.00 and the $400.00
    contractual: a $120.00 credit, $100.00 of it the supplement's overpayment and $20.00 the takeback EMA never posted.
    ema_medicare_again: dollars of Medicare money EMA posted again (EMA holding Medicare above its 835s). other_paid:
    dollars a third insurer paid that EMA holds (none of its answers on file). contractual: EMA's contractual."""
    cid, link, day = F.claim_id(n), F.link_no(n), svc.isoformat()
    remit(store, trace=f"88500{n}01", paid_on=_day(svc, 19).isoformat(), payer=MEDICARE_835, claims=[
        {"pcn": cid, "icn": f"MC{n}01", "status": "19", "lines": [ln("17311", 1000, 400, [("CO", "45", 500), ("PR", "2", 100)], svc=day)]}])
    remit(store, trace=f"88500{n}02", paid_on=_day(svc, 150).isoformat(), payer=MEDICARE_835, claims=[
        {"pcn": cid, "icn": f"MC{n}01", "status": "22", "lines": [ln("17311", -1000, -400, [("CO", "45", -500), ("PR", "2", -100)], svc=day)]},
        {"pcn": cid, "icn": f"MC{n}02", "status": "19", "lines": [ln("17311", 1000, 480, [("CO", "45", 400), ("PR", "2", 120)], svc=day)]}])
    supp_recoup(store, f"88600{n}01", _day(svc, 159), f"SC{n}01 {cid}", 100)
    m = {"primary": MEDICARE_EMA, "secondary": SUPP_EMA}
    rows = [charge(link, "17311", 1000, svc=svc, contractual=contractual, **m),
            pay(link, f"88500{n}01", 400, "17311", svc=svc, posted=_day(svc, 21), payer=MEDICARE_EMA, **m),
            pay(link, f"88500{n}02", 80, "17311", svc=svc, posted=_day(svc, 152), payer=MEDICARE_EMA, **m),
            pay(link, f"SUPP{n}01", 100, "17311", svc=svc, posted=_day(svc, 31), payer=SUPP_EMA, **m),
            pay(link, f"SUPP{n}02", 120, "17311", svc=svc, posted=_day(svc, 161), payer=SUPP_EMA, **m),
            pay(link, f"88600{n}01", -100, "17311", svc=svc, posted=_day(svc, 231), payer=SUPP_EMA, **m)]
    if supp_again:
        rows.append(pay(link, f"SUPP{n}03", 120, "17311", svc=svc, posted=_day(svc, 283), payer=SUPP_EMA, **m))
        if unposted:
            supp_recoup(store, f"88600{n}02", _day(svc, 279), f"SC{n}03 {cid}", unposted)
    if ema_medicare_again:
        rows.append(pay(link, f"88500{n}02", ema_medicare_again, "17311", svc=svc, posted=_day(svc, 160), payer=MEDICARE_EMA, **m))
    if other_paid:
        rows.append(pay(link, f"OTH{n}01", other_paid, "17311", svc=svc, posted=_day(svc, 200), payer=OTHER_EMA, **m))
    return cid, rows, [F.ar_row(claim=cid, link=link, svc=svc, current=0, aging=_day(svc, 285))]


def crossover_credit(store, lg, tmp_path, *, n, svc, **kw):
    """One crossover claim (crossover(...)) loaded with EMA's reports."""
    cid, rows, ar = crossover(store, n=n, svc=svc, **kw)
    rows.append(charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=_day(svc, 290), status="Payment Pending"))
    load(store, lg, tmp_path, rows, ar)
    return cid


def test_m1_m2_a_supplements_double_payment_beside_medicares_correction_names_the_supplement_at_what_it_owes(world, tmp_path):
    """The judged list's supplement crossovers (17 items listed at EMA's whole credit, Medicare named, Medicare's 60 days):
    Medicare's newest answer paid $480.00, its standing payments are $480.00 after the reversal, and EMA holds $480.00:
    Medicare overpaid nothing. The supplement is the one other insurer and holds $240.00 against the $120.00 share: it is
    named, with no Medicare clock. $100.00 of it, EMA's $120.00 credit less the $20.00 takeback EMA never posted, is the
    supplement's own to ask for (24 Dec 2026: nothing is sent); what is left to do is EMA's posting, listed at its $20.00.
    Across a year end."""
    store, lg = world
    cid = crossover_credit(store, lg, tmp_path, n=21, svc=D(2025, 12, 30))
    run(store, today="2026-11-15")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 12000, ev
    assert r["shortfall_cents"] == 2000, (r["shortfall_cents"], r["state_rule"], r["state_basis"])
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_unposted_takeback"), (r["state_rule"], r["state_basis"])
    assert ev["insurer_asks"] == {"cents": 10000, "by": [[SUPP_EMA, 10000]]}, ev["insurer_asks"]
    assert ev["overpaid_by"] == SUPP_EMA, ev["overpaid_by"]       # the carrier by its name (a group of many carriers)
    assert r["title"].startswith("Credit of $120.00: $20.00 of it is a takeback EMA never posted ("), r["title"]
    assert (r["payer_name"], r["payer_group"], r["payer_kind"]) == (SUPP_EMA, "Medicare Supplement carriers", "supplement"), r["payer_name"]
    assert r["appeal_deadline"] is None and "60 days" not in (r["deadline_basis"] or ""), (r["appeal_deadline"], r["deadline_basis"])
    basis = r["state_basis"]
    from remitwatch import story
    store.conn.row_factory = None
    assert f"{SUPP_EMA} also paid $100.00 too much: nothing to send for that, it has to ask." in basis, basis
    assert "Medicare expects" not in basis, basis
    cleared = "Medicare KY (CGS J15) paid what its 835s say it owed, and EMA holds just that ($480.00): it overpaid nothing"
    holds = f"{SUPP_EMA} holds $240.00 in EMA, against the $120.00 share Medicare KY (CGS J15) left on the patient"
    from remitwatch import states
    store.conn.row_factory = sqlite3.Row
    item = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (r["finding_id"],)).fetchone())
    rows = states.state_of(store.conn, item, today="2026-11-15")["evidence"]
    proof = [x["text"] for x in rows if x.get("kind") == "proof"]
    # what each insurer holds in EMA, its takebacks beside its payments; and what the supplement has to ask for
    assert proof[0] == "EMA: Medicare KY (CGS J15) paid $480.00 on this claim", proof
    assert proof[1] == "EMA: Medicare Supplement carriers paid $340.00 on this claim and took back $100.00", proof
    assert [x["text"] for x in rows if x.get("kind") == "insurer_asks"] == \
        [f"{SUPP_EMA} paid $100.00 too much: nothing to send, it has to ask for it"], rows
    store.conn.row_factory = None
    # the drawer's verdict says the same (the reason line is cut at 300 characters; the verdict is not)
    verdict = story.explain(store.conn, r["finding_id"], today="2026-11-15")["verdict"]["sentence"]
    assert verdict.startswith("Posting problem in EMA, not money owed back: ") and "it has to ask" in verdict, verdict
    assert "EMA never posted Medicare Supplement carriers' takeback of $20.00" in basis and "post the takeback" in basis, basis
    assert "\u2014" not in basis and len(basis) <= 300, basis
    # the proof: the payer cleared, by its 835s and EMA, and what the named one holds against the share
    who = ev["overpayer"]
    assert who["settled"] == {"Medicare KY (CGS J15)": 48000} and who["share_cents"] == 12000, who
    assert (who["payer"], who["kind"], who["ema_cents"]) == (SUPP_EMA, "supplement", 24000), who
    nxt = story.explain(store.conn, r["finding_id"], today="2026-11-15")["next_step"]
    assert nxt["action"].startswith("Posting problem in EMA: post Medicare Supplement carriers' takeback of $20.00"), nxt["action"]
    assert "Nothing is sent for the rest" in nxt["action"], nxt["action"]
    assert any(s.startswith(f"Nothing to send for the $100.00 {SUPP_EMA} paid too much: it has to ask for it") for s in nxt["steps"]), nxt["steps"]


def test_m2_medicares_part_is_only_what_ema_holds_above_its_835s_and_a_takeback_never_posted_takes_it_off(world, tmp_path):
    """EMA holds $80.00 more of Medicare's money than its 835s do (the corrected payment posted twice, the reversal never
    posted). Medicare's 835s do not clear it, so until 24 Dec 2026 the item named Medicare for all of EMA's $200.00 credit
    less the takebacks EMA never posted ($100.00), with Medicare's 60 days. Medicare's part is that $80.00 alone (once.credit_split),
    and the reversal EMA never posted takes it off: Medicare is owed nothing. The other $120.00 is the supplement's double
    payment, $20.00 of it taken back since: the supplement asks for its $100.00 itself, and what is left to do is to post
    the two takebacks."""
    store, lg = world
    cid = crossover_credit(store, lg, tmp_path, n=22, svc=D(2026, 1, 5), ema_medicare_again=80)
    run(store, today="2026-11-15")
    r, ev = credit_item(store, cid)
    assert ev["owed_to"] == [["Medicare KY (CGS J15)", 8000, "medicare"], [SUPP_EMA, 12000, "insurer"]], ev["owed_to"]
    assert ev["own_part"] == {"payer": "Medicare KY (CGS J15)", "ema_cents": 56000, "paid_cents": 48000, "share_cents": 12000}, ev["own_part"]
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "credit_unposted_takeback", 10000), (r["state_rule"], r["state_basis"])
    assert ev["credit_cents"] == 20000 and ev["insurer_asks"] == {"cents": 10000, "by": [[SUPP_EMA, 10000]]}, (ev["credit_cents"], ev.get("insurer_asks"))
    assert r["appeal_deadline"] is None and "Medicare expects" not in r["state_basis"], (r["appeal_deadline"], r["state_basis"])
    assert ("EMA never posted takebacks of $100.00 (Medicare KY (CGS J15) $80.00, Medicare Supplement carriers $20.00): post them."
            in r["state_basis"]), r["state_basis"]
    assert f"{SUPP_EMA} also paid $100.00 too much: nothing to send for that, it has to ask." in r["state_basis"], r["state_basis"]


def test_m2_controls_two_other_insurers_or_one_holding_only_the_share_are_never_named(world, tmp_path):
    """Controls: (a) a third insurer also holds money on the claim ($30.00, none of its answers on file): Medicare is
    cleared, but which of the two others paid too much the 835s cannot say: nobody is named ('check who overpaid'), and no
    Medicare clock. Neither is a government plan, so whichever it was has to ask for its $130.00 (24 Dec 2026), and what
    is left to do is the $20.00 takeback EMA never posted. (b) The supplement paid the share once ($120.00 net) and EMA's
    contractual is $120.00 too high, so EMA shows a $120.00 credit nobody paid: Medicare's money is what it owed and the
    supplement's no more than the share: the credit is EMA's own posting to fix, nobody's money (25 Dec 2026: named
    'nobody', no longer 'check who overpaid'). On a leap day."""
    store, lg = world
    svc = D(2024, 2, 29)
    a, rows_a, ar_a = crossover(store, n=23, svc=svc, other_paid=30)
    b, rows_b, ar_b = crossover(store, n=24, svc=svc, supp_again=False, contractual=520)
    later_row = charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=_day(svc, 290), status="Payment Pending")
    load(store, lg, tmp_path, rows_a + rows_b + [later_row], ar_a + ar_b)
    run(store, today="2024-12-20")
    for cid in (a, b):
        r, ev = credit_item(store, cid)
        assert r["appeal_deadline"] is None and "Medicare expects" not in (r["state_basis"] or ""), (r["appeal_deadline"], r["state_basis"])
    ra, ea = credit_item(store, a)
    rb, eb = credit_item(store, b)
    assert ea["overpaid_by"] == "check who overpaid", (ea["overpaid_by"], ra["title"])
    assert ea["overpayer"]["payer"] is None and ea["overpayer"]["settled"] == {"Medicare KY (CGS J15)": 48000}, ea["overpayer"]
    assert eb["overpaid_by"] == "nobody" and eb["real_over"]["received_cents"] == [60000, 0] and eb["real_over"]["owed_cents"] == [48000, 12000], eb
    one_of = f"{SUPP_EMA} or {OTHER_EMA}"
    assert (ra["state_rule"], ra["shortfall_cents"], ea["insurer_asks"]) == \
        ("credit_unposted_takeback", 2000, {"cents": 13000, "by": [[one_of, 13000]]}), (brief([ra]), ea.get("insurer_asks"))
    assert f"{one_of} also paid $130.00 too much: nothing to send for that" in ra["state_basis"], ra["state_basis"]
    assert (rb["state_rule"], rb["shortfall_cents"], eb.get("insurer_asks")) == ("credit_posting_gap", 12000, None), brief([rb])
    assert "nobody paid too much" in rb["state_basis"] and "nothing is owed back" in rb["title"], (rb["state_basis"], rb["title"])


def test_m1_control_a_credit_with_no_takeback_left_unposted_keeps_emas_credit_as_its_amount(world, tmp_path):
    """Control: the supplement's second recoupment was never made (nothing left unposted): the supplement is named at EMA's
    whole credit, $120.00, the money it holds above the share, which it has to ask for itself (24 Dec 2026). Its words
    never say "check who overpaid paid more"."""
    store, lg = world
    cid = crossover_credit(store, lg, tmp_path, n=25, svc=D(2026, 2, 2), unposted=0)
    run(store, today="2026-12-01")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 12000 and r["shortfall_cents"] == 12000, (ev["credit_cents"], r["shortfall_cents"])
    assert ev["overpaid_by"] == SUPP_EMA and (r["work_state"], r["state_rule"]) == ("done", "insurer_has_to_ask"), (ev["overpaid_by"], r["state_rule"])
    assert ev["insurer_asks"]["cents"] == 12000 and r["appeal_deadline"] is None, (ev["insurer_asks"], r["appeal_deadline"])
    assert "takeback" not in r["state_basis"] and "who overpaid paid" not in r["state_basis"], r["state_basis"]


def test_m3_a_payment_taken_back_in_full_is_never_counted_as_held(world, tmp_path):
    """The first payer paid the claim twice under two claim numbers ($60.00 each) and took the first back in full by a
    recoupment naming it, which EMA never posted: EMA shows a $40.00 credit. The 835s hold one payment, the newest
    answer's: the payer owes nothing back (it was sized as $60.00 owed back, the payment already taken counted as held).
    The credit is the takeback EMA never posted: post it, nothing is owed back, and the list carries EMA's credit."""
    store, lg = world
    n, svc = 26, D(2026, 3, 2)
    cid = credit_claim(store, lg, tmp_path, n=n, svc=svc, twice=True)
    remit(store, trace=f"88300{n}05", paid_on=_day(svc, 70).isoformat(), plb=[("WO", f"PC{n}01 {cid}", 60)],
          claims=[{"pcn": F.claim_id(9), "last": "OTHERPATIENT", "lines": [ln("99212", 90, 50, [("CO", "45", 40)], svc=_day(svc, 60).isoformat())]}])
    run(store, today="2026-08-01")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 4000, ev
    assert ev["by_835"]["payer_over_cents"] == 0 and ev["insurance_over_cents"] == 0, ev.get("by_835")
    assert r["shortfall_cents"] == 4000 and "paid more than" not in r["title"], (r["shortfall_cents"], r["title"])
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_unposted_takeback"), (r["state_rule"], r["state_basis"])


def test_m3_control_both_payments_standing_still_owe_one_back(world, tmp_path):
    """Control: no recoupment: both $60.00 payments stand, so one of them ($60.00) is the payer's to ask for."""
    store, lg = world
    cid = credit_claim(store, lg, tmp_path, n=27, svc=D(2026, 3, 9), twice=True)
    run(store, today="2026-08-01")
    r, ev = credit_item(store, cid)
    assert ev["by_835"]["payer_over_cents"] == 6000 and r["shortfall_cents"] == 6000, (ev.get("by_835"), r["shortfall_cents"])
    assert r["state_rule"] == "insurer_has_to_ask" and ev["insurer_asks"]["cents"] == 6000, (r["state_rule"], ev.get("insurer_asks"))


MEDICARE_IN_EMA = "Medicare of Indiana - J8"
ANTHEM_EMA, AETNA_835, AETNA_EMA = "Anthem Blue Cross", "AETNA", "Aetna"
LIFE_EMA = "Testmark Life Insurance"            # a carrier the payer table does not know (kind 'other')
SHARE = [("CO", "45", 400), ("PR", "2", 120)]


def answer(store, n, svc, *, k=1, status="19", paid=480, after=19, payer=MEDICARE_835, icn=None, lines=None):
    """One remittance of the first payer answering the claim: by default it paid $480.00 of $1,000.00 (CO-45 $400.00,
    and PR-2 $120.00, the share it left on the patient). A negative `paid` with status 22 takes that answer back."""
    adj = SHARE if paid >= 0 else [(g, r, -a) for g, r, a in SHARE]
    remit(store, trace=f"88700{n}{k:02d}", paid_on=_day(svc, after).isoformat(), payer=payer, claims=[
        {"pcn": F.claim_id(n), "icn": icn or f"AN{n}{k:02d}", "status": status,
         "lines": lines or [ln("17311", 1000 if paid >= 0 else -1000, paid, adj, svc=svc.isoformat())]}])


def ema_claim(n, svc, others, *, first=MEDICARE_EMA, first_paid=480, contractual=400, primary=None, secondary=None, unanswered=()):
    """EMA's side of the claim: the $1,000.00 charge and its contractual, the first payer's money posted against its
    first 835, and each (payer, dollars) of `others` as a posting of its own (none of their answers on file). EMA
    registers `primary` (by default the first payer) and `secondary` (by default the first of the others) as the claim's
    insurance. unanswered: (code, dollars) of more lines EMA wrote down in full that no 835 answered."""
    link = F.link_no(n)
    m = {"primary": primary or first, "secondary": secondary or (others[0][0] if others else SUPP_EMA)}
    rows = [charge(link, "17311", 1000, svc=svc, contractual=contractual, **m)]
    rows += [charge(link, code, dollars, svc=svc, contractual=dollars, **m) for code, dollars in unanswered]
    if first_paid:
        rows.append(pay(link, f"88700{n}01", first_paid, "17311", svc=svc, posted=_day(svc, 21), payer=first, **m))
    for j, (who, dollars) in enumerate(others):
        rows.append(pay(link, f"OT{n}{j:02d}", dollars, "17311", svc=svc, posted=_day(svc, 40 + j), payer=who, **m))
    return rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=svc, current=0, aging=_day(svc, 120))]


def load_claims(store, lg, tmp_path, built, svc):
    rows = [r for b in built for r in b[0]] + [charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=_day(svc, 290),
                                                      status="Payment Pending")]
    load(store, lg, tmp_path, rows, [a for b in built for a in b[1]])


def medicare_kept(store, cid, why):
    """Today's naming stands: Medicare, the payer holding the most money, named, with its 60 days; nobody cleared."""
    r, ev = credit_item(store, cid)
    assert ev["overpaid_by"] == "Medicare KY (CGS J15)" and "overpayer" not in ev, (why, ev["overpaid_by"], ev.get("overpayer"))
    assert r["appeal_deadline"] and "Medicare expects its overpayment" in r["deadline_basis"], (why, r["deadline_basis"])
    return r, ev


def test_m2_controls_medicare_is_cleared_only_when_its_answers_reversals_and_standing_payments_all_agree(world, tmp_path):
    """Controls: in each claim the supplement holds $240.00 against the $120.00 share (it would be named, as in the
    judged list, were Medicare cleared), and one of Medicare's checks fails, so today's naming and Medicare's 60 days
    stand: (a) a line of the claim Medicare never answered; (b) Medicare's answer carries a negative line of its own;
    (c) a reversal that takes back nothing; (d) Medicare's newest answer is a second payer's (status 2); (e) a reversal
    after Medicare's newest answer whose claim number is no answer's, so nothing says which one it takes back; (f) Medicare
    paid the claim twice and both payments stand (EMA posted one): it overpaid, by its own 835s. The number tells (24 Dec
    2026): (g) is (e) with the first answer's own number on the reversal. The second stands at the $480.00 it owed, which is
    what EMA holds, so Medicare is cleared and the $120.00 is the supplement's to ask for."""
    store, lg = world
    svc = D(2025, 10, 6)
    supp = [(SUPP_EMA, 120), (SUPP_EMA, 120)]
    built = []
    for n in (41, 42, 43, 44, 45, 46, 47):
        if n == 42:
            answer(store, n, svc, lines=[ln("17311", 1000, 480, SHARE, svc=svc.isoformat()),
                                         ln("17311", 0, -50, [("CO", "45", 50)], svc=svc.isoformat())])
        elif n == 44:
            answer(store, n, svc, status="2")
        else:
            answer(store, n, svc)
        if n == 43:
            answer(store, n, svc, k=2, status="22", paid=0, after=60, icn=f"AN{n}01",
                   lines=[ln("17311", -1000, 0, [("CO", "45", -1000)], svc=svc.isoformat())])
        if n in (45, 46, 47):
            answer(store, n, svc, k=2, after=30)                       # the same claim paid again under another number
        if n in (45, 47):
            answer(store, n, svc, k=3, status="22", paid=-480, after=150, icn=f"AN{n}{'01' if n == 47 else '77'}")
        built.append(ema_claim(n, svc, supp, first_paid=430 if n == 42 else 480, unanswered=[("17312", 500)] if n == 41 else ()))
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today="2026-06-01")
    for n, why in zip((41, 42, 43, 44, 45, 46), "abcdef"):
        medicare_kept(store, F.claim_id(n), why)
    cleared_for_supplement(store, F.claim_id(47), credit=12000, settled=48000, share=12000, held=24000)


def cleared_for_supplement(store, cid, *, credit, settled, share, held):
    """Medicare is cleared and the supplement named, at EMA's credit, with no Medicare clock: the supplement's to ask for."""
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == credit and r["shortfall_cents"] == credit, (cid, ev["credit_cents"], r["shortfall_cents"])
    assert (r["work_state"], r["state_rule"]) == ("done", "insurer_has_to_ask"), (cid, r["state_rule"], r["state_basis"])
    assert ev["overpaid_by"] == SUPP_EMA, (cid, ev["overpaid_by"], ev.get("overpayer"))
    who = ev["overpayer"]
    assert who["settled"] == {"Medicare KY (CGS J15)": settled} and who["share_cents"] == share, (cid, who)
    assert (who["payer"], who["kind"], who["ema_cents"]) == (SUPP_EMA, "supplement", held), (cid, who)
    assert r["appeal_deadline"] is None and "Medicare expects" not in r["state_basis"], (cid, r["appeal_deadline"], r["state_basis"])


def test_m2_a_reversal_is_read_by_the_money_it_takes_back_not_by_a_zero_line(world, tmp_path):
    """Medicare is cleared by the money of its 835s, never by the look of a line (the judged list of 3 Dec 2026: 34 real
    items kept Medicare's naming and clock only because a full reversal restated a line Medicare had paid nothing on).
    (a) Medicare answered 17311 ($480.00) and denied 17312 (CO-97, $0.00); one remittance then reversed the whole answer,
    17312 at the $0.00 it held, and paid both lines on the reprocessing ($480.00 and $200.00). Its standing payments,
    $680.00, are what its newest answer paid and EMA holds just that: it is cleared, and the supplement, holding twice the
    $170.00 share, is named with no Medicare clock. (c) A later answer of Medicare's took its first payment back with a
    negative line of its own, and a third paid again: its 835s net to the $480.00 it owed, EMA holds that, and it is
    cleared. Control (b): a reversal sent without the amount of a line Medicare paid, beside the repayment in the same
    remittance: both payments stand by Medicare's own 835s ($960.00 against the $480.00 its newest answer paid), so it is
    not cleared, and today's naming and Medicare's 60 days stand."""
    store, lg = world
    svc = D(2025, 6, 2)
    day = svc.isoformat()
    neg = [(g, r, -a) for g, r, a in SHARE]
    m = {"primary": MEDICARE_EMA, "secondary": SUPP_EMA}
    remit(store, trace="887008101", paid_on=_day(svc, 19).isoformat(), payer=MEDICARE_835, claims=[
        {"pcn": F.claim_id(81), "icn": "AN8101", "status": "19",
         "lines": [ln("17311", 1000, 480, SHARE, svc=day), ln("17312", 500, 0, [("CO", "97", 500)], svc=day)]}])
    remit(store, trace="887008102", paid_on=_day(svc, 100).isoformat(), payer=MEDICARE_835, claims=[
        {"pcn": F.claim_id(81), "icn": "AN8101", "status": "22",
         "lines": [ln("17311", -1000, -480, neg, svc=day), ln("17312", -500, 0, [("CO", "97", -500)], svc=day)]},
        {"pcn": F.claim_id(81), "icn": "AN8102", "status": "19",
         "lines": [ln("17311", 1000, 480, SHARE, svc=day), ln("17312", 500, 200, [("CO", "45", 250), ("PR", "2", 50)], svc=day)]}])
    link = F.link_no(81)
    rows = [charge(link, "17311", 1000, svc=svc, contractual=400, **m), charge(link, "17312", 500, svc=svc, contractual=250, **m),
            pay(link, "887008101", 480, "17311", svc=svc, posted=_day(svc, 21), payer=MEDICARE_EMA, **m),
            pay(link, "887008102", 200, "17312", svc=svc, posted=_day(svc, 102), payer=MEDICARE_EMA, **m)]
    for j in range(2):                     # the supplement paid the share ($120.00 and $50.00) twice
        rows += [pay(link, f"OT81{j:02d}", 120, "17311", svc=svc, posted=_day(svc, 40 + j), payer=SUPP_EMA, **m),
                 pay(link, f"OT81{j:02d}", 50, "17312", svc=svc, posted=_day(svc, 40 + j), payer=SUPP_EMA, **m)]
    built = [(rows, [F.ar_row(claim=F.claim_id(81), link=link, svc=svc, current=0, aging=_day(svc, 120))])]
    # (b) a reversal that restates 17311 without the $480.00 it paid, and the repayment beside it
    answer(store, 82, svc)
    remit(store, trace="887008202", paid_on=_day(svc, 100).isoformat(), payer=MEDICARE_835, claims=[
        {"pcn": F.claim_id(82), "icn": "AN8201", "status": "22", "lines": [ln("17311", -1000, 0, [("CO", "45", -1000)], svc=day)]},
        {"pcn": F.claim_id(82), "icn": "AN8202", "status": "19", "lines": [ln("17311", 1000, 480, SHARE, svc=day)]}])
    built.append(ema_claim(82, svc, [(SUPP_EMA, 120), (SUPP_EMA, 120)]))
    # (c) taken back by a negative line of a later answer, then paid again; EMA posted all three
    answer(store, 83, svc)
    answer(store, 83, svc, k=2, paid=-480, after=40, lines=[ln("17311", -1000, -480, neg, svc=day)])
    answer(store, 83, svc, k=3, after=60)
    rows, ar = ema_claim(83, svc, [(SUPP_EMA, 120), (SUPP_EMA, 120)])
    link = F.link_no(83)
    rows += [pay(link, "887008302", -480, "17311", svc=svc, posted=_day(svc, 42), payer=MEDICARE_EMA, **m),
             pay(link, "887008303", 480, "17311", svc=svc, posted=_day(svc, 62), payer=MEDICARE_EMA, **m)]
    built.append((rows, ar))
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today="2026-03-02")
    cleared_for_supplement(store, F.claim_id(81), credit=17000, settled=68000, share=17000, held=34000)
    medicare_kept(store, F.claim_id(82), "b")
    cleared_for_supplement(store, F.claim_id(83), credit=12000, settled=48000, share=12000, held=24000)


def test_m2_controls_no_other_insurer_another_medicare_or_the_registered_primary_keep_todays_naming(world, tmp_path):
    """Controls where Medicare is cleared by its 835s and EMA, yet no other payer can be named in its place, so today's
    naming and Medicare's 60 days stand: (b) another Medicare contractor holds money beside the supplement: its
    money is Medicare's too; (c) the plan holding twice the share is the one EMA registers as the claim's primary
    insurance (Medicare as its second): Medicare's own payment may be the one owed back. And (a) no other insurer holds money:
    Medicare took its first answer back and paid again at the corrected amount, which is all that stands, and EMA wrote $300.00
    too much off. Nobody paid too much, so nobody is named and no 60 days run (25 Dec 2026: Medicare was named for the $180.00
    EMA shows, 'if an insurer was paid too much it is Medicare'). Across a year end."""
    store, lg = world
    svc = D(2025, 12, 31)
    answer(store, 51, svc, paid=400, lines=[ln("17311", 1000, 400, [("CO", "45", 500), ("PR", "2", 100)], svc=svc.isoformat())])
    remit(store, trace="887005102", paid_on=_day(svc, 100).isoformat(), payer=MEDICARE_835, claims=[
        {"pcn": F.claim_id(51), "icn": "AN5101", "status": "22",
         "lines": [ln("17311", -1000, -400, [("CO", "45", -500), ("PR", "2", -100)], svc=svc.isoformat())]},
        {"pcn": F.claim_id(51), "icn": "AN5102", "status": "19", "lines": [ln("17311", 1000, 480, SHARE, svc=svc.isoformat())]}])
    for n in (52, 53):
        answer(store, n, svc)
    built = [ema_claim(51, svc, [], contractual=700),
             ema_claim(52, svc, [(MEDICARE_IN_EMA, 120), (SUPP_EMA, 120)]),
             ema_claim(53, svc, [(ANTHEM_EMA, 120), (ANTHEM_EMA, 120)], primary=ANTHEM_EMA, secondary=MEDICARE_EMA)]
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today="2026-05-01")
    r, ev = credit_item(store, F.claim_id(51))
    assert ev["credit_cents"] == 18000 and ev["overpaid_by"] == "nobody" and ev["real_over"]["owed_cents"] == [48000, 12000], ev
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "credit_posting_gap", 18000), brief([r])
    assert r["appeal_deadline"] is None and "Medicare" not in r["state_basis"], (r["deadline_basis"], r["state_basis"])
    medicare_kept(store, F.claim_id(52), "b")
    r, ev = credit_item(store, F.claim_id(53))
    assert ev["overpaid_by"] == "Medicare KY (CGS J15)" and "overpayer" not in ev, (ev["overpaid_by"], ev.get("overpayer"))


def test_m2_a_payer_that_paid_beside_medicare_more_than_a_second_payer_could_owe_is_never_named(world, tmp_path):
    """Beside a cleared Medicare, a plan that holds more than twice the share, and not a whole number of shares, paid as
    a first payer would: it may be the patient's primary insurance (Medicare's own payment then the one owed back), so it
    is never named and Medicare's 60 days stand. A plan within that (twice the share), a carrier holding a whole number
    of shares, and a supplement whatever it holds (it is never first to Medicare) are named, with no Medicare clock.
    On a leap day."""
    store, lg = world
    svc = D(2024, 2, 29)
    cases = {61: [(ANTHEM_EMA, 120), (ANTHEM_EMA, 120)],      # twice the share: named
             62: [(ANTHEM_EMA, 350)],                         # 2.9 shares: paid as a first payer would
             63: [(SUPP_EMA, 350)],                           # a supplement: named whatever it holds
             64: [(LIFE_EMA, 120)] * 4,                       # four shares exactly: named
             65: [(LIFE_EMA, 420)]}                           # 3.5 shares: never named
    for n in cases:
        answer(store, n, svc)
    load_claims(store, lg, tmp_path, [ema_claim(n, svc, o) for n, o in cases.items()], svc)
    run(store, today="2024-09-03")
    for n, (payer, kind, credit) in {61: ("Anthem / BCBS", "commercial", 12000), 63: (SUPP_EMA, "supplement", 23000),
                                     64: (LIFE_EMA, "other", 36000)}.items():
        r, ev = credit_item(store, F.claim_id(n))
        assert ev["overpaid_by"] == payer and ev["overpayer"]["kind"] == kind, (n, ev["overpaid_by"], ev.get("overpayer"))
        assert ev["credit_cents"] == credit and r["shortfall_cents"] == credit, (n, ev["credit_cents"], r["shortfall_cents"])
        assert r["appeal_deadline"] is None and "Medicare expects" not in r["state_basis"], (n, r["appeal_deadline"], r["state_basis"])
    for n in (62, 65):
        medicare_kept(store, F.claim_id(n), n)


def test_m2_beside_a_first_payer_other_than_medicare_the_registered_second_insurer_is_named(world, tmp_path):
    """Beside a first payer that is not Medicare (no 60-day clock at stake), the one other insurer holding money above
    the share is named even where it paid like a first payer (here EMA's registered second insurance): Aetna's 835s and
    EMA clear Aetna, and Anthem holds $350.00 against Aetna's $120.00 share. Control: EMA registers
    Anthem as the claim's primary insurance; nobody is cleared in its favour, and today's naming (Aetna) stands."""
    store, lg = world
    svc = D(2026, 1, 15)
    for n in (71, 72):
        answer(store, n, svc, status="1", payer=AETNA_835)
    built = [ema_claim(71, svc, [(ANTHEM_EMA, 350)], first=AETNA_EMA),
             ema_claim(72, svc, [(ANTHEM_EMA, 350)], first=AETNA_EMA, primary=ANTHEM_EMA, secondary=AETNA_EMA)]
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today="2026-07-01")
    r, ev = credit_item(store, F.claim_id(71))
    assert ev["overpaid_by"] == "Anthem / BCBS" and ev["overpayer"]["settled"] == {"Aetna": 48000}, (ev["overpaid_by"], ev.get("overpayer"))
    assert r["appeal_deadline"] is None and ev["credit_cents"] == 23000, (r["appeal_deadline"], ev["credit_cents"])
    r, ev = credit_item(store, F.claim_id(72))
    assert ev["overpaid_by"] == "Aetna" and "overpayer" not in ev, (ev["overpaid_by"], ev.get("overpayer"))


def test_the_credit_rules_live_in_files_whose_change_reanalyses_the_archive():
    """The naming and the sizing are detection rules (once.py, detect.py): a change to either changes the rules version."""
    from remitwatch import detect
    assert {"once.py", "detect.py"} <= set(detect.RULE_FILES), detect.RULE_FILES


# ------------------------------------------------- #674: the payer named, the item's payer fields and Medicare's clock
MEDIGAP_835, MEDIGAP_EMA = "MEDIGAP TEST MUTUAL", "Medigap Test Mutual"     # another carrier of the supplement group
DEDUCTIBLE = [("CO", "45", 500), ("PR", "1", 300), ("PR", "2", 120)]         # Medicare paid $80.00 of its $500.00 allowed
SUPP_FIELDS = (SUPP_EMA, "Medicare Supplement carriers", "supplement")
MEDICARE_FIELDS = ("Medicare KY (CGS J15)", "Medicare KY (CGS J15)", "medicare")


def named(store, cid, who, fields, *, clock):
    """The item names `who`, carries the payer, group and kind `fields`, and Medicare's 60 days only when `clock`."""
    r, ev = credit_item(store, cid)
    assert ev["overpaid_by"] == who, (cid, ev["overpaid_by"], ev.get("overpayer"), ev.get("medicare_kept"))
    assert (r["payer_name"], r["payer_group"], r["payer_kind"]) == fields, (cid, r["payer_name"], r["payer_group"], r["payer_kind"])
    if clock:
        assert r["appeal_deadline"] and "Medicare expects its overpayment" in (r["deadline_basis"] or ""), (cid, r["deadline_basis"])
        assert "Medicare expects it back by" in (r["state_basis"] or ""), (cid, r["state_basis"])
    else:
        assert r["appeal_deadline"] is None and "Medicare expects" not in (r["deadline_basis"] or ""), (cid, r["appeal_deadline"])
        assert "Medicare expects" not in (r["state_basis"] or ""), (cid, r["state_basis"])
    return r, ev


def test_n1_n2_the_payer_named_on_emas_money_brings_its_own_group_kind_and_clock(world, tmp_path):
    """#674 (sweep 3): the payer a credit names from EMA's money, and the item's payer group and kind and Medicare's 60
    days, are that payer's, never those of the plan EMA registers the claim to (EMA's lines). (a) Medicare paid $80.00 (its
    $500.00 allowed mostly on the deductible, $420.00 left on the patient) and EMA holds just that; the supplement paid the
    $420.00 twice and holds the most money. The item named the supplement group's label ('Medicare Supplement carriers', a
    group of many carriers) with Medicare's group, kind and 60 days. Medicare is cleared by its 835s and EMA, and the
    supplement is named by its own name, with its group and kind and no Medicare clock. (b) Medicare put the whole allowed
    on the deductible and paid nothing; the supplement paid it twice: the same. (c) EMA registers the claim to a commercial
    plan and Medicare's money holds the credit (posted twice, none of its 835s on file): Medicare was named with the plan's
    group and kind and no clock; it is named with its own, and its 60 days run. Across a year end."""
    store, lg = world
    svc = D(2025, 12, 29)
    day = svc.isoformat()
    answer(store, 31, svc, lines=[ln("17311", 1000, 80, DEDUCTIBLE, svc=day)])
    answer(store, 32, svc, lines=[ln("17311", 1000, 0, [("CO", "45", 500), ("PR", "1", 500)], svc=day)])
    built = [ema_claim(31, svc, [(SUPP_EMA, 420), (SUPP_EMA, 420)], first_paid=80, contractual=500),
             ema_claim(32, svc, [(SUPP_EMA, 500), (SUPP_EMA, 500)], first_paid=0, contractual=500),
             ema_claim(33, svc, [(MEDICARE_EMA, 480)], primary=ANTHEM_EMA, secondary=MEDICARE_EMA)]
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today="2026-06-01")
    r, ev = named(store, F.claim_id(31), SUPP_EMA, SUPP_FIELDS, clock=False)
    assert ev["credit_cents"] == 42000 and r["shortfall_cents"] == 42000, (ev["credit_cents"], r["shortfall_cents"])
    assert ev["overpayer"]["settled"] == {"Medicare KY (CGS J15)": 8000} and ev["overpayer"]["share_cents"] == 42000, ev["overpayer"]
    assert r["title"].startswith(f"Credit of $420.00: {SUPP_EMA} paid more than this claim was owed"), r["title"]
    r, ev = named(store, F.claim_id(32), SUPP_EMA, SUPP_FIELDS, clock=False)
    assert ev["credit_cents"] == 50000 and "carriers" not in r["title"], (ev["credit_cents"], r["title"])
    r, ev = named(store, F.claim_id(33), "Medicare KY (CGS J15)", MEDICARE_FIELDS, clock=True)
    assert ev["credit_cents"] == 36000 and "Medicare expects its overpayment ($360.00)" in r["deadline_basis"], r["deadline_basis"]


def test_n3_a_carrier_of_a_group_of_many_is_named_by_its_name_where_the_835s_size_the_credit(world, tmp_path):
    """#674: where the payers' 835s size the credit (once.credit_by_835), the carriers of a group of many are one company
    (the judged list's supplement sent its 835s under its old name and its new one), and the item named the group's label
    ('Medicare Supplement carriers paid more than this claim was owed') with the group and kind of the plan EMA registers
    the claim to (Medicare). The supplement paid the $120.00 share twice, once under each name, and EMA posted both under
    its one name: that carrier is named, with its group and kind, and no Medicare clock. Control: EMA posted the two
    payments under two carriers of the group: the 835s cannot say which holds the money, so the group's label stays
    (with its own group and kind). On a leap day."""
    store, lg = world
    svc = D(2024, 2, 29)
    day = svc.isoformat()
    m = {"primary": MEDICARE_EMA, "secondary": SUPP_EMA}
    built = []
    for n, second in ((36, SUPP_EMA), (37, MEDIGAP_EMA)):
        answer(store, n, svc)
        for k, (payer, after) in enumerate(((SUPP_835, 30), (MEDIGAP_835, 60))):
            remit(store, trace=f"88900{n}{k:02d}", paid_on=_day(svc, after).isoformat(), payer=payer, claims=[
                {"pcn": F.claim_id(n), "icn": f"SP{n}{k:02d}", "status": "2", "lines": [ln("17311", 1000, 120, [("OA", "23", 880)], svc=day)]}])
        rows, ar = ema_claim(n, svc, [])
        link = F.link_no(n)
        rows += [pay(link, f"88900{n}00", 120, "17311", svc=svc, posted=_day(svc, 32), payer=SUPP_EMA, **m),
                 pay(link, f"88900{n}01", 120, "17311", svc=svc, posted=_day(svc, 62), payer=second, **m)]
        built.append((rows, ar))
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today="2024-09-03")
    r, ev = named(store, F.claim_id(36), SUPP_EMA, SUPP_FIELDS, clock=False)
    assert ev["by_835"]["payer_over_cents"] == 12000 and ev["by_835"]["payer"] == SUPP_EMA, ev["by_835"]
    assert r["title"].startswith(f"Credit of $120.00: {SUPP_EMA} paid more than this claim was owed"), r["title"]
    label = "Medicare Supplement carriers"
    r, ev = named(store, F.claim_id(37), label, (label, label, "supplement"), clock=False)
    assert ev["by_835"]["payer_over_cents"] == 12000 and ev["by_835"]["payer"] == label, ev["by_835"]


def test_n4_a_credit_made_only_of_takebacks_emas_never_posted_says_so_and_runs_no_clock(world, tmp_path):
    """#674: a credit made only of takebacks EMA never posted is a posting to make, and nothing is owed back (states:
    credit_unposted_takeback). Its title said '<payer> paid more than this claim was owed', and where Medicare was named
    the item kept Medicare's 60 days and the Work page's due date. (a) The supplement took its second payment of the share
    back by a recoupment EMA never posted: EMA's $120.00 credit is that takeback (the supplement named). (b) EMA posted
    Medicare's correction check twice, $80.00 above its 835s, and nothing else (Medicare named). (c) Both, with the
    supplement's recoupment: the takebacks of two payers. The title says what it is, and no clock or due date stands.
    Across a year end."""
    store, lg = world
    svc = D(2025, 12, 31)
    a, rows_a, ar_a = crossover(store, n=34, svc=svc, unposted=120)
    b, rows_b, ar_b = crossover(store, n=35, svc=svc, supp_again=False, ema_medicare_again=80)
    c, rows_c, ar_c = crossover(store, n=38, svc=svc, unposted=120, ema_medicare_again=80)
    later = charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=_day(svc, 290), status="Payment Pending")
    load(store, lg, tmp_path, rows_a + rows_b + rows_c + [later], ar_a + ar_b + ar_c)
    run(store, today="2026-11-16")
    for cid, credit, words in ((a, "$120.00", "a takeback EMA never posted"), (b, "$80.00", "a takeback EMA never posted"),
                               (c, "$200.00", "takebacks EMA never posted")):
        r, ev = credit_item(store, cid)
        assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_unposted_takeback"), (cid, r["state_rule"], r["state_basis"])
        assert r["title"].startswith(f"Credit of {credit}: {words}; nothing is owed back ("), (cid, r["title"])
        assert (r["appeal_deadline"], r["legal_deadline"], r["deadline_basis"], r["closes_on"]) == (None, None, None, None), \
            (cid, r["appeal_deadline"], r["legal_deadline"], r["deadline_basis"], r["closes_on"])
        assert "Medicare expects" not in r["state_basis"], (cid, r["state_basis"])
    from remitwatch import states
    fid = credit_item(store, b)[0]["finding_id"]
    store.conn.row_factory = sqlite3.Row
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    st = states.state_of(store.conn, f, today="2026-11-16")
    store.conn.row_factory = None
    assert st["rule"] == "credit_unposted_takeback" and not st.get("deadline") and not st.get("last_window"), (st.get("deadline"), st.get("last_window"))


def test_n5_controls_medicare_money_its_835s_do_not_clear_keeps_its_clock_beside_a_larger_holder(world, tmp_path):
    """Controls (#674): Medicare's 60 days stand wherever Medicare holds money its own 835s do not clear, even when another
    payer holds more: nobody is named ('check who overpaid'), the item carries Medicare's group and kind, and its proof
    says why. (a) EMA posted Medicare's $80.00 twice ($80.00 above its 835s); the supplement paid the $420.00 share twice.
    (b) Medicare's 835s and EMA agree, but beside it a commercial plan holds $700.00 (5.8 shares: paid as a first payer
    would, so Medicare's own payment may be the one owed back under the Medicare Secondary Payer rules). On a leap day."""
    store, lg = world
    svc = D(2024, 2, 29)
    day = svc.isoformat()
    answer(store, 39, svc, lines=[ln("17311", 1000, 80, DEDUCTIBLE, svc=day)])
    answer(store, 40, svc)
    rows, ar = ema_claim(39, svc, [(SUPP_EMA, 420), (SUPP_EMA, 420)], first_paid=80, contractual=500)
    rows.append(pay(F.link_no(39), "887003901", 80, "17311", svc=svc, posted=_day(svc, 25), payer=MEDICARE_EMA,
                    primary=MEDICARE_EMA, secondary=SUPP_EMA))
    built = [(rows, ar), ema_claim(40, svc, [(ANTHEM_EMA, 700)])]
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today="2024-09-03")
    for n, held in ((39, 16000), (40, 48000)):
        r, ev = named(store, F.claim_id(n), "check who overpaid", MEDICARE_FIELDS, clock=True)
        assert r["title"].startswith("Credit of ") and "check who overpaid this claim" in r["title"], (n, r["title"])
        assert ev["medicare_kept"] == {"payer": "Medicare KY (CGS J15)", "ema_cents": held}, (n, ev.get("medicare_kept"))
        assert "overpayer" not in ev, (n, ev.get("overpayer"))
        from remitwatch import states
        store.conn.row_factory = sqlite3.Row
        f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (r["finding_id"],)).fetchone())
        proof = [x["text"] for x in states.state_of(store.conn, f, today="2024-09-03")["evidence"] if x.get("kind") == "proof"]
        store.conn.row_factory = None
        assert any(t.startswith("Medicare KY (CGS J15) holds ") and "its 60 days stand" in t for t in proof), (n, proof)


# ------------------------------------------------- #675: a payer's takebacks count only what EMA still holds of its money
BCBS = "Anthem / BCBS"
SHARE_LINE = [("CO", "45", 400), ("PR", "2", 120)]


MEDICAID_835, MEDICAID_EMA, MEDICAID = "KENTUCKY MEDICAID", "Medicaid of Kentucky", "Medicaid KY"


def bcbs_answer(store, n, svc, k, after, *, icn=None, status="1", sign=1, plb=(), others=False, payer="BLUE CROSS TEST"):
    """A remittance of BLUE CROSS TEST (Anthem / BCBS), check k of claim n, `after` days after the service: by default it
    pays the claim $480.00 of $1,000.00 (CO-45 $400.00, PR-2 $120.00); sign -1 reverses that answer (status 22). plb:
    its provider-level adjustments, (reason, reference, dollars). others: the check pays another patient's claim instead
    (a recoupment naming this claim is taken from it). payer: another payer answers instead."""
    if others:
        claims = [{"pcn": F.claim_id(9), "last": "OTHERPATIENT",
                   "lines": [ln("99213", 600, 500, [("CO", "45", 100)], svc=_day(svc, after - 20).isoformat())]}]
    else:
        claims = [{"pcn": F.claim_id(n), "icn": icn or f"BX{n}{k:02d}", "status": status,
                   "lines": [ln("17311", 1000 * sign, 480 * sign, [(g, r, a * sign) for g, r, a in SHARE_LINE], svc=svc.isoformat())]}]
    remit(store, trace=f"88900{n}{k:02d}", paid_on=_day(svc, after).isoformat(), plb=list(plb), claims=claims, payer=payer)


def bcbs_ema(n, svc, pays, *, contractual=400, patient=120, others=(), payer=F.PAYERS["bcbs"]):
    """EMA's side: the $1,000.00 charge, its contractual and the patient's payment, and each (check k, dollars, days after
    the service) of `pays` posted from the payer under that check's number; each (payer, dollars) of `others` posted from
    another insurer (none of its answers on file). EMA registers the payer first and Testcare Health second."""
    link = F.link_no(n)
    m = {"primary": payer, "secondary": OTHER_EMA}
    rows = [charge(link, "17311", 1000, svc=svc, contractual=contractual, pat_paid=patient, **m)]
    rows += [pay(link, f"88900{n}{k:02d}", dollars, "17311", svc=svc, posted=_day(svc, after), payer=payer, **m) for k, dollars, after in pays]
    rows += [pay(link, f"OT{n}{j:02d}", dollars, "17311", svc=svc, posted=_day(svc, 45 + j), payer=who, **m)
             for j, (who, dollars) in enumerate(others)]
    return rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=svc, current=0, aging=_day(svc, 160))]


def credit_state(store, cid, today):
    """The credit item, its evidence and its state as states.state_of decides it today."""
    from remitwatch import states
    r, ev = credit_item(store, cid)
    store.conn.row_factory = sqlite3.Row
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (r["finding_id"],)).fetchone())
    st = states.state_of(store.conn, f, today=today)
    store.conn.row_factory = None
    return r, ev, st


def proof_texts(st):
    return [x["text"] for x in st.get("evidence") or [] if x.get("kind") == "proof"]


def test_o1_a_reversal_recouped_by_later_takebacks_counts_only_the_recoupment_ema_never_booked(world, tmp_path):
    """#675 (the judged list of 4 Dec 2026): the payer paid the claim twice ($480.00 under each of two claim numbers),
    reversed the second payment on a remittance that carried the negative balance forward (FB), and recouped it later by
    two provider-level adjustments naming the claim, WO $300.00 and then WO $180.00. EMA posted both payments and the
    first recoupment, never the second: EMA's $180.00 credit is that recoupment. It was read as the whole reversal, $480.00
    EMA never posted (nothing in EMA under the reversal's own check), and the next step said to post the reversal as the
    835 shows it: that would take $480.00 back again, $300.00 of it already posted. The payer's 835s leave it $480.00 and
    EMA holds $660.00 of its money: $180.00 is still to post, the recoupment EMA never booked. Control (b): EMA booked
    neither recoupment: it holds $960.00, and the reversal's $480.00 is all still to post, as before. Across a year end."""
    store, lg = world
    svc = D(2025, 12, 29)
    built = []
    for n, booked in ((51, True), (52, False)):
        bcbs_answer(store, n, svc, 1, 19)
        bcbs_answer(store, n, svc, 2, 33)
        bcbs_answer(store, n, svc, 3, 90, icn=f"BX{n}02", status="22", sign=-1, plb=[("FB", f"BX{n}02 {F.claim_id(n)}", -480)])
        bcbs_answer(store, n, svc, 4, 120, others=True, plb=[("WO", f"BX{n}02 {F.claim_id(n)}", 300)])
        bcbs_answer(store, n, svc, 5, 150, others=True, plb=[("WO", f"BX{n}02 {F.claim_id(n)}", 180)])
        built.append(bcbs_ema(n, svc, [(1, 480, 21), (2, 480, 35)] + ([(4, -300, 122)] if booked else [])))
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today="2026-07-01")
    from remitwatch import story
    r, ev, st = credit_state(store, F.claim_id(51), "2026-07-01")
    assert ev["credit_cents"] == 18000 and st["rule"] == "credit_unposted_takeback", (ev["credit_cents"], st["rule"], st["state_basis"])
    tb = st["takeback"]
    assert tb["cents"] == 18000 and [(x["kind"], x["cents"]) for x in tb["rows"]] == [("plb", 18000)], tb
    assert r["title"].startswith("Credit of $180.00: a takeback EMA never posted; nothing is owed back ("), r["title"]
    cut = f"{BCBS}'s 835s leave it $480.00 on this claim and EMA holds $660.00 of its money: only $180.00 of its $480.00 in takebacks is still to post"
    assert cut in proof_texts(st), proof_texts(st)
    nxt = story.explain(store.conn, r["finding_id"], today="2026-07-01")["next_step"]
    assert "$180.00" in nxt["action"] and "$480.00" not in nxt["action"], nxt["action"]
    assert any(s.startswith(f"Post $180.00 from {BCBS} as a negative payment on this claim, under the check that took it back") for s in nxt["steps"]), nxt["steps"]
    assert not any(s.startswith("Post the reversal as the 835 shows it") for s in nxt["steps"]), nxt["steps"]
    # the drawer's balance line says the same $180.00: EMA posted $300.00 of the reversal under the first recoupment's check
    bal = story.explain(store.conn, r["finding_id"], today="2026-07-01")["story"]["balance"]
    assert bal["gap_cents"] == 18000, (bal["gap_cents"], [g["cause"] for g in bal.get("gap_items") or []])
    assert any("EMA posted $300.00 of it under the check of a later recoupment, and not the other $180.00" in g["cause"]
               for g in bal["gap_items"]), [g["cause"] for g in bal["gap_items"]]
    r, ev, st = credit_state(store, F.claim_id(52), "2026-07-01")
    assert ev["credit_cents"] == 48000 and st["rule"] == "credit_unposted_takeback", (ev["credit_cents"], st["rule"], st["state_basis"])
    assert [(x["kind"], x["cents"]) for x in st["takeback"]["rows"]] == [("reversal", 48000)], st["takeback"]
    assert not any("in takebacks is still to post" in t for t in proof_texts(st)), proof_texts(st)
    bal = story.explain(store.conn, r["finding_id"], today="2026-07-01")["story"]["balance"]
    assert bal["gap_cents"] == 48000, (bal["gap_cents"], [g["cause"] for g in bal.get("gap_items") or []])


def test_o4_a_refund_the_practice_sent_is_no_takeback_ema_booked(world, tmp_path):
    """#675 (control): the o1 claim, but EMA's $300.00 takeback is a refund the practice sent, posted under its own check
    number (no 835 carries it), and the payer recouped all of its $480.00 as well. The cap read the refund as the
    payer's takeback EMA booked, counted only $180.00 of the reversal as still to post, and once that was posted EMA
    would match the 835s: the $300.00 the payer recovered twice would never show. A takeback EMA posted under a number
    no 835 carries is money that went back outside the 835s: the reversal's $480.00 is all still to post, as before
    #675, and the drawer's balance line says the same. On the last day of a year."""
    store, lg = world
    n, svc = 55, D(2025, 12, 31)
    bcbs_answer(store, n, svc, 1, 19)
    bcbs_answer(store, n, svc, 2, 33)
    bcbs_answer(store, n, svc, 3, 90, icn=f"BX{n}02", status="22", sign=-1, plb=[("FB", f"BX{n}02 {F.claim_id(n)}", -480)])
    bcbs_answer(store, n, svc, 4, 120, others=True, plb=[("WO", f"BX{n}02 {F.claim_id(n)}", 300)])
    bcbs_answer(store, n, svc, 5, 150, others=True, plb=[("WO", f"BX{n}02 {F.claim_id(n)}", 180)])
    rows, ar = bcbs_ema(n, svc, [(1, 480, 21), (2, 480, 35)])
    m = {"primary": F.PAYERS["bcbs"], "secondary": OTHER_EMA}
    rows.append(pay(F.link_no(n), f"RF{n}01", -300, "17311", svc=svc, posted=_day(svc, 70), **m))
    load_claims(store, lg, tmp_path, [(rows, ar)], svc)
    run(store, today="2026-07-01")
    r, ev, st = credit_state(store, F.claim_id(n), "2026-07-01")
    assert ev["credit_cents"] == 18000 and st["rule"] == "credit_unposted_takeback", (ev["credit_cents"], st["rule"], st["state_basis"])
    assert [(x["kind"], x["cents"]) for x in st["takeback"]["rows"]] == [("reversal", 48000)], st["takeback"]
    assert not any("in takebacks is still to post" in t for t in proof_texts(st)), proof_texts(st)
    from remitwatch import story
    bal = story.explain(store.conn, r["finding_id"], today="2026-07-01")["story"]["balance"]
    assert bal["gap_cents"] == 48000, (bal["gap_cents"], [g["cause"] for g in bal.get("gap_items") or []])


def test_o5_a_takeback_ema_booked_under_another_check_of_the_payer_counts_against_the_reversal(world, tmp_path):
    """#675: the o1 claim, but the payer's two recoupments name the claim in a way that ties them to no claim on file (a
    reference of its own), so no provider-level takeback names the claim. EMA posted the first, $300.00, under that
    recoupment's check, which an 835 carries: it is EMA's booking of a takeback of this payer, and the reversal's $480.00
    is still to post only in part, $180.00. The drawer's balance line says the same."""
    store, lg = world
    n, svc = 56, D(2026, 1, 30)
    bcbs_answer(store, n, svc, 1, 19)
    bcbs_answer(store, n, svc, 2, 33)
    bcbs_answer(store, n, svc, 3, 90, icn=f"BX{n}02", status="22", sign=-1, plb=[("FB", "RECOUPMENT", -480)])
    bcbs_answer(store, n, svc, 4, 120, others=True, plb=[("WO", "RECOUPMENT", 300)])
    bcbs_answer(store, n, svc, 5, 150, others=True, plb=[("WO", "RECOUPMENT", 180)])
    load_claims(store, lg, tmp_path, [bcbs_ema(n, svc, [(1, 480, 21), (2, 480, 35), (4, -300, 122)])], svc)
    run(store, today="2026-10-01")
    r, ev, st = credit_state(store, F.claim_id(n), "2026-10-01")
    assert ev["credit_cents"] == 18000 and st["rule"] == "credit_unposted_takeback", (ev["credit_cents"], st["rule"], st["state_basis"])
    assert [(x["kind"], x["cents"], x.get("of_cents")) for x in st["takeback"]["rows"]] == [("reversal", 18000, 48000)], st["takeback"]
    cut = f"{BCBS}'s 835s leave it $480.00 on this claim and EMA holds $660.00 of its money: only $180.00 of its $480.00 in takebacks is still to post"
    assert cut in proof_texts(st), proof_texts(st)
    from remitwatch import story
    got = story.explain(store.conn, r["finding_id"], today="2026-10-01")
    steps = got["next_step"]["steps"]
    assert any(s.startswith(f"Compare EMA's postings of {BCBS} on this claim with its 835s: its reversal of ")
               and s.endswith("is still to post only in part, $180.00: that is all EMA holds of this payer's money above what its 835s "
                              "leave it.") for s in steps), steps
    bal = got["story"]["balance"]
    assert bal["gap_cents"] == 18000, (bal["gap_cents"], [g["cause"] for g in bal.get("gap_items") or []])
    assert any("EMA posted $300.00 of it under another of its checks, and not the other $180.00" in g["cause"]
               for g in bal["gap_items"]), [g["cause"] for g in bal["gap_items"]]


def test_o6_a_recoupment_counted_in_part_says_how_much_of_it_is_still_to_post(world, tmp_path):
    """#675: the o1 claim, but the poster booked $350.00 under the first recoupment's check (it took $300.00 back from
    this claim) and nothing of the second ($180.00). No EMA takeback matches either recoupment ($300.00, $180.00 or their
    $480.00), so both read as never booked. EMA holds $610.00 of the payer's money and its 835s leave it $480.00: $130.00
    is still to post, part of the newer recoupment. The step says to post $130.00 of its $180.00 under the check that took
    it, never the reversal; the takeback's proof row says the payer took back $180.00, $130.00 of it still to post; the
    drawer's balance line says $130.00. Service on a leap day, the run on the last day of a year."""
    store, lg = world
    n, svc, today = 57, D(2024, 2, 29), "2024-12-31"
    ref = f"BX{n}02 {F.claim_id(n)}"
    bcbs_answer(store, n, svc, 1, 19)
    bcbs_answer(store, n, svc, 2, 33)
    bcbs_answer(store, n, svc, 3, 90, icn=f"BX{n}02", status="22", sign=-1, plb=[("FB", ref, -480)])
    bcbs_answer(store, n, svc, 4, 120, others=True, plb=[("WO", ref, 300)])
    bcbs_answer(store, n, svc, 5, 150, others=True, plb=[("WO", ref, 180)])
    load_claims(store, lg, tmp_path, [bcbs_ema(n, svc, [(1, 480, 21), (2, 480, 35), (4, -350, 122)])], svc)
    run(store, today=today)
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert ev["credit_cents"] == 13000 and st["rule"] == "credit_unposted_takeback", (ev["credit_cents"], st["rule"], st["state_basis"])
    assert [(x["kind"], x["cents"], x.get("of_cents")) for x in st["takeback"]["rows"]] == [("plb", 13000, 18000)], st["takeback"]
    cut = f"{BCBS}'s 835s leave it $480.00 on this claim and EMA holds $610.00 of its money: only $130.00 of its $480.00 in takebacks is still to post"
    assert cut in proof_texts(st), proof_texts(st)
    took = [x["text"] for x in st.get("evidence") or [] if x.get("kind") == "takeback"]
    assert len(took) == 1 and took[0].startswith(f"{BCBS} took back $180.00 on ") and took[0].endswith("; $130.00 of it is still to post in EMA"), took
    from remitwatch import story
    got = story.explain(store.conn, r["finding_id"], today=today)
    steps = got["next_step"]["steps"]
    assert any(s.startswith(f"Post $130.00 from {BCBS} as a negative payment on this claim, under the check that took it back")
               and s.endswith("Only $130.00 of its $180.00 is still to post: that is all EMA holds of this payer's money above what its 835s "
                              "leave it.") for s in steps), steps
    assert not any(s.startswith("Post the reversal as the 835 shows it") for s in steps), steps
    bal = got["story"]["balance"]
    assert bal["gap_cents"] == 13000, (bal["gap_cents"], [g["cause"] for g in bal.get("gap_items") or []])
    assert any("EMA posted $350.00 of it under the check of a later recoupment, and not the other $130.00" in g["cause"]
               for g in bal["gap_items"]), [g["cause"] for g in bal["gap_items"]]


def test_o7_the_balance_line_counts_a_reversal_posted_under_later_recoupment_checks_once(world, tmp_path):
    """#675, the drawer's balance line: the o1 claim, the payer's reversal of $480.00 recouped by WO $300.00 and WO
    $180.00 on later checks. (a) EMA posted both recoupments under their own checks (and the patient paid $200.00 of a
    $120.00 share): the reversal agrees, posted under the checks of later recoupments, where it read as $480.00 EMA never
    posted. (b) EMA posted $300.00 of the reversal under its own check and $180.00 under the second recoupment's check
    (the patient paid $200.00 again): the reversal's other $180.00 agrees the same way. (c) As (b), but $200.00 under the
    reversal's check: $100.00 is still to post, and the state, its proof and the balance line all say $100.00 (part of the
    $300.00 recoupment no EMA row matches)."""
    store, lg = world
    svc, today = D(2025, 6, 2), "2026-03-02"
    built = []
    for n, pays, patient in ((58, [(1, 480, 21), (2, 480, 35), (4, -300, 122), (5, -180, 152)], 200),
                             (59, [(1, 480, 21), (2, 480, 35), (3, -300, 92), (5, -180, 152)], 200),
                             (60, [(1, 480, 21), (2, 480, 35), (3, -200, 92), (5, -180, 152)], 120)):
        ref = f"BX{n}02 {F.claim_id(n)}"
        bcbs_answer(store, n, svc, 1, 19)
        bcbs_answer(store, n, svc, 2, 33)
        bcbs_answer(store, n, svc, 3, 90, icn=f"BX{n}02", status="22", sign=-1, plb=[("FB", ref, -480)])
        bcbs_answer(store, n, svc, 4, 120, others=True, plb=[("WO", ref, 300)])
        bcbs_answer(store, n, svc, 5, 150, others=True, plb=[("WO", ref, 180)])
        built.append(bcbs_ema(n, svc, pays, patient=patient))
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today=today)
    from remitwatch import story

    def balance(n):
        r, ev, st = credit_state(store, F.claim_id(n), today)
        bal = story.explain(store.conn, r["finding_id"], today=today)["story"]["balance"]
        agrees = [c.get("why") or "" for c in bal.get("checks") or [] if c.get("agrees")]
        return ev, st, bal, [g["cause"] for g in bal.get("gap_items") or []], agrees
    ev, st, bal, gaps, agrees = balance(58)
    assert ev["credit_cents"] == 8000 and st["rule"] == "credit_refund" and not st.get("takeback"), (ev["credit_cents"], st["rule"], st.get("takeback"))
    assert f"{BCBS}'s 835s leave it $480.00 on this claim and EMA holds $480.00 of its money: none of its $480.00 in takebacks is still to post" in proof_texts(st), proof_texts(st)
    assert bal["gap_cents"] == 0 and not gaps, (bal["gap_cents"], gaps)
    assert any("took back $480.00 on 17311 (" in w and w.endswith("a reversal); EMA posted it under the check of a later recoupment") for w in agrees), agrees
    ev, st, bal, gaps, agrees = balance(59)
    assert ev["credit_cents"] == 8000 and st["rule"] == "credit_refund" and not st.get("takeback"), (ev["credit_cents"], st["rule"], st.get("takeback"))
    assert bal["gap_cents"] == 0 and not gaps, (bal["gap_cents"], gaps)
    assert any(w.startswith(f"EMA posted {BCBS}'s takeback of $180.00 (the 835 of ") and w.endswith(") under the check of a later recoupment")
               for w in agrees), agrees
    ev, st, bal, gaps, agrees = balance(60)
    assert ev["credit_cents"] == 10000 and st["rule"] == "credit_unposted_takeback", (ev["credit_cents"], st["rule"], st["state_basis"])
    assert [(x["kind"], x["cents"], x.get("of_cents")) for x in st["takeback"]["rows"]] == [("plb", 10000, 30000)], st["takeback"]
    assert (f"{BCBS}'s 835s leave it $480.00 on this claim and EMA holds $580.00 of its money: only $100.00 of its $280.00 in takebacks is "
            "still to post") in proof_texts(st), proof_texts(st)
    assert bal["gap_cents"] == 10000 and len(gaps) == 1, (bal["gap_cents"], gaps)
    assert gaps[0].startswith(f"EMA never posted $100.00 of {BCBS}'s takeback of $280.00 (the 835 of ") and gaps[0].endswith(
        "reverses an earlier answer of this line; EMA posted $180.00 of it under the check of a later recoupment)"), gaps


def test_o8_a_payer_whose_835s_take_back_more_than_they_pay_counts_no_more_than_ema_holds(world, tmp_path):
    """#675 (the cut measured on the real archive, 4 Dec 2026): Testcare Health pays the claim (EMA only), and the payer
    pays it too by mistake ($480.00), reverses that payment on a remittance that carries the negative balance forward
    (FB), and recoups it later by two provider-level adjustments naming the claim, WO $300.00 and WO $195.00: $15.00 more
    than it paid (interest). EMA posted its payment and the first recoupment, under that recoupment's check. Its 835s
    leave it $15.00 below nothing on the claim and EMA holds $180.00 of its money. The first cut skipped a payer below
    nothing and asked EMA to post the whole $480.00 reversal, $300.00 of which EMA booked under the recoupment's check:
    the payer would show $300.00 below nothing in EMA. Now its takebacks count no more than EMA holds, $180.00 of the
    newer recoupment; the cut's proof says the 835s take back more than they pay, the step says to check the payer's
    notice for the rest, and the drawer's balance line says $180.00. Service on New Year's Day, the run on the last day of
    the year."""
    store, lg = world
    n, svc, today = 63, D(2025, 1, 1), "2025-12-31"
    ref = f"BX{n}01 {F.claim_id(n)}"
    bcbs_answer(store, n, svc, 1, 19)
    bcbs_answer(store, n, svc, 3, 90, icn=f"BX{n}01", status="22", sign=-1, plb=[("FB", ref, -480)])
    bcbs_answer(store, n, svc, 4, 120, others=True, plb=[("WO", ref, 300)])
    bcbs_answer(store, n, svc, 5, 150, others=True, plb=[("WO", ref, 195)])
    load_claims(store, lg, tmp_path, [bcbs_ema(n, svc, [(1, 480, 21), (4, -300, 122)], others=[(OTHER_EMA, 480)])], svc)
    run(store, today=today)
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert ev["credit_cents"] == 18000 and st["rule"] == "credit_unposted_takeback", (ev["credit_cents"], st["rule"], st["state_basis"])
    assert [(x["kind"], x["cents"], x.get("of_cents")) for x in st["takeback"]["rows"]] == [("plb", 18000, 19500)], st["takeback"]
    cut = (f"{BCBS}'s 835s take back $15.00 more than they pay on this claim, and EMA holds $180.00 of its money: only $180.00 of "
           "its $480.00 in takebacks is still to post")
    assert cut in proof_texts(st), proof_texts(st)
    took = [x["text"] for x in st.get("evidence") or [] if x.get("kind") == "takeback"]
    assert len(took) == 1 and took[0].startswith(f"{BCBS} took back $195.00 on ") and took[0].endswith("; $180.00 of it is still to post in EMA"), took
    from remitwatch import story
    got = story.explain(store.conn, r["finding_id"], today=today)
    steps = got["next_step"]["steps"]
    assert any(s.startswith(f"Post $180.00 from {BCBS} as a negative payment on this claim, under the check that took it back")
               and s.endswith("Only $180.00 of its $195.00 is still to post: that is all EMA holds of this payer's money. Its "
                              "835s take back more than they pay on this claim: check the payer's notice for the rest (interest, or "
                              "another claim's recoupment).") for s in steps), steps
    assert not any(s.startswith("Post the reversal as the 835 shows it") for s in steps), steps
    bal = got["story"]["balance"]
    assert bal["gap_cents"] == 18000, (bal["gap_cents"], [g["cause"] for g in bal.get("gap_items") or []])
    assert any("EMA posted $300.00 of it under the check of a later recoupment, and not the other $180.00" in g["cause"]
               for g in bal["gap_items"]), [g["cause"] for g in bal["gap_items"]]


def test_o9_recoupments_naming_the_claim_beyond_all_the_payer_paid_count_no_more_than_ema_holds(world, tmp_path):
    """#675 (the cut measured on the real archive, 4 Dec 2026): the payer paid the claim twice ($480.00 each), and two
    provider-level adjustments name the claim: WO $300.00, which EMA booked under its check, and WO $2,000.00, which it
    never did. No reversal accounts for them, and together they take back $1,340.00 more than the payer ever paid on the
    claim (a recoupment of other claims naming this one). EMA holds $660.00 of its money. Before, the room grew with the
    payer's shortfall and nothing was cut: the step asked EMA to post all $2,000.00, $1,340.00 more than the claim ever
    held of the payer's money. Now its takebacks count no more than EMA holds: $660.00 of the $2,000.00, and the step
    says to check the payer's notice for the rest. Service on the last day of a year."""
    store, lg = world
    n, svc, today = 64, D(2024, 12, 31), "2025-11-30"
    ref = f"BX{n}02 {F.claim_id(n)}"
    bcbs_answer(store, n, svc, 1, 19)
    bcbs_answer(store, n, svc, 2, 33)
    bcbs_answer(store, n, svc, 4, 120, others=True, plb=[("WO", ref, 300)])
    bcbs_answer(store, n, svc, 5, 150, others=True, plb=[("WO", ref, 2000)])
    load_claims(store, lg, tmp_path, [bcbs_ema(n, svc, [(1, 480, 21), (2, 480, 35), (4, -300, 122)])], svc)
    run(store, today=today)
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert ev["credit_cents"] == 18000 and st["rule"] == "credit_unposted_takeback", (ev["credit_cents"], st["rule"], st["state_basis"])
    assert [(x["kind"], x["cents"], x.get("of_cents")) for x in st["takeback"]["rows"]] == [("plb", 66000, 200000)], st["takeback"]
    cut = (f"{BCBS}'s 835s take back $1,340.00 more than they pay on this claim, and EMA holds $660.00 of its money: only $660.00 "
           "of its $2,000.00 in takebacks is still to post")
    assert cut in proof_texts(st), proof_texts(st)
    took = [x["text"] for x in st.get("evidence") or [] if x.get("kind") == "takeback"]
    assert len(took) == 1 and took[0].startswith(f"{BCBS} took back $2,000.00 on ") and took[0].endswith("; $660.00 of it is still to post in EMA"), took
    from remitwatch import story
    steps = story.explain(store.conn, r["finding_id"], today=today)["next_step"]["steps"]
    assert any(s.startswith(f"Post $660.00 from {BCBS} as a negative payment on this claim, under the check that took it back")
               and s.endswith("Only $660.00 of its $2,000.00 is still to post: that is all EMA holds of this payer's money. Its "
                              "835s take back more than they pay on this claim: check the payer's notice for the rest (interest, or "
                              "another claim's recoupment).") for s in steps), steps


def test_o2_a_reversal_ema_never_posted_beside_the_repayment_it_never_posted_explains_none_of_the_credit(world, tmp_path):
    """#675: the payer reversed its $480.00 answer on a remittance that carried the negative balance forward (FB) and paid
    the claim again, $480.00 under a new claim number, on a remittance that recovered that balance: EMA posted the first
    payment and nothing of the other two, so it holds the $480.00 the payer's 835s leave on the claim. The second payer
    paid the $120.00 share twice: EMA's $120.00 credit is its money, owed back. The reversal was read as a takeback EMA
    never posted ($480.00 under its check, where EMA holds nothing), and the item said nothing is owed back. It is a
    refund to decide; the reversal is no takeback to post, and the proof says why."""
    store, lg = world
    n, svc = 53, D(2026, 2, 9)
    ref = f"BX{n}01 {F.claim_id(n)}"
    bcbs_answer(store, n, svc, 1, 19)
    bcbs_answer(store, n, svc, 2, 60, icn=f"BX{n}01", status="22", sign=-1, plb=[("FB", ref, -480)])
    bcbs_answer(store, n, svc, 3, 75, plb=[("FB", ref, 480)])
    load_claims(store, lg, tmp_path, [bcbs_ema(n, svc, [(1, 480, 21)], patient=0, others=[(OTHER_EMA, 120), (OTHER_EMA, 120)])], svc)
    run(store, today="2026-09-01")
    r, ev, st = credit_state(store, F.claim_id(n), "2026-09-01")
    assert ev["credit_cents"] == 12000 and st["rule"] == "credit_refund", (ev["credit_cents"], st["rule"], st["state_basis"])
    assert r["shortfall_cents"] == 12000 and not st.get("takeback"), (r["shortfall_cents"], st.get("takeback"))
    assert "nothing is owed back" not in r["title"] and "takeback" not in st["state_basis"], (r["title"], st["state_basis"])
    cut = f"{BCBS}'s 835s leave it $480.00 on this claim and EMA holds $480.00 of its money: none of its $480.00 in takebacks is still to post"
    assert cut in proof_texts(st), proof_texts(st)
    from remitwatch import story
    nxt = story.explain(store.conn, r["finding_id"], today="2026-09-01")["next_step"]
    assert not any(s.startswith("First post") for s in nxt["steps"]), nxt["steps"]


def test_o3_a_recoupment_of_a_payment_ema_never_posted_explains_none_of_the_credit(world, tmp_path):
    """#675: the payer paid the claim twice ($480.00 under each of two claim numbers) and recouped the second in full by a
    provider-level adjustment naming the claim (WO $480.00); EMA posted only the first payment, so it holds the $480.00
    the payer's 835s leave on the claim. EMA's $120.00 credit is its own contractual, $120.00 above the 835's CO-45:
    nobody is owed it. The recoupment was read as a takeback EMA never posted, and the next step said to post $480.00
    back as a negative payment, which would leave a $360.00 balance nobody owes. It is a posting to fix; the recoupment is
    no takeback to post, and the proof says why. On a leap day."""
    store, lg = world
    n, svc = 54, D(2024, 2, 29)
    bcbs_answer(store, n, svc, 1, 19)
    bcbs_answer(store, n, svc, 2, 33)
    bcbs_answer(store, n, svc, 4, 120, others=True, plb=[("WO", f"BX{n}02 {F.claim_id(n)}", 480)])
    load_claims(store, lg, tmp_path, [bcbs_ema(n, svc, [(1, 480, 21)], contractual=520)], svc)
    run(store, today="2024-09-03")
    r, ev, st = credit_state(store, F.claim_id(n), "2024-09-03")
    assert ev["credit_cents"] == 12000 and st["rule"] == "credit_posting_gap", (ev["credit_cents"], st["rule"], st["state_basis"])
    assert not st.get("takeback") and "takeback" not in st["state_basis"], (st.get("takeback"), st["state_basis"])
    cut = f"{BCBS}'s 835s leave it $480.00 on this claim and EMA holds $480.00 of its money: none of its $480.00 in takebacks is still to post"
    assert cut in proof_texts(st), proof_texts(st)
    from remitwatch import story
    nxt = story.explain(store.conn, r["finding_id"], today="2024-09-03")["next_step"]
    assert not any("as a negative payment" in s for s in nxt["steps"]), nxt["steps"]



def test_p1_a_credit_the_patient_overpaid_is_refunded_to_the_patient_never_recouped_by_a_payer(world, tmp_path):
    """#676: (a) the payer paid its $480.00 once and its 835 and EMA agree; the patient paid $200.00 against the $120.00
    share the 835 set: EMA's $80.00 credit is the patient's. The next step listed the payer's payments as who paid, said to
    call the payer about a recoupment and to let the payer recoup it, gave a payer's refund deadline, and the route card
    asked the payer for a refund: the payer holds none of it. It says to refund the patient (or apply the money to another
    balance they owe, if they agree), with what the patient paid against the share, and names no payer, no payer's
    deadline and no payer's card. (b) A Medicaid plan paid the claim twice ($480.00 under each of two checks, nothing taken
    back) and the patient paid $200.00: the plan's $480.00 is refunded or recouped (its card asks for $480.00, not the
    $560.00 credit) within Medicaid's 60 days, and the patient's $80.00 gets its own refund step. (b2) The same claim with a
    commercial plan: the plan has to ask for its $480.00 (24 Dec 2026), so the item is the patient's $80.00 alone, listed
    at that, with no payer's card. (c) No 835 answered the claim: EMA's figures name
    the patient, and the step says to check the share on the payer's answer before refunding. (d) The payer's 835 set the
    share; EMA holds $478.00 of the payer's $480.00 and $2.00 from another insurer no 835 carries, so the 835s do not size
    the credit and EMA's figures do: the 835's share is the one named beside them."""
    store, lg = world
    svc, today = D(2025, 12, 31), "2026-07-01"
    bcbs_answer(store, 61, svc, 1, 19)
    bcbs_answer(store, 62, svc, 1, 19)
    bcbs_answer(store, 62, svc, 2, 33, icn="BX6202")
    bcbs_answer(store, 63, svc, 1, 19, payer=MEDICAID_835)
    bcbs_answer(store, 63, svc, 2, 33, payer=MEDICAID_835)
    bcbs_answer(store, 66, svc, 1, 19)
    load_claims(store, lg, tmp_path, [bcbs_ema(61, svc, [(1, 480, 21)], patient=200),
                                      bcbs_ema(62, svc, [(1, 480, 21), (2, 480, 35)], patient=200),
                                      bcbs_ema(63, svc, [(1, 480, 21), (2, 480, 35)], patient=200, payer=MEDICAID_EMA),
                                      bcbs_ema(65, svc, [(1, 480, 21)], patient=200),
                                      bcbs_ema(66, svc, [(1, 478, 21)], patient=200, others=((OTHER_EMA, 2),))], svc)
    run(store, today=today)
    from remitwatch import routes, story

    def look(n):
        r, ev, st = credit_state(store, F.claim_id(n), today)
        ex = story.explain(store.conn, r["finding_id"], today=today)
        nxt = ex["next_step"]
        listed[n] = (r["shortfall_cents"], r["payer_group"], r["appeal_deadline"])
        return ev, st, nxt, " ".join([nxt["action"]] + nxt["steps"]), routes.card(store.conn, r["finding_id"], explain=ex, today=today)
    listed = {}

    # (a) the 835 sets the share and every insurer dollar EMA holds is on it
    ev, st, nxt, text, card = look(61)
    assert (ev["credit_cents"], ev["overpaid_by"], st["rule"]) == (8000, "the patient", "credit_refund"), (ev["overpaid_by"], st["rule"])
    assert st["state_basis"] == ("EMA shows a credit of $80.00 on this claim: the patient paid $80.00 more than their share; refund it "
                                 "to them (owner)."), st["state_basis"]
    assert nxt["action"] == ("The patient paid more than their share: refund them $80.00, or, if they agree, apply it to another "
                             "balance they owe. Do not appeal or ask the payer for anything on this line."), nxt["action"]
    assert nxt["steps"][0] == "What the patient paid: $200.00 in EMA, against a share of $120.00 on the payer's 835.", nxt["steps"]
    assert nxt["steps"][-1].startswith("Refund the patient (by check, or back to the card they paid with)"), nxt["steps"]
    for word in ("recoup", "Call the payer", F.PAYERS["bcbs"], BCBS, "Who paid"):
        assert word not in text, (word, text)
    assert nxt["deadline"] is None and nxt["basis"].startswith("No payer deadline: the money is the patient's"), nxt["basis"]
    assert card is None, card
    # (b) the plan paid twice and the patient paid above the share: each part goes back to whoever paid it
    ev, st, nxt, text, card = look(63)
    assert (ev["credit_cents"], st["rule"]) == (56000, "credit_refund") and ev["overpaid_by"] == f"{MEDICAID} ($480.00) and the patient ($80.00)", ev["overpaid_by"]
    assert "decide the payer's refund or recoupment and refund the patient (owner)." in st["state_basis"], st["state_basis"]
    assert nxt["action"] == (f"Overpaid by $560.00: decide whether to refund $480.00 or let {MEDICAID_EMA} recoup it, and refund the "
                             "patient the $80.00 they paid above their share. Do not appeal or ask for more on this line."), nxt["action"]
    assert nxt["steps"][2].startswith("Refund the patient the $80.00 they paid above their share"), nxt["steps"]
    assert nxt["steps"][1].startswith("Call the payer"), nxt["steps"]
    assert nxt["basis"].startswith("Medicaid expects its overpayment ($480.00) back within 60 days of finding it"), nxt["basis"]
    assert listed[63][0] == 56000 and listed[63][1] == MEDICAID and nxt["deadline"] == listed[63][2] is not None, (listed[63], nxt["deadline"])
    assert card and card["request"] == "overpayment_refund", card
    import json
    assert "Refund amount: $480.00" in card["copy_all"] and "$560.00" not in json.dumps(card), card["copy_all"]
    # (b2) the plan's part is its own to ask for: the patient's refund is what is listed
    ev, st, nxt, text, card = look(62)
    assert (ev["credit_cents"], st["rule"], listed[62]) == (56000, "credit_refund", (8000, "Patient", None)), (st["rule"], listed[62])
    assert ev["insurer_asks"] == {"cents": 48000, "by": [[BCBS, 48000]]}, ev["insurer_asks"]
    assert st["state_basis"] == ("EMA shows a credit of $560.00 on this claim: the patient paid $80.00 more than their share; refund it to them "
                                 f"(owner). {BCBS} also paid $480.00 too much: nothing to send for that, it has to ask."), st["state_basis"]
    assert nxt["action"].startswith("The patient paid more than their share: refund them $80.00, or"), nxt["action"]
    assert nxt["steps"][-1].startswith(f"Nothing to send for the $480.00 {BCBS} paid too much: it has to ask for it"), nxt["steps"]
    assert "Call the payer" not in text and nxt["deadline"] is None and card is None, (text, nxt["deadline"], card)
    # (c) no 835 answered the claim: EMA's figures name the patient; the payer's answer confirms the share before a refund
    ev, st, nxt, text, card = look(65)
    assert (ev["overpaid_by"], bool(ev.get("by_835")), st["rule"]) == ("the patient", False, "credit_refund"), (ev["overpaid_by"], st["rule"])
    assert st["state_basis"] == ("EMA shows a credit of $80.00 on this claim: the patient paid more than EMA leaves them owing (no 835 "
                                 "sets their share); check their share, then refund it to them (owner)."), st["state_basis"]
    assert nxt["action"].startswith("The patient paid more than EMA leaves them owing: check their share on the payer's answer, "
                                    "then refund them $80.00, or"), nxt["action"]
    assert nxt["steps"][0] == ("What the patient paid: $200.00 in EMA; EMA's charge less its write-downs and the payers' payments leaves "
                               "them $120.00 to pay. No 835 sets their share on this claim: check it on the payer's answer before "
                               "refunding. If the payer paid more than it owed, the money is the payer's, not the patient's."), nxt["steps"]
    assert nxt["deadline"] is None and "30 days" not in nxt["basis"] and card is None, (nxt["basis"], card)
    # (d) the 835 set the share, but EMA holds insurer money no 835 carries: the 835's share is named
    ev, st, nxt, text, card = look(66)
    assert (ev["overpaid_by"], bool(ev.get("by_835")), ev.get("patient_share_835_cents")) == ("the patient", False, 12000), ev
    assert st["state_basis"] == ("EMA shows a credit of $80.00 on this claim: the patient paid more than their share; refund it to them "
                                 "(owner)."), st["state_basis"]
    assert nxt["action"].startswith("The patient paid more than their share: refund them $80.00, or"), nxt["action"]
    # (what the other insurer paid of the share is the patient's no more: 24 Dec 2026)
    assert nxt["steps"][0] == ("What the patient paid: $200.00 in EMA. The payer's 835 left them a share of $120.00, and another insurer "
                               "paid $2.00 of it: $118.00 was theirs to pay."), nxt["steps"]
    assert "recoup" not in text and card is None, (text, card)


def test_p2_a_patient_part_within_a_dollar_stays_in_the_payers_refund(world, tmp_path):
    """#676: EMA posted the payer's $480.00 under two checks (one 835 on file, so EMA's figures size the credit, not the
    835s) and the patient paid 50 cents above the $120.00 share. Within the dollar the app treats as noise the patient is
    never named (detection names the payer alone), so the next step says to refund or let the payer recoup the whole
    $480.50: the payer's card asks for the same $480.50, never $480.00 (the card took the patient's 50 cents out while the
    step kept them in). A commercial plan in the same place has to ask for the whole $480.50 (24 Dec 2026)."""
    store, lg = world
    svc, today = D(2025, 12, 31), "2026-07-01"
    bcbs_answer(store, 67, svc, 1, 19, payer=MEDICAID_835)
    bcbs_answer(store, 64, svc, 1, 19)
    load_claims(store, lg, tmp_path, [bcbs_ema(67, svc, [(1, 480, 21), (2, 480, 35)], patient=120.5, payer=MEDICAID_EMA),
                                      bcbs_ema(64, svc, [(1, 480, 21), (2, 480, 35)], patient=120.5)], svc)
    run(store, today=today)
    from remitwatch import routes, story
    r, ev, st = credit_state(store, F.claim_id(64), today)
    assert (ev["credit_cents"], ev["overpaid_by"], ev["patient_over_cents"], st["rule"], ev["insurer_asks"]["cents"]) == \
        (48050, BCBS, 50, "insurer_has_to_ask", 48050) and not ev.get("by_835"), (ev["overpaid_by"], ev.get("by_835"), st["rule"])
    r, ev, st = credit_state(store, F.claim_id(67), today)
    assert (ev["credit_cents"], ev["overpaid_by"], ev["patient_over_cents"], st["rule"], st["credit_cents"]) == \
        (48050, MEDICAID, 50, "credit_refund", 48050) and not ev.get("by_835"), (ev["overpaid_by"], ev.get("by_835"), st["rule"])
    ex = story.explain(store.conn, r["finding_id"], today=today)
    nxt = ex["next_step"]
    assert nxt["action"] == (f"Overpaid by $480.50: decide whether to refund it or let {MEDICAID_EMA} recoup it. Do not appeal or ask "
                             "for more on this line."), nxt["action"]
    assert not any(s.startswith("Refund the patient") for s in nxt["steps"]), nxt["steps"]
    card = routes.card(store.conn, r["finding_id"], explain=ex, today=today)
    assert card and card["request"] == "overpayment_refund", card
    assert "Refund amount: $480.50" in card["copy_all"], card["copy_all"]


def test_p3_what_two_other_insurers_paid_of_the_share_comes_off_it_so_the_credit_is_the_patients(world, tmp_path):
    """#676: the payer paid its $480.00 once and EMA holds that; two other insurers EMA holds money from ($60.00 and $50.00,
    none of their answers on file) and the patient's $300.00 against the 835's $120.00 share make a $290.00 credit. The two
    insurers paid $110.00 of the $120.00 share, no more than it, so they overpaid nothing: $10.00 was the patient's to pay
    and the whole $290.00 is theirs. Until 24 Dec 2026 what a second insurer paid never came off the share: nobody was named
    ('check who overpaid'), $110.00 read as insurers' money, and a payer's card asked for the whole $290.00."""
    store, lg = world
    svc, today = D(2025, 12, 31), "2026-07-01"
    bcbs_answer(store, 68, svc, 1, 19)
    load_claims(store, lg, tmp_path, [bcbs_ema(68, svc, [(1, 480, 21)], patient=300, others=((OTHER_EMA, 60), (LIFE_EMA, 50)))], svc)
    run(store, today=today)
    from remitwatch import routes, story
    r, ev, st = credit_state(store, F.claim_id(68), today)
    assert (ev["credit_cents"], ev["overpaid_by"], ev["patient_over_cents"], st["rule"], st["credit_cents"]) == \
        (29000, "the patient", 29000, "credit_refund", 29000) and not ev.get("by_835"), (ev["overpaid_by"], ev.get("patient_over_cents"), st["rule"])
    assert (ev["patient_share_835_cents"], ev["patient_share_left_cents"], r["payer_group"]) == (12000, 1000, "Patient"), (ev, r["payer_group"])
    ex = story.explain(store.conn, r["finding_id"], today=today)
    nxt = ex["next_step"]
    assert nxt["action"].startswith("The patient paid more than their share: refund them $290.00, or"), nxt["action"]
    assert nxt["steps"][0] == ("What the patient paid: $300.00 in EMA. The payer's 835 left them a share of $120.00, and another insurer "
                               "paid $110.00 of it: $10.00 was theirs to pay."), nxt["steps"]
    assert routes.card(store.conn, r["finding_id"], explain=ex, today=today) is None and r["appeal_deadline"] is None


def test_p4_the_patients_share_beside_their_refund_is_every_pr_line_the_835_sets(world, tmp_path):
    """#676: the payer's 835 pays $480.00 and sets the patient's share at $120.00 in two parts, coinsurance (PR-2 $100.00)
    and a charge the plan does not cover (PR-96 $20.00); the patient paid $300.00. The 835s size the $180.00 credit, all
    the patient's. The step names the share the 835s size it by, $120.00, never the $100.00 of the deductible,
    coinsurance and copay alone (a refund of $180.00 beside a $100.00 share would not add up)."""
    store, lg = world
    n, svc, today = 69, D(2025, 12, 31), "2026-07-01"
    remit(store, trace=f"88900{n}01", paid_on=_day(svc, 19).isoformat(),
          claims=[{"pcn": F.claim_id(n), "icn": f"BX{n}01", "lines": [ln("17311", 1000, 480, [("CO", "45", 400), ("PR", "2", 100), ("PR", "96", 20)],
                                                                         svc=svc.isoformat())]}])
    load_claims(store, lg, tmp_path, [bcbs_ema(n, svc, [(1, 480, 21)], patient=300)], svc)
    run(store, today=today)
    from remitwatch import routes, story
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert (ev["credit_cents"], ev["overpaid_by"], (ev.get("by_835") or {}).get("patient_share_cents"), ev.get("patient_share_835_cents"),
            st["rule"], st["credit_cents"]) == (18000, "the patient", 12000, 12000, "credit_refund", 18000), (ev["overpaid_by"], ev.get("by_835"), st["rule"])
    ex = story.explain(store.conn, r["finding_id"], today=today)
    nxt = ex["next_step"]
    assert nxt["action"].startswith("The patient paid more than their share: refund them $180.00, or"), nxt["action"]
    assert nxt["steps"][0] == "What the patient paid: $300.00 in EMA, against a share of $120.00 on the payer's 835.", nxt["steps"]
    assert routes.card(store.conn, r["finding_id"], explain=ex, today=today) is None


def test_p5_a_payers_part_a_takeback_ema_never_posted_took_back_leaves_the_patients_refund_alone(world, tmp_path):
    """#676: the payer paid the claim twice ($480.00 under each of two claim numbers) and reversed the second payment
    (FB, the balance carried forward); EMA posted both payments and never the reversal, and the patient paid $300.00
    against the $120.00 share. EMA's $660.00 credit is the payer's $480.00 and the patient's $180.00; the payer's part is
    the reversal EMA never posted, so the $180.00 owed back is the patient's alone. The next step said to refund $0.00 or
    let the payer recoup it, and the payer's card asked for $180.00, the patient's money: it is the patient's refund, after
    the reversal is posted, with no payer card and no payer's deadline."""
    store, lg = world
    n, svc, today = 70, D(2025, 12, 31), "2026-07-01"
    bcbs_answer(store, n, svc, 1, 19)
    bcbs_answer(store, n, svc, 2, 33)
    bcbs_answer(store, n, svc, 3, 90, icn=f"BX{n}02", status="22", sign=-1, plb=[("FB", f"BX{n}02 {F.claim_id(n)}", -480)])
    load_claims(store, lg, tmp_path, [bcbs_ema(n, svc, [(1, 480, 21), (2, 480, 35)], patient=300)], svc)
    run(store, today=today)
    from remitwatch import routes, story
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert (ev["credit_cents"], ev["overpaid_by"], st["rule"], st["credit_cents"], st["takeback"]["cents"], r["shortfall_cents"]) == \
        (66000, f"{BCBS} ($480.00) and the patient ($180.00)", "credit_refund", 18000, 48000, 18000), (ev["overpaid_by"], st["rule"], st["state_basis"])
    assert st["state_basis"].startswith("EMA shows a credit of $660.00 on this claim: the patient paid more than their share; refund it to "
                                        "them (owner). Of it, ") and st["state_basis"].endswith("; the other $180.00 was overpaid."), st["state_basis"]
    assert "recoup" not in st["state_basis"], st["state_basis"]
    ex = story.explain(store.conn, r["finding_id"], today=today)
    nxt = ex["next_step"]
    text = " ".join([nxt["action"]] + nxt["steps"])
    assert nxt["action"] == ("The patient paid more than their share: refund them $180.00, or, if they agree, apply it to another "
                             "balance they owe. Do not appeal or ask the payer for anything on this line."), nxt["action"]
    assert nxt["steps"][0].startswith("First post ") and "takeback of $480.00" in nxt["steps"][0], nxt["steps"]
    assert nxt["steps"][1] == "What the patient paid: $300.00 in EMA, against a share of $120.00 on the payer's 835.", nxt["steps"]
    for word in ("recoup", "Call the payer", "refund $0", "Who paid"):
        assert word not in text, (word, text)
    assert nxt["deadline"] is None and nxt["basis"].startswith("No payer deadline: the money is the patient's"), nxt["basis"]
    assert routes.card(store.conn, r["finding_id"], explain=ex, today=today) is None


def test_p6_a_credit_both_overpaid_by_emas_figures_says_so_and_splits_the_refunds(world, tmp_path):
    """#676: EMA posted a Medicaid plan's $480.00 under two checks (one 835 on file, so EMA's figures size the credit) and
    the patient paid $300.00 against the $120.00 share: detection names both, the plan for $480.00 and the patient for
    $180.00. The item's words said the two 'paid more than it was owed; decide refund or recoupment', with no word of
    the patient's refund: they say the payer's refund or recoupment and the patient's refund are both to decide, the
    step splits the two, and the payer's card asks for the payer's $480.00 alone. A commercial plan in the same place has to
    ask for its $480.00 (24 Dec 2026): the item is the patient's $180.00."""
    store, lg = world
    n, svc, today = 71, D(2025, 12, 31), "2026-07-01"
    bcbs_answer(store, n, svc, 1, 19, payer=MEDICAID_835)
    bcbs_answer(store, 72, svc, 1, 19)
    load_claims(store, lg, tmp_path, [bcbs_ema(n, svc, [(1, 480, 21), (2, 480, 35)], patient=300, payer=MEDICAID_EMA),
                                      bcbs_ema(72, svc, [(1, 480, 21), (2, 480, 35)], patient=300)], svc)
    run(store, today=today)
    from remitwatch import routes, story
    r, ev, st = credit_state(store, F.claim_id(72), today)
    assert (ev["credit_cents"], ev["overpaid_by"], st["rule"], st["credit_cents"], r["shortfall_cents"], r["payer_group"]) == \
        (66000, f"{BCBS} ($480.00) and the patient ($180.00)", "credit_refund", 18000, 18000, "Patient"), (ev["overpaid_by"], st["rule"], r["shortfall_cents"])
    assert ev["insurer_asks"] == {"cents": 48000, "by": [[BCBS, 48000]]}, ev["insurer_asks"]
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert (ev["credit_cents"], ev["overpaid_by"], ev["patient_over_cents"], st["rule"], st["credit_cents"]) == \
        (66000, f"{MEDICAID} ($480.00) and the patient ($180.00)", 18000, "credit_refund", 66000) and not ev.get("by_835"), (ev["overpaid_by"], st["rule"])
    assert st["state_basis"].startswith(f"EMA shows a credit of $660.00 on this claim: {MEDICAID} ($480.00) and the patient ($180.00) paid more "
                                        "than they were owed; decide the payer's refund or recoupment and refund the patient (owner)."), st["state_basis"]
    ex = story.explain(store.conn, r["finding_id"], today=today)
    nxt = ex["next_step"]
    assert nxt["action"] == (f"Overpaid by $660.00: decide whether to refund $480.00 or let {MEDICAID_EMA} recoup it, and refund the "
                             "patient the $180.00 they paid above their share. Do not appeal or ask for more on this line."), nxt["action"]
    assert nxt["steps"][2].startswith("Refund the patient the $180.00 they paid above their share"), nxt["steps"]
    card = routes.card(store.conn, r["finding_id"], explain=ex, today=today)
    assert card and card["request"] == "overpayment_refund", card
    assert "Refund amount: $480.00" in card["copy_all"] and "$660.00" not in json.dumps(card), card["copy_all"]


def test_p7_the_split_of_a_credit_always_adds_up_to_it_whatever_the_evidence_holds():
    """#676: states.credit_parts, the one rule the reason line, the next step and the payer's card read: the payer's
    part and the patient's always add up to the credit, never below zero. A credit detection names the patient's alone is
    all theirs, even where its figure for the patient is missing or short; a part within the dollar goes with the other
    one ($1.00 of the payer's beside the patient's goes to the patient, $1.01 does not); a figure above the credit is cut
    to it; a credit nobody is named for, or named to nobody, is all the payer's to check; a zero, negative or missing
    credit splits into nothing; another signal, or evidence that cannot be read, is all the payer's."""
    from remitwatch import states as S
    both = f"{BCBS} ($480.00) and the patient ($180.00)"

    def f(who=None, pat=None, signal="CREDIT_BALANCE", raw=None):
        ev = {k: v for k, v in (("overpaid_by", who), ("patient_over_cents", pat)) if v is not None}
        return {"signal": signal, "evidence": raw if raw is not None else json.dumps(ev)}

    cases = [
        (f("the patient"), 8000, (0, 8000)),
        (f("the patient", 2000), 8000, (0, 8000)),
        (f("the patient", 8000), 8000, (0, 8000)),
        (f(both, 18000), 66000, (48000, 18000)),
        (f(both, 18000), 18000, (0, 18000)),
        (f(both, 18000), 18100, (0, 18100)),
        (f(both, 18000), 18101, (101, 18000)),
        (f(both, 100), 48100, (48100, 0)),
        (f(both, 101), 48101, (48000, 101)),
        (f(both, 99999), 18000, (0, 18000)),
        (f(both, -500), 48000, (48000, 0)),
        (f("check who overpaid", 18000), 29000, (29000, 0)),
        (f("nobody", 18000), 29000, (29000, 0)),
        (f(None, 18000), 29000, (29000, 0)),
        (f("", 18000), 29000, (29000, 0)),
        (f("the patient", 8000), 0, (0, 0)),
        (f("the patient", 8000), -500, (0, 0)),
        (f("the patient", 8000), None, (0, 0)),
        (f(both, 18000), -66000, (0, 0)),
        (f("the patient", 8000, signal="UNDERPAID"), 8000, (8000, 0)),
        (f(raw="{not json"), 8000, (8000, 0)),
        (f(raw="[1, 2]"), 8000, (8000, 0)),
        ({"signal": "CREDIT_BALANCE", "evidence": {"overpaid_by": "the patient"}}, 2_000_000_000_00, (0, 2_000_000_000_00)),
    ]
    for item, credit, want in cases:
        got = S.credit_parts(item, {"credit_cents": credit})
        assert got == want, (item, credit, got, want)
        assert sum(got) == max(0, int(credit or 0)) and min(got) >= 0, (item, credit, got)
        assert S.patient_credit(item, {"credit_cents": credit}) == (item["signal"] == "CREDIT_BALANCE" and got[1] > 0 and not got[0]), (item, credit, got)
