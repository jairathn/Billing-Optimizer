"""#700 (the owner, 4 Dec 2026: "Identify the credits as posting problems in the worklist"): a credit EMA shows only because
it posted a payer's answer reason that never takes money off a claim as an adjustment is a posting problem in EMA, not money
owed back.

Reason 23 is the impact of the earlier payer's adjudication: a second payer's 835 reports the first payer's payment and
write-down under it. Reasons 18 and B13 answer a copy of a claim, or a service the payer paid before. EMA posting any of them
as an adjustment writes the claim down a second time, so its balance shows a credit nobody paid. Where the payers' 835s cannot
size the credit (remitwatch.once.credit_by_835 finds insurer money with no 835), the rule reads EMA's own postings
(once.credit_posted_off): the adjustments of those reasons, each code netted across the claim's lines, hold the whole credit,
and insurance and the patient paid no more than the charge between them. Then the item is a posting to fix
(credit_posting_gap), worth $0, with no clock, its next step says to reverse the adjustment, and the Work list names it
"Posting problem in EMA". The controls stay refunds: a credit larger than those adjustments, money in above the charge, and an
adjustment posted and taken back on another line.

Every case is invented and runs on the server's file store and on the compact in-memory image (the world fixture).
"""
from __future__ import annotations

import datetime as dt
import pathlib

from tests import ema_fixtures as F
from tests.test_guard_credit import credit_state, load_claims
from tests.test_guard_unposted_claims import _env, charge, kind, load, pay, run, world  # noqa: F401

D = dt.date
FIRST_EMA, SECOND_EMA = "Testcare Health", "Supplement Test Life"
STATIC = pathlib.Path(__file__).resolve().parent.parent / "remitwatch" / "static"


def _day(svc, n):
    return svc + dt.timedelta(days=n)


def ema_claim(n, svc, *, second_paid=120, second_adj=880, reason="OA-23", patient=0, first_paid=480, contractual=400,
              second_cpt="17311", taken_back=None):
    """EMA's side of a $1,000.00 visit (17311) with no 835 on file: the first payer paid `first_paid` and wrote down
    `contractual` (CO-45); the second payer paid `second_paid`, and EMA posted its answer's `reason` as an adjustment of
    `second_adj` on `second_cpt` (a second line of $0.00 when it is not 17311). taken_back: (cpt, dollars) of the same
    reason posted back as a negative adjustment on another line. The patient paid `patient`."""
    link = F.link_no(n)
    m = {"primary": FIRST_EMA, "secondary": SECOND_EMA}
    rows = [charge(link, "17311", 1000, svc=svc, contractual=contractual, reason="CO-45", pat_paid=patient, **m)]
    if second_cpt != "17311":
        rows.append(charge(link, second_cpt, 0, svc=svc, **m))
    rows.append(pay(link, f"77100{n}01", first_paid, "17311", svc=svc, posted=_day(svc, 21), payer=FIRST_EMA, **m))
    rows.append(pay(link, f"77100{n}02", second_paid, second_cpt, svc=svc, posted=_day(svc, 40), payer=SECOND_EMA,
                    noncontractual=second_adj, reason=reason, **m))
    if taken_back:
        cpt, dollars = taken_back
        if cpt not in ("17311", second_cpt):
            rows.append(charge(link, cpt, 0, svc=svc, **m))
        rows.append(F.production_row(link=link, cpt=cpt, noncontractual=-dollars, reason=reason, svc=svc, posted=_day(svc, 55),
                                     payer=SECOND_EMA, **m))
    return rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=svc, current=0, aging=_day(svc, 160))]


def test_a_second_payers_oa23_posted_as_an_adjustment_is_a_posting_problem_in_ema_not_a_refund(world, tmp_path):
    """The first payer paid $480.00 and wrote down $400.00; the second payer paid the $120.00 share, and its 835 reported
    the first payer's $880.00 under OA-23, which EMA posted as an adjustment: EMA shows an $880.00 credit. Nobody paid more
    than the charge ($600.00 of $1,000.00) and the OA-23 holds the whole credit: a posting problem in EMA, worth $0.00, no
    clock, its proof EMA's own adjustment; the drawer says to reverse it, and the item goes to the payment poster."""
    store, lg = world
    n, svc, today = 81, D(2025, 12, 31), "2026-07-01"
    load_claims(store, lg, tmp_path, [ema_claim(n, svc)], svc)
    run(store, today=today)
    from remitwatch import story
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert ev["credit_cents"] == 88000 and not ev.get("by_835"), (ev["credit_cents"], ev.get("by_835"))
    p = ev["posted_off"]
    assert (p["cents"], p["money_in_cents"], p["charge_cents"]) == (88000, 60000, 100000), p
    assert [(x["grp"], x["code"], x["cents"], x["cpt"]) for x in p["rows"]] == [("OA", "23", 88000, "17311")], p["rows"]
    assert (ev["overpaid_by"], ev["insurance_over_cents"], ev["patient_over_cents"]) == ("nobody", 0, 0), ev["overpaid_by"]
    assert r["title"].startswith("Credit of $880.00: EMA posted a payer's reason 23 as an adjustment; nothing is owed back"), r["title"]
    assert not r["appeal_deadline"], r["appeal_deadline"]
    assert (st["work_state"], st["rule"], st["credit_cents"]) == ("work_now", "credit_posting_gap", 0), (st["rule"], st["state_basis"])
    assert st["deadline"] is None and st.get("legal_deadline") is None, (st["deadline"], st.get("legal_deadline"))
    assert st["state_basis"].startswith("EMA shows a credit of $880.00 on this claim only because it posted Supplement Test Life's "
                                        "OA-23 of $880.00 as an adjustment: that reason reports the earlier payer's own payment "
                                        "and adjustments, never money off the claim"), st["state_basis"]
    kinds = [(x["source"], x["kind"], x.get("cents")) for x in st["evidence"]]
    assert ("production", "adjustment", 88000) in kinds and ("production", "money_in", 60000) in kinds \
        and ("production", "credit", 88000) in kinds, kinds
    ex = story.explain(store.conn, r["finding_id"], today=today)
    assert ex["verdict"]["sentence"].startswith("Posting problem in EMA, not money owed back: EMA shows a credit of $880.00"), ex["verdict"]
    nxt = ex["next_step"]
    assert nxt["route"] == "post" and nxt["who"] == "Payment poster" and nxt["expected_cents"] == 0, (nxt["route"], nxt["who"])
    assert nxt["action"].startswith("Posting problem in EMA: reverse Supplement Test Life's OA-23 adjustment of $880.00, posted "), nxt["action"]
    assert "do not refund it" in nxt["action"] and nxt["steps"][-1] == "Then mark it posted.", nxt


def test_a_copy_of_a_claim_answered_oa18_and_posted_as_an_adjustment_is_a_posting_problem_too(world, tmp_path):
    """The claim sent twice: the payer paid it once ($480.00, CO-45 $400.00, the patient's $120.00 paid) and answered the
    copy OA-18 for the whole $1,000.00, which EMA posted as an adjustment: a $1,000.00 credit, held whole by the OA-18."""
    store, lg = world
    n, svc, today = 82, D(2025, 12, 31), "2026-07-01"
    load_claims(store, lg, tmp_path, [ema_claim(n, svc, second_paid=0, second_adj=1000, reason="OA-18", patient=120)], svc)
    run(store, today=today)
    r, ev, st = credit_state(store, F.claim_id(n), today)
    assert ev["credit_cents"] == 100000 and [(x["code"], x["cents"]) for x in ev["posted_off"]["rows"]] == [("18", 100000)], ev.get("posted_off")
    assert (st["rule"], st["credit_cents"]) == ("credit_posting_gap", 0), (st["rule"], st["state_basis"])
    assert "that reason reports a copy of a claim the payer already answered" in st["state_basis"], st["state_basis"]


def test_controls_a_credit_beyond_the_adjustment_money_in_above_the_charge_or_an_adjustment_taken_back_stay_refunds(world, tmp_path):
    """Controls, each a refund to decide as before: (a) the patient also paid $200.00 the plan never set, so the $500.00
    credit is more than the $300.00 OA-23 holds; (b) the second payer paid $600.00, so insurance paid $1,080.00 on a
    $1,000.00 charge; (c) the OA-23 of $880.00 was posted on 17311 and taken back in full on another line (11102), so it
    explains none of the $300.00 credit the patient's payment made (netted across the claim's lines)."""
    store, lg = world
    svc, today = D(2025, 12, 31), "2026-07-01"
    cases = {83: dict(second_adj=300, patient=200), 84: dict(second_paid=600),
             85: dict(second_adj=880, patient=300, taken_back=("11102", 880))}
    load_claims(store, lg, tmp_path, [ema_claim(n, svc, **kw) for n, kw in cases.items()], svc)
    run(store, today=today)
    got = {}
    for n in cases:
        r, ev, st = credit_state(store, F.claim_id(n), today)
        got[n] = (ev["credit_cents"], "posted_off" in ev, st["rule"], st["credit_cents"] > 0)
    assert got == {83: (50000, False, "credit_refund", True), 84: (136000, False, "credit_refund", True),
                   85: (30000, False, "credit_refund", True)}, got


def test_the_work_list_and_the_drawer_name_a_posting_credit_a_posting_problem_in_ema():
    """The Work list's row, the drawer's head and the panel's head read the item's rule: a CREDIT_BALANCE whose rule is a
    posting rule (a takeback EMA never posted, EMA's own posting) is labelled "Posting problem in EMA", never the refund
    signal's label. That comes before anything else a row says of itself: since the read of 24 Dec 2026 any other row's own words
    (`said`, tests/said_row_check.js) are laid over its signal's label."""
    today_js = (STATIC / "today.js").read_text()
    assert "const POSTING_CREDIT = new Set(['credit_unposted_takeback', 'credit_posting_gap']);" in today_js
    assert "short: 'Posting problem in EMA'" in today_js
    # an item with no next step of its own still says what to do (the independent check of 4 Dec 2026)
    assert "next: 'Fix the posting in EMA as the item shows. Nobody is owed the credit: do not refund it.'};" in today_js
    assert ("function rowLabelOf(b, r){ return r.signal === 'CREDIT_BALANCE' && POSTING_CREDIT.has(r.state_rule) ? POSTING_LABEL "
            ": Object.assign({}, labelOf(b, r.signal), r.said || {}); }") in today_js
    desk = (STATIC / "desk.js").read_text()
    assert "const lb = rowLabelOf(b, r), ws = r.work_state," in desk and "${esc(lb.short || lb.label)}`}</span>" in desk
    assert "rowLabelOf(state.brief, f).label : f.title;" in (STATIC / "index.html").read_text()
    assert "rowLabelOf(state.brief, f).label : (f.title || 'Item');" in (STATIC / "features.js").read_text()
