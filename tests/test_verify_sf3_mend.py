"""
Independent check of the sweep fix 3 mend (wip/sf3-mend) against its merge (wip/integ3): cases built to break the mend's
P5 guards (states._reversed_share_state, _standing_side) and its new order in states._decide. Every patient, claim,
payer and amount is invented (tests/ema_fixtures.py and the builders of tests/test_sweep_fix3.py,
tests/test_review_sf3_a.py and tests/test_review_sf3_B.py); each test runs on the server's file store and on the
compact in-memory image (the `world` fixture of tests/test_sweep_fix3.py).
"""
from __future__ import annotations

import datetime as dt

import pytest

import tests.test_sweep_fix3 as SF
from tests import ema_fixtures as F
from tests.test_sweep_fix3 import (_env, kind, world,  # noqa: F401  (the fixtures: both store kinds)
                                   P, SVC_B, SVC_P5, TODAY_B, TODAY_P5, b_items, b_world, brief, charge, items, ln, pay, remit,
                                   run)

PAID_NOTE = "06/05/2026 payment issued per the plan"
BILLS = ("bill_patient", "bill_patient_denial")


def _story(store, fid, today):
    from remitwatch import story
    store.conn.row_factory = None
    return story.explain(store.conn, fid, today=today)["next_step"]


def _day(d: int) -> dt.date:
    return SVC_P5 + dt.timedelta(days=d)


def vx_world(store, lg, tmp_path, *, n, ema, group="CO", reason="129", cfi="12", plan=None, payer="BLUE CROSS TEST", note=None,
             second_on=70, denial_reversed=False):
    """P5's shape (tests/test_review_sf3_a.py p5x_world): claim n (88305, $190.00); the payer's first answer allowed $98.00
    and put all of it on the deductible (PR-1 $98.00, CO-45 $92.00, $0 paid); it reversed that answer when the claim came
    again and denied the claim (group-reason $190.00) under the same payer claim number. What EMA shows (`ema`):
      'open':        the $0 answers only: $190.00 open
      'paid_open':   the $0 answers and the patient's $98.00; the first answer's CO-45 $92.00 never posted: $92.00 open
      'second_open': the $0 answers and the patient's second insurer (EMA's secondary) paying the $98.00 on a check no
                     835 carries, `second_on` days after the visit; the CO-45 $92.00 never posted: $92.00 open, the patient
                     paid nothing
    cfi, plan: the claim filing indicator and plan (contract class) on every claim. note: the A/R's last billing note.
    denial_reversed: the payer then reversed its denial too."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_P5.isoformat()
    icn = f"PCNV{n:03d}"
    after = lambda d: (SVC_P5 + dt.timedelta(days=d)).isoformat()      # noqa: E731
    on = {"cfi": cfi, "contract_class": plan}
    remit(store, trace=f"8871{n:02d}100", paid_on=after(10), payer=payer, claims=[
        {"pcn": F.claim_id(n * 100 + i), **on, "lines": [ln("88305", 190, 150, [("CO", "45", 40)], svc=after(-5), allowed=150)]}
        for i in range(25)])
    first = [("PR", "1", 98.00), ("CO", "45", 92.00)]
    remit(store, trace=f"8871{n:02d}101", paid_on=after(20), payer=payer, claims=[
        {"pcn": cid, "icn": icn, "received": after(4), **on, "lines": [ln("88305", 190, 0, first, svc=day, allowed=98)]}])
    remit(store, trace=f"8871{n:02d}102", paid_on=after(60), payer=payer, claims=[
        {"pcn": cid, "status": "22", "icn": icn, "received": after(4), **on,
         "lines": [ln("88305", -190, 0, [(g, c, -a) for g, c, a in first], svc=day, allowed=-98)]},
        {"pcn": cid, "status": "4", "icn": icn, "received": after(50), **on, "claim_adj": [(group, reason, 190)], "crmk": ["MA67"],
         "lines": [ln("88305", 190, 0, [(group, reason, 190)], svc=day, rmk=["MA67"])]}])
    if denial_reversed:
        # the payer reversed its denial too (it will process the claim again): none of the item's own answers stands
        remit(store, trace=f"8871{n:02d}104", paid_on=after(74), payer=payer, claims=[
            {"pcn": cid, "status": "22", "icn": icn, "received": after(50), **on, "claim_adj": [(group, reason, -190)],
             "lines": [ln("88305", -190, 0, [(group, reason, -190)], svc=day)]}])
    pp = {"primary": P["bcbs"], "secondary": P["commercial"]} if ema == "second_open" else {}
    rows = [charge(link, "88305", 190, svc=SVC_P5, posted=_day(2), payer=P["bcbs"], **pp),
            pay(link, f"8871{n:02d}101", 0, "88305", svc=SVC_P5, posted=_day(22), **pp),
            pay(link, f"8871{n:02d}102", 0, "88305", svc=SVC_P5, posted=_day(62), **pp)]
    if ema == "paid_open":
        rows.append(F.production_row(link=link, cpt="88305", svc=SVC_P5, posted=_day(40), payer="Patient", pat_paid=98))
    if ema == "second_open":
        rows.append(pay(link, f"TCV{n:03d}01", 98, "88305", svc=SVC_P5, posted=_day(second_on), payer=P["commercial"], **pp))
    rows.append(SF.later(SVC_P5, _day(100)))
    open_ = {"paid_open": 92, "second_open": 92}.get(ema, 190)
    SF.load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_P5, current=open_, aging=_day(90), cpt="88305",
                                                 note=note, **pp)])
    return cid


def _items(store, cid):
    return [r for r in items(store) if r["patient_control_number"] == cid and r["category"] in ("denial", "bundling")]


def _show(store, got, today):
    out = []
    for r in got:
        nxt = _story(store, r["finding_id"], today)
        out.append((r["signal"], r["procedure_code"], r["line_key"] is not None, r["work_state"], r["state_rule"], r["shortfall_cents"],
                    r["appeal_block"], (r["state_basis"] or "")[:220], nxt.get("route"), nxt.get("expected_cents"),
                    (nxt.get("action") or "")[:160]))
    return out


def _also(monkeypatch, rows=(), ar=None):
    """The world builders of tests/test_sweep_fix3.py load `rows` beside their own Production rows, and the A/R columns
    in `ar` on their A/R line (tests/test_review_sf3_B.py's _also)."""
    orig = SF.load

    def load(store, ledger, tmp_path, own_rows, ar_rows=None):
        if ar and ar_rows:
            ar_rows = [dict(r, **ar) for r in ar_rows]
        return orig(store, ledger, tmp_path, list(own_rows) + list(rows), ar_rows)
    monkeypatch.setattr(SF, "load", load)


def _read_as_paid(store) -> None:
    """The A/R note reader read the line's billing note as saying the payer paid (tests/test_review_sf3_B.py)."""
    store.conn.execute("UPDATE ema_ar SET note_kind = 'paid' WHERE has_note = 1")
    store.conn.commit()


# ================================ V1: the patient paid the share; P5 steps aside and rule 8 bills the rest of the charge
@pytest.mark.parametrize("reason", ["227", "204"])
def test_v1_a_patient_who_paid_the_share_is_never_billed_the_reduction_ema_never_posted(world, tmp_path, reason):
    """P5's pattern under an answer that stands and puts the claim on the patient (PR-227, the P5 tests' case; PR-204):
    the patient paid the $98.00 the payer's own reversed answer put on the deductible, and EMA never posted that answer's
    CO-45 $92.00, so $92.00 shows open. By P5's own design the patient's share is $98.00 (never the $190.00 the PR answer
    names: test_p5_with_the_payers_standing_answer_on_the_patient...), paid, and the $92.00 open is 'a reduction never
    posted' (the mend's own comment where it returns with $1 or less left). The patient owes nothing more. On the mend
    P5 returns None and rule 8 (K11, bill_patient_denial) bills the patient 'the $92.00 left', the item sized $150.00 (the
    payer's rate). On the merge P5 lists 'bill the patient $0.00' (the review's A finding): wrong, but no money asked.
    tests/test_review_sf3_a.py test_p5_a_patient_who_paid_the_whole_share_is_never_billed_0[PR-227] passes on the mend
    only because the rule's name is bill_patient_denial now."""
    store, lg = world
    cid = vx_world(store, lg, tmp_path, n=11, ema="paid_open", group="PR", reason=reason)
    run(store, TODAY_P5)
    got = _items(store, cid)
    assert got, brief(items(store))
    for r in got:
        nxt = _story(store, r["finding_id"], TODAY_P5)
        asked = int(nxt.get("expected_cents") or 0) if nxt.get("route") == "bill_patient" else 0
        # the money first: no dollar asked of a patient who paid the whole share
        assert asked == 0 and "$92.00 left" not in (r["state_basis"] or ""), (r["state_rule"], r["shortfall_cents"], r["state_basis"],
                                                                             nxt.get("action"))
        assert not (r["work_state"] == "work_now" and r["state_rule"] in BILLS), (r["state_rule"], r["state_basis"])


# ======================== V2: a share an insurer paid on the line; P5 steps aside and rule 8 bills the whole charge
@pytest.mark.parametrize("reason", ["227", "204"])
def test_v2_a_share_an_insurer_paid_on_the_line_is_never_billed_to_the_patient(world, tmp_path, reason):
    """P5's pattern under a standing PR answer; the patient's second insurer (EMA's secondary on the line) paid the $98.00
    share after the denial on a check no 835 carries, the patient paid nothing, and EMA never posted the first answer's
    CO-45 $92.00 ($92.00 open). The mend's P5 sees the insurance money and steps aside ('which payer paid decides first:
    never a bill on a guess'), and rule 8 (K11) then bills the patient the whole $190.00, sized $98.00: the patient is
    billed for the $98.00 an insurer paid, and $288.00 would be collected on a $190.00 charge. On the merge P5 bills
    $98.00 (the review's A finding). Never a bill to the patient while an insurer's money on the line is unexplained."""
    store, lg = world
    cid = vx_world(store, lg, tmp_path, n=12, ema="second_open", group="PR", reason=reason)
    run(store, TODAY_P5)
    got = _items(store, cid)
    assert got, brief(items(store))
    from remitwatch import states
    store.conn.row_factory = None
    for r in got:
        tot = states._ema_line_totals(states.facts_of(store.conn, [r], today=TODAY_P5)[r["finding_id"]])
        assert (tot["n"], tot["ins_paid"], tot["pat_paid"], tot["balance"]) == (1, 9800, 0, 9200), tot      # the shape
        assert r["state_rule"] not in BILLS, (r["work_state"], r["state_rule"], r["shortfall_cents"], r["state_basis"])
        assert "bill the patient" not in (r["state_basis"] or "").lower(), r["state_basis"]


# ================== V3: one service put on the patient makes the whole claim's share billable, a CO service's too
def test_v3_a_service_whose_standing_answer_is_contractual_is_never_billed_beside_one_put_on_the_patient(world, tmp_path):
    """P5's pattern on a claim of two services, 88305 ($190.00) and 17110 ($150.00): the payer's first answer allowed $98.00
    and $60.00, all on the deductible, and was reversed; the answer that stands denies 88305 CO-129 (the practice's: the
    patient owes nothing under it) and puts 17110 on the patient (PR-204). EMA shows both open. At most 17110's $60.00 is
    the patient's to bill. The mend's _standing_side reads any PR amount on the claim's standing rows as 'patient' for the
    whole item, so P5 bills the patient $158.00, 88305's $98.00 under a contractual denial included (the very bill the
    mend set out to stop). The merge bills the same."""
    store, lg = world
    n = 13
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_P5.isoformat()
    icn = f"PCNV{n:03d}"
    after = lambda d: (SVC_P5 + dt.timedelta(days=d)).isoformat()      # noqa: E731
    remit(store, trace=f"8872{n:02d}100", paid_on=after(10), claims=[
        {"pcn": F.claim_id(n * 100 + i), "lines": [ln("88305", 190, 150, [("CO", "45", 40)], svc=after(-5), allowed=150),
                                                   ln("17110", 150, 100, [("CO", "45", 50)], svc=after(-5), allowed=100)]}
        for i in range(25)])
    first = {"88305": [("PR", "1", 98.00), ("CO", "45", 92.00)], "17110": [("PR", "1", 60.00), ("CO", "45", 90.00)]}
    charges, allowed = {"88305": 190, "17110": 150}, {"88305": 98, "17110": 60}
    now = {"88305": ("CO", "129"), "17110": ("PR", "204")}
    remit(store, trace=f"8872{n:02d}101", paid_on=after(20), claims=[
        {"pcn": cid, "icn": icn, "received": after(4),
         "lines": [ln(c, charges[c], 0, first[c], svc=day, allowed=allowed[c]) for c in ("88305", "17110")]}])
    remit(store, trace=f"8872{n:02d}102", paid_on=after(60), claims=[
        {"pcn": cid, "status": "22", "icn": icn, "received": after(4),
         "lines": [ln(c, -charges[c], 0, [(g, r, -a) for g, r, a in first[c]], svc=day, allowed=-allowed[c]) for c in ("88305", "17110")]},
        {"pcn": cid, "status": "4", "icn": icn, "received": after(50), "claim_adj": [("CO", "129", 190), ("PR", "204", 150)],
         "lines": [ln(c, charges[c], 0, [(now[c][0], now[c][1], charges[c])], svc=day) for c in ("88305", "17110")]}])
    rows = [charge(link, "88305", 190, svc=SVC_P5, posted=_day(2), payer=P["bcbs"]),
            charge(link, "17110", 150, svc=SVC_P5, posted=_day(2), payer=P["bcbs"]),
            pay(link, f"8872{n:02d}101", 0, "88305", svc=SVC_P5, posted=_day(22)),
            pay(link, f"8872{n:02d}102", 0, "88305", svc=SVC_P5, posted=_day(62)),
            SF.later(SVC_P5, _day(100))]
    SF.load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_P5, current=340, aging=_day(90), cpt="88305")])
    run(store, TODAY_P5)
    got = _items(store, cid)
    assert got, brief(items(store))
    for r in got:
        nxt = _story(store, r["finding_id"], TODAY_P5)
        if r["state_rule"] in BILLS or nxt.get("route") == "bill_patient":
            assert int(nxt.get("expected_cents") or 0) <= 6000 and int(r["shortfall_cents"] or 0) <= 6000, (
                r["state_rule"], r["shortfall_cents"], r["state_basis"], nxt.get("action"))
        assert "bill the patient $158.00" not in (r["state_basis"] or ""), r["state_basis"]


# ===================== V4: a missing-referral denial of a member whose plan may be Medicaid, billed without the check
def test_v4_a_referral_denial_of_a_member_whose_plan_is_untold_is_never_billed_before_coverage_is_checked(world, tmp_path):
    """P5's pattern, the answer that stands a missing referral (PR-288), the claim filing indicator HM and no plan named:
    states.medicaid_member says 'unclear' (a company's HMO is often its Medicaid plan). Rule 8's design for exactly this
    (the owner's decision 2, its follow-ups): never a bill on a guess, 'check the member's coverage before any bill goes
    out (a Medicaid member is never billed for it)'. The mend's P5 asks only medicaid_member == 'yes' and bills the patient
    $98.00 first. The merge does the same (it asked payer_kind only)."""
    store, lg = world
    cid = vx_world(store, lg, tmp_path, n=14, ema="open", group="PR", reason="288", cfi="HM")
    run(store, TODAY_P5)
    got = _items(store, cid)
    assert got, brief(items(store))
    from remitwatch import states
    store.conn.row_factory = None
    for r in got:
        assert states.medicaid_member(states.facts_of(store.conn, [r], today=TODAY_P5)[r["finding_id"]]) == "unclear"  # the shape
        assert r["state_rule"] != "bill_patient", (r["work_state"], r["state_rule"], r["state_basis"])
        assert "coverage" in (r["state_basis"] or ""), (r["state_rule"], r["state_basis"])


# ============================== V5: a note read as paid takes P5's and B's size away: the payer's own rate comes back
@pytest.mark.parametrize("rule", ["p5", "p5_pr", "b"])
def test_v5_a_note_read_as_paid_never_sizes_the_item_at_the_payers_own_rate(world, tmp_path, rule):
    """The B6 case (a billing note read as saying the payer paid): the mend keeps P5 and B from running at all under such a
    note, so neither sizes the item, and the item on Work now (note_says_paid, right) is worth the payer's own rate:
    P5's CO-129 denial $150.00 instead of the $98.00 share (the design: under a standing CO answer the item is sized at the
    share), B's second payer's denial $261.65 instead of the $48.05 share Cigna left ('never its own primary rate'). A
    note's words decide the next step, never what the work can bring. On the merge both are sized at the share."""
    store, lg = world
    if rule in ("p5", "p5_pr"):
        # p5_pr (added at the fix): the answer that stands puts the claim on the patient (PR-227), so the size is the share
        # left to bill, set where P5 would bill, not where it sizes a contractual denial
        kw = {"group": "PR", "reason": "227"} if rule == "p5_pr" else {}
        cid = vx_world(store, lg, tmp_path, n=15, ema="open", note=PAID_NOTE, **kw)
        _read_as_paid(store)
        run(store, TODAY_P5)
        got, want = _items(store, cid), 9800
    else:
        cid = b_world(store, lg, tmp_path, n=55, note=PAID_NOTE)
        _read_as_paid(store)
        run(store, TODAY_B)
        got, want = b_items(store, cid), 4805
    listed = [r for r in got if r["work_state"] == "work_now"]
    assert len(listed) == 1, brief(got)
    r = listed[0]
    assert int(r["shortfall_cents"] or 0) == want, (rule, r["state_rule"], r["shortfall_cents"], r["state_basis"])


# ================== V6: B steps aside for a second payer's EMA payment posted before its denial (B7's guard, no date)
def test_v6_a_second_payers_payment_posted_before_its_denial_never_puts_the_item_back_at_its_own_rate(world, tmp_path, monkeypatch):
    """B's pattern, and EMA shows Blue Cross's own $5.00 on 17110 posted on Mar 19, under a check no 835 carries, months
    before its denials (CO-252 MA04, then CO-226 N706 on Jun 1). B's design steps aside when the second payer has paid
    SINCE its denial (review B7: its later answer decides); a payment before the denial is no later answer, and the denial
    that came after it still asks for Cigna's payment. The mend's guard reads any EMA-only payment of the company, whatever
    its date: B steps aside and the item goes to 'check first' at Blue Cross's own rates, $261.65, where the most Blue
    Cross can owe is the $48.05 share Cigna left. On the merge it is second_payer_share at $48.05."""
    store, lg = world
    n = 56
    link = F.link_no(n)
    pp = {"primary": "Cigna", "secondary": P["bcbs"]}
    _also(monkeypatch, [pay(link, "BCBSPAPER0", 5.00, "17110", svc=SVC_B, posted=SVC_B + dt.timedelta(days=45), payer=P["bcbs"], **pp)])
    cid = b_world(store, lg, tmp_path, n=n)
    run(store, TODAY_B)
    got = b_items(store, cid)
    listed = [r for r in got if r["work_state"] == "work_now"]
    assert len(listed) == 1, brief(got)
    r = listed[0]
    assert str(SVC_B + dt.timedelta(days=45)) < str(r["payment_date"]), r["payment_date"]      # the shape: paid before the denial
    assert 0 < int(r["shortfall_cents"] or 0) <= 4805, (r["state_rule"], r["shortfall_cents"], r["state_basis"])
