"""
Guard JLM's follow-up (the independent checker's findings on the hotfix release of 2 Dec 2026). The owner: no item on the
billers' list may be already worked or settled, and no money owed may be left on the table.

1. The money settled decides first. Guard JLM's state rules (stakes.decide: filed late, nothing at stake, the global
   answered, a post-op visit's resend, EMA's Ready for Posting) ran before the base's later settlement rules in
   states._decide (settled_in_ema with patient_paid_co, and the 835 archive's proven closures), so a line EMA shows
   settled, or a CO denial the patient paid in EMA, could be shown as lost to timely filing, accepted as nothing at stake
   or waiting for a posting. Where the money is settled, the settlement rules decide; JLM's rules decide the rest exactly
   as before (and what the store cannot show is said only after both, by states._cant_check).
2. The global answers only the codes it covers. A claim-level item (an EMA denial, a claim no payer answered) was closed
   as done, 'not owed', when its one procedure code was answered as the whole service on another claim, though its other
   codes (88312-26 beside 88305-26, a visit beside a pathology part) were still owed. Every line the claim lists is asked
   now: done only when the global answers every line with money on it; otherwise the claim stays listed for the codes
   still owed, worth what they are worth (the run stores that size), with the answer that covers the others named.
3. K3 retires the id the item has, and never a downcode still owed. A second payer's $0 line answering a downcode with
   only OA-23, CO-45 or CO-253 was read as an echo whatever was on file, and every K3 kind retired the line's
   CODE_CHANGED id, while the base's item for a downcode is DOWNCODE_SVC06's. Now the id retired (and the id a bundled
   visit keeps) is the one the base gives the line; a second payer's downcode is an echo only when the first payer's
   answer of the service is on file (with none, its line is the only answer: the downcode stays listed); and a downcode
   answered in $0 pieces is a split only beside a piece that carries the service's money.

Every patient, member number, claim, payer and amount is invented. Each test runs on the server's file store and on the
compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import ema_fixtures as F  # noqa: E402
from tests import test_states as TS  # noqa: E402
from tests.test_guard_jlm import _send837, _tables_837, _timely_item  # noqa: E402
from tests.test_scoreboard_year import store  # noqa: E402,F401  (store: the file store and the compact image)
from tests.test_states import _env, ledger  # noqa: E402,F401  (_env: the readers' settings; ledger: EMA's posting ledger)

D = dt.date


# ======================================================================================= 1: the money settled first
def _filed_late(store):
    """UnitedHealthcare's 90 days from the service: the only claim for the 99213 went out on day 92 and the payer said
    CO-29 (guard JLM's filed_late: lost to timely filing). The 837s on file reach back before the service."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(9), "2026-01-10", [("99212", "", 1, "2026-01-05")], sub="OTHER")
    _timely_item(store, dos=TS.S, paid_on="2026-06-15")
    d92 = (dt.date.fromisoformat(TS.S) + dt.timedelta(days=92)).isoformat()
    _send837(store, "K1", F.claim_id(1), d92, [("99213", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")


def test_1_a_co_denial_the_patient_paid_in_ema_is_refunded_or_appealed_never_lost_to_timely_filing(store, ledger, tmp_path):
    """Before EMA's report the item is lost to timely filing (filed_late): nothing on file settles it, and guard JLM's rule
    decides as before. EMA's report then shows the patient paid the whole $150.00 and the line closed: the payer's CO-29
    puts the service on the practice, so the practice holds the patient's money for it. That is work (refund the patient,
    or appeal: patient_paid_co), never a loss the scoreboard counts with the patient's money left in the account."""
    _filed_late(store)
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("expired", "filed_late"), st["state_basis"]
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), status="Resolved/Paid"),
                                      TS.pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 6, 18), status="Resolved/Paid"),
                                      TS.patient_pay(150, posted=D(2026, 6, 20)), TS.later(posted=D(2026, 6, 25))])
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("work_now", "patient_paid_co"), (st["rule"], st["state_basis"])
    assert "$150.00" in st["state_basis"] and "refund the patient" in st["state_basis"]


def test_1_a_post_op_visit_the_patient_paid_is_refunded_or_appealed_never_nothing_at_stake(store, ledger, tmp_path):
    """The post-op visit 99024 charged $1.50, denied CO-197: nothing at stake by its code (accepted) while nothing else is
    on file (the owner's decision of 2 Dec 2026 set no dollar floor, so the code, not the charge, decides). EMA then shows
    the patient paid the $1.50 and the line closed: a denial the payer put on the practice that the patient paid is the
    patient's money to refund (or the denial to appeal), never accepted as nothing at stake."""
    tk = TS.denied(store, code="99024", charge_=1.50, reason=("CO", "197"))
    TS.item(store, signal="DENIED_AUTH", procedure_code="99024", billed_code="99024", charge_cents=150, expected_cents=None,
            shortfall_cents=0, line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("accepted", "nothing_at_stake"), st["state_basis"]
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), cpt="99024", amount=1.50, status="Resolved/Paid"),
                                      TS.pay(F.link_no(1), F.check_no(1), 0, cpt="99024", status="Resolved/Paid"),
                                      TS.patient_pay(1.50, cpt="99024", posted=D(2026, 4, 10)), TS.later()])
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "patient_paid_co"), (st["rule"], st["state_basis"])
    assert "$1.50" in st["state_basis"]


ARCHIVE_DONE = [("answered_same_day", "Answered on another claim the same day", "Paid $90.00 on another claim the same day"),
                ("moved_to_patient", "Moved to the patient by the payer", "The payer's later answer put the $90.00 on the patient"),
                ("settled_by_prior_payer", "Settled by the prior payer", "The first payer's payment left nothing of the share")]


@pytest.mark.parametrize("reclass,label,proof", ARCHIVE_DONE)
def test_1_a_denial_the_835_archive_proves_settled_is_done_never_lost_to_timely_filing(store, reclass, label, proof):
    """The 835 archive's rules prove the denial settled (a proven 'done' reading the earlier closure does not take: a
    payment on another claim the same day, the payer's later answer to the patient, the prior payer's payment): done on
    that proof, with its rows, never expired as lost to timely filing. The same item with a 'likely' reading only is
    still decided by guard JLM's rule (a likely payment proves nothing)."""
    _filed_late(store)
    hint = {"rule": "same_day_answers", "action": "reclassify", "reclass": reclass, "label": label, "hint": f"{label}: {proof}.",
            "state_hint": "done", "strength": "proven",
            "proof": [{"source": "835", "kind": "proof", "date": "2026-04-01", "text": proof, "decisive": True}]}
    store.conn.execute("UPDATE findings SET evidence=?", (json.dumps({"archive_rule": hint}),))
    store.conn.commit()
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("done", "archive_" + reclass), (st["rule"], st["state_basis"])
    assert [e["text"] for e in st["evidence"]] == [proof]
    store.conn.execute("UPDATE findings SET evidence=?", (json.dumps({"archive_rule": dict(hint, strength="likely")}),))
    store.conn.commit()
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("expired", "filed_late"), (st["rule"], st["state_basis"])


def test_1_a_claim_the_patient_paid_in_full_is_settled_before_emas_ready_for_posting(store, ledger, tmp_path):
    """A claim no 835 answered, EMA's status Ready for Posting (guard JLM: waiting for the posting): EMA also shows the
    patient paid the whole $150.00 and the line closed. The patient's payment settles a claim no payer answered (done,
    patient_paid_no_answer, its proof EMA's posting); a payment from the payer now goes back to the patient."""
    TS.item(store, signal="NO_ANSWER", category="denial", actionable="review", carc=None, line_key=None, claim_key=None,
            transaction_key=None, source="ema", ema_link=F.link_no(1), payment_date=None, evidence={"sent": "2026-03-05"})
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), status="Ready for Posting", posted=D(2026, 3, 30)),
                                      TS.patient_pay(150, posted=D(2026, 3, 30)), TS.later()])
    st = TS.state(store, today="2026-05-02")
    assert (st["work_state"], st["rule"]) == ("done", "patient_paid_no_answer"), (st["rule"], st["state_basis"])
    assert st["proof"]["source"] == "production" and st["evidence"]


def test_1_cant_check_is_said_only_of_money_nothing_settles(store, ledger, tmp_path):
    """C16's shape: EMA posted CO-197 for 96405, no remittance and no authorization number on any claim sent: can't check.
    EMA's report then shows the patient paid the line in full and it closed: the settlement rules decide (never can't
    check, which is listed with the line's dollars as if nothing had come)."""
    _tables_837(store)
    TS.item(store, signal="EMA_DENIED", category="denial", carc="197", procedure_code="96405", billed_code="96405",
            line_key=None, claim_key=None, transaction_key=None, source="ema", payment_date="2026-04-30", ema_link=F.link_no(1))
    _send837(store, "K1", F.claim_id(1), "2026-03-05", [("96405", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    st = TS.state(store, today="2026-05-15")
    assert (st["work_state"], st["rule"]) == ("cant_check", "authorization_not_on_file"), st["state_basis"]
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), cpt="96405", status="Resolved/Paid"),
                                      TS.patient_pay(150, cpt="96405", posted=D(2026, 4, 20)), TS.later(posted=D(2026, 5, 10))])
    st = TS.state(store, today="2026-05-15")
    assert st["work_state"] != "cant_check" and st["rule"] in ("patient_paid_co", "settled_by_patient"), (st["rule"], st["state_basis"])


# ================================================================ 2: the global answers only the codes it covers
from remitwatch import detect, ema_reports as er, states  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.test_837_sends import _remits, _visits, clm837, member_of, send  # noqa: E402
from tests.test_features import svc  # noqa: E402
from tests.test_guard_jlm import clp  # noqa: E402

KINDS = ["file", "compact"]


def _store(tmp_path, kind: str) -> Store:
    if kind == "file":
        return Store(str(tmp_path / "s.sqlite"))
    s = Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (TS.SALT_HEX,))
    s.conn.commit()
    return s


def _parts_claim(store, lines, *, also=()):
    """C18's shape on a claim of several lines: Cigna adjudicated 88305 x2 as the whole service (allowed $208.26, all on
    the deductible) on one bill; the practice then billed parts again on a new bill (its 837: `lines`, as (code, modifier,
    units, charge in cents, expected in cents)), which EMA shows denied. `also`: more whole services Cigna adjudicated on
    other bills, as (bill number, code, paid in dollars)."""
    _tables_837(store)
    TS.remit(store, trace=F.check_no(1), paid_on="2026-03-20", payer="CIGNA", claims=[
        {"pcn": F.claim_id(2), "patient_id": "M-TEST-1", "lines": [TS.ln("88305", 380, 0, [("PR", "1", 208.26), ("CO", "45", 171.74)],
                                                                         allowed=208.26, units=2)]}])
    for n, code, paid in also:
        TS.remit(store, trace=F.check_no(n), paid_on="2026-03-22", payer="CIGNA", claims=[
            {"pcn": F.claim_id(n), "patient_id": "M-TEST-1", "lines": [TS.ln(code, 210, paid, [("CO", "45", 210 - paid)], allowed=paid)]}])
    _send837(store, "K1", F.claim_id(1), "2026-04-15", [(code, mod, units, TS.S) for code, mod, units, _c, _e in lines])
    charge = sum(c for _code, _m, _u, c, _e in lines)
    worth = sum(e for _code, _m, _u, _c, e in lines)
    top = max(lines, key=lambda x: x[3])[0]
    TS.item(store, signal="EMA_DENIED", category="denial", procedure_code=top, billed_code=top, carc=None,
            patient_control_number=F.claim_id(1), payment_date="2026-04-30", charge_cents=charge, expected_cents=worth,
            shortfall_cents=worth, payer_group="Cigna", payer_name="CIGNA", line_key=None, claim_key=None, transaction_key=None,
            source="ema", evidence={"lines": [[code, TS.S, c, "A/R Denied", "2026-04-30", c] for code, _m, _u, c, _e in lines],
                                    "line_expected": [e for _code, _m, _u, _c, e in lines]})


def test_2_a_claim_whose_one_code_the_global_answered_stays_listed_for_its_other_codes(store):
    """88305-TC x2 and 88312-TC billed again, EMA denied the claim. The global Cigna adjudicated on another bill answers
    88305's part only: the claim is never done as 'not owed' while 88312's $80.00 is still owed. It stays on its usual
    state for 88312, worth $80.00 (what is still owed), with the answer that covers 88305 among its evidence and in its
    basis. With 88312's whole service adjudicated on another bill too, the whole claim is done (both answers its proof)."""
    _parts_claim(store, [("88305", "TC", 2, 10916, 10916), ("88312", "TC", 1, 8000, 8000)])
    st = TS.state(store, today="2026-06-01")
    assert st["work_state"] == "work_now" and st["rule"] != "global_answered", (st["rule"], st["state_basis"])
    gp = st.get("global_part") or {}
    assert gp.get("left_cents") == 8000 and gp.get("left_codes") == ["88312"], gp
    assert [p["code"] for p in gp["parts"]] == ["88305"] and gp["parts"][0]["allowed_cents"] == 20826
    assert any("88305" in e["text"] and "not owed" in e["text"] for e in st["evidence"]), st["evidence"]
    assert "88312" in st["state_basis"] and "$80.00" in st["state_basis"], st["state_basis"]
    TS.remit(store, trace=F.check_no(3), paid_on="2026-03-22", payer="CIGNA", claims=[
        {"pcn": F.claim_id(3), "patient_id": "M-TEST-1", "lines": [TS.ln("88312", 210, 96.40, [("CO", "45", 113.60)], allowed=96.40)]}])
    st = TS.state(store, today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("done", "global_answered"), (st["rule"], st["state_basis"])
    assert "88305" in st["state_basis"] and "88312" in st["state_basis"] and len(st["evidence"]) == 2, st["evidence"]
    assert not st.get("global_part")


def test_2_a_visit_beside_the_part_is_still_owed_and_a_line_billed_at_nothing_is_not(store):
    """88305-TC x2 beside a 99213 ($70.00 expected): the global answers the part, never the visit, so the claim stays listed
    at $70.00. A 99024 billed at nothing beside the part is owed nothing: the claim is done on the global's answer."""
    _parts_claim(store, [("88305", "TC", 2, 10916, 10916), ("99213", "", 1, 15000, 7000)])
    st = TS.state(store, today="2026-06-01")
    assert st["work_state"] == "work_now" and (st.get("global_part") or {}).get("left_cents") == 7000, (st["rule"], st.get("global_part"))
    store.conn.execute("DELETE FROM findings")
    store.conn.execute("DELETE FROM lines_837")
    store.conn.execute("DELETE FROM claims_837")
    store.conn.commit()
    _send837(store, "K1", F.claim_id(1), "2026-04-15", [("88305", "TC", 2, TS.S), ("99024", "", 1, TS.S)])
    TS.item(store, signal="EMA_DENIED", category="denial", procedure_code="88305", billed_code="88305", carc=None,
            patient_control_number=F.claim_id(1), payment_date="2026-04-30", charge_cents=10916, expected_cents=10916,
            shortfall_cents=10916, payer_group="Cigna", payer_name="CIGNA", line_key=None, claim_key=None, transaction_key=None,
            source="ema", evidence={"lines": [["88305", TS.S, 10916, "A/R Denied", "2026-04-30", 10916],
                                              ["99024", TS.S, 0, "A/R Denied", "2026-04-30", 0]], "line_expected": [10916, 0]})
    st = TS.state(store, today="2026-06-01")
    assert (st["work_state"], st["rule"]) == ("done", "global_answered"), (st["rule"], st["state_basis"])


def test_2_a_part_the_global_covers_for_fewer_units_is_still_owed(store):
    """The global answered 88305 for 2 units; the claim billed 88305-TC for 3 units on two lines of its 837 (2 and 1) and
    88312-TC: neither part is answered (the global covers fewer units than the part billed), so nothing is taken off."""
    _parts_claim(store, [("88305", "TC", 2, 10916, 10916), ("88305", "TC", 1, 5458, 5458), ("88312", "TC", 1, 8000, 8000)])
    st = TS.state(store, today="2026-06-01")
    assert st["work_state"] == "work_now" and not st.get("global_part"), (st["rule"], st.get("global_part"))


def test_2_the_run_stores_the_claim_at_what_is_still_owed(store):
    """The detection run's save (Detector._set_states, on the server's file store and the serverless compact image) keeps
    the claim of the first test listed and stores it at $80.00, what 88312's part is worth, never the whole claim's
    $189.16; counted for the maintainers (meta ema:wiring global_part_sized). A claim the global answers wholly keeps its
    size: it is done."""
    _parts_claim(store, [("88305", "TC", 2, 10916, 10916), ("88312", "TC", 1, 8000, 8000)])
    det = Detector(store, run_id="t", today="2026-06-01")
    row = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    det._set_states([row])
    assert (row["work_state"], row["shortfall_cents"]) == ("work_now", 8000), (row["work_state"], row["shortfall_cents"], row["state_basis"])
    assert "88312" in row["state_basis"] and det.ema_counts["global_part_sized"] == 1
    assert det.ema_counts["global_part_sized_cents"] == 10916
    TS.remit(store, trace=F.check_no(3), paid_on="2026-03-22", payer="CIGNA", claims=[
        {"pcn": F.claim_id(3), "patient_id": "M-TEST-1", "lines": [TS.ln("88312", 210, 96.40, [("CO", "45", 113.60)], allowed=96.40)]}])
    row = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    det._set_states([row])
    assert (row["work_state"], row["state_rule"], row["shortfall_cents"]) == ("done", "global_answered", 18916), row["state_basis"]


@pytest.mark.parametrize("kind", KINDS)
def test_2_the_837_pass_lists_a_claim_only_for_the_codes_no_payer_answered(tmp_path, kind):
    """The guard beside it: the 837s show 88305-26 ($120.00) and 88312-26 ($90.00) sent to Anthem for one patient's day and
    no payer answered the bill; the same patient's 88305 was adjudicated as the whole service on another bill. The
    never-answered pass already leaves the answered part out of the claim: one item, about 88312 alone, at its own amount,
    Work now (never closed for 88305's answer, never sized with it)."""
    s = _store(tmp_path, kind)
    pcn = "CB0000G01C017"
    send(s, tmp_path, [clm837(pcn, [("88305", "120.00", "20260914", "26"), ("88312", "90.00", "20260914", "26")])], "20260915")
    _remits(s, tmp_path, [clp("CB0000G02C017", member_of(pcn), svc("88305", "180.00", "95.00", "95.00", "CAS*CO*45*85.00~",
                                                                    dos="20260914"), dos="20260914", charge="180.00", paid="95.00")],
            "20261001")
    _remits(s, tmp_path, _visits(), "20261110")
    Detector(s, run_id="t1").run()
    rows = {r["patient_control_number"]: dict(r) for r in s.query("SELECT * FROM findings WHERE signal='NO_ANSWER' AND COALESCE(stale,0)=0")}
    assert set(rows) == {pcn}, sorted(rows)
    f = rows[pcn]
    lines = json.loads(f["evidence"])["lines"]
    assert [ln[0] for ln in lines] == ["88312"] and f["procedure_code"] == "88312", lines
    assert f["work_state"] == "work_now" and f["shortfall_cents"] == lines[0][3], (f["work_state"], f["shortfall_cents"], f["state_basis"])
    s.close()


# ================================================================== 3: K3 retires the id the item has, never a downcode owed
from remitwatch.detect import _fid  # noqa: E402
from tests.test_guard_jlm import _visits as _rates  # noqa: E402  (a payer's usual rate: 25 other patients' paid lines)


def _k3_run(s) -> tuple[Detector, dict]:
    det = Detector(s, run_id="k3", today="2026-08-01")
    det.run()
    return det, {r["finding_id"]: dict(r) for r in s.query("SELECT * FROM findings WHERE COALESCE(stale,0)=0")}


def _line_of(s, pcn: str, charge_cents: int) -> str:
    return s.conn.execute("SELECT line_key FROM lines WHERE patient_control_number=? AND charge_cents=?", (pcn, charge_cents)).fetchone()[0]


HUMANA_RATES = ("20260301", "99214", "150.00", "110.00", "99213", "110.00", "80.00")


@pytest.mark.parametrize("kind", KINDS)
def test_3_a_second_payers_downcode_with_no_first_answer_on_file_stays_listed_under_its_own_id(tmp_path, kind):
    """Humana, paying second, answered the 99214 as 99213, paid $0, OA-23 and CO-45 only; Medicare's answer of the visit is
    not on file. The second payer's line is the only answer on file: the downcode (Medicare's, which Humana repeats) is
    still owed, so it stays listed as DOWNCODE_SVC06 under the id the line has, never retired as an echo of an answer
    nobody has."""
    s = _store(tmp_path, kind)
    rates = _rates(3000, 25, "99214", "150.00", "110.00", payer_dos="20260301") + _rates(3100, 25, "99213", "110.00", "80.00", payer_dos="20260301")
    echo = svc("99213", "150.00", "0.00", None, "CAS*OA*23*120.00~CAS*CO*45*30.00~", orig="99214", dos="20260405")
    _remits(s, tmp_path, rates + [clp("CB0077777C024", "H7777700", echo, status="2", cfi="15", dos="20260405", charge="150.00")],
            "20260720", payer="HUMANA", payer_id="61101")
    det, rows = _k3_run(s)
    lk = _line_of(s, "CB0077777C024", 15000)
    dc = [r for r in rows.values() if r["line_key"] == lk]
    assert [(r["signal"], r["finding_id"]) for r in dc] == [("DOWNCODE_SVC06", _fid("DOWNCODE_SVC06", lk))], dc
    assert _fid("DOWNCODE_SVC06", lk) not in det.retired and _fid("CODE_CHANGED", lk) not in det.retired, det.retired
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_3_an_echo_of_a_downcode_retires_the_id_the_item_has(tmp_path, kind):
    """Medicare's answer of the visit is on file (it paid the 99214 as billed): Humana's $0 99214-as-99213 with OA-23 and
    CO-45 only repeats it, no item. The line's item, listed while Medicare's answer was missing, leaves by the named rule
    (code_change_echo) under the id it has, DOWNCODE_SVC06's: never under CODE_CHANGED's, which would leave the listed item
    vanished, with no rule named."""
    s = _store(tmp_path, kind)
    rates = _rates(3000, 25, "99214", "150.00", "110.00", payer_dos="20260301") + _rates(3100, 25, "99213", "110.00", "80.00", payer_dos="20260301")
    echo = svc("99213", "150.00", "0.00", None, "CAS*OA*23*120.00~CAS*CO*45*30.00~", orig="99214", dos="20260405")
    _remits(s, tmp_path, rates + [clp("CB0077777C024", "H7777700", echo, status="2", cfi="15", dos="20260405", charge="150.00")],
            "20260720", payer="HUMANA", payer_id="61101")
    _, rows = _k3_run(s)
    lk = _line_of(s, "CB0077777C024", 15000)
    assert _fid("DOWNCODE_SVC06", lk) in rows                     # listed: Medicare's answer is not on file yet
    first = svc("99214", "150.00", "90.00", "112.50", "CAS*CO*45*37.50~CAS*PR*2*22.50~", dos="20260405")
    _remits(s, tmp_path, [clp("CB0077777C017", "1EG4TE5MK73", first, dos="20260405", charge="150.00", paid="90.00")], "20260710",
            payer="MEDICARE KY", payer_id="15102")
    det, rows = _k3_run(s)
    assert not [r for r in rows.values() if r["line_key"] == lk], [r["signal"] for r in rows.values() if r["line_key"] == lk]
    assert det.retired.get(_fid("DOWNCODE_SVC06", lk)) == "code_change_echo", det.retired
    assert _fid("CODE_CHANGED", lk) not in det.retired
    assert det.ema_counts["code_change_echo"] == 1 and det.ema_counts["code_change_echo_cents"] == 15000
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_3_a_downcode_answered_in_two_pieces_stays_listed_on_the_piece_that_carries_its_money(tmp_path, kind):
    """Anthem answered a 99214 in two $0 pieces, both reported as 99214 billed, 99213 paid: one allowed $80.00 and put on the
    patient's deductible (PR-1), one the CO-45 write-down. K3 read each as a piece of a service the other line carries, so
    the downcode left the lists with no line holding it. The piece that carries the service's money is the downcode
    (DOWNCODE_SVC06, under its own id); the write-down piece leaves as a split, under the id its item has."""
    s = _store(tmp_path, kind)
    rates = _rates(3200, 25, "99214", "150.00", "110.00", payer_dos="20260301") + _rates(3300, 25, "99213", "110.00", "80.00", payer_dos="20260301")
    pieces = (svc("99213", "80.00", "0.00", "80.00", "CAS*PR*1*80.00~", orig="99214", dos="20260405")
              + svc("99213", "40.00", "0.00", None, "CAS*CO*45*40.00~", orig="99214", dos="20260405"))
    _remits(s, tmp_path, rates + [clp("CB0088888C017", "A8888800", pieces, dos="20260405", charge="120.00")], "20260720",
            payer="ANTHEM", payer_id="00660")
    det, rows = _k3_run(s)
    carry, piece = _line_of(s, "CB0088888C017", 8000), _line_of(s, "CB0088888C017", 4000)
    got = [(r["signal"], r["finding_id"]) for r in rows.values() if r["line_key"] in (carry, piece)]
    assert got == [("DOWNCODE_SVC06", _fid("DOWNCODE_SVC06", carry))], got
    assert det.retired.get(_fid("DOWNCODE_SVC06", piece)) == "code_change_split", det.retired
    assert _fid("CODE_CHANGED", piece) not in det.retired and _fid("DOWNCODE_SVC06", carry) not in det.retired
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_3_a_visit_bundled_under_a_lower_visits_code_keeps_the_id_the_line_has(tmp_path, kind):
    """Anthem reported a second visit of the day as 99214 billed, 99213 paid, $0, CO-97 N19, beside the 99213 it paid: K3
    makes it the visit's bundling denial under the id the line had, which for a level lowered within its family is
    DOWNCODE_SVC06's (so a person's work on it stays with it), never CODE_CHANGED's."""
    s = _store(tmp_path, kind)
    lines = (svc("99213", "110.00", "80.00", "80.00", "CAS*CO*45*30.00~", dos="20260405")
             + svc("99213", "150.00", "0.00", None, "CAS*CO*97*150.00~LQ*HE*N19~", orig="99214", dos="20260405"))
    _remits(s, tmp_path, [clp("CB0099999C017", "A9999900", lines, dos="20260405", charge="260.00", paid="80.00")], "20260720",
            payer="ANTHEM", payer_id="00660")
    _, rows = _k3_run(s)
    lk = _line_of(s, "CB0099999C017", 15000)
    got = [r for r in rows.values() if r["line_key"] == lk]
    assert len(got) == 1 and got[0]["signal"].startswith("EM_BUNDLED") and got[0]["finding_id"] == _fid("DOWNCODE_SVC06", lk), \
        [(r["signal"], r["finding_id"]) for r in got]
    s.close()
