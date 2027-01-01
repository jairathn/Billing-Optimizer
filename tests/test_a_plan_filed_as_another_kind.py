"""
A Medicare Advantage claim its remittance files as another kind of plan (1 Jan 2027).

One company files its Medicare Advantage plans as a PPO or a POS and names Medicare only in the contract class; a Blue plan pays the members of another
Blue plan's Medicare Advantage as its own PPO's, and nothing on the remittance says so, only EMA's charge. Read by the filing indicator alone such a claim was
a commercial one: its deadline, the law its letter cites and the prices it was held against were another plan's. store.own_plans gives it its own
indicator at the start of each analysis, and keeps what was printed.
Every row is invented; each test runs on the server's file store and on the compact in-memory one.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from remitwatch import codes, detect, every_dollar, selfcheck, store as st, story
from tests import ema_fixtures as F
from tests.test_audit_second_payer_more import check
from tests.test_detect_second_payer_more import S, SVC, W, _env, late  # noqa: F401
from tests.test_ema_wiring import adj, charge, pay, remit

D = dt.date
TODAY, ON = "2026-07-10", "2026-06-05"
AETNA_MA, ANTHEM_MA = "Aetna Medicare Advantage", "Blue Cross and Blue Shield Medicare Advantage"
NAMED, BLUE = "ESA - MEDICARE MA (TESTPLAN)", "ITS HOST PPO NATIONAL"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch):
    got = W(request.param, tmp_path, monkeypatch)
    yield got
    got.close()


def refused(w, k=1, *, payer="AETNA", cfi="12", cc=NAMED, why=("CO", "50"), status="1", code="11102", paid=0, on=ON):
    """An insurer's answer to a service, with the plan as its remittance files it."""
    tk = remit(w.s, trace=F.check_no(500 + k), paid_on=on, payer=payer, status=status,
               claims=[{"pcn": F.claim_id(k), "last": "SAMPLE", "first": "DELTA", "lines": [(S, code, 150, paid, [(*why, 150 - paid)])]}])
    w.conn.execute("UPDATE claims SET claim_filing_indicator = ?, contract_class = ? WHERE transaction_key = ?", (cfi, cc, tk))
    w.conn.commit()
    return tk


def in_ema(w, k=1, *, primary=ANTHEM_MA, code="11102", link=None, **kw):
    link, kk = link or F.link_no(k), dict(patient=2, primary=primary, cpt=code, svc=SVC, **kw)
    return [charge(link, amount=150, **kk), pay(link, F.check_no(500 + k), 0, posted=D(2026, 6, 8), payer=primary, **kk),
            adj(link, "CO-50", 150, posted=D(2026, 6, 8), payer=primary, **kk)]


def plan(w, tk):
    """(the indicator the store gives the claim, what its remittance printed)."""
    cfi, refs = w.conn.execute("SELECT claim_filing_indicator, other_refs FROM claims WHERE transaction_key = ?", (tk,)).fetchone()
    return cfi, json.loads(refs or "{}").get(st.PLAN_AS_READ)


def listed(w, signal="DENIED_MEDICAL_NECESSITY"):
    got = w.items(f"signal = '{signal}' AND COALESCE(stale, 0) = 0")
    assert len(got) == 1, [(f["signal"], f["payer_group"]) for f in w.items("COALESCE(stale, 0) = 0")]
    return got[0]


# --------------------------------------------------------------------------------------------------------- what proves the kind of plan
@pytest.mark.parametrize("payer,cfi", [("AETNA", "12"), ("AETNA", "13"), ("AETNA", "HM"), ("HUMANA", "13"), ("ANTHEM BLUE CROSS", "12")])
def test_the_contract_class_that_names_medicare_says_the_plan(w, payer, cfi):
    tk = refused(w, payer=payer, cfi=cfi)
    w.load(in_ema(w, primary="Testcare Health") + [late(D(2026, 7, 8))])             # (whatever EMA calls it)
    w.run(TODAY)
    f = listed(w)
    assert plan(w, tk) == ("16", cfi)
    assert f["payer_kind"] == "medicare_advantage" and "Medicare Advantage" in f["payer_group"], (f["payer_group"], f["payer_kind"])


@pytest.mark.parametrize("cfi,cc", [("12", "PPO HRA"), ("12", "FEDERAL EMPLOYEE PROGRAM"), ("13", "KY MED-SUPP G1700"), ("12", None), ("MC", "KENTUCKY MEDICARE WLP"),
                                    ("16", "KENTUCKY MEDICARE WLP"), ("12", BLUE)])
def test_every_other_plan_stays_as_its_remittance_files_it(w, cfi, cc):
    """An employer's plan, the federal employees' program, a supplement, a class that names none, a Medicaid plan of a Medicare member, one filed right, and
    another Blue plan's member EMA knows as a commercial one."""
    tk = refused(w, payer="ANTHEM BLUE CROSS", cfi=cfi, cc=cc)
    w.load(in_ema(w, primary=F.PAYERS["bcbs"]) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    assert plan(w, tk) == (cfi, None)


def test_another_blue_plans_medicare_advantage_member_is_known_by_emas_charge(w):
    """Its days are those of the Medicare Advantage plan: 120, not the two years of Anthem's commercial plans."""
    tk = refused(w, payer="ANTHEM BLUE CROSS", cc=BLUE)
    w.load(in_ema(w) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    f = listed(w)
    assert plan(w, tk) == ("16", "12")
    assert (f["payer_group"], f["payer_kind"]) == ("Anthem / BCBS Medicare Advantage", "medicare_advantage")
    assert f["appeal_deadline"] == "2026-10-03", f["appeal_deadline"]


@pytest.mark.parametrize("why", ["two plans", "another company", "no charge in EMA", "as the second insurer", "its own class"])
def test_emas_charge_says_it_only_where_it_says_one_thing(w, why):
    """Two charges of the claim under different plans, a plan of another company, no charge at all, an answer given as the second insurer, or a contract class
    that names one of Anthem's own employer plans: the remittance's own word stands."""
    tk = refused(w, payer="ANTHEM BLUE CROSS", cc="BLUE ACCESS PPO" if why == "its own class" else BLUE, status="2" if why == "as the second insurer" else "1")
    rows = {"two plans": in_ema(w) + in_ema(w, primary=F.PAYERS["bcbs"], code="11103"), "another company": in_ema(w, primary=AETNA_MA),
            "no charge in EMA": []}.get(why, in_ema(w))
    w.load(rows + [late(D(2026, 7, 8))])
    w.run(TODAY)
    assert plan(w, tk) == ("12", None)


def test_what_was_printed_comes_back_where_emas_plan_changes(w):
    """The office corrects the patient's plan in EMA: nothing on the remittance itself had said Medicare Advantage."""
    tk = refused(w, payer="ANTHEM BLUE CROSS", cc=BLUE)
    w.load(in_ema(w) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    fid = listed(w)["finding_id"]
    w.conn.execute("UPDATE ema_lines SET payer_kind = 'commercial', payer_group = 'Anthem / BCBS', primary_payer = ?", (F.PAYERS["bcbs"],))
    w.conn.commit()
    assert list(st.own_plans(w.conn).values()) == ["16"] and plan(w, tk) == ("12", None) and not st.own_plans(w.conn)
    w.run(TODAY)
    f = listed(w)
    assert (f["finding_id"], f["payer_kind"]) == (fid, "commercial")


@pytest.mark.parametrize("cut, cc, is_advantage", [("253", BLUE, True), ("144", BLUE, False), ("45", BLUE, False), ("253", "FEDERAL EMPLOYEE PROGRAM", False),
                                                  ("253", "BLUE ACCESS PPO", False)], ids=["the cut", "an incentive", "the contract", "another program", "an employer plan"])
def test_medicares_own_cut_on_the_payment_says_it_whatever_ema_calls_the_plan(w, cut, cc, is_advantage):
    """Only Medicare and its Advantage plans hold back the federal 2% (CO-253). EMA has the member under the company's plain name: a refusal and the payment of
    the corrected claim, both are that plan's (two rows held its prices against the company's commercial ones, 1 Jan 2027)."""
    no = refused(w, payer="ANTHEM BLUE CROSS", cc=cc)
    yes = refused(w, 2, payer="ANTHEM BLUE CROSS", cc=cc, why=("CO", cut), paid=147, on="2026-06-20")
    w.conn.execute("UPDATE claims SET patient_control_number = ? WHERE transaction_key = ?", (F.claim_id(1), yes))
    w.load(in_ema(w, primary=F.PAYERS["bcbs"]) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    assert [plan(w, tk) for tk in (no, yes)] == [("16", "12") if is_advantage else ("12", None)] * 2


@pytest.mark.parametrize("cfi, own", [("HM", "16"), ("12", "16"), ("MC", "MC")])
def test_a_plan_for_people_with_medicare_and_medicaid_is_a_medicare_advantage_plan(w, cfi, own):
    """A fully integrated plan (FIDE) filed as an HMO answers first as Medicare does; what it files as Medicaid's is its Medicaid half."""
    tk = refused(w, payer="ANTHEM BLUE CROSS", cfi=cfi, cc="INDIANA FIDE")
    w.load(in_ema(w, primary=F.PAYERS["bcbs"]) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    assert plan(w, tk) == (own, cfi if own != cfi else None)


# -------------------------------------------------------------------------------------------------------------- what follows from it
def test_the_sites_own_checks_and_its_page_read_the_same_plan(w):
    refused(w)
    w.load(in_ema(w, primary=AETNA_MA) + [late(D(2026, 7, 8))])
    w.run(TODAY)
    f = listed(w)
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        told = json.dumps(story.explain(w.conn, f["finding_id"], today=TODAY), default=str)
    finally:
        w.conn.row_factory = was
    assert "fully insured" not in told, "Aetna's two years are for employers' insured plans"
    w.conn.execute("DELETE FROM findings")
    w.conn.commit()
    gap = [g for g in every_dollar.account(w.conn, TODAY)["gap_lines"] if g["code"] == "11102"]
    assert [g["payer_group"] for g in gap] == ["Aetna Medicare Advantage"]
    selfcheck.self_audit(w.conn, today=TODAY, force=True)
    missed = [r for lst in ("gap", "unseen") for r in selfcheck.audit_lists(w.conn, lst) if r["key"].endswith("|11102")]
    assert [r["payer_group"] for r in missed] == ["Aetna Medicare Advantage"]


def test_an_item_a_person_worked_keeps_its_id_and_their_word(w, monkeypatch):
    """The claim was listed as the commercial plan's before the rule."""
    from remitwatch import actions
    tk = refused(w)
    w.load(in_ema(w, primary=AETNA_MA) + [late(D(2026, 7, 8))])
    with monkeypatch.context() as m:
        m.setattr(detect, "own_plans", lambda conn: {})
        w.run(TODAY)
    f = listed(w)
    assert (f["payer_group"], plan(w, tk)[0]) == ("Aetna", "12")
    actions.apply_status(w.conn, f["finding_id"], "appealed", "sent today", None, "Biller One", at=f"{TODAY}T12:00:00+00:00")
    w.conn.commit()
    w.run(TODAY)
    g = listed(w)
    assert (g["finding_id"], g["payer_group"], g["status"]) == (f["finding_id"], "Aetna Medicare Advantage", "appealed")


def test_a_question_whose_lines_are_another_plans_leaves_by_name(w, monkeypatch):
    """Ten pathology tests of one company, five paid at its price and five at the practice's smaller charge: "your charge is below what this insurer
    allows". Those five were its Medicare Advantage plan's, which pays less. The release that reads them so drops the question, and the
    self-check knows why: an item that leaves without a reason is kept and shown in red."""
    for k in range(10):
        own = k < 5
        tk = remit(w.s, trace=F.check_no(700 + k), paid_on=ON, payer="AETNA",
                   claims=[{"pcn": F.claim_id(60 + k), "last": f"SAMPLE{chr(65 + k)}", "first": "DELTA",
                            "lines": [(S, "88305", 150 if own else 60, 98 if own else 60, [("CO", "45", 52)] if own else [],
                                       {"allowed_cents": 9800 if own else 6000, "paid_units": 1})]}])
        w.conn.execute("UPDATE claims SET claim_filing_indicator = '12', contract_class = ? WHERE transaction_key = ?",
                       ("OPEN CHOICE PPO (TESTPLAN)" if own else NAMED, tk))
    w.conn.commit()
    w.load([late(D(2026, 7, 8))])
    with monkeypatch.context() as m:
        m.setattr(detect, "own_plans", lambda conn: {})             # (the release before)
        w.run(TODAY)
    asked = w.items("signal = 'CHARGE_BELOW_RATE' AND COALESCE(stale, 0) = 0")
    assert [(f["payer_group"], f["procedure_code"]) for f in asked] == [("Aetna", "88305")]
    det = w.run("2026-07-11")
    assert w.items("signal = 'CHARGE_BELOW_RATE' AND COALESCE(stale, 0) = 0") == []
    assert det.retired.get(asked[0]["finding_id"]) == "plan_read_anew" and det.ema_counts["plan_read_anew"] == 1
    van = check(w, "vanished")
    assert van["status"] == "ok" and van["info"]["routes"] == {"retired:plan_read_anew": 1}, van


def test_it_leaves_by_name_too_after_a_run_that_stopped_before_it_saved(w, monkeypatch):
    """A release restarts the server in the middle of the first analysis by the new rules: the claims were already put under their own plan, the list was
    not saved. The next run finds nothing to put right, and still says why the question leaves."""
    for k in range(10):
        own = k < 5
        tk = remit(w.s, trace=F.check_no(700 + k), paid_on=ON, payer="AETNA",
                   claims=[{"pcn": F.claim_id(60 + k), "last": f"SAMPLE{chr(65 + k)}", "first": "DELTA",
                            "lines": [(S, "88305", 150 if own else 60, 98 if own else 60, [("CO", "45", 52)] if own else [],
                                       {"allowed_cents": 9800 if own else 6000, "paid_units": 1})]}])
        w.conn.execute("UPDATE claims SET claim_filing_indicator = '12', contract_class = ? WHERE transaction_key = ?",
                       ("OPEN CHOICE PPO (TESTPLAN)" if own else NAMED, tk))
    w.conn.commit()
    w.load([late(D(2026, 7, 8))])
    with monkeypatch.context() as m:
        m.setattr(detect, "own_plans", lambda conn: {})             # (the release before)
        w.run(TODAY)
    asked = w.items("signal = 'CHARGE_BELOW_RATE' AND COALESCE(stale, 0) = 0")
    assert len(asked) == 1

    def stopped(self):
        raise KeyboardInterrupt
    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(detect.Detector, "save", stopped)
        w.run("2026-07-11")
    w.conn.rollback()
    det = w.run("2026-07-11")
    assert w.items("signal = 'CHARGE_BELOW_RATE' AND COALESCE(stale, 0) = 0") == []
    assert det.retired.get(asked[0]["finding_id"]) == "plan_read_anew" and check(w, "vanished")["status"] == "ok"
    assert w.conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'detect:read_anew%'").fetchone()[0] == 0      # (the list on file knows it now)


def test_the_same_kind_of_plan_is_read_from_the_name_and_the_indicator():
    """What the store gives such a claim is what every reader makes of a plan filed right."""
    assert codes.payer_group_kind("AETNA", "16") == ("Aetna Medicare Advantage", "medicare_advantage")
    assert codes.payer_group_kind("ANTHEM BLUE CROSS", "16") == ("Anthem / BCBS Medicare Advantage", "medicare_advantage")
