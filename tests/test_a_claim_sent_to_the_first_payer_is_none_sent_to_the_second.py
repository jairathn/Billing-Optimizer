"""
A claim sent to the first payer again is no claim sent to the second one (1 Jan 2027).

A second insurer often gets its claim from Medicare, never from the practice, so our claim files hold one payer for it: Medicare. The rules took the
payer number of that file for the second insurer's own (the newest claim on file that was out when it answered), and the next claim that went to
Medicare read "Sent again electronically to" the second insurer: its refusal left the list and waited for an answer nobody had been asked for.
Medicare's refusal of that next claim read as "Rebilled to Medicare" on the same row: it left nothing for a second insurer to look at either.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import selfcheck as sc
from remitwatch import settled, states, x12_837
from tests import ema_fixtures as F
from tests.test_a_new_payment_only_modmed_shows_after_one_taken_back import medicares, page
from tests.test_detect_second_payer_more import S, _env, ema_medicare, late, w  # noqa: F401
from tests.test_the_second_payer_has_only_the_old_answer import OPEN, PAID, TODAY, back, medicare, posting, supplement

D = dt.date
MEDICARE, SUPPLEMENT = ("MEDICARE TEST REGION", "MED01"), ("TEST MEDIGAP LIFE", "SUP01")


def sent(w, on, to, resp, freq="1"):
    """Our claim of the visit, as the claim files hold it: the day it went out, whom to, and the place it gives that payer."""
    x12_837.ensure_schema(w.conn)
    cid = F.claim_id(8)
    key = f"K{cid}-{on}-{resp}"
    w.conn.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, rendering_npi, payer_name, payer_id, payer_resp, frequency_code, bht_created,
                      service_date, total_charge_cents) VALUES (?, ?, '1999999984', ?, ?, ?, ?, ?, ?, 15000)""", (key, cid, *to, resp, freq, on, S))
    w.conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, charge_cents, units, service_date)
                      VALUES (?, ?, ?, 1, '99213', '', 15000, 1, ?)""", (f"{key}-1", key, cid, S))
    w.conn.commit()


def share_refused(w, *claims, received=None, since=()):
    """Medicare paid and left $18.00, and sent the claim on; the supplement refused that share on Jun 1 for something missing. `claims`: ours.
    `since`: what Medicare answered after that, each (the day, its lines, the day it had received the claim)."""
    medicare(w, "2026-03-20", PAID, k=1, crossover="TEST MEDIGAP LIFE")
    supplement(w, "2026-06-01", ("CO", "16", 18), charge_=18, k=3)
    if received:
        w.conn.execute("UPDATE claims SET received_date = ? WHERE claim_status_code = '2'", (received,))
        w.conn.commit()
    for on, lines, came in since:
        medicare(w, on, lines, k=6)
        w.conn.execute("UPDATE claims SET received_date = ? WHERE transaction_key IN (SELECT transaction_key FROM transactions WHERE payment_date = ?)", (came, on))
        w.conn.commit()
    w.load(ema_medicare(8, posted=D(2026, 3, 25), check=F.check_no(209)) + [posting(D(2026, 6, 4), 0, k=3), late(D(2026, 7, 8))])
    sent(w, "2026-03-03", MEDICARE, "P")
    for claim in claims:
        sent(w, *claim)
    w.run(TODAY)
    f, = w.items(OPEN)
    assert f["carc"] == "16" and f["shortfall_cents"] == 1800, (f["signal"], f["carc"], f["shortfall_cents"])
    return f


@pytest.mark.parametrize("received", [None, "2026-05-20"], ids=["no_day_of_receipt", "the_day_it_had_the_claim"])
def test_a_claim_sent_to_medicare_again_is_none_to_the_supplement(w, received):
    f = share_refused(w, ("2026-06-10", MEDICARE, "P"), received=received)
    out = page(w, f)
    text = out["verdict"]["sentence"] + out["next_step"]["action"]
    assert f["work_state"] == "work_now" and "Sent again" not in text and "resubmitted claim" not in text, (f["work_state"], f["state_rule"], text)


@pytest.mark.parametrize("received", [None, "2026-05-20"], ids=["no_day_of_receipt", "the_day_it_had_the_claim"])
def test_a_claim_sent_to_the_supplement_waits_for_its_answer(w, received):
    f = share_refused(w, ("2026-06-10", SUPPLEMENT, "S"), received=received)
    assert (f["work_state"], f["state_rule"]) == ("waiting", "work_waiting") and "Sent again electronically to" in f["state_basis"], (f["work_state"], f["state_rule"])


def test_a_claim_sent_to_medicare_after_one_to_the_supplement_changes_nothing(w):
    """Its own claim went out before it refused: the later one to Medicare is still Medicare's."""
    f = share_refused(w, ("2026-05-12", SUPPLEMENT, "S"), ("2026-06-10", MEDICARE, "P"), received="2026-05-13")
    assert f["work_state"] == "work_now", (f["work_state"], f["state_rule"], f["state_basis"])


@pytest.mark.parametrize("sends", [(), (("2026-06-10", MEDICARE, "P"),)], ids=["by_its_remittance", "by_the_claim_file_too"])
def test_medicares_refusal_of_that_claim_is_no_work_on_the_supplements(w, sends):
    """Medicare called the claim sent again a duplicate: nothing went on to the supplement, which still has the same old claim."""
    f = share_refused(w, *sends, since=[("2026-06-20", [(S, "99213", 150, 0, [("OA", "18", 150)])], "2026-06-11")])
    out = page(w, f)
    text = out["verdict"]["sentence"] + out["next_step"]["action"]
    assert f["work_state"] == "work_now" and "Rebilled to" not in text, (f["work_state"], f["state_rule"], text)


AGAIN = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
DEDUCTIBLE = [(S, "99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], {"allowed_cents": 9000})]


@pytest.mark.parametrize("new,said", [(AGAIN, "Medicare (other) paid its $72.00 as first payer, and this is the part it left"),
                                      (DEDUCTIBLE, "Medicare (other) paid $72.00 on Mar 20, 2026 and took it back on Jun 20, 2026")], ids=["paid_again", "put_on_the_patient"])
@pytest.mark.parametrize("reason", ["16", "22"])
def test_what_medicare_pays_again_is_its_own_part_and_never_the_share(w, new, said, reason):
    """The supplement refused the share, and staff sent the claim to Medicare again: it took its payment back and processed the visit anew on one check
    (EMA's two postings of a like amount make nothing). The row was closed, "the work was answered with a payment", with the share still unpaid, and only
    the weekly check said so (2 Jan 2027)."""
    medicare(w, "2026-03-20", PAID, k=1)
    supplement(w, "2026-06-01", ("CO" if reason == "16" else "OA", reason, 18), charge_=18, k=3)
    medicare(w, "2026-06-20", back(PAID), status="22", k=6)
    medicare(w, "2026-06-20", new, k=6)
    w.conn.execute("""UPDATE claims SET received_date = '2026-06-11' WHERE claim_status_code <> '22'
                      AND transaction_key IN (SELECT transaction_key FROM transactions WHERE payment_date = '2026-06-20')""")
    w.conn.commit()
    w.load(ema_medicare(8, posted=D(2026, 3, 25), check=F.check_no(209))
           + [posting(D(2026, 6, 4), 0, k=3), medicares(214, -72, D(2026, 6, 23)), medicares(214, new[0][3], D(2026, 6, 23)), late(D(2026, 8, 28))])
    w.run("2026-08-30")
    f, = w.items("carc = ?", reason)
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "open", 1800), (f["work_state"], f["state_rule"], f["state_basis"])
    assert said in f["state_basis"], f["state_basis"]
    sc.self_audit(w.conn, today="2026-08-30", force=True)
    got = {lst: [x["cents"] for x in sc.audit_lists(w.conn, lst, limit=1000) if x["category"] == "second_payer_denied"] for lst in ("listed", "gap")}
    assert got == {"listed": [1800], "gap": []}, got


# --------------------------------------------------------------------------------------- whom a claim file went to: each thing the rule looks at, alone
def _file(payer, pid, resp="P"):
    return {"claim_id": "CLAIM1", "payer": payer, "payer_id": pid, "resp": resp, "date": "2026-03-03", "freq": "1", "services": set()}


def _answer(key, payer, status, on, cfi="12", adj=(("CO", "16", 1800),), paid=0):
    return {"line_key": key, "claim_key": f"c{key}", "pcn": "CLAIM1", "payer": payer, "cfi": cfi, "status": status, "date": on, "svc": S, "code": "99213",
            "paid": paid, "adj": list(adj), "rmk": [], "cadj": [], "crmk": [], "charge": 15000, "allowed": None, "units": 1}


def _facts(answers, files, *, primary=None, secondary=None, share=None, group="Cigna", status="2"):
    own = _answer("own", "CIGNA", status, "2026-06-01")
    ev = {"second_share": {"first_payer": share}} if share else {}
    return {"item": {"patient_control_number": "CLAIM1", "line_key": "own", "claim_key": "cown", "payer_group": group, "payment_date": "2026-06-01",
                     "service_date": S, "procedure_code": "99213", "evidence": json.dumps(ev)},
            "r835": {"rows": [*answers, own]}, "s837": files,
            "ema": {"lines": [{"primary_payer": primary, "secondary_payer": secondary}] if primary else []}}


FIRST = _answer("one", "MEDICARE TEST REGION", "1", "2026-03-20", "MB", (("PR", "2", 1800),), 7200)
TO_FIRST, TO_SECOND = _file("MEDICARE TEST REGION", "MED01"), _file("CIGNA", "CIG01", "S")


@pytest.mark.parametrize("fx,kept", [
    # the payer that comes first is known by its remittance alone, by EMA's first insurer alone, or by the share the item asks for alone
    (_facts([FIRST], [TO_FIRST, TO_SECOND]), ["CIG01"]),
    (_facts([_answer("one", "MEDICARE TEST REGION", "1", "2026-03-20", "MB")], [TO_FIRST, TO_SECOND]), ["CIG01"]),      # (that refused the claim)
    (_facts([], [TO_FIRST, TO_SECOND], primary="Medicare Test Region", secondary="Cigna"), ["CIG01"]),
    (_facts([], [TO_FIRST, TO_SECOND], share="Medicare (other)"), ["CIG01"]),
    # nothing says that the payer on the file comes first
    (_facts([], [TO_FIRST, TO_SECOND]), ["MED01", "CIG01"]),
    # a claim that gives its payer the second place is no claim to the first one, whatever that payer answered before
    (_facts([FIRST], [_file("MEDICARE TEST REGION", "MED01", "S"), TO_SECOND]), ["MED01", "CIG01"]),
    # Medicaid passes no claim on: a file under a state's name can be the plan's own
    (_facts([_answer("one", "KENTUCKY MEDICAID", "1", "2026-03-20", "MC", (("PR", "2", 1800),), 7200)], [_file("KENTUCKY MEDICAID", "KYM01"), TO_SECOND]), ["KYM01", "CIG01"]),
    # an insurer that answered first itself, its claim filed under its administrator's name, as EMA has it too
    (_facts([], [_file("UMR", "39026")], primary="UMR", status="1"), ["39026"]),
], ids=["by_its_remittance", "by_its_refusal", "by_ema", "by_the_share", "by_nothing", "second_place", "medicaid", "answered_first"])
def test_which_claim_files_went_to_the_insurer_that_answered(fx, kept):
    assert [s["payer_id"] for s in states._files_to_it(fx, "cigna")] == kept


@pytest.mark.parametrize("again,lost", [(TO_FIRST, True), (TO_SECOND, False)], ids=["to the first payer", "to the second"])
def test_a_claim_sent_to_the_first_payer_again_is_no_corrected_claim_to_the_second(again, lost):
    """EMA's action on the refused share says "submitted corrected claim", and no report says when. By the claim files it went to Medicare: the second insurer
    got nothing, and its time is over. One that went to the second insurer may still be there."""
    fx = _facts([FIRST], [TO_FIRST, TO_SECOND, dict(again, date="2026-06-10")])
    fx.update(ema={"lines": [{"action": "Submitted Corrected Claim"}], "pays": [], "reasons": []}, ar=[], rw={"events": []}, ctx={"span_837": ("2026-01-02", "2026-12-28")})
    work = [{"source": "production", "dated_by": "first_report", "kind": "corrected", "date": "2026-06-20"}]
    got = states.correction_lost(fx, work, "2026-11-28", "its dispute window", "2026-12-28")
    assert bool(got) is lost, got


# --------------------------------------------------------------------------------------- whose payment answers the work: each payer, alone
def _paid(payer, status, cfi="12"):
    return _answer("new", payer, status, "2026-06-20", cfi, (("CO", "45", 6000),), 7200)


@pytest.mark.parametrize("fx,closes", [
    # the second insurer refused the share: the first insurer's new payment is its own part, and the second one's own payment settles it
    (_facts([FIRST, _paid("MEDICARE TEST REGION", "1", "MB")], [TO_FIRST, TO_SECOND]), False),
    (_facts([FIRST, _paid("CIGNA", "2")], [TO_FIRST, TO_SECOND]), True),
    # a third insurer that pays as the first one left nobody's share: the claim has found its right payer
    (_facts([FIRST, _paid("HUMANA", "1")], [TO_FIRST, TO_SECOND]), True),
    # an insurer that refused as the first one, and the insurer that is the right one pays as the first
    (_facts([_paid("MEDICARE TEST REGION", "1", "MB")], [_file("CIGNA", "CIG01")], status="1"), True),
], ids=["the_first_insurers_again", "the_second_insurers_own", "a_third_insurers", "the_right_insurers"])
def test_whose_payment_answers_the_work(fx, closes):
    fx["item"].update(finding_id="0" * 24, signal="DENIED_MISSING_INFO", category="denial", carc="16", shortfall_cents=1800, charge_cents=15000)
    fx.setdefault("ctx", {})
    got = settled.paid_on_work(fx, "2026-06-11", "Sent again on Jun 11, 2026", [], lambda state, rule, text, rows: (state, rule))
    assert got == (("done", "paid_on_correction") if closes else None)


def test_an_insurer_that_paid_the_same_again_is_told_by_its_standing_payment():
    """Of the first insurer: "paid $72.00 as first payer". What the row's own insurer took back stays told as taken back: nothing of it may be called a first
    payer's, whatever it paid since."""
    for payer, cfi, told in (("MEDICARE TEST REGION", "MB", {"first": [7200], "back": []}), ("CIGNA", "12", {"back": [7200]})):
        new = _paid(payer, "1" if payer != "CIGNA" else "2", cfi)
        fx = _facts([FIRST, new], [])
        by = {"back": [{"n": 0, "kind": "back", "cents": 7200, "group": states.row_group(new)[0], "payer": payer, "date": "2026-03-20", "back_on": "2026-06-20"}]}
        states._put_right(fx, by)
        assert {k: [m["cents"] for m in v] for k, v in by.items()} == told, payer
