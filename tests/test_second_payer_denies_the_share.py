"""
A second payer's $0 answer that denies the patient's share the first payer left (DN7: detect._second_share_denied), read on the
service the second payer rule reads (the review of the detection merge, 21 Dec 2026):

- the first payer answered the line under another code than the one billed (SVC06). The denial names the code billed, the code
  paid, or both, and is of the one service either way: listed once, at what is left of the share. It was on no list where it named
  the code billed, or both; beside the item a person had billed Cigna from, it was listed a second time where it named the code
  paid; and the patient's payment on EMA's line of the code billed was not read;
- the claim map pairs no EMA claim with the bill: EMA's line is the one its posting finds, so what the patient paid comes off;
- the first payer put the whole service on the patient's deductible: that is the share, though it paid nothing.

Every row is invented (the builders of tests/test_detect_second_payer_more.py). Each test runs on the server's file store, the
compact in-memory store a serverless run works on, and that store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions, selfcheck as sc, story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import (ME, SEC, W, _env, ar, charge, ema_claim, failing_checks, first_payer,  # noqa: F401
                                                 forced_conflict, late, patient_paid, pay, recoded, remit, w)
from tests.test_ema_wiring import adj

D = dt.date
P = F.PAYERS
S = "2026-03-02"
# the code Cigna's line names, and the code billed beside it (SVC06): the code billed; the code paid with the code billed; the code paid
NAMED = [("99213", None), ("99212", "99213"), ("99212", None)]
IDS = ["the_code_billed", "both_codes", "the_code_paid"]
ON, TODAY = "2026-05-20", "2026-05-25"


def cigna_denies(w, code="99213", billed=None, *, n=8, on=ON, status="2", charge_=150, left=30, adj_=None, last=ME[0], first=ME[1]):
    """Cigna, answering claim n as second payer, pays nothing and denies the share (CO-16, information missing); the rest is the
    first payer's adjudication (OA-23)."""
    extra = {"original_procedure_code": billed} if billed else {}
    remit(w.s, trace=F.check_no(200 + n), paid_on=on, payer="CIGNA TEST", status=status,
          claims=[{"pcn": F.claim_id(n), "last": last, "first": first,
                   "lines": [(S, code, charge_, 0, adj_ or [("CO", "16", left), ("OA", "23", charge_ - left)], extra)]}])


# EMA's claim status of a claim it still waits on: the self-audit reads no share of a service EMA calls paid, so a test that asks what
# the audit counts gives EMA's claim this status
PENDING = dict(status="Payment Pending")


def audited(w, today=TODAY) -> list[tuple]:
    """Every line the weekly self-audit gives, whatever its category (w.audit reads two others only, never this share's own):
    (list, category, cents, the state and signal of the item that holds it, or 'no_item')."""
    sc.self_audit(w.conn, today=today, force=True)
    out = []
    for lst in ("gap", "listed", "held", "past_window"):
        for x in sc.audit_lists(w.conn, lst, limit=10_000):
            r = w.conn.execute("SELECT work_state, signal FROM findings WHERE finding_id = ?", (x["finding_id"],)).fetchone() \
                if x["finding_id"] else None
            out.append((lst, x["category"], int(x["cents"]), tuple(r) if r else "no_item"))
    return sorted(out, key=str)


def counted(cents: int, state: str = "work_now", signal: str = "DENIED_MISSING_INFO") -> list[tuple]:
    """What `audited` says when the lists hold the whole share as Cigna's denial."""
    return [("listed", "second_payer_denied", cents, (state, signal))] if cents else []


def shares(w) -> list[tuple]:
    """The live items that carry the second payer's share: (signal, work state, status, payer group, cents)."""
    return sorted((f["signal"], f["work_state"], f["status"], f["payer_group"], f["shortfall_cents"]) for f in w.items(
        "COALESCE(stale, 0) = 0 AND (signal = 'SECONDARY_NOT_BILLED' OR payer_group = 'Cigna')"))


def denied(cents: int) -> list[tuple]:
    return [("DENIED_MISSING_INFO", "work_now", "open", "Cigna", cents)] if cents else []


@pytest.mark.parametrize("code,billed", NAMED, ids=IDS)
def test_a_share_a_person_billed_is_one_item_when_the_second_payer_denies_it(w, code, billed):
    """Blue Cross paid the 99213 as a 99212 and left $30; a person billed Cigna from the item, and Cigna denied it. The person's
    item works that answer. Named by the code paid alone, the denial was listed beside it, the same $30 twice in Work now."""
    recoded(w)
    w.load(ema_claim(8, **PENDING) + [late(D(2026, 5, 8))], [ar(8)])
    w.run("2026-05-10")
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    w.conn.commit()
    cigna_denies(w, code, billed)
    w.load([late(D(2026, 5, 22))])
    w.run(TODAY)
    assert shares(w) == [("SECONDARY_NOT_BILLED", "work_now", "appealed", "Anthem / BCBS", 3000)], shares(w)
    # (the self-audit keys a line by the code its payer billed it under: a denial that names the code paid alone is no answer of the
    # line it reads, which it then counts as a second payer never billed. The person's item holds it either way)
    category = "second_payer_denied" if "99213" in (code, billed) else "secondary_not_billed"
    assert audited(w) == [("listed", category, 3000, ("work_now", "SECONDARY_NOT_BILLED"))], audited(w)


@pytest.mark.parametrize("ema_code", ["99213", "99212"])
@pytest.mark.parametrize("code,billed", NAMED, ids=IDS)
def test_the_denial_of_a_recoded_lines_share_is_listed_once(w, code, billed, ema_code):
    """The same, nobody billed Cigna from the item (the claim went to it by itself). Whichever code its line names, and whichever EMA
    holds, the $30 is listed once, as Cigna's denial. Where Cigna's line named the code billed, or both codes, it was on no list."""
    recoded(w)
    w.load(ema_claim(8, cpt=ema_code, **PENDING) + [late(D(2026, 5, 8))], [ar(8, cpt=ema_code)])
    cigna_denies(w, code, billed)
    w.load([late(D(2026, 5, 22))])
    w.run(TODAY)
    assert shares(w) == denied(3000), shares(w)
    it = w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0")[0]
    ss = json.loads(it["evidence"])["second_share"]
    assert (ss["first_payer"], ss["first_paid_cents"], ss["share_cents"], ss["left_cents"], ss["ema_balance_cents"]) == \
        ("Anthem / BCBS", 9000, 3000, 3000, 3000), ss
    # (the self-audit keys a line by the code its payer billed it under, so it reads the denial beside Blue Cross's line only where it
    # names the code billed, and beside EMA's line only where the two name one code; the other forms were not on file once in the
    # practice's data, 22 Dec 2026)
    got = audited(w)
    if "99213" in (code, billed):
        assert counted(3000)[0] in got, got
    if ema_code in (code, billed):
        assert [x for x in got if x[0] == "gap"] == [], got


@pytest.mark.parametrize("paid,left", [(2000, 1000), (3000, 0)])
@pytest.mark.parametrize("ema_code", ["99213", "99212"])
@pytest.mark.parametrize("code,billed", NAMED, ids=IDS)
def test_what_the_patient_paid_comes_off_a_recoded_lines_share(w, code, billed, ema_code, paid, left):
    """EMA shows the patient paid $20, or all $30, of the share on its line of the visit: what is left is $10, or nothing. Where
    Cigna's line named the code paid and EMA's holds the code billed, the $30 was listed with nothing owed."""
    recoded(w)
    w.load(ema_claim(8, cpt=ema_code) + [patient_paid(8, paid, cpt=ema_code), late(D(2026, 5, 8))],
           [ar(8, cpt=ema_code, current=(3000 - paid) / 100)])
    cigna_denies(w, code, billed)
    w.load([late(D(2026, 5, 22))])
    w.run(TODAY)
    assert shares(w) == denied(left), shares(w)


@pytest.mark.parametrize("is_recoded", [False, True], ids=["as_billed", "recoded"])
@pytest.mark.parametrize("paid,left", [(0, 3000), (2000, 1000), (3000, 0)])
def test_what_the_patient_paid_comes_off_where_the_claim_map_holds_only_a_conflict(w, paid, left, is_recoded):
    """The claim map keeps EMA's claim only as a conflict. The second payer rule reads EMA's line by the posting of Blue Cross's
    payment (SB9); the denial read none, so the share the patient had paid was listed whole."""
    (recoded if is_recoded else first_payer)(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8) + ([patient_paid(8, paid)] if paid else []) + [late(D(2026, 5, 22))], [ar(8, current=(3000 - paid) / 100)])
    cigna_denies(w)
    forced_conflict(w, 8)
    w.run(TODAY)
    assert shares(w) == denied(left), shares(w)


def test_a_denial_naming_another_services_code_is_that_services(w):
    """Bill 8 holds a 99213 Blue Cross paid as a 99212 ($30 left) and a 99212 billed as such ($20 left). Cigna denies a 99212, with
    no code billed beside it: that is the 99212's $20, and the 99213's $30 is still to bill."""
    lines = [(S, "99212", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000, "original_procedure_code": "99213"}),
             (S, "99212", 100, 60, [("CO", "45", 20), ("PR", "2", 20)], {"allowed_cents": 8000})]
    first_payer(w, 8, lines=lines, last=ME[0], first=ME[1])
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load(ema_claim(8) + [charge(F.link_no(8), cpt="99212", amount=100, **kk),
                           pay(F.link_no(8), F.check_no(108), 60, cpt="99212", posted=D(2026, 4, 3), **kk),
                           adj(F.link_no(8), "CO-45", 20, cpt="99212", posted=D(2026, 4, 3), contractual=True, **kk),
                           late(D(2026, 5, 22))], [ar(8), ar(8, cpt="99212", current=20)])
    cigna_denies(w, "99212", charge_=100, left=20)
    w.run(TODAY)
    got = shares(w)
    assert [x for x in got if x[0] != "SECONDARY_NOT_BILLED"] == denied(2000), got
    assert [x[4] for x in got if x[0] == "SECONDARY_NOT_BILLED"] == [3000], got


def test_a_denial_of_a_code_two_recoded_services_were_paid_as_is_neither_ones(w):
    """Blue Cross paid a 99213 and a 99214 of the bill both as a 99212. Cigna's denial of a 99212 could be of either: it takes
    neither share off its list, and is no third item."""
    lines = [(S, "99212", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000, "original_procedure_code": "99213"}),
             (S, "99212", 200, 100, [("CO", "45", 60), ("PR", "2", 40)], {"allowed_cents": 14000, "original_procedure_code": "99214"})]
    first_payer(w, 8, lines=lines, last=ME[0], first=ME[1])
    kk = dict(patient=2, secondary=SEC, primary=P["bcbs"])
    w.load(ema_claim(8) + [charge(F.link_no(8), cpt="99214", amount=200, **kk),
                           pay(F.link_no(8), F.check_no(108), 100, cpt="99214", posted=D(2026, 4, 3), **kk),
                           adj(F.link_no(8), "CO-45", 60, cpt="99214", posted=D(2026, 4, 3), contractual=True, **kk),
                           late(D(2026, 5, 22))], [ar(8), ar(8, cpt="99214", current=40)])
    cigna_denies(w, "99212")
    w.run(TODAY)
    got = shares(w)
    assert [(x[0], x[4]) for x in got] == [("SECONDARY_NOT_BILLED", 3000), ("SECONDARY_NOT_BILLED", 4000)], got


ON_DEDUCTIBLE = [(S, "99213", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], {"allowed_cents": 12000})]


def _all_on_the_deductible(w, *, more=(), paid=0, balance=120):
    """Blue Cross allowed $120 of the visit and put all of it on the patient's deductible; EMA's line shows it so."""
    first_payer(w, 8, lines=ON_DEDUCTIBLE, last=ME[0], first=ME[1])
    w.load(ema_claim(8, paid=None, **PENDING) + list(more) + ([patient_paid(8, paid, **PENDING)] if paid else []) + [late(D(2026, 5, 22))],
           [ar(8, current=balance)])


@pytest.mark.parametrize("paid,left", [(0, 12000), (5000, 7000), (12000, 0)])
def test_a_share_that_is_the_whole_deductible_is_listed_when_the_second_payer_denies_it(w, paid, left):
    """Blue Cross paid nothing: the $120 it allowed is the patient's deductible, which is Cigna's to answer as the second payer. Its
    denial (CO-16) was on no list, since only a first payer that paid something was read; the self-audit counted a gap."""
    _all_on_the_deductible(w, paid=paid, balance=(12000 - paid) / 100)
    cigna_denies(w, left=120)
    w.run(TODAY)
    assert shares(w) == denied(left), shares(w)
    assert audited(w) == counted(left), audited(w)
    if left == 12000:
        it = w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0")[0]
        ss = json.loads(it["evidence"])["second_share"]
        assert (ss["first_paid_cents"], ss["share"], ss["share_cents"]) == (0, "deductible", 12000), ss
        words = json.dumps(story.explain(w.conn, it["finding_id"], today=TODAY), default=str)
        assert "deductible" in words, words


def test_a_deductible_the_first_payer_took_back_is_no_share(w):
    """Blue Cross reversed that answer since (claim status 22) and gave no other: no share is left for Cigna to owe, and its denial is
    no item."""
    _all_on_the_deductible(w)
    remit(w.s, trace=F.check_no(150), paid_on="2026-04-20", payer="BLUE CROSS TEST", status="22",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1],
                   "lines": [(S, "99213", -150, 0, [("CO", "45", -30), ("PR", "1", -120)], {"allowed_cents": -12000})]}])
    cigna_denies(w, left=120)
    w.run(TODAY)
    assert shares(w) == [], shares(w)


def test_the_first_payers_newest_answer_says_what_the_share_is(w):
    """Blue Cross put $120 on the deductible, then processed the claim again and paid $90 of it, $30 coinsurance: the share Cigna
    denied is $30."""
    _all_on_the_deductible(w, more=[pay(F.link_no(8), F.check_no(160), 90, posted=D(2026, 4, 22), patient=2, secondary=SEC, primary=P["bcbs"],
                                        payer=P["bcbs"])], balance=30)
    first_payer(w, 8, paid_on="2026-04-20", trace=F.check_no(160), last=ME[0], first=ME[1])
    cigna_denies(w)
    w.run(TODAY)
    assert shares(w) == denied(3000), shares(w)


def test_a_first_payer_that_denied_the_service_left_no_share(w):
    """Blue Cross denied the visit (CO-16 on all of it) and put nothing on the patient: its denial is the service's item, and Cigna's
    is no share."""
    first_payer(w, 8, lines=[(S, "99213", 150, 0, [("CO", "16", 150)], {})], last=ME[0], first=ME[1])
    w.load(ema_claim(8, paid=None, co45=None) + [late(D(2026, 5, 22))], [ar(8, current=150)])
    cigna_denies(w, left=150)
    w.run(TODAY)
    assert shares(w) == [], shares(w)


# ==================================================================== the first payer answers again after the second payer's denial
# (the review of release 2, 21 Dec 2026)
def _cigna_denied_in_april(w, person=None, *, share=30, **kw):
    """Blue Cross paid $90 of the visit on Apr 1 and left $30; Cigna denied the $30 on Apr 20 (CO-16), and the item is listed. `person`:
    the status Biller One set on it."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8, **PENDING) + [late(D(2026, 4, 24))], [ar(8)])
    cigna_denies(w, on="2026-04-20", **kw)
    w.run("2026-04-25")
    assert shares(w) == denied(100 * share), shares(w)
    if person:
        fid = w.items("payer_group = 'Cigna'")[0]["finding_id"]
        assert actions.apply_status(w.conn, fid, person, "Sent Cigna the first payer's EOB", None, "Biller One", at="2026-04-25T15:00:00+00:00")
        w.conn.commit()


def _answers_again(w, n=8, *, on="2026-05-10", paid=90, pr=30, reason="2", reversed_=False, trace=None):
    """Blue Cross answers claim n again: `paid` of the visit and `pr` on the patient (`reason`: 2 the coinsurance, 1 the deductible);
    `reversed_`: after it takes its first answer back on the same remittance (claim status 22)."""
    who = {"pcn": F.claim_id(n), "last": ME[0], "first": ME[1]}
    back = dict(who, status="22", lines=[(S, "99213", -150, -90, [("CO", "45", -30), ("PR", "2", -30)], {"allowed_cents": -12000})])
    new = dict(who, status="1", lines=[(S, "99213", 150, paid, [("CO", "45", 150 - paid - pr)] + ([("PR", reason, pr)] if pr else []),
                                        {"allowed_cents": 100 * (paid + pr)})])
    remit(w.s, trace=trace or F.check_no(400 + n), paid_on=on, payer="BLUE CROSS TEST", claims=([back] if reversed_ else []) + [new])


def _posted_again(n=8, *, paid=90, posted=D(2026, 5, 12)):
    """EMA's postings of that remittance: the $90 taken back and what Blue Cross paid instead."""
    kk = dict(svc=D(2026, 3, 2), posted=posted, payer=P["bcbs"], patient=2, secondary=SEC, primary=P["bcbs"], **PENDING)
    return [pay(F.link_no(n), F.check_no(400 + n), x, **kk) for x in (-90, paid) if x]


STATE_OF = {None: ("open", "work_now"), "in_progress": ("in_progress", "work_now"), "appealed": ("appealed", "waiting")}


@pytest.mark.parametrize("person", STATE_OF, ids=["nobody", "started", "sent"])
@pytest.mark.parametrize("paid,pr", [(90, 30), (20, 0)], ids=["its_answer_again", "a_payment_more"])
def test_the_first_payers_own_later_payment_never_pays_the_second_payers_denial(w, person, paid, pr):
    """Blue Cross sends its $90 answer again on May 10, with no reversal on file, or pays $20 more. That is Blue Cross's own money:
    Cigna still owes the $30 it denied. The item closed as Paid with $30 (or $20) recovered that never came, over a person's Started
    or Sent too, and the self-audit counted the $30 as money no list holds."""
    _cigna_denied_in_april(w, person)
    _answers_again(w, paid=paid, pr=pr)
    w.load([late(D(2026, 5, 22))])
    w.run(TODAY)
    status, state = STATE_OF[person]
    it = w.items("payer_group = 'Cigna'")
    assert [(f["status"], f["work_state"], int(f["stale"] or 0), f["shortfall_cents"], f["recovered_cents"]) for f in it] == \
        [(status, state, 0, 3000, None)], it
    assert "mark it Paid" not in it[0]["state_basis"], it[0]["state_basis"]
    assert ("answered this service again on 2026-05-10" if pr else "Check first: Anthem / BCBS paid $20.00 more on 2026-05-10") in it[0]["hint"], \
        it[0]["hint"]
    if pr:
        assert audited(w) == counted(3000, state), audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


def test_the_second_payers_own_payment_still_closes_its_denial_after_the_first_payer_paid_again(w):
    """The same, and Cigna pays the $30 on May 20: the item closes on Cigna's payment, $30 recovered, never on Blue Cross's."""
    _cigna_denied_in_april(w, "appealed")
    _answers_again(w)
    remit(w.s, trace=F.check_no(208), paid_on="2026-05-20", payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [(S, "99213", 150, 30, [("OA", "23", 120)], {})]}])
    w.load([late(D(2026, 5, 22))])
    w.run(TODAY)
    it = w.items("payer_group = 'Cigna'")
    assert [(f["status"], f["work_state"], f["recovered_cents"], f["recovered_date"]) for f in it] == [("resolved", "done", 3000, "2026-05-20")], it
    paid_later = json.loads(it[0]["evidence"])["paid_later"]
    assert (paid_later["payment_date"], paid_later["paid_cents"], paid_later["claim_status"]) == ("2026-05-20", 3000, "2"), paid_later
    assert audited(w) == [], audited(w)


def _charge_export(w, rows):
    """EMA's weekly Encounter and Charge Lines export: (claim id, insurance paid on the 99213 in cents or None, EMA's patient id)."""
    w.conn.executemany("""INSERT INTO ema_rows (row_fingerprint, family, source_name, row_index, service_date, claim_id, cpt, activity_type,
                                                insurance_payments_cents, patient_id)
                          VALUES (?, 'charge_lines', 'Encounter & Charge Lines.xlsx', ?, ?, ?, '99213', 'Charge', ?, ?)""",
                       [(f"f{i}", i, S, pcn, cents, who) for i, (pcn, cents, who) in enumerate(rows)])
    w.conn.commit()


@pytest.mark.parametrize("insurers_paid,closes", [(9000, False), (10000, False), (12000, True)],
                         ids=["blue_cross_alone", "ten_dollars_more", "cignas_share_too"])
def test_emas_charge_export_never_pays_the_denial_with_the_first_payers_money(w, insurers_paid, closes):
    """EMA's weekly charge export says what every insurer together paid on the line. Its $90 is Blue Cross's, so Cigna's denial of the
    $30 stays listed: it closed as Paid, $30 recovered, as soon as that export was on file. $120 holds Cigna's $30 too, and closes it."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8, **PENDING) + [late(D(2026, 5, 22))], [ar(8)])
    cigna_denies(w)
    _charge_export(w, [(F.claim_id(8), insurers_paid, None)])
    w.run(TODAY)
    got = [(f["status"], f["work_state"], f["shortfall_cents"], f["recovered_cents"]) for f in w.items("payer_group = 'Cigna'")]
    assert got == [("resolved", "done", 3000, 3000) if closes else ("open", "work_now", 3000, None)], got
    if not closes:
        assert audited(w) == counted(3000), audited(w)
        assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


@pytest.mark.parametrize("payer,status,paid,closes", [("BLUE CROSS TEST", "1", 90, False), ("CIGNA TEST", "2", 30, True)],
                         ids=["blue_cross_pays_it", "cigna_pays_the_share"])
def test_another_bills_payment_pays_the_denial_only_when_it_is_the_share(w, payer, status, paid, closes):
    """The visit was entered again under a bill of its own, and EMA ties both bills to one patient. Blue Cross's $90 on the new bill is
    its own part again; Cigna's $30 there is the share, and closes the denial."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    remit(w.s, trace=F.check_no(700), paid_on="2026-04-01", payer="BLUE CROSS TEST",       # a visit is paid once a day: 80 patients say so
          claims=[{"pcn": F.claim_id(40 + i), "last": "OTHER", "first": "ONE", "member": f"MEMBER{100 + i:06d}",
                   "lines": [(S, "99213", 150, 90, [("CO", "45", 60)], {"allowed_cents": 9000})]} for i in range(80)])
    cigna_denies(w, on="2026-04-20")
    remit(w.s, trace=F.check_no(309), paid_on="2026-05-10", payer=payer, status=status,
          claims=[{"pcn": F.claim_id(9), "last": ME[0], "first": ME[1],
                   "lines": [(S, "99213", 150, paid, [("CO", "45", 30), ("PR", "2", 30)] if paid == 90 else [("OA", "23", 120)], {})]}])
    _charge_export(w, [(F.claim_id(8), None, "EMA-77"), (F.claim_id(9), None, "EMA-77")])
    w.run(TODAY)
    got = [(f["patient_control_number"], f["status"], f["work_state"], f["shortfall_cents"], f["recovered_cents"])
           for f in w.items("payer_group = 'Cigna' AND signal = 'DENIED_MISSING_INFO'")]
    assert got == [(F.claim_id(8), "resolved", "done", 3000, 3000) if closes else (F.claim_id(8), "open", "work_now", 3000, None)], got


@pytest.mark.parametrize("more", [12, 15])
def test_a_paper_check_of_the_first_payer_is_no_money_on_the_share(w, more):
    """Blue Cross's own later $12 (or $15) came by a check no 835 carries, posted in EMA on May 12. EMA's balance, $18 (or $15), is what
    Cigna can still owe. The check closed the item as "Rebilled to Blue Cross, paid", with its money as recovered. It is not Cigna's:
    the item stays at the balance, and the per-run check that nothing listed was paid after its denial reads it the same way."""
    left = 3000 - 100 * more
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8, **PENDING) + [pay(F.link_no(8), "PAPER-9", more, svc=D(2026, 3, 2), posted=D(2026, 5, 12), payer=P["bcbs"], patient=2,
                                          secondary=SEC, primary=P["bcbs"], **PENDING), late(D(2026, 5, 22))], [ar(8, current=30 - more)])
    cigna_denies(w, on="2026-04-20")
    w.run(TODAY)
    got = [(f["signal"], f["status"], f["work_state"], f["shortfall_cents"], f["recovered_cents"]) for f in w.items("payer_group = 'Cigna'")]
    assert got == [("DENIED_MISSING_INFO", "open", "work_now", left, None)], got
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)
    if more == 12:          # (at half the share the audit reads EMA's insurance money over the first payer's 835 as another payer's)
        assert audited(w) == counted(left), audited(w)


def test_the_drawer_says_the_step_and_never_asks_whether_it_is_a_second_payers_answer(w):
    """EMA posted Blue Cross's $90 before Cigna's denial, as it does on most of these. The row and the drawer then said "Check first:
    find out whether this denial is a duplicate or a second payer's answer before doing anything else", which the item knows already:
    they say what Cigna's denial asks for, and that it is about the $30 share."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8, **PENDING) + [late(D(2026, 5, 22))], [ar(8)])
    cigna_denies(w)
    w.run(TODAY)
    it = w.items("payer_group = 'Cigna'")[0]
    told = story.explain(w.conn, it["finding_id"], today=TODAY)
    for words in (it["hint"] or "", it["state_basis"] or "", told["verdict"]["sentence"], told["next_step"]["action"]):
        assert "duplicate" not in words and "Check first" not in words, words
    assert "about the patient's share the primary left, $30.00" in it["hint"], it["hint"]
    assert told["next_step"]["action"].startswith("Supply what the remark asks for"), told["next_step"]
    assert (told["next_step"]["expected_cents"], it["shortfall_cents"]) == (3000, 3000)


@pytest.mark.parametrize("person", STATE_OF, ids=["nobody", "started", "sent"])
@pytest.mark.parametrize("paid,pr,reason", [(90, 30, "2"), (95, 25, "2"), (0, 120, "1")],
                         ids=["the_same_share", "a_smaller_share", "all_on_the_deductible"])
def test_a_first_payer_that_takes_its_answer_back_and_answers_again_leaves_the_denial_listed(w, person, paid, pr, reason):
    """On May 10 Blue Cross takes its $90 back and answers the visit again: $90 and $30 of coinsurance as before, or $95 and $25, or
    all of it on the deductible. Cigna's denial of Apr 20 stands: the item is worth the share Blue Cross's newest answer leaves, as
    the self-audit counts it. It left the lists, and a worked item was told that Blue Cross's own payment settled it."""
    _cigna_denied_in_april(w, person)
    _answers_again(w, paid=paid, pr=pr, reason=reason, reversed_=True)
    w.load(_posted_again(paid=paid) + [late(D(2026, 5, 22))])
    w.run(TODAY)
    status, state = STATE_OF[person]
    it = w.items("payer_group = 'Cigna'")
    assert [(f["status"], f["work_state"], int(f["stale"] or 0), f["shortfall_cents"], f["recovered_cents"]) for f in it] == \
        [(status, state, 0, 100 * pr, None)], it
    assert it[0]["payment_date"] == "2026-04-20", it[0]["payment_date"]        # its window runs from Cigna's answer
    share = json.loads(it[0]["evidence"])["second_share"]
    assert (share["share_cents"], share["first_paid_on"]) == (100 * pr, "2026-05-10"), share
    assert it[0]["hint"].startswith("Anthem / BCBS answered this service again on 2026-05-10, after this denial"), it[0]["hint"]
    assert audited(w) == counted(100 * pr, state), audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


@pytest.mark.parametrize("person", STATE_OF, ids=["nobody", "started", "sent"])
def test_a_first_payer_that_takes_its_answer_back_and_pays_it_in_full_leaves_no_share(w, person):
    """Blue Cross takes its $90 back and pays all $120 it allows: nothing is left for Cigna to pay, and nothing is counted."""
    _cigna_denied_in_april(w, person)
    _answers_again(w, paid=120, pr=0, reversed_=True)
    w.load(_posted_again(paid=120) + [late(D(2026, 5, 22))])
    w.run(TODAY)
    assert [f["shortfall_cents"] for f in w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0")] == [], shares(w)
    assert audited(w) == [], audited(w)


# ==================================================================== the second payer answers its own denial again, and EMA posts it
def _cigna_answers_again(w, *, on="2026-05-20", paid=30, again=0, posted=D(2026, 5, 22), pcn=None, trace=None):
    """Cigna answers claim 8 again: it pays `paid` of the share and denies `again` of it with the same reason (CO-16); the postings EMA
    makes of it, where `posted` gives their day."""
    adj_ = [("OA", "23", 120)] + ([("CO", "16", again)] if again else [])
    remit(w.s, trace=trace or F.check_no(300), paid_on=on, payer="CIGNA TEST", status="2",
          claims=[{"pcn": pcn or F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [(S, "99213", 150, paid, adj_, {})]}])
    return [pay(F.link_no(8), trace or F.check_no(300), paid, svc=D(2026, 3, 2), posted=posted, payer=SEC, patient=2, secondary=SEC,
                primary=P["bcbs"], **PENDING)] if posted and paid else []


@pytest.mark.parametrize("person", STATE_OF, ids=["nobody", "started", "sent"])
def test_the_second_payers_payment_closes_its_denial_when_ema_has_posted_it(w, person):
    """Cigna pays the $30 on May 20 and EMA posts it, as it posts nearly every remittance: the item closes as Paid, $30 recovered. The
    posting made the item leave the run without a word: nothing was recorded as recovered, and one a person had worked stayed on Work
    now, asking to be marked Paid."""
    _cigna_denied_in_april(w, person)
    w.load(_cigna_answers_again(w) + [late(D(2026, 5, 23))])
    w.run(TODAY)
    it = w.items("payer_group = 'Cigna'")
    assert [(f["status"], f["work_state"], int(f["stale"] or 0), f["shortfall_cents"], f["recovered_cents"], f["recovered_date"]) for f in it] == \
        [("resolved", "done", 0, 3000, 3000, "2026-05-20")], it
    assert audited(w) == [], audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


@pytest.mark.parametrize("person", [None, "appealed"], ids=["nobody", "sent"])
def test_the_second_payers_paper_check_closes_its_denial(w, person):
    """Cigna's $30 comes by a check no 835 carries, posted in EMA on May 12: the item closes on EMA's posting, $30 recovered, instead of
    leaving the run."""
    _cigna_denied_in_april(w, person)
    w.load([pay(F.link_no(8), "PAPER-9", 30, svc=D(2026, 3, 2), posted=D(2026, 5, 12), payer=SEC, patient=2, secondary=SEC, primary=P["bcbs"],
                **PENDING), late(D(2026, 5, 23))])
    w.run(TODAY)
    it = w.items("payer_group = 'Cigna'")
    assert [(f["status"], f["work_state"], int(f["stale"] or 0), f["recovered_cents"], f["recovered_date"]) for f in it] == \
        [("resolved", "done", 0, 3000, "2026-05-12")], it
    assert audited(w) == [], audited(w)


def _on_paper(cents, payer=SEC, day=12):
    """A payment of `cents` on claim 8 by a check no 835 carries, posted in EMA in May, after Cigna's denial."""
    return pay(F.link_no(8), "PAPER-9", cents / 100, svc=D(2026, 3, 2), posted=D(2026, 5, day), payer=payer, patient=2, secondary=SEC,
               primary=P["bcbs"], **PENDING)


@pytest.mark.parametrize("payer", [SEC, "Aetna Test"], ids=["the_second_payer", "another_plan"])
@pytest.mark.parametrize("person", STATE_OF, ids=["nobody", "started", "sent"])
def test_a_small_paper_check_comes_off_the_denied_share_and_never_closes_it(w, person, payer):
    """$10 of the $30 comes by a check only EMA shows: $20 is left to ask for, and the item and the self-audit both say so. (Release 2's
    rule took the $10 off the item, then closed the $20 as Paid with the same $10.)"""
    _cigna_denied_in_april(w, person)
    w.load([_on_paper(1000, payer), late(D(2026, 5, 23))])
    w.run(TODAY)
    [f] = w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0")
    assert (f["status"], f["shortfall_cents"], f["expected_cents"], f["recovered_cents"]) == (person or "open", 2000, 2000, None), f["state_basis"]
    assert f["work_state"] != "done" and f["hint"].startswith("Partly paid per EMA: $10.00"), (f["work_state"], f["state_basis"], f["hint"])
    got = audited(w)
    assert [(x[0], x[2]) for x in got] == [("listed", 2000)], got
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


def test_the_patients_payment_is_off_the_share_once_beside_a_small_paper_check(w):
    """The patient paid $12 of the $30, then Cigna $4 by a check only EMA shows: $14 is left to ask for. The $12 is off the item already:
    counted once more beside the $4, it closed the item as Paid."""
    _cigna_denied_in_april(w)
    w.load([patient_paid(8, 1200, posted=D(2026, 5, 2), **PENDING), _on_paper(400), late(D(2026, 5, 23))])
    w.run(TODAY)
    assert shares(w) == denied(1400), shares(w)
    assert [(x[0], x[2]) for x in audited(w)] == [("listed", 1400)], audited(w)


@pytest.mark.parametrize("payer", [SEC, "Aetna Test"], ids=["the_second_payer", "another_plan"])
@pytest.mark.parametrize("cents,left", [(1000, 2000), (2000, None)], ids=["under_half", "half_or_more"])
def test_a_denied_share_first_read_after_its_paper_check_is_what_is_left_of_it(w, cents, left, payer):
    """The denial and the paper check are both on file on the first run. Under half of the share, what is left is listed; half or more
    settles it, and nothing is listed: no item was there for the payment to close."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    cigna_denies(w, on="2026-04-20")
    w.load(ema_claim(8, **PENDING) + [_on_paper(cents, payer), late(D(2026, 5, 23))], [ar(8, current=30 - cents / 100)])
    w.run(TODAY)
    assert shares(w) == ([] if left is None else denied(left)), shares(w)
    got = audited(w)
    assert [(x[0], x[2]) for x in got] == ([] if left is None else [("listed", left)]), got


def test_another_plans_paper_check_settles_the_denied_share(w):
    """Another plan's $20 by a check only EMA shows is over half of the share: nothing is left to ask Cigna for. The item leaves under a
    reason of its own, never without a word."""
    _cigna_denied_in_april(w)
    w.load([_on_paper(2000, "Aetna Test"), late(D(2026, 5, 23))])
    w.run(TODAY)
    assert shares(w) == [] and audited(w) == [], (shares(w), audited(w))
    assert [r[0] for r in w.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone'")] == ["detect:second_share_paid_in_ema"]
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


@pytest.mark.parametrize("posted", [D(2026, 4, 12), D(2026, 4, 28)], ids=["posted_before_the_denial", "posted_after_it"])
def test_a_share_paid_before_the_denial_is_off_it_whenever_ema_posted_it(w, posted):
    """Another plan paid $10 of the $30 on Apr 10, on its own 835, before Cigna's denial of Apr 20; EMA posted it before the denial, or a
    week after it, and took $5 off the line since. EMA's balance of $15 is what is left, either way."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    remit(w.s, trace=F.check_no(300), paid_on="2026-04-10", payer="AETNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [(S, "99213", 150, 10, [("OA", "23", 140)], {})]}])
    cigna_denies(w, on="2026-04-20")
    kk = dict(svc=D(2026, 3, 2), patient=2, secondary=SEC, primary=P["bcbs"], **PENDING)
    w.load(ema_claim(8, **PENDING) + [pay(F.link_no(8), F.check_no(300), 10, posted=posted, payer="Aetna Test", **kk),
                                      adj(F.link_no(8), "CO-45", 5, posted=D(2026, 4, 28), contractual=True, payer=P["bcbs"], **kk),
                                      late(D(2026, 5, 22))], [ar(8, current=15)])
    w.run(TODAY)
    assert [(x[0], x[2], x[4]) for x in shares(w)] == [("DENIED_MISSING_INFO", "open", 1500)], shares(w)


def test_a_first_payers_denial_of_two_units_still_waits_for_both(w):
    """Leaving the first payer's money out of a second payer's denied share must not change any other denial: Blue Cross denied two
    units of a biopsy and pays one of them later. The other unit is still owed, so the denial stays."""
    who = {"pcn": F.claim_id(8), "last": ME[0], "first": ME[1]}
    for i, day in enumerate(("2026-03-20", "2026-03-22", "2026-03-24", "2026-03-26", "2026-03-28", "2026-03-30")):   # its usual $90 a unit
        remit(w.s, trace=F.check_no(700 + i), paid_on=day, payer="BLUE CROSS TEST",
              claims=[{"pcn": F.claim_id(40 + i), "last": "OTHER", "first": "ONE", "member": f"MEMBER{100 + i:06d}",
                       "lines": [(S, "11102", 150, 90, [("CO", "45", 60)], {"allowed_cents": 9000, "paid_units": 1})]}])
    remit(w.s, trace=F.check_no(108), paid_on="2026-04-01", payer="BLUE CROSS TEST",
          claims=[dict(who, lines=[(S, "11102", 300, 0, [("CO", "16", 300)], {"original_units": 2})])])
    remit(w.s, trace=F.check_no(208), paid_on="2026-05-10", payer="BLUE CROSS TEST",
          claims=[dict(who, lines=[(S, "11102", 150, 90, [("CO", "45", 60)], {"allowed_cents": 9000, "paid_units": 1})])])
    w.run(TODAY)
    it = [f for f in w.items("procedure_code = '11102'") if f["signal"].startswith("DENIED")]
    assert [(f["status"], f["work_state"]) for f in it] == [("open", "work_now")], [(f["signal"], f["status"], f["state_basis"]) for f in it]


# ==================================================================== EMA posts the denial, and writes the share off by its reason
def _denial_posted(cents=30, *, on=D(2026, 4, 22), n=8, cpt="99213", check=True, reason="CO-16", payer=SEC):
    """EMA's posting of Cigna's denial: $0 on its check and, `on` that day, `cents` taken off the balance as CO-16. Without `check`,
    the write-off alone, under any reason and name: a person's, on a day of its own."""
    kk = dict(cpt=cpt, svc=D(2026, 3, 2), posted=on, payer=payer, patient=2, secondary=SEC, primary=P["bcbs"], **PENDING)
    return ([pay(F.link_no(n), F.check_no(200 + n), 0, **kk)] if check else []) + (
        [adj(F.link_no(n), reason, cents, contractual=reason == "CO-45", **kk)] if cents else [])


@pytest.mark.parametrize("person", STATE_OF, ids=["nobody", "started", "sent"])
def test_a_denied_share_stays_listed_when_ema_posts_the_denial(w, person):
    """EMA posts Cigna's denial and takes the $30 off its balance as CO-16, as it does with a first payer's denial: Cigna still owes the
    $30, and the item stays, saying so. It left the lists the day EMA posted the very denial it asks to work, one a person had sent
    too, and the self-audit counted $30 with no item."""
    _cigna_denied_in_april(w, person)
    [before] = w.items("payer_group = 'Cigna'")
    w.load(_denial_posted() + [late(D(2026, 5, 22))])
    w.run(TODAY)
    [f] = w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0")
    assert (f["finding_id"], (f["status"], f["work_state"]), f["shortfall_cents"]) == (before["finding_id"], STATE_OF[person], 3000), f["state_basis"]
    if not person:
        assert "EMA wrote it off the day it posted" in f["state_basis"] and "settled" not in f["state_basis"], f["state_basis"]
    assert audited(w) == counted(3000, STATE_OF[person][1]), audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


@pytest.mark.parametrize("patient,left", [(0, 3000), (20, 1000), (30, 0)])
def test_the_patients_payment_still_comes_off_a_share_ema_wrote_off(w, patient, left):
    """The patient paid $20 of the $30 and EMA took the $10 left off as CO-16: the $10 is what Cigna can still be asked for. With all of
    it paid, nothing is."""
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load(ema_claim(8, **PENDING) + _denial_posted(30 - patient, on=D(2026, 5, 22))
           + ([patient_paid(8, patient * 100, **PENDING)] if patient else []) + [late(D(2026, 5, 23))], [ar(8, current=0)])
    cigna_denies(w)
    w.run(TODAY)
    assert shares(w) == denied(left), shares(w)
    assert [f["state_rule"] for f in _work(w)] == (["open"] if left else []), _work(w)         # (nothing asks to refund the patient)
    assert audited(w) == counted(left), audited(w)


def test_two_denied_lesions_ema_wrote_off_keep_their_own_shares(w):
    """Two lesions, $40 and $20 left, both denied, and EMA took the $60 off its one line of the code: two items of their own shares."""
    first, second, want = BOTH_DENIED["coinsurance_unequal"]
    _lesions(w, first, [(ON, F.claim_id(8), second)])
    w.load(_denial_posted(60, on=D(2026, 5, 22), cpt=LESION) + [late(D(2026, 5, 23))])
    w.run(TODAY)
    assert _open(w) == want, _open(w)
    assert audited(w) == counted(sum(want)), audited(w)


@pytest.mark.parametrize("before", [None, "2026-05-28"], ids=["one_run", "listed_before"])
def test_a_denial_beside_a_paper_payment_stays_listed_when_ema_posts_it(w, before):
    """The same where Blue Cross's $90 is in EMA alone: the $30 Cigna denied stays its item once EMA has taken it off as CO-16. An item
    "second payer never billed" that EMA's posting reaches first still leaves under the reason that Cigna answered."""
    _paper(w, run="2026-05-20")
    cigna_denies(w, on=CIGNA_ON)
    if before:
        w.run(before)
        assert shares(w) == denied(3000), shares(w)
    w.load(_denial_posted(on=D(2026, 5, 28)) + [late(D(2026, 5, 29))])
    w.run(CIGNA_READ)
    assert shares(w) == denied(3000), shares(w)
    assert _why_gone(w) == ["detect:snb_second_answered_835"], _why_gone(w)
    assert failing_checks(w, CIGNA_READ) == [], failing_checks(w, CIGNA_READ)


def test_a_share_ema_closed_under_another_name_is_not_this_payers(w):
    """EMA's line closed under another plan's name, or the first payer's: no share of Cigna's is left on it, as before."""
    _cigna_denied_in_april(w)
    w.load(_denial_posted(on=D(2026, 5, 20), check=False, payer="Aetna Test") + [late(D(2026, 5, 22))])
    w.run(TODAY)
    assert shares(w) == [], shares(w)


def test_a_paper_payments_share_the_first_payer_took_off_is_none_to_bill(w):
    """Blue Cross's payment is in EMA alone, and EMA took the $30 off under its own name: no second payer to bill, and no reason of the
    second payer rule counts it, as before."""
    _paper(w, current=0)
    w.load(_denial_posted(on=D(2026, 4, 3), check=False, payer=P["bcbs"]) + [late(D(2026, 5, 20))])
    w.run(TODAY)
    assert shares(w) == [], shares(w)
    assert {k: v for k, v in w.wiring().items() if k.startswith("snb_") and v} == {}, w.wiring()


def test_the_second_payers_payment_closes_a_denial_ema_had_written_off(w):
    """Sent again, Cigna pays the $30: EMA takes its write-off back and posts the payment, and the item closes as Paid."""
    _cigna_denied_in_april(w, "appealed")
    w.load(_denial_posted() + [late(D(2026, 5, 1))])
    w.run("2026-05-02")
    w.load(_denial_posted(-30, on=D(2026, 5, 22), check=False) + _cigna_answers_again(w) + [late(D(2026, 5, 23))])
    w.run(TODAY)
    it = w.items("payer_group = 'Cigna'")
    assert [(f["status"], f["work_state"], f["shortfall_cents"], f["recovered_cents"]) for f in it] == [("resolved", "done", 3000, 3000)], it
    assert audited(w) == [], audited(w)


@pytest.mark.parametrize("reason,person,want", [("CO-16", None, ("accepted", "staff_writeoff")), ("OA-209", None, ("accepted", "staff_writeoff")),
                                                ("CO-45", None, ("waiting", "touched_since")), ("CO-16", "in_progress", ("work_now", "person_started"))],
                         ids=["its_reason", "another_reason", "as_contractual", "started"])
def test_a_denied_share_a_person_wrote_off_later_is_read_as_a_first_payers_is(w, reason, person, want):
    """EMA's posting left the $30 open, and a person took it off weeks later, on a day with no remittance: that person's decision, on the
    owner's list of staff write-offs, or, taken off as contractual, something to look at first, as for a first payer's denial. The
    item left the lists, a gap in the self-audit. One a person started stays theirs."""
    _cigna_denied_in_april(w, person)
    w.load(_denial_posted(0) + _denial_posted(on=D(2026, 5, 20), check=False, reason=reason) + [late(D(2026, 5, 22))])
    w.run(TODAY)
    [f] = w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0")
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"], f["status"]) == (*want, 3000, person or "open"), f["state_basis"]
    held = "held" if want[0] == "accepted" else "listed"
    assert audited(w) == [(held, "second_payer_denied", 3000, (want[0], "DENIED_MISSING_INFO"))], audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


# ==================================================================== two lines of one code and one day: each its own share
LESION = "88305"


def _left(share, paid=90, charge_=150, units=1):
    """A line of Blue Cross's answer: `paid`, and `share` left to the patient (coinsurance, or the deductible where it paid nothing)."""
    return (S, LESION, charge_, paid, [("CO", "45", charge_ - paid - share), ("PR", "2" if paid else "1", share)],
            {"allowed_cents": (paid + share) * 100, "original_units": units, "paid_units": units if paid else None})


def _refused(share, charge_=150, reason="16"):
    """A line Cigna paid nothing on, denying `share` of it (CO-16), the rest the first payer's adjudication (OA-23)."""
    return (S, LESION, charge_, 0, [("CO", reason, share), ("OA", "23", charge_ - share)], {})


def _lesions(w, first, answers, *, ema=True, patient=0):
    """Claim 8 billed `first`'s lines of 88305 on one day: Blue Cross answers them on Apr 1, and Cigna as second payer in `answers`
    ([(day, claim id, lines)], its remittances 400, 401...). With `ema`, EMA's reports hold the service on one line, every payment
    posted two days after it, `patient` paid by the patient, and what is left on Cigna's claim."""
    first_payer(w, 8, lines=first, last=ME[0], first=ME[1])
    kk = dict(cpt=LESION, svc=D(2026, 3, 2), patient=2, secondary=SEC, primary=P["bcbs"], **PENDING)
    paid, co, total = sum(x[3] for x in first), sum(x[4][0][2] for x in first), sum(x[2] for x in first)
    rows = [charge(F.link_no(8), amount=total, units=float(len(first)), **kk),
            adj(F.link_no(8), "CO-45", co, posted=D(2026, 4, 3), contractual=True, payer=P["bcbs"], **kk)]
    if paid:
        rows.append(pay(F.link_no(8), F.check_no(108), paid, posted=D(2026, 4, 3), payer=P["bcbs"], **kk))
    if patient:
        rows.append(patient_paid(8, patient * 100, cpt=LESION))
    left = total - paid - co - patient
    for i, (on, pcn, lines) in enumerate(answers):
        remit(w.s, trace=F.check_no(400 + i), paid_on=on, payer="CIGNA TEST", status="2",
              claims=[{"pcn": pcn, "last": ME[0], "first": ME[1], "lines": lines}])
        got = sum(x[3] for x in lines)
        left -= got
        if got:
            rows.append(pay(F.link_no(8), F.check_no(400 + i), got, posted=dt.date.fromisoformat(on) + dt.timedelta(days=2), payer=SEC, **kk))
    if ema:
        w.load(rows + [late(D(2026, 5, 22))], [ar(8, cpt=LESION, current=left)] if left > 0 else [ar(9, cpt=LESION, current=5)])


def _open(w) -> list:
    """What each live item of Cigna's asks for, smallest first; every one is on Work now."""
    it = w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0 AND status NOT IN ('resolved', 'written_off') AND work_state != 'done'")
    assert {f["work_state"] for f in it} <= {"work_now"}, [(f["signal"], f["work_state"]) for f in it]
    return sorted(f["shortfall_cents"] for f in it)


BOTH_DENIED = {
    "deductible": ([_left(120, 0, 250)] * 2, [_refused(120, 250)] * 2, [12000, 12000]),
    "deductible_unequal": ([_left(120, 0, 250), _left(80, 0, 250)], [_refused(80, 250), _refused(120, 250)], [8000, 12000]),
    "deductible_and_coinsurance": ([_left(30), _left(120, 0, 250)], [_refused(30), _refused(120, 250)], [3000, 12000]),
    "coinsurance_unequal": ([_left(40), _left(20)], [_refused(40), _refused(20)], [2000, 4000]),
    "whole_charge_denied": ([_left(40), _left(20)], [_refused(150), _refused(150)], [2000, 4000]),
    "three_lesions": ([_left(30)] * 3, [_refused(30)] * 3, [3000, 3000, 3000]),
    "one_line_of_two_units": ([_left(240, 0, 500, units=2)], [_refused(120, 250)] * 2, [12000, 12000]),
}


@pytest.mark.parametrize("ema", [True, False], ids=["ema", "no_ema"])
@pytest.mark.parametrize("shape", BOTH_DENIED)
def test_each_of_two_denied_lines_is_worth_its_own_share(w, shape, ema):
    """Two lesions of one code on one day, and Cigna denies both: each item asks for its own line's share, and together they are the
    service's, as the audit counts it once. Two lesions wholly on the deductible were two items of both shares ($480.00 of work for
    $240.00 of money); where Blue Cross had paid on them, the unequal shares were halved."""
    first, second, want = BOTH_DENIED[shape]
    _lesions(w, first, [(ON, F.claim_id(8), second)], ema=ema)
    w.run(TODAY)
    assert _open(w) == want, _open(w)
    assert audited(w) == counted(sum(want)), audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


def test_what_the_patient_paid_comes_off_two_denied_lines_once(w):
    """Two lesions on the deductible, $120.00 each, and the patient paid $50.00 at the desk: $190.00 is left, on two items."""
    _lesions(w, [_left(120, 0, 250)] * 2, [(ON, F.claim_id(8), [_refused(120, 250)] * 2)], patient=50)
    w.run(TODAY)
    assert _open(w) == [7000, 12000], _open(w)
    assert audited(w) == counted(19000), audited(w)


# what sets a second lesion apart on the practice's own claim: the number it gives each line (REF 6R), or a modifier
APART = {"line_numbers": ({"line_control_number": "LN0011"}, {"line_control_number": "LN0012"}), "a_modifier": ({}, {"modifiers": '["59"]'}),
         "nothing": ({}, {})}


def _with(line, extra):
    """The line with what the practice's claim says of it."""
    return (*line[:5], {**line[5], **extra})


@pytest.mark.parametrize("apart,numbers,want", [
    ("line_numbers", ("CLAIM-A", "OTHER-B"), [2000, 4000]), ("a_modifier", ("CLAIM-A", "OTHER-B"), [2000, 4000]),
    ("nothing", ("CLAIM-A", "CLAIM-A"), [1000, 1000]), ("nothing", ("CLAIM-A", "OTHER-B"), [1000, 1000])],
    ids=["two_claims_of_its", "two_claims_of_its_one_with_59", "one_claim_answered_again", "answered_again_under_a_new_number"])
def test_two_lesions_the_first_payer_answered_on_two_days_leave_two_shares(w, apart, numbers, want):
    """Blue Cross answered the two lesions on two claims of its own, $40.00 left on Apr 1 and $20.00 on Apr 8; Cigna denied both lines
    on one answer: $60.00 of work. The same claim number answered again is one claim, whose newest answer leaves $20.00. So is a new number
    where nothing on the claim sets a second lesion apart: many payers number each answer anew (30 Dec 2026: 281 such pairs in three years,
    none of two lesions)."""
    for i, (day, line) in enumerate((("2026-04-01", _left(40)), ("2026-04-08", _left(20)))):
        tk = first_payer(w, 8, lines=[_with(line, APART[apart][i])], last=ME[0], first=ME[1], paid_on=day, trace=F.check_no(108 + i),
                         pcn=F.claim_id(8, sub=1 + i))
        w.s.conn.execute("UPDATE claims SET payer_claim_control_number = ? WHERE transaction_key = ?", (numbers[i], tk))
    remit(w.s, trace=F.check_no(400), paid_on=ON, payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [_refused(40), _refused(20)]}])
    w.s.conn.commit()
    w.run(TODAY)
    assert _open(w) == want, _open(w)
    assert audited(w) == counted(sum(want)), audited(w)


def _paid(cents, charge_=150, units=1):
    """A line Cigna paid as second payer, the rest the first payer's adjudication (OA-23)."""
    return (S, LESION, charge_, cents, [("OA", "23", charge_ - cents)], {"original_units": units, "paid_units": units})


def _on_patient(share, charge_=150):
    """A line Cigna put on the patient's own deductible with it (PR-1), paying nothing."""
    return (S, LESION, charge_, 0, [("OA", "23", charge_ - share), ("PR", "1", share)], {})


ONE_ANSWERED = {
    "the_other_paid": ([_left(30)] * 2, [_paid(30), _refused(30)], 3000),
    "the_smaller_paid": ([_left(40), _left(20)], [_refused(40), _paid(20)], 4000),
    "the_larger_paid": ([_left(40), _left(20)], [_paid(40), _refused(20)], 2000),
    "on_the_deductible": ([_left(120, 0, 250), _left(80, 0, 250)], [_refused(120, 250), _paid(80, 250)], 12000),
    "the_other_on_the_patient": ([_left(30)] * 2, [_on_patient(30), _refused(30)], 3000),
    "the_other_owes_nothing": ([_left(30), _left(0, 120)], [_refused(30), (S, LESION, 150, 0, [("OA", "23", 150)], {})], 3000),
    "authorization": ([_left(30)] * 2, [_paid(30), _refused(30, reason="197")], 3000),
}


@pytest.mark.parametrize("ema", [True, False], ids=["ema", "no_ema"])
@pytest.mark.parametrize("shape", ONE_ANSWERED)
def test_a_denied_line_beside_an_answered_one_is_listed_at_its_own_share(w, shape, ema):
    """Two lesions of one code on one day: Cigna pays the share of one (or puts it on the patient, or owes nothing on it) and denies
    the other's. The denied one is work, at its own share, as the audit counts it. Its payment on the first lesion read as half of the
    two shares paid, so nothing was listed; unequal shares were halved."""
    first, second, want = ONE_ANSWERED[shape]
    _lesions(w, first, [(ON, F.claim_id(8), second)], ema=ema)
    w.run(TODAY)
    assert _open(w) == [want], _open(w)
    signal = "DENIED_AUTH" if shape == "authorization" else "DENIED_MISSING_INFO"
    assert audited(w) == counted(want, signal=signal), audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


def test_one_unit_denied_of_a_line_the_first_payer_answered_as_two(w):
    """Blue Cross answered both units on one line and left $60.00; Cigna answered them on two, paid one unit's $30.00 and denied the
    other's: $30.00 of work. (The audit reads a share per line of the first payer's, so it takes the $60.00 for half paid.)"""
    _lesions(w, [_left(60, 180, 300, units=2)], [(ON, F.claim_id(8), [_paid(30), _refused(30)])])
    w.run(TODAY)
    assert _open(w) == [3000], _open(w)


MAY = "2026-05-01"
LATER = {       # Cigna's first answer (May 1), its later one (May 20): what stays open, what was recovered, what the audit counts
    "one_paid_one_denied_again": ([_refused(30)] * 2, [_paid(30), _refused(30)], [3000], 3000),
    "one_paid_alone": ([_refused(30)] * 2, [_paid(30)], [3000], 3000),
    "both_paid": ([_refused(30)] * 2, [_paid(30)] * 2, [], 6000),
    "one_put_on_the_patient": ([_refused(30)] * 2, [_on_patient(30)], [3000], 0),
    "the_denied_one_paid": ([_paid(30), _refused(30)], [_paid(30)], [], 3000),
}


@pytest.mark.parametrize("ema", [True, False], ids=["ema", "no_ema"])
@pytest.mark.parametrize("shape", LATER)
def test_a_later_answer_settles_the_one_line_it_answers(w, shape, ema):
    """Cigna denied two lesions' shares, then pays one: that item closes as Paid, $30.00 recovered, and the other stays at its own $30.00.
    One payment closed both items, and $30.00 still owed left the lists. The checks a run makes on itself read it the same way: the
    item still open was not paid after its denial."""
    before, after, want, back = LATER[shape]
    _lesions(w, [_left(30)] * 2, [(MAY, F.claim_id(8), before), (ON, F.claim_id(8, sub=2), after)], ema=ema)
    w.run(TODAY)
    assert _open(w) == want, _open(w)
    assert sum(f["recovered_cents"] or 0 for f in w.items("payer_group = 'Cigna'")) == back
    assert audited(w) == counted(sum(want)), audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


def test_one_line_of_two_units_that_pays_both_denied_lines_closes_both(w):
    """Cigna denied two lesions' shares, $30.00 each, then pays both on one line of two units: both items close, $30.00 recovered on each."""
    _lesions(w, [_left(30)] * 2, [(MAY, F.claim_id(8), [_refused(30)] * 2), (ON, F.claim_id(8, sub=2), [_paid(60, 300, units=2)])])
    w.run(TODAY)
    it = w.items("payer_group = 'Cigna'")
    assert sorted((f["status"], f["recovered_cents"]) for f in it) == [("resolved", 3000)] * 2, it


def test_a_sent_item_stays_when_the_second_payer_pays_the_lesion_beside_it(w):
    """A biller sent both lesions' claims to Cigna again on Apr 25; Cigna pays the $40.00 one on May 20: that item closes as Paid, and the
    $20.00 one stays theirs, Sent, back on Work now because the payer answered."""
    first = [_left(40), _left(20)]
    first_payer(w, 8, lines=first, last=ME[0], first=ME[1])
    remit(w.s, trace=F.check_no(400), paid_on="2026-04-20", payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [_refused(40), _refused(20)]}])
    w.run("2026-04-25")
    for f in w.items("payer_group = 'Cigna'"):
        assert actions.apply_status(w.conn, f["finding_id"], "appealed", "Sent Cigna the first payer's EOB", None, "Biller One",
                                    at="2026-04-25T15:00:00+00:00")
    w.conn.commit()
    remit(w.s, trace=F.check_no(401), paid_on=ON, payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8, sub=2), "last": ME[0], "first": ME[1], "lines": [_paid(40)]}])
    w.run(TODAY)
    it = {f["shortfall_cents"]: f for f in w.items("payer_group = 'Cigna'")}
    assert sorted((c, f["status"], int(f["stale"] or 0), f["recovered_cents"]) for c, f in it.items()) == \
        [(2000, "appealed", 0, None), (4000, "resolved", 0, 4000)], it
    assert (it[2000]["work_state"], it[2000]["state_rule"]) == ("work_now", "work_answered"), it[2000]["state_basis"]


@pytest.mark.parametrize("paid_on", [MAY, ON], ids=["before", "the_same_day"])
@pytest.mark.parametrize("numbers,want", [(("CLAIM-A", "CLAIM-B"), [3000]), (("CLAIM-A", "CLAIM-A"), [])],
                         ids=["two_claims_of_its", "one_claim_answered_again"])
def test_a_lesion_the_second_payer_paid_on_another_claim_is_not_the_denied_one(w, numbers, want, paid_on):
    """Cigna answered the two lesions on two claims of its own: it paid one's $30.00 and denied the other's, the same day or later. The
    denied one is work. Where its claim number is the same, it is one claim answered again, whose payment stays money on the share."""
    first_payer(w, 8, lines=[_left(30)] * 2, last=ME[0], first=ME[1])
    for i, (day, line) in enumerate(((paid_on, _paid(30)), (ON, _refused(30)))):
        tk = remit(w.s, trace=F.check_no(400 + i), paid_on=day, payer="CIGNA TEST", status="2",
                   claims=[{"pcn": F.claim_id(8, sub=1 + i), "last": ME[0], "first": ME[1], "lines": [line]}])
        w.s.conn.execute("UPDATE claims SET payer_claim_control_number = ? WHERE transaction_key = ?", (numbers[i], tk))
    w.s.conn.commit()
    w.run(TODAY)
    assert _open(w) == want, _open(w)
    assert audited(w) == counted(sum(want)), audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


def _part(paid, again, reason="16", group="CO"):
    """A line Cigna paid part of the $30.00 share on, with `again` of it for a reason of its own, the rest of the charge the first
    payer's adjudication (OA-23)."""
    return (S, LESION, 150, paid, [("OA", "23", 150 - paid - again)] + ([(group, reason, again)] if again else []), {})


APR, JUNE = "2026-04-20", "2026-05-22"
IN_PART = {     # Cigna's answers in order: what stays open, what was recovered, what the audit counts as listed
    "a_token": ([(APR, [_refused(30)]), (MAY, [_part(10, 20)])], [2000], 1000, 2000),
    "two_thirds": ([(APR, [_refused(30)]), (MAY, [_part(20, 10)])], [1000], 2000, 0),
    "the_same_day": ([(APR, [_refused(30)]), (APR, [_part(10, 20)])], [2000], 1000, 2000),
    "then_the_rest_paid": ([(APR, [_refused(30)]), (MAY, [_part(10, 20)]), (ON, [_part(20, 0)])], [], 3000, 0),
    "then_denied_again": ([(APR, [_refused(30)]), (MAY, [_part(10, 20)]), (ON, [_refused(20)])], [2000], 1000, 2000),
    "then_part_of_the_rest": ([(APR, [_refused(30)]), (MAY, [_part(10, 20)]), (ON, [_part(10, 10)])], [1000], 2000, 0),
    "denied_again_then_paid": ([(APR, [_refused(30)]), (MAY, [_part(10, 20)]), (ON, [_refused(20)]), (JUNE, [_part(20, 0)])], [], 3000, 0),
    "in_part_first": ([(APR, [_part(10, 20)]), (MAY, [_refused(20)])], [2000], 0, 2000),
}


@pytest.mark.parametrize("ema", [True, False], ids=["ema", "no_ema"])
@pytest.mark.parametrize("shape", IN_PART)
def test_the_rest_the_second_payer_denied_again_stays_work(w, shape, ema):
    """Cigna denied the $30.00 share, then paid $10.00 of it and denied $20.00 again: the item closes for the $10.00 that came, and the
    $20.00 is an item of its own, as when it pays half or more. The $10.00 closed the item as Paid and the $20.00 was on no list. One
    rest is one item, however often it is denied again, and what comes in later counts as recovered."""
    answers, want, back, seen = IN_PART[shape]
    _lesions(w, [_left(30)], [(day, F.claim_id(8, sub=1 + i), lines) for i, (day, lines) in enumerate(answers)], ema=ema)
    w.run(TODAY)
    assert _open(w) == want, _open(w)
    assert sum(f["recovered_cents"] or 0 for f in w.items("payer_group = 'Cigna'")) == back
    assert audited(w) == counted(seen), audited(w)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


@pytest.mark.parametrize("line", [_part(10, 20, "45"), _part(10, 20, "1", "PR"), _part(10, 0)], ids=["its_own_price", "on_the_patient", "no_word"])
def test_a_part_payment_that_denies_nothing_again_settles_the_share(w, line):
    """Cigna denied the $30.00 share, then paid $10.00 of it and denied nothing: the rest is its own price, or the patient's. That is its
    whole answer, so the item closes as Paid with $10.00 recovered."""
    _lesions(w, [_left(30)], [(APR, F.claim_id(8), [_refused(30)]), (MAY, F.claim_id(8, sub=2), [line])])
    w.run(TODAY)
    assert _open(w) == []
    assert [(f["work_state"], f["recovered_cents"]) for f in w.items("payer_group = 'Cigna'")] == [("done", 1000)]
    assert audited(w) == [] and failing_checks(w, TODAY) == []


@pytest.mark.parametrize("ema", [True, False], ids=["ema", "no_ema"])
def test_the_first_payers_money_never_pays_the_rest(w, ema):
    """Cigna paid $10.00 of the share and denied $20.00 again on May 1; Blue Cross sends its $90.00 answer again on May 20: the $20.00
    stays on Work now, with a word that Blue Cross answered again."""
    _lesions(w, [_left(30)], [(APR, F.claim_id(8), [_refused(30)]), (MAY, F.claim_id(8, sub=2), [_part(10, 20)])], ema=ema)
    first_payer(w, 8, paid_on=ON, trace=F.check_no(410), lines=[_left(30)], last=ME[0], first=ME[1])
    w.run(TODAY)
    assert _open(w) == [2000], _open(w)
    [rest] = w.items("payer_group = 'Cigna' AND shortfall_cents = 2000")
    assert rest["recovered_cents"] is None and f"answered this service again on {ON}" in rest["hint"], rest["hint"]
    assert audited(w) == counted(2000) and failing_checks(w, TODAY) == []


def test_a_share_sent_again_and_paid_in_part_comes_back_for_the_rest(w):
    """A biller sent the denied share to Cigna again on Apr 25; Cigna paid $10.00 of it on May 1 and denied $20.00: the item they sent
    closes with the $10.00 recovered, and the $20.00 is on Work now, dated from that answer."""
    first_payer(w, 8, lines=[_left(30)], last=ME[0], first=ME[1])
    remit(w.s, trace=F.check_no(400), paid_on=APR, payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [_refused(30)]}])
    w.run("2026-04-25")
    [fid] = [f["finding_id"] for f in w.items("payer_group = 'Cigna'")]
    assert actions.apply_status(w.conn, fid, "appealed", "Sent Cigna the first payer's EOB", None, "Biller One", at="2026-04-25T15:00:00+00:00")
    w.conn.commit()
    remit(w.s, trace=F.check_no(401), paid_on=MAY, payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8, sub=2), "last": ME[0], "first": ME[1], "lines": [_part(10, 20)]}])
    w.run(TODAY)
    it = {f["finding_id"]: f for f in w.items("payer_group = 'Cigna'")}
    assert (it[fid]["status"], it[fid]["recovered_cents"]) == ("resolved", 1000), it[fid]
    [rest] = [f for k, f in it.items() if k != fid]
    assert (rest["work_state"], rest["shortfall_cents"], rest["payment_date"]) == ("work_now", 2000, MAY), rest
    assert rest["appeal_deadline"] > it[fid]["appeal_deadline"]
    assert audited(w) == counted(2000) and failing_checks(w, TODAY) == []


COPY = (S, LESION, 150, 0, [("CO", "18", 150)], {})
PAID_WITH_SHARE = (S, LESION, 150, 24, [("OA", "23", 120), ("PR", "2", 6)], {})
RESENT = {      # Cigna's answers to a claim of two lesions, line for line: what stays open, what was recovered (and the share left on
    #             each, where not $30.00)
    "the_paid_one_is_a_copy": ([[_refused(30), PAID_WITH_SHARE], [_refused(30), COPY]], [3000], 0),
    "the_other_payers_copy_reason": ([[_refused(30), _paid(30)], [_refused(30), (S, LESION, 150, 0, [("OA", "18", 30), ("OA", "23", 120)], {})]], [3000], 0),
    "the_copy_is_line_1": ([[_on_patient(30), _refused(30)], [COPY, _refused(30)]], [3000], 0),
    "part_paid_then_on_the_patient": ([[_refused(30), _part(10, 20)], [_refused(30), _on_patient(20)]], [3000], 0),
    "both_paid_in_part": ([[_part(10, 20), _part(10, 20)], [_refused(20), _on_patient(20)]], [2000], 0),
    "the_part_paid_one_answered_alone": ([[_refused(30), _part(10, 20)], [_on_patient(20)]], [3000], 0),
    "both_paid_in_part_then_denied": ([[_refused(30)] * 2, [_part(10, 20)] * 2, [_refused(20)] * 2], [2000, 2000], 2000),
    "one_in_part_the_other_paid": ([[_refused(30)] * 2, [_part(10, 20), _refused(30)], [_refused(20), _paid(30)]], [2000], 4000),
    "the_larger_one_in_part_twice": ([[_part(13, 27), _refused(20)], [_part(9, 18), _refused(20)]], [2000], 0, (40, 20)),
    "the_other_one_in_part_then": ([[_refused(40), _part(7, 13)], [_part(13, 27)]], [2700], 1300, (40, 20)),
    "in_part_then_both_denied": ([[_part(13, 27), _refused(20)], [_refused(27), _refused(20)]], [2000, 2700], 0, (40, 20)),
    "one_in_part_then_denied_beside_a_copy": ([[_part(10, 20), _paid(30)], [_refused(20), COPY]], [2000], 0),
    "the_rest_of_one_paid_alone": ([[_part(10, 20), _refused(24)], [_refused(20), _refused(24)], [_paid(20)]], [2400], 2000, (30, 24)),
    "in_part_before_any_denial": ([[_part(5, 25), _part(15, 15)], [_refused(25), _refused(15)]], [1500, 2500], 0),
}


@pytest.mark.parametrize("ema", [True, False], ids=["ema", "no_ema"])
@pytest.mark.parametrize("shape", RESENT)
def test_what_a_payer_answered_of_one_lesion_before_never_comes_off_the_other(w, shape, ema):
    """The last review of release 2 (22 Dec 2026). Cigna answers a claim of two lesions, and the claim is sent again. Cigna denies the
    first lesion again and refuses the second as a duplicate (CO-18): what it paid on the second one came off the first one's share, and
    its $30.00 was on no list. The same where it had paid part of the second one before."""
    answers, want, back, left = (*RESENT[shape], (30, 30))[:4]
    _lesions(w, [_left(share) for share in left], [(day, F.claim_id(8, sub=1 + i), lines) for i, (day, lines) in enumerate(zip((APR, MAY, ON), answers))], ema=ema)
    w.run(TODAY)
    assert _open(w) == want, (_open(w), [(f["shortfall_cents"], f["work_state"], f["hint"]) for f in w.items("payer_group = 'Cigna'")])
    assert sum(f["recovered_cents"] or 0 for f in w.items("payer_group = 'Cigna'")) == back
    assert all(x[0] == "listed" for x in audited(w)), audited(w)       # (the audit reads the service whole: no gap)
    assert failing_checks(w, TODAY) == [], failing_checks(w, TODAY)


TAKEN_BACK = {      # what the first payer left on each lesion, Cigna's answer it takes back, its new answer, what stays open
    "put_on_the_patient": ((30, 30), [_refused(30), _on_patient(30)], [_refused(30)] * 2, [3000, 3000]),
    "paid_with_a_share": ((30, 30), [_refused(30), PAID_WITH_SHARE], [_refused(30)] * 2, [3000, 3000]),
    "both_on_the_patient": ((30, 30), [_on_patient(30)] * 2, [_refused(30)] * 2, [3000, 3000]),
    "one_paid_since": ((20, 40), [_on_patient(20), _on_patient(40)], [_paid(20), _refused(40)], [4000]),
    # (the first payer answered three lesions on one line of three units: what is left of its share is told by what Cigna answered)
    "one_line_of_the_first_payer": (((90, 270, 450, 3),), [_refused(30), _refused(30), _on_patient(30)],
                                    [_refused(30), _refused(30), _paid(30)], [3000, 3000]),
}


@pytest.mark.parametrize("shape", TAKEN_BACK)
def test_an_answer_the_second_payer_took_back_settles_nothing(w, shape):
    """The same review. Cigna takes its answer to two lesions back (claim status 22) and denies both: $30.00 each is work. What the answer
    it took back had put on the patient came off the two shares."""
    left, before, since, want = TAKEN_BACK[shape]
    first_payer(w, 8, lines=[_left(*share) if isinstance(share, tuple) else _left(share) for share in left], last=ME[0], first=ME[1])
    remit(w.s, trace=F.check_no(400), paid_on=APR, payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": before}])
    undo = [(x[0], x[1], -x[2], -x[3], [(g, rc, -c) for g, rc, c in x[4]], {}) for x in before]
    remit(w.s, trace=F.check_no(401), paid_on=MAY, payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "status": "22", "last": ME[0], "first": ME[1], "lines": undo},
                  {"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": since}])
    w.run(TODAY)
    assert _open(w) == want, (_open(w), [(f["shortfall_cents"], f["work_state"], f["hint"]) for f in w.items("payer_group = 'Cigna'")])
    assert audited(w) == counted(sum(want)) and failing_checks(w, TODAY) == [], (audited(w), failing_checks(w, TODAY))


@pytest.mark.parametrize("dollars,want", [(10, [2000]), (30, [])], ids=["a_part_of_it", "all_of_it"])
def test_a_paper_check_before_the_denial_comes_off_it_beside_a_paid_lesion(w, dollars, want):
    """The same review. EMA holds a paper check of Cigna for the service, posted before the remittance that denies one lesion's $30.00 and
    pays the other's: what is left of the denied one is work, and nothing where the check paid all of it."""
    _lesions(w, [_left(30)] * 2, [(APR, F.claim_id(8), [_refused(30), _paid(30)])])
    w.load([pay(F.link_no(8), "PAPER-9", dollars, cpt=LESION, svc=D(2026, 3, 2), posted=D(2026, 4, 10), payer=SEC, patient=2, secondary=SEC,
                primary=P["bcbs"]), late(D(2026, 5, 23))])
    w.run(TODAY)
    assert _open(w) == want, (_open(w), [(f["shortfall_cents"], f["work_state"], f["hint"]) for f in w.items("payer_group = 'Cigna'")])


@pytest.mark.parametrize("last,back", [(_on_patient(20), 1000), (_part(7, 13, "45"), 1700)], ids=["on_the_patient", "its_own_price"])
@pytest.mark.parametrize("ema", [True, False], ids=["ema", "no_ema"])
def test_a_rest_the_second_payer_answers_in_full_is_no_work(w, last, back, ema):
    """The same review. Cigna paid $10.00 of the denied $30.00 and denied $20.00 again; its third answer puts the $20.00 on the patient, or
    pays $7.00 at its own price. That is its whole answer of the rest, and the item of $20.00 never closed."""
    _lesions(w, [_left(30)], [(APR, F.claim_id(8), [_refused(30)]), (MAY, F.claim_id(8, sub=2), [_part(10, 20)]),
                              (ON, F.claim_id(8, sub=3), [last])], ema=ema)
    w.run(TODAY)
    assert _open(w) == [], _open(w)
    assert sum(f["recovered_cents"] or 0 for f in w.items("payer_group = 'Cigna'")) == back
    assert all(x[0] == "listed" for x in audited(w)) and failing_checks(w, TODAY) == [], (audited(w), failing_checks(w, TODAY))


@pytest.mark.parametrize("apart", ["line_numbers", "a_modifier"])
@pytest.mark.parametrize("listed_before", [False, True], ids=["one_run", "listed_before"])
def test_another_lesions_denial_never_goes_with_the_rest_of_the_first(w, listed_before, apart):
    """The same review. Blue Cross answered two lesions on two claims of its own, $30.00 left on each. Cigna denied the first, paid $10.00 of
    it and denied $20.00 again, then denied the second one's $30.00. That last denial was read as the $20.00 denied once more and left the
    lists without a word."""
    for i, day in enumerate(("2026-04-01", "2026-04-02")):
        tk = first_payer(w, 8, lines=[_with(_left(30), APART[apart][i])], last=ME[0], first=ME[1], paid_on=day, trace=F.check_no(108 + i),
                         pcn=F.claim_id(8, sub=1 + i))
        w.s.conn.execute("UPDATE claims SET payer_claim_control_number = ? WHERE transaction_key = ?", (("CLAIM-A", "OTHER-B")[i], tk))
    for i, (day, number, line) in enumerate(((APR, "CLAIM-C", _refused(30)), (MAY, "CLAIM-C", _part(10, 20)), (ON, "OTHER-D", _refused(30)))):
        if listed_before and i == 2:
            w.s.conn.commit()
            w.run("2026-05-10")
            assert _open(w) == [2000]
        # (a second payer's copy of the claim carries the modifiers, and line numbers of its own or none)
        mods = {k: v for k, v in APART[apart][i == 2].items() if k == "modifiers"}
        tk = remit(w.s, trace=F.check_no(400 + i), paid_on=day, payer="CIGNA TEST", status="2",
                   claims=[{"pcn": F.claim_id(8, sub=1 + (i == 2)), "last": ME[0], "first": ME[1], "lines": [_with(line, mods)]}])
        w.s.conn.execute("UPDATE claims SET payer_claim_control_number = ? WHERE transaction_key = ?", (number, tk))
    w.s.conn.commit()
    w.run(TODAY)
    assert _open(w) == [2000, 3000], _open(w)


@pytest.mark.parametrize("status", ["in_progress", "appealed"])
def test_a_persons_item_stays_when_an_older_answer_arrives_late(w, status):
    """The same review. On file: Cigna's denial of the $30.00 share (Apr 20) and of the $20.00 left (May 12), whose item a biller started or
    sent. Then the file of May 1 arrives, which paid $10.00 and denied the $20.00: one share, one item, the biller's own. It left every list,
    and a new open item of the same $20.00 took its place."""
    first_payer(w, 8, lines=[_left(30)], last=ME[0], first=ME[1])
    for i, (day, line) in enumerate(((APR, _refused(30)), ("2026-05-12", _refused(20)))):
        remit(w.s, trace=F.check_no(400 + i), paid_on=day, payer="CIGNA TEST", status="2",
              claims=[{"pcn": F.claim_id(8, sub=1 + i), "last": ME[0], "first": ME[1], "lines": [line]}])
    w.run("2026-05-14")
    mine = max(w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0"), key=lambda f: f["payment_date"])["finding_id"]
    assert actions.apply_status(w.conn, mine, status, "Sent Cigna the first payer's EOB", None, "Biller One", at="2026-05-14T15:00:00+00:00")
    w.conn.commit()
    remit(w.s, trace=F.check_no(402), paid_on=MAY, payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8, sub=3), "last": ME[0], "first": ME[1], "lines": [_part(10, 20)]}])
    w.run(TODAY)
    live = [f for f in w.items("payer_group = 'Cigna' AND COALESCE(stale, 0) = 0") if f["status"] not in ("resolved", "written_off")]
    assert [(f["finding_id"], f["status"], f["shortfall_cents"]) for f in live] == [(mine, status, 2000)], \
        [(f["status"], f["shortfall_cents"], f["payment_date"]) for f in live]


# --- The first payer's payment is in EMA alone (a paper check, a payer that sends no 835): finding E --------------------

def _paper(w, n=8, *, run=None, person=None, patient=0, current=None, **kw):
    """EMA alone holds Blue Cross's $90 on the visit (check PAPER-8, no 835 of it), with Cigna the second payer on file. `run`: the
    day of a run before Cigna answers; `person`: the status a person gave the item that run listed."""
    kw = {**dict(check=f"PAPER-{n}"), **PENDING, **kw}
    rows = ema_claim(n, **kw) + ([patient_paid(n, patient * 100)] if patient else [])
    left = current if current is not None else 150 - 90 - (30 if kw.get("co45", 30) else 0) - patient
    w.load(rows + [late(D(2026, 5, 19))], [ar(n, current=left)])
    if run:
        w.run(run)
        [f] = w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")
        assert (f["shortfall_cents"], f["work_state"], f["line_key"]) == (3000, "work_now", None)
        if person:
            assert actions.apply_status(w.conn, f["finding_id"], person, "Billed: Cigna", None, "Biller One", at=run + "T15:00:00+00:00")
            w.conn.commit()


def _work(w) -> list[dict]:
    """The items on Work now."""
    return w.items("COALESCE(stale, 0) = 0 AND work_state = 'work_now'")


def _why_gone(w) -> list[str]:
    """The rules under which items left the lists, from the decision log."""
    return [r[0] for r in w.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' ORDER BY rowid")]


def test_another_lesions_later_denial_stays_beside_the_rest_of_the_first_where_ema_alone_holds_the_first_payment(w):
    """The last review of release 2 (22 Dec 2026). Blue Cross paid two lesions on paper, $90 of $120 allowed each. Cigna denies the first
    one's $30, then pays $10 of it and denies $20, then denies the $30 of the second one on a claim of its own. The last denial is of more
    than the rest, so it is another lesion's: both are work (it left the lists as the $20 denied once more)."""
    kk = dict(cpt=LESION, svc=D(2026, 3, 2), patient=2, secondary=SEC, primary=P["bcbs"], **PENDING)
    rows = [charge(F.link_no(8), amount=300, units=2.0, **kk)]
    for i, on in enumerate((D(2026, 4, 3), D(2026, 4, 8))):
        rows += [pay(F.link_no(8), f"PAPER-{i}", 90, posted=on, payer=P["bcbs"], allowed=120, **kk),
                 adj(F.link_no(8), "CO-45", 30, posted=on, contractual=True, payer=P["bcbs"], **kk)]
    for i, (on, claim, line) in enumerate(((APR, 1, _refused(30)), (MAY, 1, _part(10, 20)), (ON, 2, _refused(30)))):
        remit(w.s, trace=F.check_no(400 + i), paid_on=on, payer="CIGNA TEST", status="2",
              claims=[{"pcn": F.claim_id(8, sub=claim), "last": ME[0], "first": ME[1], "lines": [line]}])
    w.load(rows + [pay(F.link_no(8), F.check_no(401), 10, posted=D(2026, 5, 3), payer=SEC, **kk), late(D(2026, 5, 22))],
           [ar(8, cpt=LESION, current=50)])
    w.run(TODAY)
    assert _open(w) == [2000, 3000], [(f["shortfall_cents"], f["work_state"], f["status"], f["hint"]) for f in w.items("payer_group = 'Cigna'")]


OTHER_LESIONS_OWN = {       # Cigna's own answer of the second lesion, whose share is $5.00
    "paid": _paid(5),
    "on_the_patient": _on_patient(5),
    "at_its_own_price": (S, LESION, 150, 2, [("OA", "23", 145), ("CO", "45", 3)], {}),
}


@pytest.mark.parametrize("claims", [(1, 1, 2), (1, 2, 3), (1, 1, 1)], ids=["on_its_own_claim", "each_on_its_own", "one_claim"])
@pytest.mark.parametrize("answer", OTHER_LESIONS_OWN)
def test_the_rest_of_one_lesions_share_is_never_closed_by_the_other_ones_smaller_answer(w, answer, claims):
    """The last review of release 2 (22 Dec 2026). Blue Cross leaves $30 on one lesion and $5 on the other. Cigna denies the $30, then
    pays $10 of it and denies $20 again: the $20 is on Work now. Then its answer of the other lesion arrives, $5 paid, or put on the
    patient, or $2 paid and $3 off as its own price: that closed the $20 as Paid (or as the patient's), on no list and in no figure."""
    days = [(APR, _refused(30)), (MAY, _part(10, 20)), (ON, OTHER_LESIONS_OWN[answer])]
    _lesions(w, [_left(30), _left(5, 115)], [(on, F.claim_id(8, sub=n), [line]) for (on, line), n in zip(days, claims)])
    w.run(TODAY)
    assert _open(w) == [2000], [(f["shortfall_cents"], f["work_state"], f["status"], f["state_basis"]) for f in w.items("payer_group = 'Cigna'")]


ON_THE_PATIENT_SINCE = {        # Cigna's first answer of two lesions, its next one, and what is left to work
    "both": ([_refused(30), _refused(30)], [_on_patient(30), _on_patient(30)], []),
    "one_with_the_other_paid": ([_refused(30), _refused(30)], [_on_patient(30), _paid(30)], []),
    "one_with_the_other_paid_before": ([_refused(30), _paid(30)], [_on_patient(30)], []),
    "one_beside_a_rest_denied_again": ([_refused(30), _part(10, 20)], [_on_patient(30)], [2000]),
    "the_rest_beside_one_denied": ([_refused(30), _part(10, 20)], [_on_patient(20)], [3000]),
    "one_of_two": ([_refused(30), _refused(30)], [_on_patient(30)], [3000]),
}


@pytest.mark.parametrize("paper", [True, False], ids=["on_paper", "on_one_line"])
@pytest.mark.parametrize("shape", ON_THE_PATIENT_SINCE)
def test_a_lesions_share_put_on_the_patient_since_is_no_work(w, shape, paper):
    """The last review of release 2 (22 Dec 2026). Blue Cross's payment of two lesions is known as one sum: on paper, in EMA alone, or on
    one line of two units. Cigna denies a lesion's $30, then answers it again and puts the $30 on the patient: nothing is left to ask it
    for. On paper the item stayed on Work now for good. And the $20 it denied of a lesion it paid $10 of stays in the other one's
    amount only until it answers that $20 too."""
    answers = [(on, F.claim_id(8, sub=1), lines) for on, lines in zip((APR, MAY), ON_THE_PATIENT_SINCE[shape])]
    if paper:
        kk = dict(cpt=LESION, svc=D(2026, 3, 2), patient=2, secondary=SEC, primary=P["bcbs"], **PENDING)
        rows, left = [charge(F.link_no(8), amount=300, units=2.0, **kk), pay(F.link_no(8), "PAPER-8", 180, posted=D(2026, 4, 3), payer=P["bcbs"], **kk),
                      adj(F.link_no(8), "CO-45", 60, posted=D(2026, 4, 3), contractual=True, payer=P["bcbs"], **kk)], 60
        for i, (on, pcn, lines) in enumerate(answers):
            remit(w.s, trace=F.check_no(400 + i), paid_on=on, payer="CIGNA TEST", status="2",
                  claims=[{"pcn": pcn, "last": ME[0], "first": ME[1], "lines": lines}])
            if got := sum(x[3] for x in lines):
                rows.append(pay(F.link_no(8), F.check_no(400 + i), got, posted=dt.date.fromisoformat(on) + dt.timedelta(days=2), payer=SEC, **kk))
                left -= got
        w.load(rows + [late(D(2026, 5, 22))], [ar(8, cpt=LESION, current=left)])
    else:
        _lesions(w, [_left(60, 180, 300, units=2)], answers)
    w.run(TODAY)
    assert _open(w) == ON_THE_PATIENT_SINCE[shape][2], [(f["shortfall_cents"], f["work_state"], f["state_basis"]) for f in w.items("payer_group = 'Cigna'")]
    if paper and shape == "both":
        words = "CIGNA TEST answered this line again on 2026-05-01 and put $30.00 of it on the patient (deductible, coinsurance or copay)"
        assert [f["hint"].startswith(words) for f in w.items("payer_group = 'Cigna'")] == [True, True], w.items("payer_group = 'Cigna'")


CIGNA_ON, CIGNA_READ = "2026-05-26", "2026-05-29"


@pytest.mark.parametrize("before", [None, "2026-05-20"], ids=["one_run", "listed_before"])
def test_a_second_payers_denial_beside_a_paper_payment_is_listed(w, before):
    """Cigna denies the $30 Blue Cross left (CO-16), and Blue Cross's $90 is in EMA alone. The item "second payer never billed" left
    the lists that day without a word, and the $30 was on no list. Now it is Cigna's denial: $30, dated by Cigna's window, and
    its hint says to get Blue Cross's EOB first. The older item leaves under the reason that Cigna answered."""
    _paper(w, run=before)
    cigna_denies(w, on=CIGNA_ON)
    w.load([late(D(2026, 5, 28))])
    w.run(CIGNA_READ)
    assert shares(w) == denied(3000), shares(w)
    [f] = _work(w)
    ss = json.loads(f["evidence"])["second_share"]
    assert (ss["first_payer"], ss["first_paid_cents"], ss["first_paid_on"], ss["share_cents"], ss["left_cents"], ss["first_remittance"]) == \
        ("Anthem / BCBS", 9000, "2026-04-03", 3000, 3000, "not on file"), ss
    assert f["hint"].startswith("Get Anthem / BCBS's EOB first: its remittance is not on file"), f["hint"]
    assert "by EMA's postings, $30.00" in json.loads(f["evidence"])["basis"]
    assert _why_gone(w) == (["detect:snb_second_answered_835"] if before else [])
    assert (w.wiring().get("snb_second_answered_835"), w.wiring().get("snb_second_answered_835_cents")) == (1, 3000), w.wiring()
    assert [x for x in audited(w, CIGNA_READ) if x[0] == "gap"] == []
    assert failing_checks(w, CIGNA_READ) == []


@pytest.mark.parametrize("adj_,paid", [([("OA", "23", 120)], 30), ([("OA", "23", 150)], 0), ([("OA", "23", 120), ("PR", "2", 30)], 0)],
                         ids=["paid", "nothing_past_the_first", "on_the_patient"])
def test_a_second_payers_other_answers_beside_a_paper_payment_leave_no_item(w, adj_, paid):
    """Cigna pays the $30, says it owes nothing past Blue Cross's payment, or puts it on the patient: nothing is left to ask Cigna for.
    The item leaves, and its $30 is counted under the reason that Cigna answered (it was counted under no name)."""
    _paper(w, run="2026-05-20")
    remit(w.s, trace=F.check_no(208), paid_on=CIGNA_ON, payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [(S, "99213", 150, paid, adj_, {})]}])
    w.load([late(D(2026, 5, 28))])
    w.run(CIGNA_READ)
    assert shares(w) == [], shares(w)
    assert _why_gone(w) == ["detect:snb_second_answered_835"]
    assert (w.wiring().get("snb_second_answered_835"), w.wiring().get("snb_second_answered_835_cents")) == (1, 3000), w.wiring()
    assert [x for x in audited(w, CIGNA_READ) if x[0] == "gap"] == []


def test_an_item_a_person_billed_beside_a_paper_payment_works_the_denial(w):
    """A person had billed Cigna from the item: that item works Cigna's answer, and the $30 is never listed a second time."""
    _paper(w, run="2026-05-20", person="appealed")
    cigna_denies(w, on=CIGNA_ON)
    w.load([late(D(2026, 5, 28))])
    w.run(CIGNA_READ)
    assert shares(w) == [("SECONDARY_NOT_BILLED", "work_now", "appealed", "Anthem / BCBS", 3000)], shares(w)
    [f] = _work(w)
    assert f["state_rule"] == "work_answered" and "Cigna answered" in f["state_basis"], f["state_basis"]


def test_the_patients_payment_comes_off_a_share_known_to_ema_alone(w):
    """The patient paid $12 of the $30 by EMA's postings: Cigna can owe $18. Paid in full, nothing is listed."""
    _paper(w, patient=12)
    cigna_denies(w, on=CIGNA_ON)
    w.load([late(D(2026, 5, 28))])
    w.run(CIGNA_READ)
    assert shares(w) == denied(1800), shares(w)
    w.load([patient_paid(8, 1800, posted=D(2026, 5, 28))])
    w.run("2026-05-30")
    assert _open(w) == [] and failing_checks(w, "2026-05-30") == []


@pytest.mark.parametrize("allowed,asked,cents,sure", [(120, 150, 3000, True), (None, 30, 3000, True), (None, 150, 6000, False)],
                         ids=["ema_holds_the_allowed_amount", "the_denial_names_the_share", "nothing_says_the_share"])
def test_a_share_nothing_names_says_to_check_first(w, allowed, asked, cents, sure):
    """EMA posted no write-down of Blue Cross's: its balance is $60, not the share. Its allowed amount, or the $30 Cigna denied beside
    $120 it left to Blue Cross, says $30. With neither, the item is the $60 at most, and says so: get the EOB first."""
    _paper(w, co45=None, allowed=allowed, current=60)
    cigna_denies(w, on=CIGNA_ON, left=asked, adj_=None if asked < 150 else [("CO", "16", 150)])
    w.load([late(D(2026, 5, 28))])
    w.run(CIGNA_READ)
    assert shares(w) == denied(cents), shares(w)
    [f] = _work(w)
    assert ("the most it can be" in f["hint"]) is not sure and "EOB" in f["hint"], f["hint"]


@pytest.mark.parametrize("person", [None, "appealed"], ids=["nobody", "sent"])
def test_the_second_payers_later_payment_closes_its_denial_beside_a_paper_payment(w, person):
    """Cigna pays the $30 on its next answer: the item closes as Paid, with $30 recovered. The rest of the visit is Blue Cross's."""
    _paper(w)
    cigna_denies(w, on="2026-05-20")
    w.load([late(D(2026, 5, 22))])
    w.run(TODAY)
    [f] = _work(w)
    if person:
        assert actions.apply_status(w.conn, f["finding_id"], person, "Sent the EOB", None, "Biller One", at=TODAY + "T15:00:00+00:00")
        w.conn.commit()
    remit(w.s, trace=F.check_no(308), paid_on=CIGNA_ON, payer="CIGNA TEST", status="2",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [(S, "99213", 150, 30, [("OA", "23", 120)], {})]}])
    w.load([late(D(2026, 5, 28))])
    w.run(CIGNA_READ)
    [f] = w.items("signal = 'DENIED_MISSING_INFO'")
    assert _open(w) == [] and (f["work_state"], f["recovered_cents"]) == ("done", 3000), (f["work_state"], f["state_basis"], f["recovered_cents"])
    assert failing_checks(w, CIGNA_READ) == []


def test_the_first_payers_remittance_arriving_later_keeps_the_one_item(w):
    """Blue Cross's own 835 comes after all: the same item now reads the share from it, and no second one is made."""
    _paper(w)
    cigna_denies(w, on="2026-05-20")
    w.load([late(D(2026, 5, 22))])
    w.run(TODAY)
    [f] = _work(w)
    first_payer(w, 8, last=ME[0], first=ME[1])
    w.load([late(D(2026, 5, 28))])
    w.run(CIGNA_READ)
    assert shares(w) == denied(3000), shares(w)
    [g] = _work(w)
    assert g["finding_id"] == f["finding_id"] and "first_remittance" not in json.loads(g["evidence"])["second_share"]
    assert audited(w, CIGNA_READ) == counted(3000)


@pytest.mark.parametrize("what", ["medicaid", "the_first_payer_itself", "its_check_is_on_a_remittance"])
def test_what_is_no_second_payers_denial_beside_a_paper_payment(w, what):
    """No item: the second payer that denied is a Medicaid plan (it pays the share up to its own rate, and its member is never
    billed); the answer is Blue Cross's own, given as second payer; the check EMA posted is on a remittance on file that holds
    no line of the visit, so what that remittance says of the claim is not known (as for a second payer never billed)."""
    payer = {"medicaid": "KENTUCKY MEDICAID", "the_first_payer_itself": "BLUE CROSS TEST"}.get(what, "CIGNA TEST")
    if what == "its_check_is_on_a_remittance":
        first_payer(w, 9, trace=F.check_no(108), last="OTHER", first="PERSON", lines=[("2026-03-05", "11102", 100, 100, [], {"allowed_cents": 10000})])
    _paper(w, **({"check": F.check_no(108)} if what == "its_check_is_on_a_remittance" else {}))
    remit(w.s, trace=F.check_no(208), paid_on=CIGNA_ON, payer=payer, status="2",
          claims=[{"pcn": F.claim_id(8), "last": ME[0], "first": ME[1], "lines": [(S, "99213", 150, 0, [("CO", "16", 30), ("OA", "23", 120)], {})]}])
    w.load([late(D(2026, 5, 28))])
    w.run(CIGNA_READ)
    assert [x for x in w.items("COALESCE(stale, 0) = 0") if "second_share" in (x["evidence"] or "")] == []
