"""
A Medicaid plan that pays after another insurer weighs that insurer's money service by service: it pays its own price of a service less what the
first insurer paid of that service, whatever the claim's other services brought (31 Dec 2026: of 13 claims Kentucky Medicaid paid after a first
insurer, 11 show it: a visit left wholly on the deductible was paid at Medicaid's price though the lesion beside it had brought more).

So where the first insurer paid part of a claim and left a visit wholly on the patient's deductible, Medicaid's refusal of the claim leaves that
visit to collect. The lists read the claim as a whole: a crossover refused that way was on no list, and where the first insurer's payment is in
ModMed alone the row was closed as already paid. The weekly check named these visits as missed.

Every claim, name, amount, check and date here is invented. Each story runs on the server's store file and on the compact in-memory store.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import archive_rules, selfcheck, states  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests import test_ema_wiring as W  # noqa: E402
from tests.review3.r3helpers import clm, sv  # noqa: E402
from tests.test_expected_amounts import KINDS, KY, ev, usual, who  # noqa: E402
from tests.test_followup import CLAIM, DAY, PRICE, TODAY, answer, line, run, world  # noqa: E402
from tests.test_paid_first_elsewhere import MA, MCD, MCO, STATE, _carry, _env, _history, _host, _svc  # noqa: E402,F401
from tests.test_paid_first_elsewhere import TODAY as TODAY_EMA  # noqa: E402

MEDICAID = {"payer": "KENTUCKY MEDICAID", "payer_id": "KYMCD"}


# ================================================================================= 1. the first insurer's answer is on a remittance
def on_the_deductible(code: str, mods: str = "", dos: str = "20260401") -> str:
    """A line the first insurer priced and put wholly on the patient's deductible."""
    p = PRICE[code]
    return sv(code, f"{p * 2:.2f}", "0.00", 1, f"CAS*CO*45*{p:.2f}~CAS*PR*1*{p:.2f}~", dos, allowed=f"{p:.2f}", mods=mods)


def refused_whole(claim: str, *codes, status: str = "4", said: str = "CO*96", remark: str = "N198") -> str:
    """Medicaid's refusal of the whole claim: of each (code, modifiers), or the line itself where it is given."""
    text = answer("medicare", claim, *(x if isinstance(x, str) else line(*x, said, remark) for x in codes)).replace("*MB*", "*MC*", 1)
    return text.replace(f"CLP*{claim}*1*", f"CLP*{claim}*{status}*", 1)


def crossed_over(tmp_path, kind: str, *first: str, refused: str | None = None, codes=(("99213", "25"), ("17000", ""))):
    """Medicare answers a visit and a lesion with `first`; the claim crosses over to Kentucky Medicaid, which refuses it whole over the
    clinician's enrollment. Medicaid's own price of the visit is $60.00, and of the lesion $20.00."""
    w = world(tmp_path, kind, "medicare", "99213", "17000")
    for i, (code, charge, price) in enumerate((("99213", "180.00", "60.00"), ("17000", "140.00", "20.00"))):
        w.remit(usual(code, charge, price, 400 + 40 * i, payer_cfi="MC"), f"2026032{2 + i}", **MEDICAID)
    w.remit([answer("medicare", CLAIM, *first)], "20260421", **KY)
    w.remit([refused or refused_whole(CLAIM, *codes)], "20260505", **MEDICAID)
    run(w)
    return w


def medicaids(w) -> list[dict]:
    return w.rows("patient_control_number=? AND payer_kind='medicaid'", CLAIM)


def weekly(w) -> dict:
    return selfcheck.self_audit(w.store.conn, today=TODAY, force=True)["rows"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_left_on_the_deductible_beside_a_paid_lesion_is_medicaids_to_pay(tmp_path, kind):
    """Medicare paid the lesion and left the visit on the deductible; Medicaid refused the claim. The visit is on the list, at Medicaid's
    own price, and the lesion, which Medicare paid above that price, is not. The weekly check finds nothing missed."""
    w = crossed_over(tmp_path, kind, on_the_deductible("99213", "25"), line("17000"))
    got = medicaids(w)
    assert len(got) == 1, [(r["signal"], r["title"], r["work_state"]) for r in w.rows("patient_control_number=?", CLAIM)]
    r = got[0]
    assert (r["work_state"], r["shortfall_cents"], r["stale"]) == ("work_now", 6000, 0), (r["work_state"], r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert ev(r)["codes"] == ["99213"] and "17000" not in r["title"], (r["title"], ev(r))
    rows = weekly(w)
    assert not rows["second_payer"].get("gap_n") and not rows["denials"].get("gap_n"), (rows["second_payer"], rows["denials"])
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_whose_every_service_brought_medicaids_price_asks_for_nothing(tmp_path, kind):
    """Medicare paid the visit and the lesion: Medicaid's price of each is below what came. No row, and nothing missed."""
    w = crossed_over(tmp_path, kind, line("99213", "25"), line("17000"))
    assert medicaids(w) == [], [(r["signal"], r["title"], r["work_state"]) for r in medicaids(w)]
    rows = weekly(w)
    assert not rows["second_payer"].get("gap_n") and not rows["denials"].get("gap_n"), (rows["second_payer"], rows["denials"])
    w.store.close()


def part_paid(code: str, paid: float, deductible: float, coinsurance: float = 0, mods: str = "") -> str:
    """A line the first insurer paid `paid` of, the rest of its price on the patient."""
    p = PRICE[code]
    return sv(code, f"{p * 2:.2f}", f"{paid:.2f}", 1, f"CAS*CO*45*{p * 2 - paid - deductible - coinsurance:.2f}~"
              + (f"CAS*PR*1*{deductible:.2f}~" if deductible else "") + (f"CAS*PR*2*{coinsurance:.2f}~" if coinsurance else ""), DAY,
              allowed=f"{paid + deductible + coinsurance:.2f}", mods=mods)


def priced(tmp_path, kind: str, *first: str, prices: dict, few: dict | None = None, codes=(("99213", "25"), ("17000", ""), ("17110", ""))):
    """A visit and the day's procedures (`codes`) Medicare answered with `first`, refused whole by Kentucky Medicaid, whose own price of a code is
    in `prices` (25 claims of it on file) or in `few` (two claims: too few to be sure of)."""
    w = world(tmp_path, kind, "medicare", "99213", "17000", "17110")
    for i, (code, price) in enumerate({**prices, **(few or {})}.items()):
        w.remit(usual(code, "240.00", price, 400 + 40 * i, 25 if code in prices else 2, payer_cfi="MC"), f"2026032{2 + i}", **MEDICAID)
    w.remit([answer("medicare", CLAIM, *first)], "20260421", **KY)
    w.remit([refused_whole(CLAIM, *codes)], "20260505", **MEDICAID)
    run(w)
    got = medicaids(w)
    assert len(got) == 1, [(r["signal"], r["title"], r["work_state"]) for r in got]
    w.store.close()
    return got[0]


@pytest.mark.parametrize("kind", KINDS)
def test_the_row_asks_for_what_medicaid_owes_of_each_service_and_not_for_all_the_first_insurer_left(tmp_path, kind):
    """Medicare left $176.00 on the claim: the whole visit ($90.00) on the deductible, $80.00 of the $110.00 for the 17110 and $6.00 of the
    17000. Medicaid pays $60.00 for the visit, $50.00 for the 17110 (half of its $100.00, the day's second procedure: $20.00 more than
    Medicare's $30.00) and $140.00 for the 17000, of which no more than the $6.00 is left: $86.00 in all."""
    r = priced(tmp_path, kind, on_the_deductible("99213", "25"), part_paid("17000", 64, 0, 6), part_paid("17110", 30, 80),
               prices={"99213": "60.00", "17000": "140.00", "17110": "100.00"})
    assert (r["work_state"], r["shortfall_cents"]) == ("work_now", 8600), (r["shortfall_cents"], r["hint"])
    assert "it owes $86.00 of the $176.00 share" in r["hint"], r["hint"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_price_seen_only_twice_sizes_the_row_and_is_called_about(tmp_path, kind):
    """The same claim, with two payments of Medicaid's for a 17110 on file: too few to be sure of its price, near enough to size the row."""
    r = priced(tmp_path, kind, on_the_deductible("99213", "25"), part_paid("17000", 64, 0, 6), part_paid("17110", 30, 80),
               prices={"99213": "60.00", "17000": "140.00"}, few={"17110": "100.00"})
    assert (r["work_state"], r["shortfall_cents"]) == ("work_now", 8600), (r["shortfall_cents"], r["hint"])
    assert "it owes about $86.00 of the $176.00 share" in r["hint"], r["hint"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_drug_nobody_knows_medicaids_price_of_counts_at_all_that_was_left_of_it(tmp_path, kind):
    """A compounded drug (J7999) has no price on any file. Medicare left $20.00 of it, beside the visit it put on the deductible."""
    r = priced(tmp_path, kind, on_the_deductible("99213", "25"), sv("J7999", "200.00", "80.00", 1, "CAS*CO*45*100.00~CAS*PR*2*20.00~", DAY, allowed="100.00"),
               prices={"99213": "60.00"}, codes=(("99213", "25"), sv("J7999", "200.00", "0.00", 1, "CAS*CO*96*200.00~LQ*HE*N198~", DAY)))
    assert (r["work_state"], r["shortfall_cents"]) == ("work_now", 8000) and "it owes about $80.00 of the $110.00 share" in r["hint"], (r["shortfall_cents"], r["hint"])


def test_what_no_price_is_known_of_is_owed_at_most_at_all_that_was_left():
    """Three services Medicare left $20.00 each of: one nobody knows Medicaid's price of ($20.00 at most), one it never pays (nothing), and one it
    pays $50.00 for, of which $45.00 came ($5.00). Not sure of the first, so it is said as about."""
    day = "2026-04-01"
    f = {"evidence": json.dumps({"each_worth": {f"17110 {day}": 0, f"99213 {day}": 5000}, "rate_expected": {f"99213 {day}": 5000}})}
    share = {("17999", day): 2000, ("17110", day): 2000, ("99213", day): 2000}
    assert archive_rules._medicaid_owes(f, {("99213", day): 4500}, share) == (2500, False)
    assert archive_rules._medicaid_owes({"evidence": json.dumps({"rate_expected": {f"99213 {day}": 5000}})}, {}, share) is None


@pytest.mark.parametrize("kind", KINDS)
def test_a_code_medicaid_never_pays_is_no_part_of_what_it_owes(tmp_path, kind):
    """Kentucky Medicaid paid $0.00 on each of the twelve G2211 it answered. Medicare paid it and left $19.00 of it, beside the visit it put on
    the deductible."""
    w = world(tmp_path, kind, "medicare", "99213")
    w.remit(usual("99213", "240.00", "60.00", 400, 25, payer_cfi="MC"), "20260322", **MEDICAID)
    w.remit([clm(f"CB{600 + i:07d}C017", "1", "20.00", "0.00", sv("G2211", "20.00", "0.00", 1, "CAS*CO*97*20.00~", "20260310"), who=who(600 + i),
                 payer_ctl=f"PU{600 + i}", dos="20260310").replace("*0.00*12*", "*0.00*MC*", 1) for i in range(12)], "20260323", **MEDICAID)
    w.remit([answer("medicare", CLAIM, on_the_deductible("99213", "25"),
                    sv("G2211", "20.00", "1.00", 1, "CAS*PR*1*19.00~", DAY, allowed="20.00"))], "20260421", **KY)
    w.remit([refused_whole(CLAIM, ("99213", "25"), sv("G2211", "20.00", "0.00", 1, "CAS*CO*96*20.00~LQ*HE*N198~", DAY))], "20260505", **MEDICAID)
    run(w)
    r, = medicaids(w)
    assert r["shortfall_cents"] == 6000 and "of the $109.00 share" in r["hint"], (r["shortfall_cents"], r["hint"], ev(r).get("each_worth"))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_service_paid_in_full_says_nothing_of_how_sure_the_rest_is(tmp_path, kind):
    """The 17110 was paid with nothing left to the patient: that two payments are all Medicaid's file shows of its price changes nothing."""
    r = priced(tmp_path, kind, on_the_deductible("99213", "25"), part_paid("17110", 110, 0), prices={"99213": "60.00"}, few={"17110": "200.00"},
               codes=(("99213", "25"), ("17110", "")))
    assert r["shortfall_cents"] == 6000 and "it owes $60.00 of the $90.00 share" in r["hint"], (r["shortfall_cents"], r["hint"])


@pytest.mark.parametrize("kind", KINDS)
def test_two_lesions_on_two_lines_are_two_shares(tmp_path, kind):
    """Two 17110 on lines of their own, $10.00 paid and $100.00 left on each. Medicaid pays $100.00 for the day's first and half of it for the
    second: $130.00 more than the $20.00 that came, beside the visit's $60.00."""
    r = priced(tmp_path, kind, on_the_deductible("99213", "25"), part_paid("17110", 10, 100), part_paid("17110", 10, 100, mods="59"),
               prices={"99213": "60.00", "17110": "100.00"}, codes=(("99213", "25"), ("17110", ""), ("17110", "59")))
    assert r["shortfall_cents"] == 19000 and "it owes $190.00 of the $290.00 share" in r["hint"], (r["shortfall_cents"], r["hint"])


@pytest.mark.parametrize("kind", KINDS)
def test_a_price_not_sure_of_closes_nothing(tmp_path, kind):
    """Medicare's claim held the 17110 alone and paid more than the two payments on file say Medicaid would: too few to call the $22.00 it left
    nobody's, so the row stays, at that share."""
    r = priced(tmp_path, kind, line("17110"), prices={"99213": "60.00"}, few={"17110": "50.00"}, codes=(("99213", "25"), ("17110", "")))
    assert (r["work_state"], r["shortfall_cents"]) == ("work_now", 2200) and "written off" not in r["hint"], (r["work_state"], r["shortfall_cents"], r["hint"])


@pytest.mark.parametrize("kind", KINDS)
def test_a_supplements_refusal_of_the_claim_lists_each_share_once(tmp_path, kind):
    """A Medicare supplement pays what Medicare left, whatever its own prices: the visit's whole deductible and the lesion's coinsurance, each a
    row of its own and neither twice."""
    w = world(tmp_path, kind, "medicare", "99213", "17000")
    w.remit([answer("medicare", CLAIM, on_the_deductible("99213", "25"), line("17000"))], "20260421", **KY)
    refusal = answer("medicare", CLAIM, line("99213", "25", "CO*16", "N198"), line("17000", "", "CO*16", "N198")).replace("*MB*", "*12*", 1)
    w.remit([refusal.replace(f"CLP*{CLAIM}*1*", f"CLP*{CLAIM}*4*", 1)], "20260505", payer="MUTUAL OF OMAHA", payer_id="71412")
    run(w)
    got = w.rows("patient_control_number=? AND payer_name='MUTUAL OF OMAHA' AND COALESCE(stale,0)=0", CLAIM)
    assert sorted((r["work_state"], r["shortfall_cents"]) for r in got) == [("work_now", 1400), ("work_now", 9000)], [
        (r["signal"], r["title"], r["shortfall_cents"]) for r in got]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_second_plan_that_counts_medicares_answer_as_all_there_is_to_pay_asks_for_nothing(tmp_path, kind):
    """A plan that is no Medicaid plan, second here, answers both services with nothing left after Medicare's answer (OA-23): its own price decides,
    and it says none of the share is its to pay. No row."""
    w = world(tmp_path, kind, "medicare", "99213", "17000")
    w.remit([answer("medicare", CLAIM, on_the_deductible("99213", "25"), line("17000"))], "20260421", **KY)
    said = answer("medicare", CLAIM, line("99213", "25", "OA*23"), line("17000", "", "OA*23")).replace("*MB*", "*12*", 1)
    w.remit([said.replace(f"CLP*{CLAIM}*1*", f"CLP*{CLAIM}*4*", 1)], "20260505", payer="HOLLOWAY MUTUAL", payer_id="HOLLO")
    run(w)
    got = w.rows("patient_control_number=? AND payer_name='HOLLOWAY MUTUAL' AND COALESCE(stale,0)=0", CLAIM)
    assert got == [], [(r["signal"], r["title"], r["shortfall_cents"]) for r in got]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("why", ["49", "204", "96"])
def test_a_visit_the_first_insurer_does_not_cover_is_no_share_for_medicaid_to_pay(tmp_path, kind, why):
    """Medicare paid the lesion and does not cover the visit (a routine exam, a service outside the plan): nothing of its price was left to a
    second payer, and Kentucky Medicaid has paid no such service of a claim that crossed over. No row, as before."""
    visit = sv("99213", "180.00", "0.00", 1, f"CAS*PR*{why}*180.00~", DAY, mods="25")
    w = crossed_over(tmp_path, kind, visit, line("17000"))
    assert medicaids(w) == [], [(r["signal"], r["title"], r["work_state"]) for r in medicaids(w)]
    w.store.close()


# ================================================================================= 2. the first insurer's payment is in ModMed alone
DUAL = "Testcare Dual Complete"         # another name of that company's checks


def both(tmp_path, kind: str, monkeypatch, *, first: str = MCO, visit: float = 0, cut: float = 30, lesion: float = 80, patient: float = 0,
         code: str = "99214", charge: float = 150, refused: str = "96", since: float = 0, first_on: int = 20, own_cut: float = 0,
         said_only: bool = False, center: bool = False):
    """A visit (`code`, billed at `charge`) and a 17110 billed at $120.00. The first insurer's check has no remittance on file: ModMed shows it took
    `cut` off the visit under its contract, paid `visit` of it and `lesion` of the 17110. Kentucky Medicaid, which pays $70.00 for a 99214, then
    refused the claim whole, and ModMed's posting rule wrote off what was open. `since`: what Medicaid paid of the visit two weeks later.
    `first_on`: how many days after the visit the first insurer's answer was posted. `own_cut`: what Medicaid's own answer took off the visit under
    its contract. `said_only`: ModMed posted the first insurer's reduction of the visit with no payment beside it. `center`: the surgery center's
    own claim of the 17110 is in ModMed too, put wholly on the deductible. Returns Medicaid's row, and what its page reads (state_of)."""
    s, lg = _host(tmp_path, kind, monkeypatch)
    _history(s)
    n, svc = 51, _svc(51)
    said = svc + dt.timedelta(days=45)
    W.remit(s, trace=F.check_no(n), paid_on=said.isoformat(), payer=STATE, status="4", claims=[{
        "pcn": F.claim_id(n), "last": "SAMPLE", "first": "CASE",
        "lines": [(svc.isoformat(), code, charge, 0, [("CO", refused, charge)]), (svc.isoformat(), "17110", 120, 0, [("CO", refused, 120)])]}])
    if since:
        W.remit(s, trace=F.check_no(n + 1), paid_on=(said + dt.timedelta(days=14)).isoformat(), payer=STATE, status="2", claims=[{
            "pcn": F.claim_id(n), "last": "SAMPLE", "first": "CASE",
            "lines": [(svc.isoformat(), code, charge, since, [("OA", "23", charge - since)])]}])
    link, rows = F.link_no(n), [_carry(dt.date(2026, 5, 25))]
    for cpt, billed, paid, off in ((code, charge, visit, cut), ("17110", 120, lesion, 40)):
        kw = dict(patient=1, svc=svc, cpt=cpt, primary=MA, secondary=MCD, status="Resolved/Other")
        rows.append(W.charge(link, amount=billed, posted=svc, **kw))
        if not (said_only and cpt == code):
            rows.append(W.pay(link, "PAPER0051", paid, posted=svc + dt.timedelta(days=first_on), payer=first, **kw))
        if off:
            rows.append(W.adj(link, "CO-45", off, posted=svc + dt.timedelta(days=first_on), contractual=True, payer=first, **kw))
        if own_cut and cpt == code:
            rows.append(W.adj(link, "CO-45", own_cut, posted=said + dt.timedelta(days=2), contractual=True, payer=MCD, **kw))
        if patient and cpt == code:
            rows.append(F.production_row(link=link, pat_paid=patient, posted=svc + dt.timedelta(days=30), **kw))
        rows.append(W.pay(link, F.check_no(n), 0, posted=said + dt.timedelta(days=2), payer=MCD, **kw))
        left = round(billed - off - paid - (patient + own_cut if cpt == code else 0), 2)
        if left > 0:
            rows.append(W.adj(link, "CO-B7", left, posted=said + dt.timedelta(days=2), payer=MCD, **kw))
    ar = [F.ar_row(claim=F.claim_id(n), link=link, status="Denied", denial=charge, current=0, aging=said, svc=svc, cpt=code, primary=MA,
                   secondary=MCD, patient=1)]
    if center:
        kw = dict(patient=1, svc=svc, cpt="17110", primary=MA, secondary=MCD, status="Resolved/Other")
        rows += [W.charge(F.link_no(n + 5), amount=300, posted=svc, **kw), W.pay(F.link_no(n + 5), "PAPER0056", 0, posted=svc + dt.timedelta(days=21), payer=first, **kw),
                 W.adj(F.link_no(n + 5), "CO-45", 100, posted=svc + dt.timedelta(days=21), contractual=True, payer=first, **kw)]
        ar.append(F.ar_row(claim=F.claim_id(n, facility=True), link=F.link_no(n + 5), status="Resolved", denial=0, current=0, aging=said, svc=svc, cpt="17110",
                           primary=MA, secondary=MCD, patient=1))
    W.load(s, lg, tmp_path, rows, ar)
    W.run(s, today=TODAY_EMA)
    got = W.items(s, "patient_control_number=? AND category IN ('denial','bundling') AND stale=0", F.claim_id(n))
    assert len(got) == 1, [(r["signal"], r["title"]) for r in got]
    st = states.state_of(s.conn, got[0], today=TODAY_EMA)
    lg.close()
    s.close()
    return got[0], st


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("first", [MCO, DUAL], ids=["a check under the company's Medicaid name", "a check under another name"])
def test_what_the_first_insurer_paid_for_the_lesion_does_not_pay_the_visit_it_left_to_the_patient(tmp_path, kind, monkeypatch, first):
    r, st = both(tmp_path, kind, monkeypatch, first=first)
    assert (r["work_state"], r["shortfall_cents"]) == ("work_now", 7000), (r["work_state"], r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert f"{first} paid $80.00 first" in r["state_basis"] and "nothing of 99214: Medicaid owes up to $70.00 as second payer" in r["state_basis"], r["state_basis"]
    assert len(r["state_basis"]) <= 300 and st["work_state"] == "work_now" and st["paid_first_partial"]["owed"] == 7000, st


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how, state, owed", [
    ({"visit": 20}, "work_now", 5000),                  # under half of Medicaid's price: the rest of that price
    ({"visit": 40}, "done", None),                      # more than half came: the claim's money settles it, as before
    ({"visit": 85, "cut": 30}, "done", None),           # above Medicaid's price
    ({"cut": 0}, "done", None),                         # a $0 answer with no reduction: the first insurer refused the visit, it left nothing
    ({"cut": 100}, "work_now", 5000),                   # what its contract left of the charge is below Medicaid's price
    ({"patient": 120}, "done", None),                   # the patient paid what was left
    ({"patient": 80}, "work_now", 4000),                # the patient paid part of it
    ({"patient": 119.5}, "done", None),                 # all but 50 cents of it: rounding
    ({"first_on": 60}, "done", None),                   # the first insurer answered after Medicaid's refusal, and paid the lesion: as before
    ({"cut": 0, "own_cut": 30}, "done", None),          # the reduction is in Medicaid's own answer: the first insurer priced nothing
    ({"said_only": True}, "done", None),                # a reduction with no answer of the first insurer beside it says nothing of the visit
    ({"visit": 85, "center": True}, "done", None),      # what the surgery center's claim left to the patient is no part of this one
], ids=lambda x: " ".join(f"{k} {v}" for k, v in x.items()) if isinstance(x, dict) else str(x))
def test_medicaid_owes_only_the_rest_of_its_own_price_of_that_service(tmp_path, kind, monkeypatch, how, state, owed):
    r, _st = both(tmp_path, kind, monkeypatch, **how)
    assert r["work_state"] == state, (r["work_state"], r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert owed is None or r["shortfall_cents"] == owed, (r["shortfall_cents"], r["state_basis"])
    assert ("only $20.00 of 99214" in r["state_basis"]) == (how.get("visit") == 20), r["state_basis"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_code_nobody_chases_is_not_what_keeps_the_claim_on_the_list(tmp_path, kind, monkeypatch):
    """A G2211 left to the patient beside a paid lesion: as before, the claim is done."""
    r, _st = both(tmp_path, kind, monkeypatch, code="G2211", charge=30, cut=5)
    assert r["work_state"] == "done", (r["work_state"], r["state_rule"], r["state_basis"])


@pytest.mark.parametrize("kind", KINDS)
def test_a_first_insurer_that_paid_nothing_of_either_service_is_named_so(tmp_path, kind, monkeypatch):
    """Both services went to the deductible: the claim stays at Medicaid's price of both, and the words name no payment of $0.00."""
    r, _st = both(tmp_path, kind, monkeypatch, lesion=0)
    assert r["work_state"] == "work_now" and r["shortfall_cents"] == ev(r)["each_worth"]["99214 " + _svc(51).isoformat()] + ev(r)["each_worth"][
        "17110 " + _svc(51).isoformat()], (r["work_state"], r["state_rule"], r["shortfall_cents"], ev(r))
    assert f"; {MCO} paid nothing of 17110 and 99214 (" in r["state_basis"] and ", no 835): Medicaid owes up to $" in r["state_basis"], r["state_basis"]
    assert "$0.00" not in r["state_basis"], r["state_basis"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_medicaid_has_paid_since_is_not_left_to_collect(tmp_path, kind, monkeypatch):
    """Medicaid refused the claim, then paid the visit. The row holds the lesion alone, which brought more than Medicaid's price: done."""
    r, st = both(tmp_path, kind, monkeypatch, since=70)
    assert ev(r)["codes"] == ["17110"] and r["work_state"] == "done", (ev(r)["codes"], r["work_state"], r["state_rule"], r["state_basis"])
    assert not st.get("paid_first_partial"), st
