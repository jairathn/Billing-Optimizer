"""
A second payer never billed where the first payer's payment is in EMA alone (no remittance of it on file: a paper check, a
payer that sends no 835). The rule for a second payer never billed (SECONDARY_NOT_BILLED) read the remittances only, so the
share such a payer left was on no list; the weekly self-audit counted it as a gap (24 lines of the private copy).

The rule now reads EMA's own line too: the first payer's payment posted, a second payer on file, nothing from it, and a balance
left. It waits the 45 days a claim the first payer forwarded gets (no remittance says whether it was forwarded), is dated by the
second payer's filing limit, and leaves out what the remittances' rule leaves out, counted under the same names.

Every row is invented (the builders of tests/test_detect_second_payer_more.py). Each test runs on the server's file store, the
compact in-memory store a serverless run works on, and that store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions, states, story
from tests import ema_fixtures as F
from tests.limits import confirm_filing
from tests.test_deductible_with_medicaid_second import medicaid_pays
from tests.test_detect_second_payer_more import (SEC, SUP, W, _env, ar, charge, ema_claim, ema_medicare, first_payer, late,  # noqa: F401
                                                 other_claim, patient_paid, pay, w)
from tests.test_ema_wiring import adj

D = dt.date
P = F.PAYERS
LATER = "2026-05-20"                # 47 days after EMA posted the first payer's payment (3 April)


def load(w, *rows, ar_rows=None):
    w.load([r for part in rows for r in (part if isinstance(part, list) else [part])] + [late(D(2026, 5, 19))], ar_rows)


def the_item(w) -> dict:
    got = w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")
    assert len(got) == 1, [(x["signal"], x["shortfall_cents"]) for x in got]
    return got[0]


def test_the_share_a_payer_known_to_ema_alone_left_is_listed(w):
    """Blue Cross paid $90 of the $150 visit by a check no 835 carries, wrote $30 down and left $30. Cigna is the second payer in
    EMA and nothing from it is on file: an item of $30 on EMA's claim, work now, and the self-audit holds it. The step says that
    Blue Cross's remittance is not on file, so it has to be got first, and that it may show the claim was forwarded."""
    load(w, ema_claim(8, allowed=120), ar_rows=[ar(8)])
    w.run(LATER)
    f = the_item(w)
    assert (f["shortfall_cents"], f["work_state"], f["state_rule"], f["ema_link"]) == (3000, "work_now", "open", F.link_no(8))
    assert (f["line_key"], f["claim_key"], f["source"], f["procedure_code"]) == (None, None, "ema", "99213")
    assert (f["payment_date"], f["paid_cents"], f["payer_group"]) == ("2026-04-03", 9000, "Anthem / BCBS")
    ev = json.loads(f["evidence"])
    assert ev["second_payer"] == "Cigna" and ev["first_remittance"] == "not on file" and not ev.get("crossover")
    assert "Cigna" in f["deadline_basis"]
    got = w.audit(LATER)
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", 3000)], got
    told = story.explain(w.conn, f["finding_id"], today=LATER)
    words = json.dumps(told, default=str)
    assert "remittance is not on file" in words and "forwarded" in words and "its 835" not in words, words


def test_it_waits_as_long_as_a_forwarded_claim_does(w):
    """37 days after the posting: no remittance says whether Blue Cross forwarded the claim, so the share waits out the 45 days,
    counted, and the self-audit counts no gap either."""
    load(w, ema_claim(8))
    w.run("2026-05-10")
    assert w.snb() == []
    assert (w.wiring().get("snb_crossover_wait"), w.wiring().get("snb_crossover_wait_cents")) == (1, 3000), w.wiring()
    got = w.audit("2026-05-10")
    assert got["gap"] == [] and got["listed"] == [], got


@pytest.mark.parametrize("what,counter", [
    ("medicaid", "snb_medicaid_pays_nothing"), ("same", "snb_same_payer"), ("self", "snb_self_pay"), ("paid", "snb_other_paid_ema"),
    ("refused", "snb_second_answered_ema"), ("other_claim", "snb_other_paid_ema")])
def test_what_the_remittances_rule_leaves_out_is_left_out_here_too(w, what, counter):
    """The second payer is a Medicaid plan whose own price ($70) the first payment ($90) covers, the first payer's own company or the
    patient; it paid the line, or refused it, in EMA; or it paid the service on another of the patient's EMA claims. No item, each
    counted once under the name the other rule uses. (Until rules 2.30 any Medicaid plan's share was only counted here:
    tests/test_a_deductible_only_modmed_shows.py.)"""
    second = {"medicaid": "Medicaid of KY", "same": P["bcbs"], "self": "Self Pay"}.get(what, SEC)
    rows = [ema_claim(8, second=second)]
    kk = dict(patient=2, secondary=second, primary=P["bcbs"])
    if what == "paid":
        rows.append(pay(F.link_no(8), "PAPER-8", 10, posted=D(2026, 4, 28), payer=SEC, **kk))
    elif what == "refused":
        rows += [pay(F.link_no(8), "PAPER-8", 0, posted=D(2026, 4, 28), payer=SEC, **kk),
                 adj(F.link_no(8), "CO-16", 0.01, posted=D(2026, 4, 28), payer=SEC, **kk)]
    elif what == "other_claim":
        rows.append(other_claim(9))
    elif what == "medicaid":
        medicaid_pays(w, 70)
    load(w, *rows)
    w.run(LATER)
    assert w.snb() == [], w.snb()
    assert w.wiring().get(counter) == 1, w.wiring()
    assert w.audit(LATER)["gap"] == []


def test_the_patients_own_payment_comes_off_the_share(w):
    """The patient paid $12 of the $30 by EMA's postings: $18 is left for the second payer. Paid in full, nothing is."""
    kk = dict(on_link=True, secondary=SEC, primary=P["bcbs"])
    load(w, ema_claim(8), patient_paid(8, 1200, **kk), ema_claim(9, patient=3), patient_paid(9, 3000, patient=3, **kk))
    w.run(LATER)
    f = the_item(w)
    assert (f["ema_link"], f["shortfall_cents"]) == (F.link_no(8), 1800)


def test_a_balance_beyond_what_the_first_payer_left_is_not_the_second_payers(w):
    """EMA posted no write-down: its balance is $60, but the first payer allowed $120 and paid $90, so the share is $30."""
    load(w, ema_claim(8, co45=None, allowed=120))
    w.run(LATER)
    assert the_item(w)["shortfall_cents"] == 3000


@pytest.mark.parametrize("extra,cents,sure", [({}, 76000, False), ({"allowed": 400}, 16000, True), ({"co45": 600}, 16000, True)],
                         ids=["nothing_says_the_share", "the_allowed_amount_does", "a_write_down_does"])
def test_a_share_emas_postings_do_not_say_is_the_most_it_can_be(w, extra, cents, sure):
    """$1,000 charged, $240 paid by Blue Cross on paper. EMA posted neither an allowed amount nor a write-down, so its $760 balance is
    all Blue Cross did not pay, and not the share it left. The item said "paid and left $760.00" and asked to bill Cigna for it. It
    stays listed at the $760, and the row, the drawer and the step say that it is the most it can be and to read the EOB first."""
    kw = {"co45": None, **extra}
    load(w, ema_claim(8, amount=1000, paid=240, **kw), ar_rows=[ar(8, current=(cents if "co45" in extra else 76000) / 100)])
    w.run(LATER)
    f = the_item(w)
    told = story.explain(w.conn, f["finding_id"], today=LATER)
    said, step = told["verdict"]["sentence"], told["next_step"]
    assert (f["shortfall_cents"], f["work_state"], step["expected_cents"]) == (cents, "work_now", cents)
    for words in (f["title"], said, step["action"], step["expected_basis"] + json.loads(f["evidence"])["basis"]):
        assert ("most" in words.replace("at most what its allowed amount leaves", "")) is not sure, words
    assert f["hint"].startswith("Get Anthem / BCBS's EOB first" if sure else "Check first: get Anthem / BCBS's EOB."), f["hint"]
    assert "EOB" in step["action"], step["action"]
    assert w.audit(LATER)["gap"] == []


def test_the_follow_up_of_a_billed_share_names_it_once(w):
    """A person billed Cigna, and nothing came by the day to ask: the step said "when it will pay the the patient's share"."""
    load(w, ema_claim(8), ar_rows=[ar(8)])
    w.run(LATER)
    _billed(w, the_item(w))
    w.load([late(D(2026, 7, 10))])
    w.run("2026-07-15")
    f = the_item(w)
    step = story.explain(w.conn, f["finding_id"], today="2026-07-15")["next_step"]
    assert f["work_state"] == "work_now" and "pay the patient's share ($30.00)" in step["action"], (f["state_basis"], step["action"])


def test_a_service_a_remittance_answered_is_the_other_rules(w):
    """The same claim with the first payer's 835 on file: one item, from the remittance, never a second one from EMA's line."""
    first_payer(w, 8)
    load(w, ema_claim(8), ar_rows=[ar(8)])
    w.run(LATER)
    f = the_item(w)
    assert f["source"] == "835" and f["line_key"]


@pytest.mark.parametrize("units,pays,cents", [
    (2, [(80, 100), (20, 100)], 10000), (2, [(80, 100), (80, 100)], 4000), (1, [(50, 100), (30, 100)], 2000)],
    ids=["two_lesions_one_to_the_deductible", "two_lesions", "one_lesion_paid_in_two_parts"])
def test_two_payments_of_one_line_each_have_their_allowed_amount(w, units, pays, cents):
    """The last review of release 2 (22 Dec 2026). EMA's line holds two lesions of one code, and Blue Cross paid each on a day
    of its own by a check no 835 carries: $80 of $100 allowed, then $20 of $100 (the rest is the deductible). The largest of
    the two allowed amounts stood for both payments, so nothing was left for Cigna: the $100 share was in no item and no
    figure of the self-audit. One lesion paid in two parts still has one allowed amount, whatever EMA's balance says."""
    rows = [charge(F.link_no(8), cpt="11102", amount=150, patient=2, primary=P["bcbs"], secondary=SEC) for _ in range(units)]
    rows += [pay(F.link_no(8), F.check_no(108 + i), paid, cpt="11102", posted=D(2026, 4, 3 + 7 * i), payer=P["bcbs"], patient=2,
                 primary=P["bcbs"], secondary=SEC, allowed=allowed) for i, (paid, allowed) in enumerate(pays)]
    load(w, rows, ar_rows=[ar(8)])
    w.run("2026-05-29")
    assert the_item(w)["shortfall_cents"] == cents
    got = w.audit("2026-05-29")
    assert got["gap"] == [] and [x[:3] for x in got["listed"]] == [("2026-03-02|11102", "secondary_not_billed", cents)], got


def test_a_payment_on_a_remittances_check_is_never_read_as_known_to_ema_alone(w):
    """Blue Cross's check is on file as an 835 of another claim: EMA's posting carries that check (in_835), so the payment is not known
    to EMA alone, and what the remittance says of this claim is not known. Counted with its $30, never listed."""
    first_payer(w, 9, trace=F.check_no(108), last="OTHER", first="PERSON", lines=[("2026-03-05", "11102", 100, 100, [], {"allowed_cents": 10000})])
    load(w, ema_claim(8))
    w.run(LATER)
    on = w.conn.execute("SELECT MAX(in_835) FROM ema_line_payments WHERE link = ?", (F.link_no(8),)).fetchone()[0]
    assert on == 1 and w.snb() == [], w.snb()
    assert (w.wiring().get("snb_check_on_835"), w.wiring().get("snb_check_on_835_cents")) == (1, 3000), w.wiring()


def test_the_second_payer_paying_the_whole_claim_on_one_line_settles_the_other_lines_share(w):
    """Two services, $30 and $60 left. Cigna's $90 is posted whole on the visit: the other line's item is raised (no other payer
    posted on it) and the state closes it, done, on that payment, as it does for a share a remittance shows."""
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    load(w, ema_claim(8), charge(F.link_no(8), cpt="11102", amount=100, svc=D(2026, 3, 2), **kk),
         pay(F.link_no(8), F.check_no(108), 40, cpt="11102", svc=D(2026, 3, 2), posted=D(2026, 4, 3), payer=P["bcbs"], **kk),
         pay(F.link_no(8), "PAPER-8", 90, posted=D(2026, 5, 1), payer=SEC, **kk))
    w.run(LATER)
    got = [(f["procedure_code"], f["work_state"], f["state_rule"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")]
    assert got == [("11102", "done", "second_payer_paid")], got


def test_past_the_second_payers_limit_it_is_counted_never_listed(w, monkeypatch):
    """Cigna's 90 days end on May 31. Where its own manual says so the share is counted from a month later on and not listed; where
    nobody has confirmed them it stays listed until a year from the visit (usual_limit)."""
    load(w, ema_claim(8))
    w.run("2026-12-01")
    assert [(f["work_state"], f["state_rule"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")] == [("work_now", "past_usual_limit")]
    assert not w.wiring().get("snb_past_limit"), w.wiring()
    confirm_filing(monkeypatch, r"^Cigna$")
    w.run("2026-12-01")
    assert w.snb() == [] and w.wiring().get("snb_past_limit") == 1, w.wiring()


def test_a_payment_the_first_payer_took_back_leaves_no_share(w):
    """Blue Cross took its $90 back: nothing of it stands, so the visit is not a second payer's to finish."""
    load(w, ema_claim(8), pay(F.link_no(8), F.check_no(208), -90, posted=D(2026, 4, 20), patient=2, secondary=SEC, primary=P["bcbs"]))
    w.run(LATER)
    assert w.snb() == [], w.snb()


def test_each_service_of_the_claim_is_an_item_of_its_own_and_keeps_its_name(w):
    """Two services of one claim: two items, the same two on the next run (their ids come from EMA's claim, date and code)."""
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    load(w, ema_claim(8), charge(F.link_no(8), cpt="11102", amount=100, svc=D(2026, 3, 2), **kk),
         pay(F.link_no(8), F.check_no(108), 40, cpt="11102", svc=D(2026, 3, 2), posted=D(2026, 4, 3), payer=P["bcbs"], **kk))
    w.run(LATER)
    one = {f["finding_id"]: (f["procedure_code"], f["shortfall_cents"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")}
    assert sorted(one.values()) == [("11102", 6000), ("99213", 3000)]
    w.run("2026-05-21")
    assert {f["finding_id"]: (f["procedure_code"], f["shortfall_cents"])
            for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")} == one


def _billed(w, f, on="2026-05-21"):
    """A person marks the item billed on the page."""
    assert actions.apply_status(w.conn, f["finding_id"], "appealed", "Billed: Cigna, May 21", None, "Biller One", at=on + "T15:00:00Z")
    w.conn.commit()


def test_an_item_a_person_billed_stays_until_the_second_payer_answers(w):
    """A person billed Cigna on 21 May. It waits for Cigna. Cigna's $30 posts in EMA on 10 June: the item is never dropped as
    answered, it says Cigna paid and asks to be marked Paid."""
    load(w, ema_claim(8))
    w.run(LATER)
    f = the_item(w)
    _billed(w, f)
    w.run("2026-05-22")
    got = the_item(w)
    assert (got["finding_id"], got["status"], got["work_state"]) == (f["finding_id"], "appealed", "waiting"), got["state_basis"]
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load([pay(F.link_no(8), "PAPER-8", 30, posted=D(2026, 6, 10), payer=SEC, **kk), late(D(2026, 6, 12))])
    w.run("2026-06-12")
    got = the_item(w)
    assert (got["finding_id"], got["status"], got["state_rule"]) == (f["finding_id"], "appealed", "person_billed_paid"), got["state_basis"]


@pytest.mark.parametrize("status,state", [("appealed", "waiting"), ("dismissed", "accepted"), (None, "work_now")])
def test_the_first_payers_remittance_takes_the_item_over_with_a_persons_work(w, status, state):
    """Blue Cross's 835 arrives after the item was listed. The share is then listed on that remittance's line, one item, with what the
    person had recorded: billed, or let go. An item nobody touched keeps the day it was first listed. The old item is folded into
    the new one, so the self-checks know where it went."""
    load(w, ema_claim(8), ar_rows=[ar(8)])
    w.run(LATER)
    f = the_item(w)
    if status:
        assert actions.apply_status(w.conn, f["finding_id"], status, "Said by a person", None, "Biller One", at="2026-05-21T15:00:00Z")
        w.conn.commit()
    first_payer(w, 8)
    w.load([late(D(2026, 5, 22))])
    w.run("2026-05-23")
    got = the_item(w)
    assert got["finding_id"] != f["finding_id"] and got["line_key"] and got["source"] == "835"
    assert (got["status"], got["work_state"], got["first_seen"]) == (status or "open", state, f["first_seen"]), got["state_basis"]
    assert [x["finding_id"] for x in json.loads(got["evidence"])["folded"]] == [f["finding_id"]]
    if status:
        assert "Said by a person" in (got["notes"] or "")
    w.run("2026-05-24")
    assert (the_item(w)["finding_id"], the_item(w)["status"]) == (got["finding_id"], status or "open")
    fails = [r[0] for r in w.conn.execute("SELECT check_id FROM selfcheck_results WHERE status = 'fail'")] if w.conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'selfcheck_results'").fetchone() else []
    assert fails == []


def test_the_second_payers_answer_that_arrives_with_the_remittance_still_reaches_the_persons_item(w):
    """A person billed Cigna. Then Blue Cross's 835 and Cigna's $30 arrive together: the remittances' rule lists nothing for a share
    Cigna paid, so the person's item stays and asks to be marked Paid, never dropped."""
    load(w, ema_claim(8), ar_rows=[ar(8)])
    w.run(LATER)
    f = the_item(w)
    _billed(w, f)
    first_payer(w, 8)
    w.load([pay(F.link_no(8), "PAPER-8", 30, posted=D(2026, 6, 10), payer=SEC, patient=2, secondary=SEC, primary=P["bcbs"]),
            late(D(2026, 6, 12))])
    w.run("2026-06-12")
    got = the_item(w)
    assert (got["finding_id"], got["status"], got["state_rule"]) == (f["finding_id"], "appealed", "person_billed_paid"), got["state_basis"]


def test_an_unworked_item_leaves_once_the_second_payer_pays(w):
    load(w, ema_medicare(8))
    w.run(LATER)
    assert (the_item(w)["shortfall_cents"], the_item(w)["payer_group"][:8]) == (1800, "Medicare")
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"])
    w.load([pay(F.link_no(8), "PAPER-9", 18, posted=D(2026, 5, 25), payer=SUP, **kk), late(D(2026, 5, 26))])
    w.run("2026-05-27")
    assert w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0 AND work_state IN ('work_now', 'waiting')") == []
    assert states is not None
