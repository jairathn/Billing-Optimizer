"""
Independent check of sweep fix 3 (lane A: the seven rules and their money) on its merge onto release 3. Each test states
the right behaviour and fails on the merge for the reason its docstring gives. Every patient, claim, payer and amount is
invented (tests/ema_fixtures.py and the builders of tests/test_sweep_fix3.py); each test runs on the server's file store
and on the compact in-memory image the serverless site builds (the `world` fixture of tests/test_sweep_fix3.py).
"""
from __future__ import annotations

import datetime as dt

import pytest

from tests import ema_fixtures as F
from tests.test_sweep_fix3 import (  # noqa: F401  (_env, kind and world are fixtures: pytest finds them in this module)
    LINES_A, MCR_AGAIN, P, SUPP_835, SVC_A, SVC_P5, TODAY_A, TODAY_P5, _env, a_world, brief, charge, credit_of, items, kind,
    later, ln, load, pay, remit, run, state_now, world)


def _story(store, fid, today):
    from remitwatch import story
    store.conn.row_factory = None
    return story.explain(store.conn, fid, today=today)["next_step"]


# ================================== A: one remittance delivered twice (a file sent again, or from Dropbox and TriZetto)
def _supp_check_again(store, n):
    """The supplement's check 4 of a_world (its replacement claim, and its PLB WO taking the first $138.59 back) delivered
    a second time: the same payer, trace number, payment date, claim and PLB. The store hides one of the two copies, as
    every cycle does (Store.mark_superseded)."""
    cid, day = F.claim_id(n), SVC_A.isoformat()
    after = lambda d: (SVC_A + dt.timedelta(days=d)).isoformat()      # noqa: E731
    remit(store, trace=f"8831{n:02d}104", paid_on=after(80), payer=SUPP_835, plb=[("WO", f"SUPCLM{n:03d}0A", 138.59)],
          claims=[{"pcn": cid, "status": "2", "freq": "7", "icn": f"SUPCLM{n:03d}0B", "received": after(66), "cfi": "CI",
                   "lines": [ln(c, ch, pr, [("OA", "23", ch - pr)], svc=day) for (c, ch), (_p, _co, pr) in zip(LINES_A, MCR_AGAIN)]}])
    assert store.mark_superseded() == 1


def test_a1_a_takeback_on_a_remittance_delivered_twice_is_one_takeback(world, tmp_path):
    """The pattern of test_a_a_second_payers_takeback_ema_never_posted... (the supplement took its first $138.59 back on
    the check of its replacement, PLB WO; EMA never posted it), and that check's remittance reached the store twice. The
    store hides the second copy (superseded), so the 835s carry one takeback of $138.59: the state's takeback is $138.59
    and the step posts it once. On the merge states._r835 reads the PLB rows of hidden copies too (its PLB query has no
    superseded filter, where detect's ledger has one): the takeback reads $277.18 and the steps post $138.59 twice, which
    would put EMA $138.59 below what the payer paid."""
    store, lg = world
    _cid, link = a_world(store, lg, tmp_path, n=41)
    _supp_check_again(store, 41)
    run(store, TODAY_A)
    r = credit_of(store, link)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "credit_unposted_takeback"), (r["state_rule"], r["state_basis"])
    st = state_now(store, r, TODAY_A)
    assert st["takeback"]["cents"] == 13859, st["takeback"]
    assert "$277.18" not in r["state_basis"], r["state_basis"]
    steps = _story(store, r["finding_id"], TODAY_A)["steps"]
    assert len([s for s in steps if "provider-level adjustment WO" in s]) == 1, steps


def test_a1_a_takeback_the_payer_gave_back_is_no_takeback_when_its_check_came_twice(world, tmp_path):
    """The control test_a_control_a_takeback_the_payer_gave_back_is_no_takeback (the supplement took its $138.59 back and
    gave it back on a later check: nothing is taken back, so EMA's $138.59 credit is the supplement's double payment, its own
    to ask for), with the takeback's check delivered twice. The 835s still net to nothing taken back: the item stays the
    supplement's money. On the merge the hidden copy's PLB counts again (+$138.59 twice, -$138.59 once): the credit reads
    as a takeback EMA never posted, and a person told to post a $138.59 takeback would erase money EMA rightly holds."""
    store, lg = world
    _cid, link = a_world(store, lg, tmp_path, n=42, supp_returned=True)
    _supp_check_again(store, 42)
    run(store, TODAY_A)
    r = credit_of(store, link)
    assert (r["work_state"], r["state_rule"]) == ("done", "insurer_has_to_ask"), (r["state_rule"], r["state_basis"])
    assert r["shortfall_cents"] == 13859 and not state_now(store, r, TODAY_A).get("takeback"), r["shortfall_cents"]


# ===================================================== P5: the share a reversed answer put on the patient, three edges
def p5x_world(store, lg, tmp_path, *, n, ema, payer="BLUE CROSS TEST", cfi="12", plan=None, second_on=40, group="CO",
              reason="129", cover="all"):
    """The shape of test_sweep_fix3.p5_world: claim n (88305, $190.00); the payer's first answer allowed $98.00 and put all
    of it on the deductible (PR-1 $98.00, CO-45 $92.00, $0 paid); it reversed that answer when the claim came again and
    denied the claim (CO-129 MA67) under the same payer claim number. What EMA shows (`ema`):
      'paid_open': EMA posted the $0 answers and the patient's $98.00, never the first answer's CO-45 $92.00: $92.00 open
      'none':      EMA holds no line of the claim; its reports are current (another claim's rows reach past the answers)
      'open':      EMA posted the $0 answers and nothing else: $190.00 open (p5_world's ema_open)
      'second_paid': EMA posted the first answer ($0 and its CO-45 $92.00 under its check) and the patient's second
                   insurer (EMA's secondary on the line) paid the $98.00 on a check no 835 carries, posted `second_on` days
                   after the service (the denial's $0 is posted on day 62): nothing open, the patient paid nothing
                   (p5_world's patient_paid, with the share paid by the second insurer)
    cfi and plan: the claim filing indicator and the plan (contract class) on every claim of the payer's 835s.
    group and reason: the denial that stands (CO-129 by default; PR-242 puts the share on the patient, the one answer under
    which P5 may bill the patient since the mend of 3 Dec 2026).
    cover (with ema 'none'): 'all' (EMA's Production report on file covers the visit's date), 'later' (it covers only
    services 45 days after the visit) or 'ar_only' (no Production report on file: the serverless site reads the A/R only);
    with 'later' and 'ar_only' the A/R lists the claim at its $190.00."""
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_P5.isoformat()
    icn = f"PCNY{n:03d}"
    after = lambda d: (SVC_P5 + dt.timedelta(days=d)).isoformat()      # noqa: E731
    on = {"cfi": cfi, "contract_class": plan}
    # the payer's usual rate for 88305 on other patients' claims ($150.00): what the denial was sized at before sweep fix 3
    remit(store, trace=f"8862{n:02d}100", paid_on=after(10), payer=payer, claims=[
        {"pcn": F.claim_id(n * 100 + i), **on, "lines": [ln("88305", 190, 150, [("CO", "45", 40)], svc=after(-5), allowed=150)]}
        for i in range(25)])
    first = [("PR", "1", 98.00), ("CO", "45", 92.00)]
    remit(store, trace=f"8862{n:02d}101", paid_on=after(20), payer=payer, claims=[
        {"pcn": cid, "icn": icn, "received": after(4), **on, "lines": [ln("88305", 190, 0, first, svc=day, allowed=98)]}])
    remit(store, trace=f"8862{n:02d}102", paid_on=after(60), payer=payer, claims=[
        {"pcn": cid, "status": "22", "icn": icn, "received": after(4), **on,
         "lines": [ln("88305", -190, 0, [(g, c, -a) for g, c, a in first], svc=day, allowed=-98)]},
        {"pcn": cid, "status": "4", "icn": icn, "received": after(50), **on, "claim_adj": [(group, reason, 190)], "crmk": ["MA67"],
         "lines": [ln("88305", 190, 0, [(group, reason, 190)], svc=day, rmk=["MA67"])]}])
    posted = lambda d: SVC_P5 + dt.timedelta(days=d)      # noqa: E731
    osvc = SVC_P5 if cover == "all" else SVC_P5 + dt.timedelta(days=45)
    if ema == "none":
        other, olink = F.claim_id(n + 50), F.link_no(n + 50)
        rows = [charge(olink, "99213", 150, svc=osvc, posted=posted(2 if cover == "all" else 47), patient=2),
                pay(olink, f"8862{n:02d}109", 90, "99213", svc=osvc, posted=posted(30 if cover == "all" else 75), patient=2)]
        ar = [F.ar_row(claim=other, link=olink, svc=osvc, current=60, aging=posted(90), patient=2)]
        if cover != "all":
            ar.append(F.ar_row(claim=cid, link=link, svc=SVC_P5, current=190, aging=posted(90), cpt="88305"))
    else:
        pp = {"primary": P["bcbs"], "secondary": P["commercial"]} if ema == "second_paid" else {}
        rows = [charge(link, "88305", 190, svc=SVC_P5, posted=posted(2), payer=P["bcbs"], **pp),
                pay(link, f"8862{n:02d}101", 0, "88305", svc=SVC_P5, posted=posted(22), **pp),
                pay(link, f"8862{n:02d}102", 0, "88305", svc=SVC_P5, posted=posted(62), **pp)]
        if ema == "paid_open":
            rows.append(F.production_row(link=link, cpt="88305", svc=SVC_P5, posted=posted(40), payer="Patient", pat_paid=98))
        if ema == "second_paid":
            rows += [F.production_row(link=link, cpt="88305", svc=SVC_P5, posted=posted(22), payer=P["bcbs"], reason="CO-45",
                                      contractual=92, check=f"8862{n:02d}101", **pp),
                     pay(link, f"TCH{n:03d}01", 98, "88305", svc=SVC_P5, posted=posted(second_on), payer=P["commercial"], **pp)]
        open_ = {"paid_open": 92, "second_paid": 0}.get(ema, 190)
        ar = [F.ar_row(claim=cid, link=link, svc=SVC_P5, current=open_, aging=posted(90), cpt="88305")]
    rows.append(later(osvc, posted(100)))
    if cover == "ar_only":
        from tests.test_sweep_fix3 import Log
        from remitwatch import ema_ledger as el, ema_reports as er
        r = er.ingest_file(store, F.write(str(tmp_path / f"ar_only{n}.xlsx"), F.ar_xlsx(ar)), via="test", log=Log())
        assert r["status"] == "current", r
        el.refresh(store, lg, parts="AB", log=Log())
    else:
        load(store, lg, tmp_path, rows, ar)
    return cid


def _p5_items(store, cid):
    return [r for r in items(store) if r["patient_control_number"] == cid and r["category"] in ("denial", "bundling")]


@pytest.mark.parametrize("group,reason", [("CO", "129"), ("PR", "242")])
def test_p5_a_patient_who_paid_the_whole_share_is_never_billed_0(world, tmp_path, group, reason):
    """The patient paid the $98.00 the payer's own reversed answer put on the deductible; EMA never posted the first
    answer's CO-45 $92.00, so $92.00 shows open. The patient owes nothing: the item is never on Work now as a bill to the
    patient, least of all 'bill the patient $0.00' sized $0 (the design: done when the patient's money covers the share;
    the follow-up's own test says the step never bills $0; guard A returns nothing to bill when $1 or less is left). On
    the merge _reversed_share_state cuts the share to $0 and still lists it: work_now, bill_patient, 'bill the patient
    $0.00', and the step's action is 'Bill the patient $0.00' with a Billed the patient button.
    Run under the contractual denial that stands (CO-129) and under a standing answer that puts the share on the
    patient (PR-242): since the mend of 3 Dec 2026 the contractual denial alone keeps P5 from billing, so only the
    PR-242 case shows that this check holds on its own."""
    store, lg = world
    cid = p5x_world(store, lg, tmp_path, n=81, ema="paid_open", group=group, reason=reason)
    run(store, TODAY_P5)
    got = _p5_items(store, cid)
    assert got, brief(items(store))
    for r in got:
        assert not (r["work_state"] == "work_now" and r["state_rule"] == "bill_patient"), (r["work_state"], r["state_rule"],
                                                                                            r["shortfall_cents"], r["state_basis"])
        assert "bill the patient $0.00" not in (r["state_basis"] or ""), r["state_basis"]
        nxt = _story(store, r["finding_id"], TODAY_P5)
        assert not nxt["action"].startswith("Bill the patient $0.00"), nxt["action"]


@pytest.mark.parametrize("group,reason", [("CO", "129"), ("PR", "242")])
def test_p5_with_no_ema_line_of_the_claim_the_patient_is_never_billed_on_a_guess(world, tmp_path, group, reason):
    """The reversed deductible answer, and EMA (its reports current) holds no line of the claim: what the patient paid, and
    whether the share is still open, cannot be seen. Guard A never bills a patient then ('the patient's side shows only on
    EMA's line of the service: never a bill on a guess', and the decisions round's blind-billing fix). On the merge
    _reversed_share_state has no such check: with no EMA line it lists 'bill the patient $98.00', route bill_patient.
    Run under the contractual denial that stands (CO-129) and under a standing answer that puts the share on the
    patient (PR-242): since the mend of 3 Dec 2026 the contractual denial alone keeps P5 from billing, so only the
    PR-242 case shows that this check holds on its own. Under PR-242 the release's own rule for an answer that puts the
    charge on the patient decides (rule 8, bill_patient_denial, in its own words): P5 never bills."""
    store, lg = world
    cid = p5x_world(store, lg, tmp_path, n=82, ema="none", group=group, reason=reason)
    run(store, TODAY_P5)
    got = _p5_items(store, cid)
    assert got, brief(items(store))
    for r in got:
        assert r["state_rule"] != "bill_patient", (r["work_state"], r["state_rule"], r["state_basis"])
        assert "first answer allowed" not in (r["state_basis"] or ""), r["state_basis"]      # P5's own words
        if group == "CO":
            assert "bill the patient" not in (r["state_basis"] or "").lower(), r["state_basis"]


@pytest.mark.parametrize("cover", ["later", "ar_only"])
@pytest.mark.parametrize("group,reason", [("CO", "129"), ("PR", "242")])
def test_p5_with_no_ema_line_and_no_report_covering_the_visit_is_never_billed(world, tmp_path, group, reason, cover):
    """The reversed deductible answer; EMA holds no line of the claim and no Production report on file covers the visit
    (the one on file starts 45 days after it, or none is on file and the A/R lists the claim at $190.00): what the
    patient paid cannot be seen. Never a bill to the patient, never the share on a guess (the independent check of the
    merge, A4: P5 billed $98.00 here). Under PR-242 the release's rule for an answer that puts the charge on the patient
    decides, and it cannot check (decisions round r1-1: cant_check, Check the patient's account in EMA before billing)."""
    store, lg = world
    cid = p5x_world(store, lg, tmp_path, n=83, ema="none", group=group, reason=reason, cover=cover)
    run(store, TODAY_P5)
    got = _p5_items(store, cid)
    assert got, brief(items(store))
    for r in got:
        assert r["state_rule"] not in ("bill_patient", "bill_patient_denial"), (r["work_state"], r["state_rule"], r["state_basis"])
        assert "first answer allowed" not in (r["state_basis"] or ""), r["state_basis"]      # P5's own words
        if group == "PR":
            assert (r["work_state"], r["state_rule"]) == ("cant_check", "cant_check_patient"), (r["work_state"], r["state_rule"],
                                                                                                r["state_basis"])
            assert not _story(store, r["finding_id"], TODAY_P5)["action"].startswith("Bill the patient")
        else:
            assert "bill the patient" not in (r["state_basis"] or "").lower(), r["state_basis"]


@pytest.mark.parametrize("cover", ["later", "ar_only"])
def test_p5_a_plan_that_waits_for_the_patients_answer_is_worked_and_never_billed(world, tmp_path, cover):
    """PR-227: the plan asked the patient something and pays once it knows. The read of every claim on 24 Dec 2026 found it billed to the
    patient, or held as "check the patient's account": it is work now, and its step is to have the patient answer the plan."""
    store, lg = world
    cid = p5x_world(store, lg, tmp_path, n=83, ema="none", group="PR", reason="227", cover=cover)
    run(store, TODAY_P5)
    got = _p5_items(store, cid)
    assert got, brief(items(store))
    for r in got:
        assert (r["work_state"], r["state_rule"]) == ("work_now", "open"), (r["work_state"], r["state_rule"], r["state_basis"])
        said = _story(store, r["finding_id"], TODAY_P5)
        assert "patient" in said["action"] and "answer" in said["action"] and "Bill the patient" not in " ".join([said["action"], *said["steps"]]), said


@pytest.mark.parametrize("group,reason", [("CO", "129"), ("PR", "242")])
def test_p5_a_member_of_a_medicaid_plan_named_by_the_remittance_is_never_billed(world, tmp_path, group, reason):
    """The control test_p5_control_a_medicaid_plans_reversed_answer_never_makes_a_bill_to_its_member, with the Medicaid
    plan named the way a commercial company's Medicaid product often is: the payer is Blue Cross, the claim filing
    indicator HM (untold), and the remittance's plan (contract class) a Medicaid plan. states.medicaid_member says 'yes'
    and guard A never bills such a member ('a Medicaid plan's member owes nothing'). On the merge _reversed_share_state
    asks only payer_kind == 'medicaid' (here 'commercial'): it lists 'bill the patient $98.00' for a Medicaid member.
    Run under the contractual denial that stands (CO-129) and under a standing answer that puts the share on the
    patient (PR-242): since the mend of 3 Dec 2026 the contractual denial alone keeps P5 from billing, so only the
    PR-242 case shows that this check holds on its own."""
    store, lg = world
    cid = p5x_world(store, lg, tmp_path, n=83, ema="open", cfi="HM", plan="SAMPLE MEDCAID PLAN", group=group, reason=reason)
    run(store, TODAY_P5)
    got = _p5_items(store, cid)
    assert got, brief(items(store))
    from remitwatch import states
    store.conn.row_factory = None
    for r in got:
        assert r["payer_kind"] != "medicaid", (r["payer_group"], r["payer_kind"])      # the shape: not caught by payer_kind
        # the store's own reading of the member, as guard A asks it: a Medicaid plan's member
        assert states.medicaid_member(states.facts_of(store.conn, [r], today=TODAY_P5)[r["finding_id"]]) == "yes"
        assert r["state_rule"] not in ("bill_patient", "payer_share_was_patients"), (r["work_state"], r["state_rule"], r["state_basis"])


@pytest.mark.parametrize("group,reason", [("CO", "129"), ("PR", "242")])
def test_p5_a_share_the_patients_second_insurer_paid_is_never_billed_to_the_patient(world, tmp_path, group, reason):
    """The reversed deductible answer ($98.00 on the patient's deductible), and the patient's second insurer (EMA's
    secondary on the line) paid that $98.00 after the payer's denial was posted (day 70; the denial's $0 on day 62). EMA
    posted the first answer's CO-45 $92.00 and shows nothing open: the patient paid nothing and owes nothing. Whatever
    decides the item (the release's settled_in_ema: 'find which payer paid and whether it settles this service'), it is
    never a bill to the patient for money an insurer paid. (Paid before the denial, day 40, the release's
    paid_before_other_payer closes it: done, right.) On the merge _reversed_share_state counts only the patient's money
    against the share (pat_paid + pat_adj), never EMA's insurance money: work_now, bill_patient, 'bill the patient
    $98.00 (EMA's posting rule wrote it off on ..., CO-45, with nobody's decision)', the $92.00 contractual named as the
    share written off, so the step puts it back on the line and bills the patient.
    Run under the contractual denial that stands (CO-129) and under a standing answer that puts the share on the
    patient (PR-242): since the mend of 3 Dec 2026 the contractual denial alone keeps P5 from billing, so only the
    PR-242 case shows that this check holds on its own."""
    store, lg = world
    cid = p5x_world(store, lg, tmp_path, n=84, ema="second_paid", second_on=70, group=group, reason=reason)
    run(store, TODAY_P5)
    got = _p5_items(store, cid)
    assert got, brief(items(store))
    from remitwatch import states
    store.conn.row_factory = None
    for r in got:
        # the shape: one EMA line, the second insurer's $98.00 on it after the denial, nothing from the patient, nothing open
        tot = states._ema_line_totals(states.facts_of(store.conn, [r], today=TODAY_P5)[r["finding_id"]])
        assert (tot["n"], tot["ins_paid"], tot["pat_paid"], tot["balance"]) == (1, 9800, 0, 0), tot
        assert r["state_rule"] != "bill_patient", (r["work_state"], r["state_rule"], r["shortfall_cents"], r["state_basis"])
        assert "bill the patient" not in (r["state_basis"] or "").lower(), r["state_basis"]
