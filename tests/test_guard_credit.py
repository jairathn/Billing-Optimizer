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

Controls: Medicare's money in EMA above its own 835s keeps today's naming and clock; two other insurers holding money,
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
    named. The list's amount is $100.00, EMA's $120.00 credit less the $20.00 takeback EMA never posted. No Medicare clock.
    Across a year end."""
    store, lg = world
    cid = crossover_credit(store, lg, tmp_path, n=21, svc=D(2025, 12, 30))
    run(store, today="2026-11-15")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 12000, ev
    assert r["shortfall_cents"] == 10000, (r["shortfall_cents"], r["state_rule"], r["state_basis"])
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_refund"), (r["state_rule"], r["state_basis"])
    assert ev["overpaid_by"] == SUPP_EMA, ev["overpaid_by"]       # the carrier by its name (a group of many carriers)
    assert f"{SUPP_EMA} paid more than" in r["title"] and "KY" not in r["title"], r["title"]
    assert (r["payer_name"], r["payer_group"], r["payer_kind"]) == (SUPP_EMA, "Medicare Supplement carriers", "supplement"), r["payer_name"]
    assert r["appeal_deadline"] is None and "60 days" not in (r["deadline_basis"] or ""), (r["appeal_deadline"], r["deadline_basis"])
    basis = r["state_basis"]
    from remitwatch import story
    store.conn.row_factory = None
    assert f"{SUPP_EMA} paid more than it was owed" in basis and "Medicare expects" not in basis, basis
    cleared = "Medicare KY (CGS J15) paid what its 835s say it owed, and EMA holds just that ($480.00): it overpaid nothing"
    holds = f"{SUPP_EMA} holds $240.00 in EMA, against the $120.00 share Medicare KY (CGS J15) left on the patient"
    from remitwatch import states
    store.conn.row_factory = sqlite3.Row
    item = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (r["finding_id"],)).fetchone())
    proof = [x["text"] for x in states.state_of(store.conn, item, today="2026-11-15")["evidence"] if x.get("kind") == "proof"]
    assert proof == [cleared, holds], proof
    store.conn.row_factory = None
    # the drawer's verdict carries the same proof (the reason line is cut at 300 characters; the verdict is not)
    verdict = story.explain(store.conn, r["finding_id"], today="2026-11-15")["verdict"]["sentence"]
    assert cleared in verdict and holds in verdict, verdict
    assert "Of it, Medicare Supplement carriers' takeback of $20.00" in basis and "was never posted in EMA" in basis, basis
    assert "the other $100.00 was overpaid" in basis and "\u2014" not in basis and len(basis) <= 300, basis
    # the proof: the payer cleared, by its 835s and EMA, and what the named one holds against the share
    who = ev["overpayer"]
    assert who["settled"] == {"Medicare KY (CGS J15)": 48000} and who["share_cents"] == 12000, who
    assert (who["payer"], who["kind"], who["ema_cents"]) == (SUPP_EMA, "supplement", 24000), who
    nxt = story.explain(store.conn, r["finding_id"], today="2026-11-15")["next_step"]
    assert "Overpaid by $100.00" in nxt["action"] and f"let {SUPP_EMA} recoup" in nxt["action"], nxt["action"]


def test_m2_control_medicare_money_in_ema_above_its_835s_keeps_todays_naming_and_clock(world, tmp_path):
    """Control: EMA holds $80.00 more of Medicare's money than its 835s do (the corrected payment posted twice). Medicare is
    not cleared by its 835s, so the item keeps today's naming (Medicare) and Medicare's 60 days. The list's amount is still
    EMA's credit ($200.00) less the $20.00 takeback EMA never posted."""
    store, lg = world
    cid = crossover_credit(store, lg, tmp_path, n=22, svc=D(2026, 1, 5), ema_medicare_again=80)
    run(store, today="2026-11-15")
    r, ev = credit_item(store, cid)
    # EMA's $200.00 credit less what EMA never posted of the takebacks: the correction check's $80.00 above its 835 (a
    # reversal EMA never posted) and the supplement's $20.00 recoupment; each payer's part named, never under one name
    assert ev["credit_cents"] == 20000 and r["shortfall_cents"] == 10000, (ev["credit_cents"], r["shortfall_cents"], r["state_basis"])
    assert ev["overpaid_by"] == "Medicare KY (CGS J15)" and "overpayer" not in ev, (ev["overpaid_by"], ev.get("overpayer"))
    assert r["appeal_deadline"] and "Medicare expects its overpayment" in r["deadline_basis"], r["deadline_basis"]
    basis = r["state_basis"]
    # the whole sentence would pass the reason line's 300 characters: the short one keeps the amounts and Medicare's date
    assert "Of it, $100.00 are takebacks EMA never posted; the other $100.00 was overpaid." in basis, basis
    from remitwatch import states
    assert f"Medicare expects it back by {states.day(r['appeal_deadline'])}." in basis and len(basis) <= 300, basis
    # each payer's part of the takebacks stays in the next step and the proof rows
    from remitwatch import story
    nxt = story.explain(store.conn, r["finding_id"], today="2026-11-15")["next_step"]
    first = nxt["steps"][0]
    assert first.startswith("First post takebacks of $100.00 (Medicare KY (CGS J15) $80.00, Medicare Supplement carriers $20.00) in EMA: "
                            "EMA never posted them"), first


def test_m2_controls_two_other_insurers_or_one_holding_only_the_share_are_never_named(world, tmp_path):
    """Controls: (a) a third insurer also holds money on the claim ($30.00, none of its answers on file): Medicare is
    cleared, but which of the two others paid too much the 835s cannot say: nobody is named ('check who overpaid'), and no
    Medicare clock. (b) The supplement paid the share once ($120.00 net) and EMA's contractual is $120.00 too high, so EMA
    shows a $120.00 credit nobody paid: Medicare is cleared, and the supplement holds no more than the share, so it is never
    named either. On a leap day."""
    store, lg = world
    svc = D(2024, 2, 29)
    a, rows_a, ar_a = crossover(store, n=23, svc=svc, other_paid=30)
    b, rows_b, ar_b = crossover(store, n=24, svc=svc, supp_again=False, contractual=520)
    later_row = charge(F.link_no(99), cpt="99212", patient=3, svc=svc, posted=_day(svc, 290), status="Payment Pending")
    load(store, lg, tmp_path, rows_a + rows_b + [later_row], ar_a + ar_b)
    run(store, today="2024-12-20")
    for cid in (a, b):
        r, ev = credit_item(store, cid)
        assert ev["overpaid_by"] == "check who overpaid", (cid, ev["overpaid_by"], r["title"])
        assert ev["overpayer"]["payer"] is None and ev["overpayer"]["settled"] == {"Medicare KY (CGS J15)": 48000}, ev["overpayer"]
        assert "check who overpaid" in r["title"] and r["appeal_deadline"] is None, (r["title"], r["appeal_deadline"])
        assert "Medicare expects" not in (r["state_basis"] or ""), r["state_basis"]
    ra, _ = credit_item(store, a)
    rb, _ = credit_item(store, b)
    assert (ra["shortfall_cents"], rb["shortfall_cents"]) == (13000, 12000), brief([ra, rb])


def test_m1_control_a_credit_with_no_takeback_left_unposted_keeps_emas_credit_as_its_amount(world, tmp_path):
    """Control: the supplement's second recoupment was never made (nothing left unposted): the supplement is named at EMA's
    whole credit, $120.00, the money it holds above the share. Its words never say "check who overpaid paid more"."""
    store, lg = world
    cid = crossover_credit(store, lg, tmp_path, n=25, svc=D(2026, 2, 2), unposted=0)
    run(store, today="2026-12-01")
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == 12000 and r["shortfall_cents"] == 12000, (ev["credit_cents"], r["shortfall_cents"])
    assert ev["overpaid_by"] == SUPP_EMA and r["state_rule"] == "credit_refund", (ev["overpaid_by"], r["state_rule"])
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
    """Control: no recoupment: both $60.00 payments stand, so the payer owes one back ($60.00), as before."""
    store, lg = world
    cid = credit_claim(store, lg, tmp_path, n=27, svc=D(2026, 3, 9), twice=True)
    run(store, today="2026-08-01")
    r, ev = credit_item(store, cid)
    assert ev["by_835"]["payer_over_cents"] == 6000 and r["shortfall_cents"] == 6000, (ev.get("by_835"), r["shortfall_cents"])
    assert r["state_rule"] == "credit_refund", r["state_rule"]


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
    after Medicare's newest answer; (f) Medicare paid the claim twice and both payments stand (EMA posted one): it
    overpaid, by its own 835s."""
    store, lg = world
    svc = D(2025, 10, 6)
    supp = [(SUPP_EMA, 120), (SUPP_EMA, 120)]
    built = []
    for n in (41, 42, 43, 44, 45, 46):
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
        if n in (45, 46):
            answer(store, n, svc, k=2, after=30)                       # the same claim paid again under another number
        if n == 45:
            answer(store, n, svc, k=3, status="22", paid=-480, after=150, icn=f"AN{n}01")
        built.append(ema_claim(n, svc, supp, first_paid=430 if n == 42 else 480, unanswered=[("17312", 500)] if n == 41 else ()))
    load_claims(store, lg, tmp_path, built, svc)
    run(store, today="2026-06-01")
    for n, why in zip((41, 42, 43, 44, 45, 46), "abcdef"):
        medicare_kept(store, F.claim_id(n), why)


def cleared_for_supplement(store, cid, *, credit, settled, share, held):
    """Medicare is cleared and the supplement named, at EMA's credit, with no Medicare clock."""
    r, ev = credit_item(store, cid)
    assert ev["credit_cents"] == credit and r["shortfall_cents"] == credit, (cid, ev["credit_cents"], r["shortfall_cents"])
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_refund"), (cid, r["state_rule"], r["state_basis"])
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
    naming and Medicare's 60 days stand: (a) no other insurer holds money (Medicare took its first answer back and paid
    again at the corrected amount, which the 835s' sizing leaves alone; EMA's contractual is $180.00 too high): if an
    insurer was paid too much it is Medicare; (b) another Medicare contractor holds money beside the supplement: its
    money is Medicare's too; (c) the plan holding twice the share is the one EMA registers as the claim's primary
    insurance (Medicare as its second): Medicare's own payment may be the one owed back. Across a year end."""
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
    assert ev["credit_cents"] == 18000, ev
    medicare_kept(store, F.claim_id(51), "a")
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
