"""
A claim sent again is noticed on a row that hangs on EMA's visit number alone.

EMA's Production report gives a visit no claim number. A payment ties it to one of ours, or the A/R report does; a refused visit that neither
holds is known to an item by EMA's visit number only (106 open rows on 1 Jan 2027). The rules that decide an item's state looked for our claim
files and the payers' remittances by the item's own claim number, so on those rows a claim a biller sent again, or a second insurer's claim,
went unseen until EMA's next report, and the payer's new answer too. The claim file that holds the patient, the day, the code and the charge
says which claim the visit is (claim_numbers.by_link), as the pages already show it.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from remitwatch import appeals, states, story
from tests import ema_fixtures as F
from tests.test_a_deductible_only_modmed_shows import KK, our_claim, put_on_patient, run
from tests.test_detect_second_payer_more import _env, ar, charge, first_payer, late, w          # noqa: F401
from tests.test_ema_wiring import adj
from tests.test_second_payer_known_to_ema_alone import LATER

D = dt.date
P = F.PAYERS
TIED = pytest.mark.parametrize("tied", [False, True], ids=["by_the_visit_alone", "by_our_number"])


def refused(n=8, **kw):
    """EMA's visit `n`: a $150 99213 that Blue Cross refused for something missing (CO-16), posted April 10. No remittance on file says it."""
    kk = dict(patient=2, primary=P["bcbs"], **kw)
    return [charge(F.link_no(n), amount=150, svc=D(2026, 3, 2), **kk),
            adj(F.link_no(n), "CO-16", 150, svc=D(2026, 3, 2), posted=D(2026, 4, 10), payer=P["bcbs"], **kk)]


def again(w, n=8, *, to="BLUE CROSS TEST", resp="P", on="2026-05-21", freq="7", code="99213", cents=15000):
    """The claim sent again under its next number (C, three digits), by the claim files."""
    person, npi = w.conn.execute("SELECT person_key, rendering_npi FROM claims_837 WHERE patient_control_number = ?", (F.claim_id(n),)).fetchone()
    cid = F.claim_id(n, 2)
    w.conn.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, rendering_npi, payer_name, payer_resp, frequency_code, bht_created,
                      service_date, total_charge_cents, person_key) VALUES (?, ?, ?, ?, ?, ?, ?, '2026-03-02', ?, ?)""",
                   (f"K{cid}", cid, npi, to, resp, freq, on, cents, person))
    w.conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers, charge_cents, units,
                      service_date) VALUES (?, ?, ?, 1, ?, '', ?, 1, '2026-03-02')""", (f"K{cid}-1", f"K{cid}", cid, code, cents))
    w.conn.commit()


def the_row(w, signal):
    f, = w.items("signal = ? AND COALESCE(stale, 0) = 0", signal)
    return f


@TIED
def test_a_refusal_waits_once_its_claim_is_sent_again(w, tied):
    """The same story with the visit tied to our claim by EMA's A/R report and by the claim file alone: the same state on the same day."""
    w.load(refused() + [late(D(2026, 5, 19))], [ar(8, second=None, current=150)] if tied else None)
    our_claim(w, to="BLUE CROSS TEST")
    w.run(LATER)
    f = the_row(w, "EMA_DENIED")
    assert f["work_state"] == "work_now" and bool(f["patient_control_number"]) is tied, (f["work_state"], f["state_basis"])
    again(w)
    w.run("2026-05-22")
    got = the_row(w, "EMA_DENIED")
    assert got["work_state"] == "waiting" and (got["follow_up_on"] or "") > "2026-05-22", (got["work_state"], got["state_rule"], got["state_basis"])


@TIED
def test_the_payers_new_answer_closes_it(w, tied):
    """Blue Cross pays the claim sent again, by its remittance, before EMA's next report."""
    w.load(refused() + [late(D(2026, 5, 19))], [ar(8, second=None, current=150)] if tied else None)
    our_claim(w, to="BLUE CROSS TEST")
    w.run(LATER)
    again(w)
    first_payer(w, 8, pcn=F.claim_id(8, 2), paid_on="2026-06-05", lines=[("2026-03-02", "99213", 150, 120, [("CO", "45", 30)], {"allowed_cents": 12000})])
    w.run("2026-06-08")
    got = w.items("signal = 'EMA_DENIED' AND COALESCE(stale, 0) = 0")
    assert all(x["work_state"] == "done" for x in got), [(x["work_state"], x["state_rule"], x["state_basis"]) for x in got]


@TIED
def test_a_second_insurers_share_waits_once_its_claim_is_sent(w, tied):
    """Blue Cross put the whole price on the patient, by EMA's postings alone. Our claim to Cigna, the second insurer, goes out on May 21."""
    w.load(put_on_patient() + [late(D(2026, 5, 19))], [ar(8, current=120)] if tied else None)
    our_claim(w, to="BLUE CROSS TEST")
    w.run(LATER)
    assert the_row(w, "SECONDARY_NOT_BILLED")["work_state"] == "work_now"
    again(w, to="CIGNA", resp="S", freq="1")
    w.run("2026-05-22")
    got = the_row(w, "SECONDARY_NOT_BILLED")
    assert got["work_state"] == "waiting", (got["state_rule"], got["state_basis"])


def test_a_claim_that_may_be_another_visits_changes_nothing(w):
    """Two visits of the patient that day hold the same code and charge: which one our claim is, nobody can say, so the row stays as it was."""
    w.load(refused() + refused(9) + [late(D(2026, 5, 19))])
    our_claim(w, to="BLUE CROSS TEST")
    w.run(LATER)
    again(w)
    w.run("2026-05-22")
    got = w.items("signal = 'EMA_DENIED' AND COALESCE(stale, 0) = 0")
    assert {x["work_state"] for x in got} == {"work_now"}, [(x["work_state"], x["state_rule"]) for x in got]


def test_a_row_that_names_a_claim_keeps_its_own_number(w):
    """The visit's claim is read for the row that names none. One that names a claim (the third sending here) is about that one."""
    run(w, refused())
    our_claim(w, to="BLUE CROSS TEST")
    rows = [{"ema_link": F.link_no(8), "patient_control_number": number} for number in (None, F.claim_id(8, 3))]
    assert [x["patient_control_number"] for x in states._with_our_number(w.conn, rows)] == [F.claim_id(8), F.claim_id(8, 3)]


def test_the_stored_item_keeps_no_number(w):
    """What is read for the state never changes the store: the analysis gave the item no number (claim_numbers), and the pages show it by the visit."""
    run(w, refused())
    our_claim(w, to="BLUE CROSS TEST")
    w.run("2026-05-22")
    f = the_row(w, "EMA_DENIED")
    assert (f["patient_control_number"], f["ema_link"]) == (None, F.link_no(8)), f["patient_control_number"]


assert KK          # (the same patient and insurers as the shares of that file)


# ------------------------------------------------------------------------------------------------ what the page offers where no remittance is on file
MA = "UnitedHealthcare Medicare Advantage"


def _page(w, f):
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        return story.explain(w.conn, f["finding_id"], today=LATER)["next_step"]
    finally:
        w.conn.row_factory = was


@pytest.mark.parametrize("on_file", [False, True], ids=["by_modmed_alone", "by_its_remittance"])
def test_a_letter_is_offered_only_where_the_app_can_write_one(w, on_file):
    """A radiation session refused for want of an authorization, and our claim carried one. The letter is written from the payer's remittance. Where
    only ModMed shows the refusal the page offered it all the same, and the button ended in an error (2 Jan 2027: fifteen rows, before a release)."""
    kk = dict(patient=2, primary=MA)
    if on_file:
        first_payer(w, 8, status="1", payer="UNITEDHEALTHCARE MEDICARE ADVANTAGE", lines=[("2026-03-02", "G6001", 150, 0, [("CO", "197", 150)])])
    w.load([charge(F.link_no(8), cpt="G6001", amount=150, svc=D(2026, 3, 2), **kk),
            adj(F.link_no(8), "CO-197", 150, cpt="G6001", svc=D(2026, 3, 2), posted=D(2026, 4, 10), payer=MA, **kk), late(D(2026, 5, 19))])
    our_claim(w, to=MA, code="G6001")
    w.conn.execute("UPDATE claims_837 SET prior_auth = 'A0000001'")
    w.conn.commit()
    w.run(LATER)
    f = the_row(w, "DENIED_AUTH" if on_file else "EMA_DENIED")
    assert f["work_state"] == "work_now" and bool(f["claim_key"]) is on_file, (f["work_state"], f["state_rule"], f["state_basis"])
    nxt = _page(w, f)
    said = " ".join([nxt["action"], *nxt["steps"]])
    assert appeals.has_letter(f) is on_file
    assert ("build_packet" in nxt["buttons"]) is on_file, (nxt["route"], nxt["buttons"])
    assert ("No letter can be built here" in said) is not on_file, said
    assert "dispute" in nxt["action"], nxt["action"]


@pytest.mark.parametrize("f,written", [
    ({"signal": "EMA_DENIED", "claim_key": None}, False), ({"signal": "DENIED_AUTH", "claim_key": "c1"}, True),
    ({"signal": "TAKEBACK", "claim_key": None}, True), ({"signal": "FEE_SKIM", "claim_key": None}, True), ({"signal": "NO_ANSWER", "claim_key": ""}, False)])
def test_which_items_a_letter_can_be_written_for(f, written):
    assert appeals.has_letter(f) is written
