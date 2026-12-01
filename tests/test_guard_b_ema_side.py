"""
Unit B of the already-worked guard (the review of 2026-12-01, wave 1 K8 and wave 2a C02, C04): what EMA posted.

  1. A payment C4 (ema_checks.unposted_remits) now explains claim by claim leaves Work now. The claims explained it, so
     the run stopped raising its item, and the self-check's vanished check kept the old item (no route out): every K8
     item stayed listed. The run now retires such an item on purpose (Detector.retired, 'unposted_explained').
  2. The review's RIGHT checks stay listed: a reversal EMA took back twice (EMA holds $0 from the payer against the
     payer's final $157.33), and a payment EMA posted short whose reprocessing's takeback EMA posted as well (EMA holds
     less than the payer's final word). What the payer's processings add up to is checked against all EMA holds from it.
  3. C02: a payment reversed and repaid lower on another remittance, with EMA's total equal to the payer's final word,
     is not money to post.
  4. C04: money a payment's claims show paid too much is never "post it": a payment a person backed out of EMA under its
     own check, with nothing left open on the claim, waits 60 days for the payer to take it back, then is listed as a
     refund to decide (ranked at $0). With money still open on the claim, it stays a payment to post.

Every row is invented (tests/ema_fixtures.py and the builders of tests/test_guard_unposted_claims.py); both store kinds
run the same detection.
"""
from __future__ import annotations

import datetime as dt
import json

from remitwatch import ema_checks as ec, selfcheck
from remitwatch.detect import _fid
from tests import ema_fixtures as F
from tests.test_guard_unposted_claims import (_env, charge, kind, later, ln, load, pairs, pay, remit, run,  # noqa: F401
                                              summary, unposted, world)

D = dt.date
P = F.PAYERS


def listed(store, tk):
    """The item of this payment people are shown as work (Work now, or Waiting past its day), as the lists read it."""
    return [f for f in unposted(store, tk) if f["status"] in ("open", "in_progress") and f["work_state"] in ("work_now", "waiting")]


# --------------------------------------------------------------------------------------- 1. an explained item leaves
def test_a_payment_the_claims_now_explain_leaves_work_now_on_purpose(world, tmp_path, monkeypatch):
    """K8: the earlier rules listed this payment '$50 short' (a recoupment of another claim EMA posted under the check).
    The rules now explain it claim by claim: the next run must take its item off Work now, not keep it as vanished."""
    store, lg = world
    remit(store, trace="880000009", paid_on="2026-03-10",
          claims=[{"pcn": F.claim_id(9), "lines": [ln("99212", 90, 50, [("CO", "45", 40)])]}])
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", plb=[("WO", F.claim_id(9), 50)],
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 400, 100, [("CO", "45", 300)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 400, 200, [("CO", "45", 200)])]},
                       {"pcn": F.claim_id(3), "lines": [ln("99213", 400, 300, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(n), amount=400) for n in (1, 2, 3)] + [charge(F.link_no(9), cpt="99212", amount=90)]
    rows += [pay(F.link_no(9), "880000009", 50, cpt="99212", posted=D(2026, 3, 12)),
             pay(F.link_no(1), F.check_no(1), 100), pay(F.link_no(2), F.check_no(1), 200), pay(F.link_no(3), F.check_no(1), 300),
             pay(F.link_no(9), F.check_no(1), -50, cpt="99212"), later()]
    load(store, lg, tmp_path, rows, pairs(1, 2, 3, 9))
    # the run before the rules learned to judge each claim: the trace as one sum
    with monkeypatch.context() as m:
        m.setattr(ec, "_claims_unposted", lambda *a, **k: {})
        run(store)
    assert [(f["work_state"], f["shortfall_cents"]) for f in listed(store, tk)] == [("work_now", 5000)]
    det = run(store, today="2026-05-04")
    assert listed(store, tk) == [], [(f["title"], f["work_state"]) for f in listed(store, tk)]
    assert det.retired.get(_fid("REMIT_NOT_POSTED", tk)) == "unposted_explained"
    assert summary(store)["accounted_n"] == 1


# ------------------------------------------------------------------------------- 2. the review's RIGHT checks stay
def test_a_reversal_ema_took_back_twice_stays_listed(world, tmp_path):
    """RIGHT check (C02): a supplement paid claim 1 $157.33, reversed it on a remittance that moved no money (a PLB WO gave
    the takeback back), and paid it again later. EMA posted the first payment and the second, and took the reversal back
    twice: it holds $0 from the supplement against the supplement's final $157.33. The reversal's payment stays listed."""
    store, lg = world
    sup = "SUPPLEMENT TEST MUTUAL"
    remit(store, trace=F.check_no(1), paid_on="2026-03-10", payer=sup,
          claims=[{"pcn": F.claim_id(1), "status": "2", "lines": [ln("14021", 786.63, 157.33, [("OA", "23", 629.30)])]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-03-31", payer=sup, method="NON", plb=[("WO", F.claim_id(1), -157.33)],
               claims=[{"pcn": F.claim_id(1), "status": "22", "lines": [ln("14021", -786.63, -157.33, [("OA", "23", -629.30)])]},
                       {"pcn": F.claim_id(1), "status": "2", "freq": "7", "lines": [ln("14021", 786.63, 0, [("OA", "23", 786.63)])]}])
    remit(store, trace=F.check_no(3), paid_on="2026-04-20", payer=sup, plb=[("WO", F.claim_id(1), 157.33)],
          claims=[{"pcn": F.claim_id(1), "status": "2", "freq": "7", "lines": [ln("14021", 786.63, 157.33, [("OA", "23", 629.30)])]}])
    who = {"primary": P["medicare"], "secondary": "Supplement Test Mutual"}
    rows = [charge(F.link_no(1), cpt="14021", amount=786.63, **who),
            pay(F.link_no(1), "MCR000001", 629.11, cpt="14021", posted=D(2026, 3, 5), payer=P["medicare"], **who),
            pay(F.link_no(1), F.check_no(1), 157.33, cpt="14021", posted=D(2026, 3, 12), payer=who["secondary"], **who),
            pay(F.link_no(1), F.check_no(2), -157.33, cpt="14021", posted=D(2026, 4, 2), payer=who["secondary"], **who),
            pay(F.link_no(1), F.check_no(2), -157.33, cpt="14021", posted=D(2026, 4, 3), payer=who["secondary"], **who),
            pay(F.link_no(1), F.check_no(3), 157.33, cpt="14021", posted=D(2026, 4, 22), payer=who["secondary"], **who), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 15733)], [(f["title"], f["state_rule"]) for f in got]


def test_a_payment_posted_short_beside_its_reprocessings_takeback_stays_listed(world, tmp_path):
    """RIGHT check (C02): the payer paid claim 1 $1,505.03; EMA posted $1,424.08 under that check. The payer later
    reversed the claim and paid it again at $1,424.08, and EMA posted that reprocessing's net -$80.95 as well: EMA holds
    $1,343.13 against the payer's final $1,424.08. The first payment stays listed for the $80.95 EMA still lacks."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-10", payer="ANTHEM TEST",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("17311", 2000, 1505.03, [("CO", "45", 494.97)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-15", payer="ANTHEM TEST",
          claims=[{"pcn": F.claim_id(1), "status": "22", "lines": [ln("17311", -2000, -1505.03, [("CO", "45", -494.97)])]},
                  {"pcn": F.claim_id(1), "lines": [ln("17311", 2000, 1424.08, [("CO", "45", 575.92)])]},
                  {"pcn": F.claim_id(5), "lines": [ln("99213", 300, 200, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(1), cpt="17311", amount=2000), charge(F.link_no(5), amount=300),
            pay(F.link_no(1), F.check_no(1), 1424.08, cpt="17311", posted=D(2026, 3, 12)),
            pay(F.link_no(1), F.check_no(2), -80.95, cpt="17311", posted=D(2026, 4, 17)),
            pay(F.link_no(5), F.check_no(2), 200, posted=D(2026, 4, 17)), later()]
    load(store, lg, tmp_path, rows, pairs(1, 5))
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in got] == [("post_payment", 8095)], [(f["title"], f["state_rule"]) for f in got]


# ------------------------------------------------------------------------------- 3. C02: the payer's final word held
def test_a_payment_reversed_and_repaid_lower_with_ema_holding_the_final_word_is_not_money_to_post(world, tmp_path):
    """C02 (the cluster's test): the payer paid claim 1 $180.47, then on day 50 reversed it and paid $90.24 on another
    remittance. EMA posted the first payment and took $90.23 back under the same check: it holds $90.24, the payer's final
    word. Nothing of the first payment is left to post."""
    store, lg = world
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-10", payer="AETNA TEST",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("17000", 322.74, 180.47, [("CO", "45", 142.27)])]},
                       {"pcn": F.claim_id(2), "lines": [ln("99213", 150, 70, [("CO", "45", 80)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-29", payer="AETNA TEST",
          claims=[{"pcn": F.claim_id(1), "status": "22", "lines": [ln("17000", -322.74, -180.47, [("CO", "45", -142.27)])]},
                  {"pcn": F.claim_id(1), "lines": [ln("17000", 322.74, 90.24, [("CO", "45", 232.50)])]}])
    rows = [charge(F.link_no(1), cpt="17000", amount=322.74), charge(F.link_no(2)),
            pay(F.link_no(1), F.check_no(1), 180.47, cpt="17000", posted=D(2026, 3, 12)),
            pay(F.link_no(2), F.check_no(1), 70, posted=D(2026, 3, 12)),
            pay(F.link_no(1), F.check_no(1), -90.23, cpt="17000", posted=D(2026, 5, 1)), later(posted=D(2026, 5, 2))]
    load(store, lg, tmp_path, rows, pairs(1, 2))
    run(store, today="2026-05-04")
    assert listed(store, tk) == [], [(f["title"], f["shortfall_cents"]) for f in listed(store, tk)]


def test_one_payment_on_two_remittances_reversed_since_is_not_money_to_post(world, tmp_path):
    """K8 (a paper check and its EFT): the payer's 835s carry one payment of $133.84 twice the same day, once by paper check
    and once by EFT. It later reversed the claim and answered it again paying nothing. EMA posted the payment under both
    numbers and took it back: it holds $0, the payer's final word. The paper check's payment is not money to post (the
    same answer the same day for the same money counts once, and EMA's postings under either number are the payer's)."""
    store, lg = world
    tk = remit(store, trace="CHK0101", paid_on="2026-03-10", method="CHK",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 250, 133.84, [("CO", "45", 116.16)])]}])
    remit(store, trace=F.check_no(2), paid_on="2026-03-10",
          claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 250, 133.84, [("CO", "45", 116.16)])]}])
    remit(store, trace=F.check_no(3), paid_on="2026-04-20",
          claims=[{"pcn": F.claim_id(1), "status": "22", "lines": [ln("99213", -250, -133.84, [("CO", "45", -116.16)])]},
                  {"pcn": F.claim_id(1), "lines": [ln("99213", 250, 0, [("CO", "96", 250)])]},
                  {"pcn": F.claim_id(5), "lines": [ln("99212", 300, 200, [("CO", "45", 100)])]}])
    rows = [charge(F.link_no(1), amount=250), charge(F.link_no(5), cpt="99212", amount=300),
            pay(F.link_no(1), "CHK0101", 133.84, posted=D(2026, 3, 12)), pay(F.link_no(1), "CHK0101", -133.84, posted=D(2026, 3, 14)),
            pay(F.link_no(1), F.check_no(2), 133.84, posted=D(2026, 3, 12)),
            pay(F.link_no(1), F.check_no(3), -133.84, posted=D(2026, 4, 22)),
            pay(F.link_no(5), F.check_no(3), 200, cpt="99212", posted=D(2026, 4, 22)), later()]
    load(store, lg, tmp_path, rows, pairs(1, 5))
    run(store)
    assert listed(store, tk) == [], [(f["title"], f["shortfall_cents"]) for f in listed(store, tk)]


# --------------------------------------------------------------------------- 4. C04: money paid too much, backed out
def _backed_out_world(store, lg, tmp_path, *, medicare_paid: float):
    """Claim 1 ($300): Medicare paid `medicare_paid` (paper, no 835); the supplement's 835 paid $150 as second payer. EMA
    posted the $150 and a person took $50 of it back under the same check on 2026-03-10."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-05", payer="SUPPLEMENT TEST CO",
               claims=[{"pcn": F.claim_id(1), "status": "2", "lines": [ln("11102", 300, 150, [("OA", "23", 150)])]}])
    sup, who = "Supplement Test Co", {"primary": P["medicare"], "secondary": "Supplement Test Co"}
    rows = [charge(F.link_no(1), cpt="11102", amount=300, **who),
            pay(F.link_no(1), "MCR000002", medicare_paid, cpt="11102", posted=D(2026, 3, 4), payer=P["medicare"], **who),
            pay(F.link_no(1), F.check_no(1), 150, cpt="11102", posted=D(2026, 3, 7), payer=sup, **who),
            pay(F.link_no(1), F.check_no(1), -50, cpt="11102", posted=D(2026, 3, 10), payer=sup, **who), later()]
    load(store, lg, tmp_path, rows, pairs(1))
    return tk


def test_a_payment_a_person_backed_out_with_nothing_open_waits_for_the_takeback_then_is_a_refund(world, tmp_path):
    """C04 (the cluster's case 2): the supplement's payment was $50 more than the claim had left, and a person backed the
    excess out of EMA under the same check (the claim's balance is $0). It is never 'post it': it waits 60 days from the
    backing out for the supplement to take the money back, then it is a refund to decide, ranked at $0."""
    store, lg = world
    tk = _backed_out_world(store, lg, tmp_path, medicare_paid=200)
    run(store)
    got = listed(store, tk)
    assert [(f["state_rule"], f["work_state"], f["follow_up_on"], f["shortfall_cents"]) for f in got] == \
        [("overpaid_wait", "waiting", "2026-05-09", 5000)], [(f["title"], f["state_rule"]) for f in got]
    ev = json.loads(got[0]["evidence"])
    assert ev["overpaid_how"] == ["backed_out"] and ev["overpaid_on"] == "2026-03-10"
    assert "post" not in got[0]["state_basis"].split(":")[0].lower()
    run(store, today="2026-05-10")         # 60 days on, and no takeback came
    got = listed(store, tk)
    assert [(f["state_rule"], f["work_state"], f["expected_value_cents"]) for f in got] == [("overpaid_refund", "work_now", 0)]
    assert "refund it" in got[0]["state_basis"]


def test_a_payment_backed_out_while_the_claim_still_owes_it_stays_a_payment_to_post(world, tmp_path):
    """C04 control: Medicare paid $150, so the claim still owes the $50 a person backed out: posting it again leaves the
    claim at $0, not in credit. That is money to post."""
    store, lg = world
    tk = _backed_out_world(store, lg, tmp_path, medicare_paid=150)
    run(store)
    assert [(f["state_rule"], f["shortfall_cents"]) for f in listed(store, tk)] == [("post_payment", 5000)]


def test_an_overpaid_item_is_ranked_as_money_owed_back():
    """The ranking: an item whose work is money paid too much is worth $0 to recover, whatever its dollars."""
    item = {"category": "fees", "signal": "REMIT_NOT_POSTED", "shortfall_cents": 5000, "state_rule": "overpaid_refund"}
    assert selfcheck.expected_value(item, {})[0] == 0
    assert selfcheck.expected_value(dict(item, state_rule="post_payment"), {})[0] == 5000


# ------------------------------------------------------------- 5. K9: a claim never answered, as EMA's exports list it
def test_one_charge_two_export_layouts_key_by_two_ids_is_one_charge():
    """K9: two layouts of EMA's charge export key the same charge by two bill item ids. Ids one export lists together are
    two charges; ids never in the same export are one charge seen twice. Empty, single and unknown ids stay as they are."""
    from remitwatch.detect import _one_per_export
    assert _one_per_export([], {}) == []
    assert _one_per_export(["a"], {"a": {"s1"}}) == ["a"]
    assert _one_per_export(["a", "b"], {"a": {"s1"}, "b": {"s2"}}) == ["a"]                  # one charge, two layouts
    assert _one_per_export(["a", "b"], {"a": {"s1"}, "b": {"s1"}}) == ["a", "b"]             # two charges in one export
    assert _one_per_export(["a", "b", "c"], {"a": {"s1"}, "b": {"s1"}, "c": {"s2"}}) == ["a", "b"]
    assert _one_per_export([None, "a", "b"], {"a": {"s1"}, "b": {"s2"}}) == [None, "a"]
    assert _one_per_export(["a", "b"], {"a": {"s1"}}) == ["a", "b"]                          # nothing known of b's export


def test_a_claim_two_export_layouts_list_is_chased_at_its_own_charge(tmp_path):
    """K9 (the review's NO_ANSWER whose lines were counted twice): the charge export in two layouts gives the claim's one
    99214 charge two bill item ids. The claim is chased once at its own charge, so its EMA claim can be found by its
    content; a claim with two charges of the same code in one export keeps both."""
    from tests.test_features import build_store, clean_visits
    from tests.test_workable import chased, ema
    s = build_store(tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60"), pay_date="20261110")
    c = s.conn
    ema(c, "CB0000B01C017", bill_item_id="L1-0001", source_sha256="charges-a")
    ema(c, "CB0000B01C017", bill_item_id="L2-9001", source_sha256="charges-b")
    ema(c, "CB0000B02C017", bill_item_id="L1-0002", source_sha256="charges-a", patient_id="P0B02")
    ema(c, "CB0000B02C017", bill_item_id="L1-0003", source_sha256="charges-a", patient_id="P0B02")
    found = chased(s)
    assert found["CB0000B01C017"]["charge_cents"] == 22365, found["CB0000B01C017"]["charge_cents"]
    assert len(json.loads(found["CB0000B01C017"]["evidence"])["lines"]) == 1
    assert found["CB0000B02C017"]["charge_cents"] == 2 * 22365


def test_a_claim_ema_shows_answered_leaves_work_now_on_purpose(tmp_path):
    """K9: a claim an earlier run chased as never answered (the bridge had not found its EMA claim) that EMA shows answered
    now leaves on purpose: the run retires its item ('answered_in_ema'), so the self-check does not keep it as vanished."""
    from remitwatch import detect as Dt
    from remitwatch.store import Store
    s = Store(str(tmp_path / "store.sqlite"))
    Dt.ensure_schema(s.conn)
    det = Dt.Detector(s, run_id="t1", today="2026-05-04")
    cd = {"pcn": F.claim_id(1), "items": [("99213", "2026-03-02", 15000, 1, None, None)], "sent": "2026-03-04",
          "id_signal": Dt.OPEN_837_ID, "grp": "UnitedHealthcare"}
    det._ema_claims_found = lambda step, cds: {F.claim_id(1): {"link": F.link_no(1), "answered": True}}
    det._answered_rule = lambda step, cds, answers: {F.claim_id(1): []}
    assert det._837_ema_answers([cd], "2026-05-01", {}) == []
    assert det.retired.get(_fid(Dt.OPEN_837_ID, F.claim_id(1))) == "answered_in_ema"
    s.close()

