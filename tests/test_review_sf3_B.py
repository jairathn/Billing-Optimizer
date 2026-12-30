"""
The independent check of sweep fix 3 merged onto release 3 (lane B: the order in which the rules decide).

states._decide reads sweep fix 3's P5 (a denial whose payer's own reversed answer put all of it on the deductible) and B
(a second payer's denial worth the share the first payer left) in one block, just before guard A's chain, the once rules,
guard JLM, the patient's money read in EMA (settled_in_ema, patient_paid_co) and a billing note read as saying the payer
paid (note_says_paid). Each test below builds a case where a rule that runs after that block knows something the block does
not read, and states what the item should be. Every test fails on the merge for the reason its docstring gives.

Every patient, claim, payer and amount is invented (the builders of tests/test_sweep_fix3.py and tests/ema_fixtures.py).
Each test runs on the server's file store and on the compact in-memory image the serverless site builds (the `world`
fixture of tests/test_sweep_fix3.py).
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import actions, settled
from tests import ema_fixtures as F
import tests.test_sweep_fix3 as SF
from tests.test_sweep_fix3 import (_env, kind, world,  # noqa: F401  (the fixtures: both store kinds)
                                   P, SVC_B, SVC_P5, TODAY_B, TODAY_P5, b_items, b_world, brief, charge, p5_item, p5_items,
                                   p5_world, pay, run)

PAID_NOTE = "06/05/2026 payment issued per the plan"


def _also(monkeypatch, rows=(), ar=None):
    """Make the world builders of tests/test_sweep_fix3.py load `rows` beside their own Production rows, and set the A/R
    columns in `ar` on their A/R line (a billing note, for one), in the same reports they read."""
    orig = SF.load

    def load(store, ledger, tmp_path, own_rows, ar_rows=None):
        if ar and ar_rows:
            ar_rows = [dict(r, **ar) for r in ar_rows]
        return orig(store, ledger, tmp_path, list(own_rows) + list(rows), ar_rows)
    monkeypatch.setattr(SF, "load", load)


def _p5_day(d: int) -> dt.date:
    return SVC_P5 + dt.timedelta(days=d)


def _read_as_paid(store) -> None:
    """The A/R note reader read the line's billing note as saying the payer paid (note_kind 'paid'), as the model stores it
    (the same step as tests/test_sweep_fix2.py's _read_as_paid)."""
    store.conn.execute("UPDATE ema_ar SET note_kind = 'paid' WHERE has_note = 1")
    store.conn.commit()


# ===================================== B1: P5's reading of a later write-off overrides the owner's decision on the item
@pytest.mark.parametrize("decision", ["to_do", "pursue", "switch_off"])
def test_b1_p5_never_closes_an_item_the_owner_said_to_pursue_after_a_persons_write_off(world, tmp_path, decision):
    """P5's pattern, the patient paid nothing, and a person wrote the $190.00 off in EMA two weeks after the denial's
    posting: guard A's staff write-off takes it (accepted, the owner's list). Then the owner decides to pursue it: a To do
    on the item, Pursue on the Write-off policy page for its pattern ('the items stay in the work queue'), or the owner's
    switch staff_writeoffs turned off (every staff write-off stays on the billers' list). Guard A steps aside on each of
    those, on purpose (settled.staff_writeoff: _manual_since, _owner_pursues, switch_on). P5 then reads EMA's own outcome
    (written off after the answer) as 'a person took it off' and closes the item as done (payer_share_was_patients): the
    owner's decision is overwritten by an automatic one. The item stays in the work queue, never done."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=71, person_writeoff=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("accepted", "staff_writeoff"), (r["work_state"], r["state_rule"], r["state_basis"])
    at = "2026-06-20T15:00:00+00:00"            # after the write-off of May 31, before today
    if decision == "to_do":
        actions.apply_status(store.conn, r["finding_id"], "open", actor="Owner Test", at=at)
    elif decision == "pursue":
        from remitwatch.ema_checks import _pattern
        assert actions.apply(store.conn, {"kind": "ema_policy", "pattern": _pattern(r, "CO-45"), "decision": "pursue", "at": at})
    else:
        assert actions.apply(store.conn, {"kind": "owner_switch", "name": "staff_writeoffs", "on": False, "actor": "Owner Test", "at": at})
    store.conn.commit()
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["state_rule"] != "payer_share_was_patients", (decision, r["work_state"], r["state_rule"], r["state_basis"])
    assert r["work_state"] in ("work_now", "waiting"), (decision, r["work_state"], r["state_rule"], r["state_basis"])
    if decision == "to_do":
        assert r["work_state"] == "work_now", (r["work_state"], r["state_rule"], r["state_basis"])


# ================ B2: P5's reading of a later write-off closes a bulk posting nobody decided, and work in flight after it
@pytest.mark.parametrize("case", ["bulk_posting", "appeal_after"])
def test_b2_p5_never_reads_a_bulk_posting_or_a_write_off_the_work_reopened_as_the_share_taken_off(world, tmp_path, monkeypatch, case):
    """P5's pattern, the patient paid nothing, and the $190.00 written off in EMA two weeks after the denial's posting.
    bulk_posting: the same day EMA shows the same reason (CO-45) posted on eleven other patients' lines with no payment on
    them, part of each charge: a bulk posting, nobody's decision on the item (settled.bulk_days; guard A leaves it). P5's
    own design says a share nobody decided to write off is still the patient's to bill (the owner's rule 2), yet its
    fallback reads any write-off after the answer as a person's and closes the item as done. appeal_after: EMA's A/R note
    says the appeal and the records went to the payer on Jun 5, after the write-off: the work reopened it (guard A leaves
    it; the release holds it as work in flight, work_waiting), and P5 closes it as done before the work is read. Neither
    is done: the first stays work (the share to collect), the second waits on the payer's answer to the appeal."""
    store, lg = world
    if case == "bulk_posting":
        rows = []
        for i in range(1, 12):
            lk, sv = F.link_no(300 + i), SVC_P5 + dt.timedelta(days=i)
            rows += [charge(lk, "88305", 150, svc=sv, posted=sv + dt.timedelta(days=2), patient=i % 4, dob=dt.date(1950, 1, i + 1)),
                     F.production_row(link=lk, cpt="88305", svc=sv, posted=_p5_day(76), payer=P["bcbs"], reason="CO-45", contractual=40,
                                      patient=i % 4, dob=dt.date(1950, 1, i + 1))]
        _also(monkeypatch, rows)
    else:
        _also(monkeypatch, ar={"Last Billing Note": "06/05 appeal sent to payer with records"})
    cid = p5_world(store, lg, tmp_path, n=72, person_writeoff=True)
    if case == "bulk_posting":
        assert (_p5_day(76).isoformat(), "CO", "45") in settled.batch_days(store.conn)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["state_rule"] != "payer_share_was_patients", (case, r["work_state"], r["state_rule"], r["state_basis"])
    assert r["work_state"] in ("work_now", "waiting"), (case, r["work_state"], r["state_rule"], r["state_basis"])
    if case == "appeal_after":
        assert (r["work_state"], r["state_rule"]) == ("waiting", "work_waiting"), (r["work_state"], r["state_rule"], r["state_basis"])


# ==================================================== B3: P5 runs before guard A's charge EMA took off the claim (H)
@pytest.mark.parametrize("group,reason", [("CO", "129"), ("PR", "227")])
@pytest.mark.parametrize("how", ["removed", "moved"])
def test_b3_p5_never_bills_the_patient_for_a_charge_ema_took_off_the_claim(world, tmp_path, monkeypatch, how, group, reason):
    """P5's pattern with the line still open in EMA, then a person reversed the $190.00 charge in EMA (no charge and no
    units left, no money on the line): removed, or moved to another EMA claim of the same patient, day and code (billed
    again there). Guard A decides that before any other automatic rule (charge_removed, on the owner's report of staff
    write-offs; charge_moved, its money followed on the new bill). P5 runs first and puts the item on Work now to bill the
    patient $98.00 for a charge that is no longer on the claim. Done, as guard A says. Run under the contractual denial
    (CO-129) and under a standing answer that puts the share on the patient (PR-227): since the mend of 3 Dec 2026 P5
    never bills under the contractual denial, so only the PR-227 case shows that guard A decides first."""
    store, lg = world
    n = 73
    rows = [charge(F.link_no(n), "88305", -190, svc=SVC_P5, posted=_p5_day(80), payer=P["bcbs"], units=-1.0)]
    if how == "moved":
        rows.append(charge(F.link_no(74), "88305", 190, svc=SVC_P5, posted=_p5_day(82), payer=P["bcbs"]))
    _also(monkeypatch, rows)
    cid = p5_world(store, lg, tmp_path, n=n, ema_open=True, group=group, reason=reason)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("done", f"charge_{how}"), (r["work_state"], r["state_rule"], r["shortfall_cents"],
                                                                            r["state_basis"])


# ============================== B4: P5 closes what the patient paid on a practice-liable denial (patient_paid_co)
@pytest.mark.parametrize("reason", ["29", "197"])
def test_b4_what_the_patient_paid_on_a_practice_liable_denial_stays_owed_back_never_done(world, tmp_path, reason):
    """P5's pattern (the payer's first answer allowed $98.00, all on the deductible, since reversed) where the payer's denial
    leaves the service on the practice: late filing (CO-29) or no authorization (CO-197). The patient paid the $98.00 and
    nothing is open. The release keeps such an item listed whatever the patient paid (the refund to them:
    patient_paid_co: guard A's PRACTICE_LIABLE, settled_in_ema, and sweep fix 2's mend in stakes.money_or_paid_note;
    tests/test_sweep_fix2.py test_m1_*, tests/test_guard_a_settled.py test_e_a_denial_that_leaves_the_service_on_the_practice_*).
    P5 runs first and closes it as done (payer_share_was_patients): money the practice may owe back is taken off the list."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=75, reason=reason, patient_paid=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert (r["work_state"], r["state_rule"]) == ("work_now", "patient_paid_co"), (r["work_state"], r["state_rule"], r["state_basis"])


# ========================================== B5: P5 bills the patient for a denial that leaves the service on the practice
@pytest.mark.parametrize("reason", ["29", "50"])
def test_b5_a_practice_liable_denial_is_never_made_a_bill_to_the_patient(world, tmp_path, reason):
    """The same pattern with the line still open in EMA and the payer's denial for late filing (CO-29) or medical
    necessity (CO-50, no notice to the patient on file): a contractual denial that leaves the service on the practice
    (settled.PRACTICE_LIABLE: 'what the patient paid for it may be owed back'). P5 makes it work to bill the patient
    $98.00, kept out of every appeal (bill_patient, appeal_block patient_share). The release lists it as the payer's to
    answer (open). The item stays on Work now, never as a bill to the patient."""
    store, lg = world
    cid = p5_world(store, lg, tmp_path, n=76, reason=reason, ema_open=True)
    run(store, TODAY_P5)
    r = p5_item(store, cid)
    assert r["work_state"] == "work_now", (r["work_state"], r["state_rule"], r["state_basis"])
    assert r["state_rule"] != "bill_patient" and r["appeal_block"] != "patient_share", (r["state_rule"], r["appeal_block"], r["state_basis"])


# ================================================ B6: P5 and B ask for work before a note read as paid is checked in EMA
@pytest.mark.parametrize("rule", ["p5", "b"])
def test_b6_a_note_read_as_paid_is_checked_in_ema_before_billing_the_patient_or_sending_the_claim_again(world, tmp_path, monkeypatch, rule):
    """The A/R's billing note was read as saying the payer paid (the note reader, the owner's decision of 2 Dec 2026). The
    release's rule: a note's words never close an item, and a person checks EMA before any other work (note_says_paid, its
    step a check of EMA; tests/test_note_reader.py test_a_note_read_as_paid_never_closes_the_item_and_its_step_says_check_ema,
    tests/test_sweep_fix2.py test_m1_a_note_read_as_paid_*). P5 (the line open in EMA) asks to bill the patient $98.00, and B
    asks to send Blue Cross the claim again with Cigna's EOB, both before the note is read. The item's work is the check of
    EMA first."""
    store, lg = world
    if rule == "p5":
        _also(monkeypatch, ar={"Last Billing Note": PAID_NOTE})
        cid = p5_world(store, lg, tmp_path, n=77, ema_open=True)
        _read_as_paid(store)
        run(store, TODAY_P5)
        got = p5_items(store, cid)
    else:
        cid = b_world(store, lg, tmp_path, n=87, note=PAID_NOTE)
        _read_as_paid(store)
        run(store, TODAY_B)
        got = b_items(store, cid)
    listed = [r for r in got if r["work_state"] == "work_now"]
    assert len(listed) == 1, brief(got)
    r = listed[0]
    assert r["state_rule"] == "note_says_paid", (rule, r["state_rule"], r["state_basis"])


# ===================================== B7: B ignores the second payer's own payment EMA posted after its denial
def test_b7_a_second_payers_payment_posted_in_ema_after_its_denial_is_its_answer_never_a_resend(world, tmp_path, monkeypatch):
    """B's pattern (Cigna paid first, in EMA only; Blue Cross processed the bill as second payer and denied it asking for
    the primary's payment, CO-252 MA04 then CO-226 N706). After the last denial EMA posted Blue Cross's own payment of
    $34.95 on 17110 under a check no 835 carries (a paper answer), leaving $10.00 open on 99214. B's own rule steps aside
    when the second payer has since paid ('its later answer decides'), but it reads only the 835s: it keeps the item on
    Work now asking to send Blue Cross the claim again with Cigna's EOB, worth the whole $48.05 share, as if Blue Cross had
    paid nothing. The second payer's posted payment is its answer: never the claim sent again for a share it partly paid."""
    store, lg = world
    n = 88
    link = F.link_no(n)
    pp = {"primary": "Cigna", "secondary": P["bcbs"]}
    _also(monkeypatch, [pay(link, "BCBSPAPER1", 34.95, "17110", svc=SVC_B, posted=SVC_B + dt.timedelta(days=125), payer=P["bcbs"], **pp)])
    cid = b_world(store, lg, tmp_path, n=n)
    run(store, TODAY_B)
    got = b_items(store, cid)
    assert got, brief(got)
    assert not [r for r in got if r["state_rule"] == "second_payer_share"], brief(got)


# ===================================== B8: B's size (a share) less part 1's recoded part (a whole rate) leaves $0.00
def _send_837(store, *, cid: str, day: str, payer: str, payer_id: str, freq: str, services) -> None:
    """One 837 claim the practice sent (claims_837 and its lines), as x12_837 keeps it (the shape of
    tests/test_guard_a.py's send_837, with several services of the bill's own claim id)."""
    from remitwatch import x12_837
    x12_837.ensure_schema(store.conn)
    key = f"K837-{cid}-{day}-{freq}"
    store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, "
                       "payer_id) VALUES (?,?,?,?,?,?)", (key, cid, day, freq, payer, payer_id))
    for i, (code, svc) in enumerate(services, 1):
        store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, "
                           "service_date, units) VALUES (?,?,?,?,?,?,?)", (f"{key}-{i}", key, cid, i, code, svc, None))
    store.conn.commit()


def test_b8_a_second_payers_share_never_loses_a_recoded_services_whole_rate(world, tmp_path):
    """B's pattern; after Blue Cross's last denial the practice sent it a replacement claim (837 frequency 7, Jun 4) that
    billed 99214 again and 17110 as 17111, and Blue Cross paid 17111 $30.00 (Jun 12). Part 1's P5 reads 17110 as billed
    again under another code and paid: no longer owed here, its money off the item's size (res 'recoded_part'). B sizes
    the item at the share Cigna left ($48.05: 99214's $10.00 after the patient's $40.00, 17110's $38.05). The two measure
    the item in different units: detect._set_states takes 17110's whole rate ($111.65, the claim's rate_expected) off the
    $48.05 share, and the item, on Work now on Aug 10 to follow up the replacement claim (no answer on 99214), is worth
    $0.00, ranked last and counted nowhere. Right: what Blue Cross can still owe on 99214, more than $0 and never more
    than the share less what it paid on the recode ($48.05 - $30.00 = $18.05). (Release 3 alone sizes it at 99214's own
    rate, $150.00, the size B was made to stop; sweep fix 3 alone at the whole share, $48.05.)"""
    store, lg = world
    n = 89
    cid, day = F.claim_id(n), SVC_B.isoformat()
    on = lambda d: (SVC_B + dt.timedelta(days=d)).isoformat()       # noqa: E731
    _send_837(store, cid=cid, day=on(122), payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7",
              services=[("99214", day), ("17111", day)])
    SF.remit(store, trace=f"8891{n:02d}105", paid_on=on(130), claims=[
        {"pcn": cid, "status": "2", "icn": f"BCB{n:03d}E", "received": on(124),
         "lines": [SF.ln("17111", 200, 30.00, [("OA", "23", 170)], svc=day)]}])
    b_world(store, lg, tmp_path, n=n, ends=188)
    run(store, "2026-08-10")
    got = b_items(store, cid)
    listed = [r for r in got if r["work_state"] == "work_now"]
    assert len(listed) == 1, brief(got)
    r = listed[0]
    assert "17111" in (r["state_basis"] or ""), r["state_basis"]          # part 1's P5 read the recode
    assert 0 < int(r["shortfall_cents"] or 0) <= 4805 - 3000, (r["shortfall_cents"], r["state_rule"], r["state_basis"])


@pytest.mark.parametrize("group,reason", [("CO", "129"), ("PR", "227")])
def test_b8_p5_the_share_never_counts_a_service_billed_again_under_another_code_and_paid(world, tmp_path, group, reason):
    """P5's pattern on a claim of two services, 88305 ($190.00) and 17110 ($150.00): the payer's first answer allowed $98.00
    and $60.00 and put all of it on the deductible (PR-1, the rest CO-45), paying $0; it reversed that answer when the claim
    came again and denied the claim (CO-129, or PR-227 putting it on the patient). Then the practice sent a replacement
    claim (837 frequency 7) that billed 88305 again and 17110 as 17111, and the payer answered it as second payer (status
    2) and paid 17111 $40.00, posted in EMA. Detection's own reading of a service billed again reads a primary's answer
    only, so 17110 stays on the item; part 1's P5 reads it as billed again under another code and paid (res
    'recoded_part'): no longer owed here. P5's share is 88305's alone, $98.00, never $158.00 with 17110's $60.00, and the
    run takes nothing more off it (the mend of 3 Dec 2026: P5 passes the recoded codes to reversed_share, as B does;
    review B8). The item waits on the replacement claim, worth $98.00."""
    store, lg = world
    n = 91
    cid, link, day = F.claim_id(n), F.link_no(n), SVC_P5.isoformat()
    icn = f"PCNY{n:03d}"
    after = lambda d: (SVC_P5 + dt.timedelta(days=d)).isoformat()      # noqa: E731
    remit = SF.remit
    # the payer's usual rates on other patients' claims: 88305 $150.00, 17110 $100.00
    remit(store, trace=f"8891{n:02d}100", paid_on=after(10), claims=[
        {"pcn": F.claim_id(n * 100 + i), "lines": [SF.ln("88305", 190, 150, [("CO", "45", 40)], svc=after(-5), allowed=150),
                                                   SF.ln("17110", 150, 100, [("CO", "45", 50)], svc=after(-5), allowed=100)]}
        for i in range(25)])
    first = {"88305": [("PR", "1", 98.00), ("CO", "45", 92.00)], "17110": [("PR", "1", 60.00), ("CO", "45", 90.00)]}
    charges, allowed = {"88305": 190, "17110": 150}, {"88305": 98, "17110": 60}
    remit(store, trace=f"8891{n:02d}101", paid_on=after(20), claims=[
        {"pcn": cid, "icn": icn, "received": after(4),
         "lines": [SF.ln(c, charges[c], 0, first[c], svc=day, allowed=allowed[c]) for c in ("88305", "17110")]}])
    remit(store, trace=f"8891{n:02d}102", paid_on=after(60), claims=[
        {"pcn": cid, "status": "22", "icn": icn, "received": after(4),
         "lines": [SF.ln(c, -charges[c], 0, [(g, r, -a) for g, r, a in first[c]], svc=day, allowed=-allowed[c]) for c in ("88305", "17110")]},
        {"pcn": cid, "status": "4", "icn": icn, "received": after(50), "claim_adj": [(group, reason, 340)],
         "lines": [SF.ln(c, charges[c], 0, [(group, reason, charges[c])], svc=day) for c in ("88305", "17110")]}])
    _send_837(store, cid=cid, day=after(64), payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7",
              services=[("88305", day), ("17111", day)])
    remit(store, trace=f"8891{n:02d}103", paid_on=after(72), claims=[
        {"pcn": cid, "status": "2", "icn": f"PCNR{n:03d}", "received": after(66),
         "lines": [SF.ln("17111", 150, 40.00, [("CO", "45", 110)], svc=day, allowed=40)]}])
    posted = lambda d: SVC_P5 + dt.timedelta(days=d)      # noqa: E731
    rows = [charge(link, "88305", 190, svc=SVC_P5, posted=posted(2), payer=P["bcbs"]),
            charge(link, "17111", 150, svc=SVC_P5, posted=posted(2), payer=P["bcbs"]),
            pay(link, f"8891{n:02d}101", 0, "88305", svc=SVC_P5, posted=posted(22)),
            pay(link, f"8891{n:02d}102", 0, "88305", svc=SVC_P5, posted=posted(62)),
            pay(link, f"8891{n:02d}103", 40, "17111", svc=SVC_P5, posted=posted(74)),
            SF.later(SVC_P5, posted(100))]
    SF.load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC_P5, current=300, aging=posted(90), cpt="88305")])
    run(store, TODAY_P5)
    import json
    got = [r for r in p5_items(store, cid) if not r.get("line_key")]
    assert len(got) == 1, brief(p5_items(store, cid))
    r = got[0]
    assert ["17110", day] in json.loads(r["evidence"])["unpaid"], r["evidence"]       # the shape: 17110 is still on the item
    assert r["work_state"] in ("work_now", "waiting"), (r["work_state"], r["state_rule"], r["state_basis"])
    assert int(r["shortfall_cents"] or 0) == 9800, (r["work_state"], r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert "$158.00" not in (r["state_basis"] or ""), r["state_basis"]


# ================== B9: P5 reads a later answer's own contractual adjustment as a person's taking the share off (review of
# 11 Dec 2026)
@pytest.mark.parametrize("case", ["answer", "person"])
def test_b9_a_later_answers_own_contractual_adjustment_is_no_person_taking_the_share_off(world, tmp_path, monkeypatch, case):
    """P5's pattern under a denial that puts the charge on the patient (PR-96), the line closed in EMA by contractual
    adjustments alone: the first answer's own CO-45 ($92.00) the day EMA posted it, and the $98.00 share taken off as CO-45 on
    Jun 4, after the denial's posting. answer: EMA posted a supplement's answer on file that day, which carries that CO-45
    (its own pricing, posted with it): no person took the share off, so the item still bills the patient the $98.00, as
    before the outcome read every later posting as a person's. person: the same CO-45 posted by itself is a person taking
    the share off after the payer's answer: done, with the write-off as its proof, as P5 reads any later write-off."""
    r = _b9_item(world, tmp_path, monkeypatch, case, "PR", "96")
    if case == "answer":
        assert (r["work_state"], r["state_rule"], r["ema_outcome"]) == ("work_now", "bill_patient", "contractual_at_posting"), (
            r["work_state"], r["state_rule"], r["ema_outcome"], r["state_basis"])
        assert int(r["shortfall_cents"] or 0) == 9800, r["shortfall_cents"]
    else:
        assert (r["work_state"], r["state_rule"], r["ema_outcome"]) == ("done", "payer_share_was_patients", "contractual_later"), (
            r["work_state"], r["state_rule"], r["ema_outcome"], r["state_basis"])
        assert "a person took it off in EMA on Jun 4, 2026" in r["state_basis"], r["state_basis"]


@pytest.mark.parametrize("case,state,rule", [("answer", "work_now", "open"), ("person", "waiting", "touched_since")])
@pytest.mark.parametrize("group", ["CO", "PR"])
def test_b9_a_refusal_that_only_waits_for_the_patients_answer_puts_nothing_on_them(world, tmp_path, monkeypatch, group, case, state, rule):
    """The same story under reason 227: the insurer only waits for the patient to answer it. That is the practice's to follow up, whatever
    group the insurer files it under: nobody bills the patient, and a write-off by hand is something to look at, not the end of it."""
    r = _b9_item(world, tmp_path, monkeypatch, case, group, "227")
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == (state, rule, 9800), (r["work_state"], r["state_rule"], r["state_basis"])


def _b9_item(world, tmp_path, monkeypatch, case, group, reason):
    store, lg = world
    n = 77
    link = F.link_no(n)
    rows = [pay(link, f"8861{n:02d}101", 0, "88305", svc=SVC_P5, posted=_p5_day(22)),
            F.production_row(link=link, cpt="88305", svc=SVC_P5, posted=_p5_day(22), payer=P["bcbs"], reason="CO-45", contractual=92,
                             check=f"8861{n:02d}101"),
            F.production_row(link=link, cpt="88305", svc=SVC_P5, posted=_p5_day(80), payer=P["bcbs"], reason="CO-45", contractual=98)]
    if case == "answer":
        rows.append(pay(link, f"8861{n:02d}105", 0, "88305", svc=SVC_P5, posted=_p5_day(80)))
        SF.remit(store, trace=f"8861{n:02d}105", paid_on=_p5_day(78).isoformat(), payer="TESTGAP SUPPLEMENT", claims=[
            {"pcn": F.claim_id(n), "status": "2",
             "lines": [SF.ln("88305", 190, 0, [("CO", "45", 98), ("OA", "23", 92)], svc=SVC_P5.isoformat())]}])
    _also(monkeypatch, rows)
    cid = p5_world(store, lg, tmp_path, n=n, ema_open=True, group=group, reason=reason)
    run(store, TODAY_P5)
    return p5_item(store, cid)
