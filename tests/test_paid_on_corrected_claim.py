"""
A denial its corrected claim paid under another claim id (the owner's order of 8 Dec 2026: an item is listed only when
something is left for the biller to do). On the owner's copy of 24 Nov, 215 denials in Work now sat on a single-unit EMA
line that EMA shows paid by insurance after the denial, nothing open; for 197 of them the check EMA posted that payment
under is in the 835s, and on it the payer paid the service under another claim id (most often the corrected claim after
a missing-modifier denial), which no rule linked back: the denial stayed in Work now as unpaid.

The rule (states.paid_on_corrected_claim): EMA posted an insurance payment to the denied service's line under a check
number; an 835 on file holds that check (its trace number, leading zeros ignored); on it, a line of the same patient (a
keyed name or a person key, never a name), the same date of service and the same procedure code (modifiers may differ)
paid the service with money after the denial, under another claim id, by the payer that denied it. Then the denial is
done (rule paid_on_corrected_claim), its proof the 835 line (check, date, the claim id it was paid under, the amount) and
EMA's posting of it to this service. When the payer allowed less there than its own rate for the item, it is not closed:
it stays listed for the rest, sized to the rest, the payment as its evidence (corrected_claim_paid_short), unless work or
a decision on file since that answer holds it (then the usual rules for work and decisions decide it, worth the rest). A
later reversal of that 835 line brings the item back. Never on EMA's status or balance alone, never on another patient's
(another keyed name, or the same name with another middle initial), another date's or another code's line, nor one part
of the service for the whole, a payment in another role (as the second payer), a claim id EMA's own maps put on another
EMA claim or a submission of the item's own bill; never over a person's decision; and nothing changes on a store that
holds no EMA postings (a serverless store image reads EMA's A/R only) or where the posting carries no check. The
dashboard's copy, which keeps no keyed name, shows the state the run stored.

The review of 8 Dec 2026 (the last section): the line must be the payment EMA posted here, the only line that paid
exactly what EMA's postings under its check net to on the service; EMA must still hold that money (no takeback under the
check, none on the claim under another check since); EMA must hold the service for the patient on no other of its
claims; an answer processed after another payer's (CARC 22 or 23) is a second payer's whatever its claim status; an item
with no rate on file is not decided by this rule; a reversal of one standing copy of an answer reverses it; and a person's
Reopen of the Done (recorded as To do to To do: the Done is a state) holds until newer money comes.

Every row is invented (tests/ema_fixtures.py). The states run on both store kinds: the server's file store and the
compact in-memory image a serverless run holds.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions, cloud, detect as Dt, ema_checks as ec, ema_ledger as el, ema_reports as er, states, story
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests import test_states as TS

D = dt.date
DENIED_ON = "2026-03-28"         # Blue Cross's denial, on check 1
PAID_ON = "2026-04-15"           # its payment of the corrected claim, on check 2
POSTED = D(2026, 4, 20)          # the day EMA posted check 2 to the denied service
TODAY = TS.TODAY
RULE, SHORT, REST = "paid_on_corrected_claim", "corrected_claim_paid_short", "corrected_claim_rest"
MOD25 = json.dumps(["25"])       # a line's modifiers as the 835 reader keeps them


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    states._RESPONSE_CACHE.clear()
    states._RECOVERY_CACHE.clear()


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def new_store(tmp_path, kind: str) -> Store:
    if kind == "file":
        return TS.new_store(str(tmp_path / "store.sqlite"))
    s = Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    Dt.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (TS.SALT_HEX,))
    s.conn.commit()
    return s


@pytest.fixture
def world(tmp_path, kind):
    s = new_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    yield s, lg
    lg.close()
    s.close()


# ------------------------------------------------------------------------------------------------------- builders
def denial_835(store, *, svc=TS.S, denied_on=DENIED_ON, code="99213") -> str:
    """Blue Cross denied claim 1's 99213 of Mar 2 for a missing modifier (CO-16 with N519) on check 1, Mar 28."""
    return TS.remit(store, trace=F.check_no(1), paid_on=denied_on, claims=[{
        "pcn": F.claim_id(1), "status": "1", "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [TS.ln(code, 150, 0, [("CO", "16", 150)], svc=svc, lcn="1", rmk=["N519"])]}])


def denial(store, *, svc=TS.S, denied_on=DENIED_ON, code="99213", **kw) -> str:
    """The denial as the detection run saves it: the item, tied to its EMA claim (EMA claim 1)."""
    tk = denial_835(store, svc=svc, denied_on=denied_on, code=code)
    f = dict(signal="DENIED_MISSING_MODIFIER", carc="16", rarc="N519", actionable="correct_and_resubmit",
             title=f"{code} denied: missing/invalid modifier (N519)", line_key=TS.line_key(store, tk), claim_key=f"{tk}-0",
             transaction_key=tk, payment_date=denied_on, service_date=svc, year=svc[:4], ema_link=F.link_no(1),
             procedure_code=code, billed_code=code)
    f.update(kw)
    TS.item(store, **f)
    return tk


def corrected(store, *, trace=None, paid_on=PAID_ON, code="99213", svc=TS.S, paid=90, allowed=90, mods=MOD25, who=None,
              member=None, payer="BLUE CROSS TEST", status="1", middle=None) -> str:
    """The corrected claim: claim 2 (another claim id, another bill) with modifier 25 added, paid on check 2. Blue Cross
    allows $90.00 for a 99213: what it did not allow is its contractual reduction, what it allowed and did not pay the
    patient's coinsurance."""
    share = allowed - paid
    adj = [("CO", "45", 150 - allowed)] + ([("PR", "2", share)] if share else [])
    tk = TS.remit(store, trace=trace or F.check_no(2), paid_on=paid_on, payer=payer, claims=[{
        "pcn": F.claim_id(2), "status": status, "pccn": "PCN-B", "received": "2026-04-02", "patient_id": member or "MEMBER-TEST-1",
        "lines": [TS.ln(code, 150, paid, adj, svc=svc, allowed=allowed, mods=mods, lcn="1")]}])
    if who:
        store.conn.execute("UPDATE claims SET patient_last=?, patient_first=? WHERE transaction_key=?", (who[0], who[1], tk))
    if middle:
        store.conn.execute("UPDATE claims SET patient_middle=? WHERE transaction_key=?", (middle, tk))
    store.conn.commit()
    return tk


def postings(*, check="000" + F.check_no(2), paid=90, contractual=60, patient=0, posted=POSTED, units=1.0, payment=True,
             svc=TS.SVC, denial_posted=D(2026, 3, 31), cpt="99213"):
    """EMA's line of the denied service (EMA claim 1): the charge, the denial's $0 posting under check 1, then the
    corrected claim's payment posted to this service under `check` (EMA keeps the number with leading zeros), its
    contractual reduction and what the patient paid; and a later charge on another claim that carries Production's as_of
    to May 1."""
    rows = [TS.charge(F.link_no(1), cpt=cpt, units=units, svc=svc),
            TS.pay(F.link_no(1), F.check_no(1), 0, cpt=cpt, svc=svc, posted=denial_posted)]
    if payment:
        rows.append(TS.pay(F.link_no(1), check, paid, cpt=cpt, svc=svc, posted=posted))
    rows.append(TS.adj(F.link_no(1), "CO-45", contractual, cpt=cpt, svc=svc, posted=posted, contractual=True))
    if patient:
        rows.append(TS.patient_pay(patient, cpt=cpt, svc=svc, posted=D(2026, 4, 28)))
    return rows + [TS.later()]


def names_claim_2(st: dict) -> bool:
    """The state's words or its evidence name the corrected claim's id."""
    return F.claim_id(2) in (st.get("state_basis") or "") or any(F.claim_id(2) in str(r.get("text") or "")
                                                                 for r in st.get("evidence") or [])


# ------------------------------------------------------------------------------------------------ the common case
@pytest.mark.parametrize("zeros", ["in_ema", "in_the_835"])
def test_a_denial_its_corrected_claim_paid_under_another_claim_id_is_done(world, tmp_path, zeros):
    """Blue Cross denied the 99213 for a missing modifier on Mar 28. The practice sent a corrected claim with modifier 25,
    under a new claim id (claim 2), and Blue Cross paid it $90.00 on check 2 on Apr 15 (allowed $90.00, its rate). EMA
    posted that check's $90.00 to the denied service on Apr 20, the check number written with leading zeros (or the 835's
    trace carries them and EMA does not). Nothing is left for the biller: done, its proof the 835 line and EMA's posting."""
    store, lg = world
    denial(store)
    if zeros == "in_ema":
        corrected(store)
        TS.load(store, lg, tmp_path, postings())
    else:
        corrected(store, trace="00" + F.check_no(2))
        TS.load(store, lg, tmp_path, postings(check=F.check_no(2)))
    st = TS.state(store)
    assert (st["work_state"], st["rule"], st["appeal_block"]) == ("done", RULE, "paid"), (st["rule"], st["state_basis"])
    basis = st["state_basis"]
    for words in ("Paid on the corrected claim", F.claim_id(2), "$90.00", "Apr 15, 2026", "check ending 0002", "Apr 20, 2026"):
        assert words in basis, (words, basis)
    # Results reads a closure whose words name the patient or another payer as settled by them, never as paid
    assert not any(w in basis.lower() for w in ("patient", "another payer", "other payer", "secondary")), basis
    proof = st["proof"]
    assert (proof["rule"], proof["cents"], proof["source"], proof["date"]) == (RULE, 9000, "835", PAID_ON), proof
    a = [r for r in st["evidence"] if r["source"] == "835"]
    b = [r for r in st["evidence"] if r["source"] == "production"]
    assert len(a) == 1 and a[0]["date"] == PAID_ON and F.claim_id(2) in a[0]["text"] and "check ending 0002" in a[0]["text"] \
        and "$90.00" in a[0]["text"], a
    assert len(b) == 1 and b[0]["date"] == POSTED.isoformat() and "$90.00" in b[0]["text"] and "check ending 0002" in b[0]["text"], b
    # the check's whole number is never in the words: its last four characters only
    assert F.check_no(2) not in json.dumps(st["evidence"]) + basis


def test_a_denial_only_ema_saw_is_settled_the_same_way(world, tmp_path):
    """EMA posted Blue Cross's denial of the 99213 (first posted Mar 31) and no remittance of it is on file (EMA_DENIED):
    the patient is EMA's own keyed name. The corrected claim's payment on check 2 (Apr 15), which EMA posted to the
    service on Apr 20, settles it the same way: done, its proof the 835 line and EMA's posting."""
    store, lg = world
    TS.item(store, signal="EMA_DENIED", category="denial", carc=None, line_key=None, claim_key=None, transaction_key=None,
            payment_date=None, ema_link=F.link_no(1), source="ema",
            evidence={"lines": [["99213", TS.S, 15000]], "first_denial_posted": "2026-03-31"})
    corrected(store)
    TS.load(store, lg, tmp_path, postings())
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("done", RULE), (st["rule"], st["state_basis"])
    assert F.claim_id(2) in st["state_basis"] and st["proof"]["cents"] == 9000, st["state_basis"]


def test_the_same_patient_spelled_with_an_accent_on_the_corrected_claim_is_still_the_patient(world, tmp_path):
    """The corrected claim's remittance writes the patient's name with an accent (TÉSTPATIENT): the keyed name drops
    accents, so it is the same patient, and the denial is done."""
    store, lg = world
    denial(store)
    corrected(store, who=("TÉSTPATIENT", "ALPHA"))
    TS.load(store, lg, tmp_path, postings())
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("done", RULE), (st["rule"], st["state_basis"])


def test_a_denial_of_new_years_eve_paid_in_january_is_done(world, tmp_path):
    """A visit of Dec 15, 2025 denied on Dec 31; its corrected claim paid on Jan 2, 2026 and posted by EMA on Jan 5:
    paid after the denial across the year's end."""
    store, lg = world
    denial(store, svc="2025-12-15", denied_on="2025-12-31")
    corrected(store, svc="2025-12-15", paid_on="2026-01-02")
    TS.load(store, lg, tmp_path, postings(svc=D(2025, 12, 15), denial_posted=D(2026, 1, 3), posted=D(2026, 1, 5)))
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("done", RULE), (st["rule"], st["state_basis"])
    assert "Jan 2, 2026" in st["state_basis"] and "Jan 5, 2026" in st["state_basis"], st["state_basis"]


def test_the_patients_coinsurance_on_the_corrected_claim_is_not_money_short(world, tmp_path):
    """Blue Cross allowed its rate, $90.00, on the corrected claim, paid $72.00 and put $18.00 of coinsurance on the
    patient, which the patient paid. The service brought what it should: done, at the $72.00 the payer paid."""
    store, lg = world
    denial(store)
    corrected(store, paid=72, allowed=90)
    TS.load(store, lg, tmp_path, postings(paid=72, patient=18))
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("done", RULE), (st["rule"], st["state_basis"])
    assert st["proof"]["cents"] == 7200


def test_the_panel_says_what_paid_it_on_which_check_and_day(world, tmp_path):
    """The item's panel (story.explain): the verdict names the corrected claim's id, the check and the day the payer paid
    it, and EMA's posting of it to this service; the 835 line is a row of its own, marked as deciding; the next step is
    to close it as Paid with the $90.00 that came."""
    store, lg = world
    denial(store)
    corrected(store)
    TS.load(store, lg, tmp_path, postings())
    x = story.explain(store.conn, "F1", today=TODAY)
    v = x["verdict"]
    assert (v["state"], v["code"], v["strength"]) == ("done", RULE, "proven"), v
    for words in (F.claim_id(2), "check ending 0002", "Apr 15, 2026", "Apr 20, 2026", "$90.00"):
        assert words in v["sentence"], (words, v["sentence"])
    rows = x["story"]["rows"]
    paid = [r for r in rows if "paid_elsewhere" in r["tags"]]
    assert len(paid) == 1 and paid[0]["source"] == "835" and paid[0]["claim_id"] == F.claim_id(2) and paid[0]["decisive"], paid
    posting = [r for r in rows if r["source"] == "production" and r["kind"] == "payment"]
    assert posting and all(r["decisive"] for r in posting), posting
    assert any("Close it as Paid with $90.00" in s for s in x["next_step"]["steps"]), x["next_step"]["steps"]


# --------------------------------------------------------------------------------------------- the payment short
def test_a_corrected_claim_paid_short_of_the_payers_rate_stays_listed_for_the_rest(world, tmp_path):
    """Blue Cross allowed only $60.00 on the corrected claim, $30.00 under its $90.00 rate for the item. Not closed as
    paid: listed for the $30.00 left, sized to it, the payment and EMA's posting as its evidence, the window to dispute
    that answer as its deadline, and never in a bulk appeal of the denial (the corrected claim was answered)."""
    store, lg = world
    denial(store)
    corrected(store, paid=60, allowed=60)
    TS.load(store, lg, tmp_path, postings(paid=60, contractual=90))
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", SHORT), (st["rule"], st["state_basis"])
    assert (st.get("size_cents"), st.get("size_by")) == (3000, REST), (st.get("size_cents"), st.get("size_by"))
    assert st["appeal_block"] and st.get("proof") is None and st["route"] == "call"
    for words in ("$60.00", "$30.00", "$90.00", F.claim_id(2), "check ending 0002"):
        assert words in st["state_basis"], (words, st["state_basis"])
    assert any(r["source"] == "835" and r["date"] == PAID_ON and "$60.00" in r["text"] for r in st["evidence"]), st["evidence"]
    assert any(r["source"] == "production" and "$60.00" in r["text"] for r in st["evidence"]), st["evidence"]
    assert st["deadline"] and st["deadline"] > PAID_ON and "corrected claim" in (st["deadline_basis"] or "")
    # (its dollars: the run saves the rest as the item's shortfall, tests below; here the item was never saved by a run)
    x = story.explain(store.conn, "F1", today=TODAY)
    assert (x["verdict"]["code"], x["verdict"]["strength"], x["next_step"]["route"]) == (SHORT, "proven", "call"), x["verdict"]
    assert F.claim_id(2) in x["next_step"]["action"] and "$30.00" in x["next_step"]["action"], x["next_step"]["action"]
    assert "build_packet" not in x["next_step"]["buttons"] and not x["next_step"].get("appeal_ok"), x["next_step"]


def test_past_the_window_to_dispute_the_corrected_claims_answer_the_rest_is_lost_to_that_deadline(world, tmp_path):
    """Nobody asked Blue Cross for the $30.00 the corrected claim left before the window to dispute its answer of Apr 15
    closed: lost to that deadline (expired, worth the $30.00, never the denial's $90.00), the answer named."""
    store, lg = world
    denial(store)
    corrected(store, paid=60, allowed=60)
    TS.load(store, lg, tmp_path, postings(paid=60, contractual=90))
    open_ = TS.state(store)
    closes = open_["deadline"]
    assert open_["rule"] == SHORT and closes and closes > PAID_ON, open_
    on_day = TS.state(store, today=closes)
    assert (on_day["work_state"], on_day["rule"]) == ("work_now", SHORT), (on_day["rule"], on_day["state_basis"])
    after = (dt.date.fromisoformat(closes) + dt.timedelta(days=1)).isoformat()
    st = TS.state(store, today=after)
    assert (st["work_state"], st["rule"], st["closed_on"]) == ("expired", "expired", closes), (st["rule"], st["state_basis"])
    assert (st.get("size_cents"), st.get("size_by")) == (3000, REST) and "Paid in part on the corrected claim" in st["state_basis"], st


def test_a_payment_on_the_corrected_claim_decides_before_a_late_filing_the_837s_suggest(world, tmp_path):
    """Blue Cross's 90 days from the service: the only claim on file for it went out on day 92 and Blue Cross said CO-29
    (Jun 15), which guard JLM reads as lost to timely filing (stakes._filed_late). Blue Cross then paid the corrected
    claim (another claim id) $60.00 of its $90.00 rate on Jul 1, on a check EMA posted to the service, the rest still open
    in EMA. The payment on file decides first (states.settled_first): the rest is listed, never lost to the limit the
    837s suggested."""
    from tests import test_guard_jlm as GJ
    store, lg = world
    GJ._tables_837(store)
    GJ._send837(store, "K0", F.claim_id(9), "2026-01-10", [("99212", "", 1, "2026-01-05")], sub="OTHER")
    tk = TS.remit(store, trace=F.check_no(1), paid_on="2026-06-15", claims=[
        {"pcn": F.claim_id(1), "received": None, "lines": [TS.ln("99213", 150, 0, [("CO", "29", 150)], lcn="1")]}])
    TS.item(store, signal="DENIED_TIMELY_FILING", carc="29", payment_date="2026-06-15", line_key=TS.line_key(store, tk),
            claim_key=f"{tk}-0", transaction_key=tk, ema_link=F.link_no(1))
    d92 = (TS.SVC + dt.timedelta(days=92)).isoformat()
    GJ._send837(store, "K1", F.claim_id(1), d92, [("99213", "", 1, TS.S)], payer="BLUE CROSS TEST", payer_id="00227")
    corrected(store, paid_on="2026-07-01", paid=60, allowed=60)
    TS.load(store, lg, tmp_path, postings(paid=60, contractual=60, posted=D(2026, 7, 6), denial_posted=D(2026, 6, 17)))
    st = TS.state(store, today="2026-08-01")
    assert (st["work_state"], st["rule"]) == ("work_now", SHORT), (st["rule"], st["state_basis"])


def test_a_later_reversal_of_the_corrected_claims_payment_brings_the_item_back(world, tmp_path):
    """Blue Cross reversed the corrected claim's payment on check 3 (Apr 28), and EMA never posted the takeback: the
    payment that settled the denial no longer stands, so the denial is back on Work now."""
    store, lg = world
    denial(store)
    corrected(store)
    TS.load(store, lg, tmp_path, postings())
    assert TS.state(store)["rule"] == RULE
    TS.remit(store, trace=F.check_no(3), paid_on="2026-04-28", claims=[{
        "pcn": F.claim_id(2), "status": "22", "pccn": "PCN-B", "received": "2026-04-02",
        "lines": [TS.ln("99213", -150, -90, [("CO", "45", -60)], allowed=-90, mods=MOD25, lcn="1")]}])
    st = TS.state(store)
    assert st["work_state"] == "work_now" and st["rule"] not in (RULE, SHORT), (st["rule"], st["state_basis"])


# ---------------------------------------------------------------------------------------------------------- never
@pytest.mark.parametrize("case", ["another_patient", "another_date", "another_code", "another_payer", "paid_nothing",
                                  "paid_before_the_denial", "two_units", "as_the_second_payer", "one_part_of_the_service",
                                  "two_people_of_one_name", "on_another_ema_claim", "on_its_own_bill"])
def test_never_on_a_line_that_is_not_this_services_payment(world, tmp_path, case):
    """On the check EMA posted to the service, the 835 line must pay this patient's service: never another patient's
    line (another keyed name), another date's, another code's, another payer's (a payment the denying payer did not
    make), a line paid nothing (the corrected claim denied again), one answered before the denial, or a line of an EMA
    claim that charged two units of the code (a second lesion's payment is not this one's). Nor Blue Cross's payment as
    the second payer (claim status 2) of a service it denied as the payer that pays first, nor a payment of one part of
    the service (88305-26, the reading) for a denial of the whole service (88305), nor a line of the same keyed name
    with another middle initial (a father and a son of one name, seen the same day), nor a claim id EMA's own A/R puts
    on another EMA claim (the corrected claim is that claim's, whatever EMA posted here). And a submission of the item's
    own bill (claim 1's second submission, paid $40.00, under the half of the rate a later payment of the bill must reach)
    is the base rules' to read (states.paid_proof), never this rule's."""
    store, lg = world
    code = "88305" if case == "one_part_of_the_service" else "99213"
    denial(store, code=code)
    kw, rows, ar = {"code": code}, {"cpt": code}, None
    if case == "another_patient":
        kw["who"] = ("OTHERTEST", "BRAVO")
    elif case == "another_date":
        kw["svc"] = "2026-03-03"
    elif case == "another_code":
        kw["code"] = "99214"
    elif case == "another_payer":
        kw["payer"] = "HUMANA TEST"
    elif case == "paid_nothing":
        kw.update(paid=0, allowed=0)
    elif case == "paid_before_the_denial":
        kw["paid_on"] = "2026-03-20"
    elif case == "two_units":
        rows["units"] = 2.0
    elif case == "as_the_second_payer":
        kw["status"] = "2"
    elif case == "one_part_of_the_service":
        kw["mods"] = json.dumps(["26"])
    elif case == "two_people_of_one_name":
        store.conn.execute("UPDATE claims SET patient_middle='A' WHERE patient_control_number=?", (F.claim_id(1),))
        kw["middle"] = "B"
    elif case == "on_another_ema_claim":
        ar = [F.ar_row(claim=F.claim_id(2), link=F.link_no(2), svc=TS.SVC, cpt="99213", current=0.0, status="Resolved/Paid",
                       aging=D(2026, 4, 28))]
    if case == "on_its_own_bill":
        TS.remit(store, trace=F.check_no(2), paid_on=PAID_ON, claims=[{
            "pcn": F.claim_id(1, sub=2), "status": "1", "pccn": "PCN-B", "received": "2026-04-02",
            "lines": [TS.ln("99213", 150, 40, [("CO", "45", 110)], allowed=40, mods=MOD25, lcn="1")]}])
        rows.update(paid=40, contractual=110)
    else:
        corrected(store, **kw)
    TS.load(store, lg, tmp_path, postings(**rows), ar_rows=ar)
    st = TS.state(store)
    assert st["rule"] not in (RULE, SHORT) and not names_claim_2(st), (case, st["work_state"], st["rule"], st["state_basis"])


@pytest.mark.parametrize("born", ["the_same_day", "another_day"])
def test_a_birth_date_on_both_sides_decides_who_the_patient_is(world, tmp_path, born):
    """The corrected claim's 837 is on file with the patient's keyed name and birth date (x12_837's person key), and EMA's
    line carries its own (EMA's patient and birth date). With both, the birth date decides whatever the names say: the
    same person, done; the same name born on another day (a parent and a child of one name), never this denial's
    payment."""
    from tests import test_guard_jlm as GJ
    store, lg = world
    denial(store)
    corrected(store)
    GJ._tables_837(store)
    salt = bytes.fromhex(TS.SALT_HEX)
    dob = D(1950, 1, 2) if born == "the_same_day" else D(1978, 6, 9)        # tests/ema_fixtures.py PATIENTS[0] was born 1950-01-02
    GJ._send837p(store, "K2", F.claim_id(2), "2026-04-01", [("99213", "25", 1, TS.S)],
                 person=er.person_key(salt, "TESTPATIENT, ALPHA", dob), name=er.name_key_parts(salt, "TESTPATIENT", "ALPHA"))
    TS.load(store, lg, tmp_path, postings())
    st = TS.state(store)
    if born == "the_same_day":
        assert (st["work_state"], st["rule"]) == ("done", RULE), (st["rule"], st["state_basis"])
    else:
        assert st["rule"] not in (RULE, SHORT) and not names_claim_2(st), (st["work_state"], st["rule"], st["state_basis"])


@pytest.mark.parametrize("case", ["middle_initial_on_one_claim_only", "the_whole_service_for_a_denial_of_the_reading"])
def test_what_does_not_stop_it(world, tmp_path, case):
    """Controls for the cases above: a middle initial on one claim only names no other person, and a payment of the whole
    service (88305) answers a denial of its reading (88305-26). Both are done."""
    store, lg = world
    code = "88305" if case != "middle_initial_on_one_claim_only" else "99213"
    kw = {"code": code}
    if case == "middle_initial_on_one_claim_only":
        kw["middle"] = "B"
        denial(store, code=code)
    else:
        denial(store, code=code, modifiers="26")
        kw["mods"] = None
    corrected(store, **kw)
    TS.load(store, lg, tmp_path, postings(cpt=code))
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("done", RULE), (case, st["rule"], st["state_basis"])


@pytest.mark.parametrize("case", ["no_check_number", "check_not_in_our_835s", "zero_posting", "status_and_balance_only"])
def test_never_on_emas_posting_alone(world, tmp_path, case):
    """EMA's side alone never closes it by this rule: a posting with no check number, a check no 835 on file carries
    (another rule may still read EMA's own payment: paid_later_ema, on a check with no 835), a $0 posting under the
    corrected claim's check, or EMA's line closed as Resolved/Paid by a write-off with no payment posted at all. The
    corrected claim's 835 is on file in each case and is never linked."""
    store, lg = world
    denial(store)
    corrected(store)
    if case == "no_check_number":
        rows = postings(check=None)
    elif case == "check_not_in_our_835s":
        rows = postings(check="770000555")
    elif case == "zero_posting":
        rows = postings(paid=0, contractual=150)
    else:
        rows = postings(payment=False, contractual=150)
    TS.load(store, lg, tmp_path, rows)
    st = TS.state(store)
    assert st["rule"] not in (RULE, SHORT) and not names_claim_2(st), (case, st["work_state"], st["rule"], st["state_basis"])


def _ar_note(note: str) -> list[dict]:
    """The denied line on EMA's A/R of Apr 28, its billing note as given."""
    return [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=TS.SVC, cpt="99213", current=0.0, denial=150.0, status="Denied",
                     note=note, aging=D(2026, 4, 28))]


@pytest.mark.parametrize("note,want", [
    ("4/25/2026 per payer rules no appeal, adjust", ("accepted", "decided_no_appeal")),
    ("4/25/2026 called payer, asked them to reprocess", ("waiting", "work_waiting")),
    ("4/1/2026 corrected claim sent", ("work_now", SHORT)),
    ("4/5/2026 per payer rules no appeal, adjust", ("work_now", SHORT)),
    ("called payer, asked them to reprocess", ("work_now", SHORT)),
])
def test_work_or_a_decision_since_the_corrected_claims_answer_decides_the_rest(world, tmp_path, note, want):
    """The corrected claim paid $60.00 of Blue Cross's $90.00 rate on Apr 15, and EMA wrote the rest off as contractual (its
    line settled). A person's decision in EMA's billing note dated after that answer (no appeal, Apr 25) is theirs:
    accepted, never put back on Work now; a call dated after it waits on its answer, never a question of which payer paid
    (the payer is known). Either way the item is worth the $30.00 left. Work dated before that answer (the corrected
    claim itself, sent Apr 1) was answered by it, and so was a decision dated before it (Apr 5: the payer's answer since
    is worked): Work now for the rest. So is a call whose own day is unknown (a note with no date on the first A/R): it
    cannot be said to come after the answer."""
    store, lg = world
    denial(store)
    corrected(store, paid=60, allowed=60)
    TS.load(store, lg, tmp_path, postings(paid=60, contractual=90), ar_rows=_ar_note(note))
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == want, (note, st["work_state"], st["rule"], st["state_basis"])
    assert (st.get("size_cents"), st.get("size_by")) == (3000, REST), (st.get("size_cents"), st.get("size_by"))


@pytest.mark.parametrize("decision", ["sent", "started", "let_go", "paid", "reopened"])
def test_a_persons_decision_is_never_overwritten(world, tmp_path, decision):
    """A person's status decides the item whatever this rule finds: Sent (it waits on the work, the payment named so the
    person can mark it Paid), Started (work now, the same), Let go (accepted), Paid (their own Paid), and a Reopen of an
    item RemitWatch had closed (worked as open, the payment named: they said it does not pay this line). This rule's Done
    is a state, never a status, so the page records that Reopen as a change from To do to To do (the review of 8 Dec 2026)."""
    store, lg = world
    at = "2026-04-25T15:00:00"
    status = {"sent": "appealed", "started": "in_progress", "let_go": "dismissed", "paid": "resolved", "reopened": "open"}[decision]
    denial(store, status=status, status_changed_at=at, appealed_at=at if decision == "sent" else None,
           recovered_cents=9000 if decision == "paid" else None)
    TS.event(store, "F1", "manual", at=at, frm="open", to=status, actor="Biller One", note="not this line" if decision == "reopened" else None)
    corrected(store)
    TS.load(store, lg, tmp_path, postings())
    st = TS.state(store)
    want = {"sent": ("waiting", None), "started": ("work_now", "person_started"), "let_go": ("accepted", "person_let_go"),
            "paid": ("done", "person_paid"), "reopened": ("work_now", "person_reopened")}[decision]
    assert st["work_state"] == want[0] and (want[1] is None or st["rule"] == want[1]) and st["rule"] != RULE, \
        (decision, st["work_state"], st["rule"], st["state_basis"])
    assert st["person"], st
    if decision in ("sent", "started"):
        # the payment is named on the person's own state, for them to mark it Paid
        assert "Paid on the corrected claim" in st["state_basis"] and "mark it Paid" in st["state_basis"], st["state_basis"]


def test_a_store_without_emas_postings_changes_nothing(world, tmp_path):
    """A serverless store image reads EMA's A/R only (ema_reports.switch: Production waits for the server), so it holds
    no EMA postings and no checks: the denial is decided exactly as it would be with no corrected claim on file. The
    server, which reads Production, closes it (the tests above): the two hosts' lists differ here until Production is
    read on the serverless host too, as its setup page says (cloud.ema_reads_text)."""
    store, lg = world
    denial(store)
    before = TS.state(store)
    corrected(store)
    after = TS.state(store)
    assert after["rule"] not in (RULE, SHORT) and not names_claim_2(after), (after["rule"], after["state_basis"])
    assert (after["work_state"], after["rule"], after["state_basis"]) == (before["work_state"], before["rule"], before["state_basis"])


# ------------------------------------------------------------------------------------------- the detection run
def _run(store, run_id: str, today: str = TODAY) -> None:
    det = Dt.Detector(store, run_id=run_id, today=today)
    det.run()
    assert det.ema_errors == [], det.ema_errors


def _denials(store) -> list[dict]:
    store.conn.row_factory = None
    cols = [r[1] for r in store.conn.execute("PRAGMA table_info(findings)")]
    got = [dict(zip(cols, r)) for r in store.conn.execute(
        "SELECT * FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0 AND category='denial'", (F.claim_id(1),))]
    store.conn.row_factory = __import__("sqlite3").Row
    return got


def test_a_run_closes_it_logs_why_and_the_dashboards_copy_shows_the_stored_state(tmp_path, kind):
    """Two detection runs. In the first, EMA had not posted the corrected claim's payment to the service: the denial is
    work. In the second, a newer Production report shows that posting: the run closes it by this rule, and the decision
    log says so with the rule's name and version and the rule's words, scrubbed (no claim id, no whole check number, no
    date of the claim's). The dashboard's copy keeps neither EMA's keys nor the other bill's remittances: its panel shows
    the state the run stored, in the run's words."""
    s = new_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        denial_835(s)
        corrected(s)
        TS.load(s, lg, tmp_path, postings(payment=False, contractual=0))
        _run(s, "r1")
        (f,) = _denials(s)
        assert f["work_state"] == "work_now" and f["state_rule"] not in (RULE, SHORT), (f["signal"], f["state_rule"], f["state_basis"])
        TS.load(s, lg, tmp_path, postings())
        _run(s, "r2")
        (f,) = _denials(s)
        assert (f["work_state"], f["state_rule"], f["appeal_block"]) == ("done", RULE, "paid"), (f["state_rule"], f["state_basis"])
        assert f["status"] == "open"            # a state, never a status: nothing a person set is touched
        rows = s.conn.execute("SELECT kind, rule, rule_version, change, evidence FROM item_decisions WHERE finding_id=? AND run_id='r2'",
                              (f["finding_id"],)).fetchall()
        mine = [r for r in rows if r[0] == "state" and r[1] == "states:" + RULE]
        assert len(mine) == 1 and mine[0][2] == Dt.DETECT_VERSION, rows
        assert json.loads(mine[0][3])["work_state"] == ["work_now", "done"]
        ev = mine[0][4]
        assert any(e.get("source") == "states" and str(e.get("basis") or "").startswith("Paid on the corrected claim")
                   for e in json.loads(ev)), ev
        assert F.claim_id(2) not in ev and F.check_no(2) not in ev and "Apr 15, 2026" not in ev, ev
        x = story.explain(s.conn, f["finding_id"], today=TODAY)
        assert x["verdict"]["code"] == RULE and F.claim_id(2) in x["verdict"]["sentence"], x["verdict"]
        copy = str(tmp_path / "serving.sqlite")
        cloud.build_serving(s.conn, copy)
        served = Store(copy)
        try:
            y = story.explain(served.conn, f["finding_id"], today=TODAY)
            assert y["state"]["work_state"] == "done" and "Paid on the corrected claim" in y["verdict"]["sentence"], y["verdict"]
        finally:
            served.close()
    finally:
        lg.close()
        s.close()


def _volume(store) -> None:
    """Blue Cross's usual 99213: 25 other patients' visits of Apr 20 allowed and paid $90.00 (the payer's rate the run
    measures)."""
    for n in range(25):
        tk = TS.remit(store, trace=f"BC{n:05d}", paid_on="2026-05-01", claims=[{
            "pcn": F.claim_id(200 + n), "status": "1", "patient_id": f"MV{n:08d}",
            "lines": [TS.ln("99213", 150, 90, [("CO", "45", 60)], svc="2026-04-20", allowed=90, lcn="1")]}])
        store.conn.execute("UPDATE claims SET patient_last='VOLUMETEST', patient_first=? WHERE transaction_key=?", (f"P{n:02d}X", tk))
    store.conn.commit()


def test_a_run_keeps_a_corrected_claim_paid_short_at_the_rest_and_its_panel_agrees(tmp_path, kind):
    """Blue Cross's rate for the 99213 is $90.00 (25 visits). It allowed $60.00 on the corrected claim, sent under a new
    member number (so the name alone ties it to the patient, and EMA's posting of the check to this service). The run
    keeps the denial on Work now at the $30.00 left: its dollars are the rest, its expected amount stays the payer's rate,
    so the panel works the same rest out again and agrees with the stored state. The dashboard's copy keeps no keyed name
    to tie the corrected claim to the patient: its panel shows the state the run stored, in the run's words, and the same
    next step (ask the payer, never a bulk appeal), never a check of which payer paid."""
    s = new_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        _volume(s)
        denial_835(s)
        corrected(s, paid=60, allowed=60, member="MEMBER-TEST-9")
        TS.load(s, lg, tmp_path, postings(paid=60, contractual=90))
        _run(s, "r1")
        (f,) = _denials(s)
        assert (f["work_state"], f["state_rule"]) == ("work_now", SHORT), (f["state_rule"], f["state_basis"])
        assert (f["shortfall_cents"], f["expected_cents"]) == (3000, 9000), (f["shortfall_cents"], f["expected_cents"])
        x = story.explain(s.conn, f["finding_id"], today=TODAY)
        assert not x["state"].get("stored_differs") and x["state"]["rule"] == SHORT, x["state"]
        assert (x["next_step"]["expected_cents"], x["next_step"]["expected_basis"]) == (3000, story.SIZE_BASIS[REST]), x["next_step"]
        copy = str(tmp_path / "serving.sqlite")
        cloud.build_serving(s.conn, copy)
        served = Store(copy)
        try:
            y = story.explain(served.conn, f["finding_id"], today=TODAY)
            assert (y["state"]["work_state"], y["state"]["rule"], y["next_step"]["route"]) == ("work_now", SHORT, "call"), y["state"]
            assert y["verdict"]["sentence"].startswith("Work now: Paid in part on the corrected claim"), y["verdict"]["sentence"]
            assert "Paid in part on the corrected claim" in y["next_step"]["action"], y["next_step"]["action"]
            assert y["next_step"]["expected_cents"] == 3000 and not y["next_step"].get("appeal_ok"), y["next_step"]
        finally:
            served.close()
    finally:
        lg.close()
        s.close()


def test_a_run_stores_a_decision_since_the_corrected_claims_answer_at_the_rest(tmp_path, kind):
    """The same short payment, and a person's decision in EMA's billing note of Apr 25 not to pursue it: the run stores the
    person's decision (accepted, never Work now), worth the $30.00 it let go, never the denial's whole $90.00 (the weekly
    figure of the staff's decisions counts what they let go). Its expected amount stays the payer's rate."""
    s = new_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        _volume(s)
        denial_835(s)
        corrected(s, paid=60, allowed=60, member="MEMBER-TEST-9")
        TS.load(s, lg, tmp_path, postings(paid=60, contractual=90), ar_rows=_ar_note("4/25/2026 per payer rules no appeal, adjust"))
        _run(s, "r1")
        (f,) = _denials(s)
        assert (f["work_state"], f["state_rule"]) == ("accepted", "decided_no_appeal"), (f["state_rule"], f["state_basis"])
        assert (f["shortfall_cents"], f["expected_cents"]) == (3000, 9000), (f["shortfall_cents"], f["expected_cents"])
    finally:
        lg.close()
        s.close()


def test_the_last_day_saved_is_the_window_to_dispute_the_corrected_claims_answer():
    """The Due cell, at risk and the deadline alerts read the day the run saves (findings.closes_on): for what the
    corrected claim left, the window to dispute that answer when it closes after the item's own last window."""
    st = {"work_state": "work_now", "rule": SHORT, "deadline": "2026-10-12", "last_window": {"date": "2026-09-24"}}
    assert states.saved_last_day(st) == "2026-10-12"
    assert states.saved_last_day(dict(st, deadline="2026-08-01")) == "2026-09-24"


def test_the_site_and_the_panel_take_the_corrected_claims_payment_as_money_that_came_after_the_listing():
    """A payment found after the item was listed is what Paid records as recovered: the panel's step says to close it as
    Paid with that amount (story.CLOSE_RECOVERED), and a Paid with $0.00 is refused on the server (api.RECOVERED_PROOFS) and
    on the page (features.js PAID_RECOVERED). The three lists name the same rules, this one among them."""
    import pathlib
    import re
    from remitwatch import api
    js = (pathlib.Path(story.__file__).parent / "static" / "features.js").read_text(encoding="utf-8")
    m = re.search(r"const PAID_RECOVERED = new Set\(\[(.*?)\]\)", js, re.S)
    assert m, "features.js PAID_RECOVERED"
    page = set(re.findall(r"'([a-z_0-9]+)'", m.group(1)))
    assert RULE in story.CLOSE_RECOVERED and RULE in api.RECOVERED_PROOFS and RULE in page
    assert set(story.CLOSE_RECOVERED) == set(api.RECOVERED_PROOFS) == page, (story.CLOSE_RECOVERED, api.RECOVERED_PROOFS, page)


# ----------------------------------------------------------------------------------------- the review of 8 Dec 2026
# An independent review proved false closures in the rule's first version; each test below failed on it for the reason its
# docstring gives (the controls excepted).
FATHER_DOB = D(1925, 5, 5)          # tests/ema_fixtures.py PATIENTS[0], the son, was born 1950-01-02
MOHS = "17311"


def father_claim(store, *, paid=90, allowed=90, member="MEMBER-TEST-7") -> str:
    """Claim 3 on check 2: the father of the same name (TESTPATIENT, ALPHA on the remittance, no middle initial on either
    claim), under another member number, seen the same day for a 99213."""
    return TS.remit(store, trace=F.check_no(2), paid_on=PAID_ON, claims=[{
        "pcn": F.claim_id(3), "status": "1", "pccn": "PCN-C", "received": "2026-04-02", "patient_id": member,
        "lines": [TS.ln("99213", 150, paid, [("CO", "45", 150 - allowed)], allowed=allowed, mods=MOD25, lcn="1")]}])


def father_ema(posted_check=None) -> list:
    """EMA's claim 3, the father's (his own birth date): his charge, and his payment under `posted_check` when given."""
    who = {"patient": "Testpatient, Alpha", "dob": FATHER_DOB}
    rows = [TS.charge(F.link_no(3), svc=TS.SVC, **who)]
    if posted_check:
        rows += [TS.pay(F.link_no(3), posted_check, 90, svc=TS.SVC, posted=POSTED, **who),
                 TS.adj(F.link_no(3), "CO-45", 60, svc=TS.SVC, posted=POSTED, contractual=True, **who)]
    return rows


def _named(st: dict, n: int) -> bool:
    """The state's words or its evidence name claim n's id."""
    return F.claim_id(n) in (st.get("state_basis") or "") + json.dumps(st.get("evidence") or [])


@pytest.mark.parametrize("case", ["both_lines", "both_lines_father_charge_in_ema", "both_lines_father_paid_in_ema",
                                  "only_father_line", "only_father_line_father_charge_in_ema"])
def test_only_the_line_that_paid_what_ema_posted_is_this_services_payment(world, tmp_path, case):
    """Review 1: EMA posted $60.00 of check 2 to the denied service and wrote $60.00 off, $30.00 still open on its line. On
    check 2 the same keyed name has a $90.00 99213 of the same day under claim 3 and another member number (a father of
    the same name), with or without the son's own corrected claim ($60.00, claim 2) beside it. The first version took the
    line with the most money, the father's, and closed the son's denial as paid in full, its own proof row saying EMA's
    posting differed by $30.00. Only the line that paid exactly what EMA posted here is this service's: the son's own
    $60.00 (listed for the $30.00 left), and with no such line on the check, none."""
    store, lg = world
    denial(store)
    if case.startswith("both_lines"):
        corrected(store, paid=60, allowed=60)
    father_claim(store)
    rows = postings(paid=60, contractual=60)
    if case.endswith("father_charge_in_ema"):
        rows = rows[:-1] + father_ema() + rows[-1:]
    elif case.endswith("father_paid_in_ema"):
        rows = rows[:-1] + father_ema(posted_check=F.check_no(2)) + rows[-1:]
    TS.load(store, lg, tmp_path, rows)
    st = TS.state(store)
    assert not _named(st, 3), (case, st["rule"], st["state_basis"])
    if case.startswith("both_lines"):
        assert (st["work_state"], st["rule"], st.get("size_cents")) == ("work_now", SHORT, 3000), (case, st["rule"], st["state_basis"])
        assert _named(st, 2) and "$60.00" in st["state_basis"], st["state_basis"]
    else:
        assert st["rule"] not in (RULE, SHORT), (case, st["work_state"], st["rule"], st["state_basis"])


def test_two_lines_that_each_paid_what_ema_posted_close_nothing(world, tmp_path):
    """Review 1: the son's corrected claim (claim 2) and his father's claim of the same name, day and code (claim 3) each paid
    $90.00 on check 2, and EMA posted $90.00 to the son's denied service. Either line could be the one EMA posted: it is
    not known which paid this service, so no closure and no payment named as its own."""
    store, lg = world
    denial(store)
    corrected(store)
    father_claim(store)
    TS.load(store, lg, tmp_path, postings())
    st = TS.state(store)
    assert st["rule"] not in (RULE, SHORT) and not _named(st, 2) and not _named(st, 3), (st["rule"], st["state_basis"])


@pytest.mark.parametrize("father", [False, True])
def test_a_run_never_takes_a_fathers_payment_for_the_sons_short_corrected_claim(tmp_path, kind, father):
    """Review 1 through a detection run: Blue Cross's rate is $90.00 (25 visits), and the corrected claim allowed $60.00 under
    a new member number (detect.resolve_elsewhere leaves a hint; this rule decides): the run lists the $30.00 left. With
    the father of the same name paid $90.00 on the same check under claim 3 (EMA holds his claim, his payment not posted
    yet), the first version closed the son's denial as paid in full on the father's $90.00, EMA showing $30.00 open on the
    son's line. The run lists the same $30.00 either way."""
    s = new_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        _volume(s)
        denial_835(s)
        corrected(s, paid=60, allowed=60, member="MEMBER-TEST-9")
        rows = postings(paid=60, contractual=60)
        if father:
            father_claim(s)
            rows = rows[:-1] + father_ema() + rows[-1:]
        TS.load(s, lg, tmp_path, rows)
        _run(s, "r1")
        (f,) = _denials(s)
        assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", SHORT, 3000), (f["state_rule"], f["state_basis"])
        assert F.claim_id(3) not in (f["state_basis"] or ""), f["state_basis"]
    finally:
        lg.close()
        s.close()


def _mohs_volume(store) -> None:
    """Blue Cross's usual 17311: 25 other patients' Mohs days of Apr 20 allowed and paid $600.00 a lesion, 3 of them with
    two lesions that day (a code often paid twice a day)."""
    for n in range(25):
        lines = [TS.ln(MOHS, 900, 600, [("CO", "45", 300)], svc="2026-04-20", allowed=600, lcn="1")]
        if n < 3:
            lines.append(TS.ln(MOHS, 900, 600, [("CO", "45", 300)], svc="2026-04-20", allowed=600, lcn="2", mods='["59"]'))
        tk = TS.remit(store, trace=f"BC{n:05d}", paid_on="2026-05-01", claims=[{
            "pcn": F.claim_id(200 + n), "status": "1", "patient_id": f"MV{n:08d}", "lines": lines}])
        store.conn.execute("UPDATE claims SET patient_last='VOLUMETEST', patient_first=? WHERE transaction_key=?", (f"P{n:02d}X", tk))
    store.conn.commit()


def test_a_run_never_takes_a_second_lesions_payment_for_the_first(tmp_path, kind):
    """Review 1 through a detection run: Blue Cross denied lesion one's 17311 (claim 1). Its corrected claim (claim 2) allowed
    $400.00 of the $600.00 rate on check 2, and EMA posted the $400.00 to the denied service. Lesion two (17311-59 on claim
    3, which EMA's claim 3 holds) was paid $600.00 on the same check, not posted yet. The first version took lesion two's
    $600.00 as this service's payment: Done, paid in full. The denial stays on Work now."""
    s = new_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        _mohs_volume(s)
        TS.remit(s, trace=F.check_no(1), paid_on=DENIED_ON, claims=[{
            "pcn": F.claim_id(1), "status": "1", "pccn": "PCN-A", "received": "2026-03-05",
            "lines": [TS.ln(MOHS, 900, 0, [("CO", "16", 900)], lcn="1", rmk=["N519"])]}])
        TS.remit(s, trace=F.check_no(2), paid_on=PAID_ON, claims=[
            {"pcn": F.claim_id(2), "status": "1", "pccn": "PCN-B", "received": "2026-04-02",
             "lines": [TS.ln(MOHS, 900, 400, [("CO", "45", 500)], allowed=400, mods=MOD25, lcn="1")]},
            {"pcn": F.claim_id(3), "status": "1", "pccn": "PCN-C", "received": "2026-04-02",
             "lines": [TS.ln(MOHS, 900, 600, [("CO", "45", 300)], allowed=600, mods='["59"]', lcn="1")]}])
        TS.load(s, lg, tmp_path, [TS.charge(F.link_no(1), cpt=MOHS, amount=900, svc=TS.SVC),
                                  TS.pay(F.link_no(1), F.check_no(1), 0, cpt=MOHS, svc=TS.SVC, posted=D(2026, 3, 31)),
                                  TS.pay(F.link_no(1), "000" + F.check_no(2), 400, cpt=MOHS, svc=TS.SVC, posted=POSTED),
                                  TS.adj(F.link_no(1), "CO-45", 300, cpt=MOHS, svc=TS.SVC, posted=POSTED, contractual=True),
                                  TS.charge(F.link_no(3), cpt=MOHS, amount=900, svc=TS.SVC), TS.later()])
        _run(s, "r1")
        (f,) = _denials(s)
        assert f["work_state"] == "work_now" and f["state_rule"] != RULE, (f["state_rule"], f["state_basis"])
        assert F.claim_id(3) not in (f["state_basis"] or ""), f["state_basis"]
    finally:
        lg.close()
        s.close()


@pytest.mark.parametrize("ema_holds_lesion_two", [True, False])
def test_ema_holding_the_service_again_for_the_patient_ties_no_line_to_this_one(world, tmp_path, ema_holds_lesion_two):
    """Review 1: on check 2, lesion one's corrected claim (claim 2) was paid $400.00 and lesion two of the same day (17311-59,
    claim 3) $600.00, and EMA posted lesion two's $600.00 to lesion one's denied line by mistake, while its claim 3 holds
    lesion two's own charge (with two claims of the patient's day on the check, EMA's map ties neither to its claim 3).
    The amount fits lesion two's line, and the first version took it: Done on lesion two's payment. EMA holding the same
    service for the patient again on another of its claims says the check's payment may be that claim's: no closure.
    Control: with no such claim in EMA nothing on file tells the lesions apart, and the line that paid what EMA posted to
    this service is taken, as EMA's posting says."""
    store, lg = world
    denial(store, code=MOHS, expected_cents=60000, shortfall_cents=60000)
    TS.remit(store, trace=F.check_no(2), paid_on=PAID_ON, claims=[
        {"pcn": F.claim_id(2), "status": "1", "pccn": "PCN-B", "received": "2026-04-02",
         "lines": [TS.ln(MOHS, 900, 400, [("CO", "45", 500)], allowed=400, mods=MOD25, lcn="1")]},
        {"pcn": F.claim_id(3), "status": "1", "pccn": "PCN-C", "received": "2026-04-02",
         "lines": [TS.ln(MOHS, 900, 600, [("CO", "45", 300)], allowed=600, mods='["59"]', lcn="1")]}])
    rows = [TS.charge(F.link_no(1), cpt=MOHS, amount=900, svc=TS.SVC),
            TS.pay(F.link_no(1), F.check_no(1), 0, cpt=MOHS, svc=TS.SVC, posted=D(2026, 3, 31)),
            TS.pay(F.link_no(1), "000" + F.check_no(2), 600, cpt=MOHS, svc=TS.SVC, posted=POSTED),
            TS.adj(F.link_no(1), "CO-45", 300, cpt=MOHS, svc=TS.SVC, posted=POSTED, contractual=True)]
    if ema_holds_lesion_two:
        rows.append(TS.charge(F.link_no(3), cpt=MOHS, amount=900, svc=TS.SVC))
    TS.load(store, lg, tmp_path, rows + [TS.later()])
    st = TS.state(store)
    if ema_holds_lesion_two:
        assert st["rule"] not in (RULE, SHORT) and not _named(st, 3), (st["rule"], st["state_basis"])
    else:
        assert (st["work_state"], st["rule"]) == ("done", RULE) and _named(st, 3), (st["rule"], st["state_basis"])


def test_an_answer_processed_after_another_payer_is_never_the_primarys_payment(world, tmp_path):
    """Review 2: Blue Cross denied the 99213 as the payer that pays first. Its answer to the corrected claim reports claim
    status 1 but was processed after another payer's (OA-23 $72.00, that payer's part): it allowed $90.00 and paid its
    $18.00 share. The first version read the role by the claim status alone and took it as Blue Cross's own payment at its
    rate: Done, paid in full, $72.00 still open in EMA. An answer after another payer's is a second payer's whatever its
    claim status (states._after_other_payer), never the primary's payment."""
    store, lg = world
    denial(store)
    TS.remit(store, trace=F.check_no(2), paid_on=PAID_ON, claims=[{
        "pcn": F.claim_id(2), "status": "1", "pccn": "PCN-B", "received": "2026-04-02",
        "lines": [TS.ln("99213", 150, 18, [("CO", "45", 60), ("OA", "23", 72)], allowed=90, mods=MOD25, lcn="1")]}])
    TS.load(store, lg, tmp_path, postings(paid=18, contractual=60))
    st = TS.state(store)
    assert st["rule"] not in (RULE, SHORT) and not _named(st, 2), (st["rule"], st["state_basis"])


@pytest.mark.parametrize("after_another_payer", [True, False])
def test_a_run_never_closes_a_primary_denial_on_a_share_paid_after_another_payer(tmp_path, kind, after_another_payer):
    """Review 2 through a detection run (a new member number on the corrected claim, so resolve_elsewhere leaves a hint and
    this rule decides): Blue Cross's answer allowed $90.00 and paid $18.00, its other $72.00 the prior payer's part (OA-23).
    The first version closed the denial as paid in full on it. Control: the same $18.00 with $72.00 of the patient's
    coinsurance (PR-2) is Blue Cross's own answer at its rate: done."""
    s = new_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        _volume(s)
        denial_835(s)
        adj = [("CO", "45", 60), ("OA", "23", 72)] if after_another_payer else [("CO", "45", 60), ("PR", "2", 72)]
        TS.remit(s, trace=F.check_no(2), paid_on=PAID_ON, claims=[{
            "pcn": F.claim_id(2), "status": "1", "pccn": "PCN-B", "received": "2026-04-02", "patient_id": "MEMBER-TEST-9",
            "lines": [TS.ln("99213", 150, 18, adj, allowed=90, mods=MOD25, lcn="1")]}])
        TS.load(s, lg, tmp_path, postings(paid=18, contractual=60))
        _run(s, "r1")
        (f,) = _denials(s)
        if after_another_payer:
            assert f["work_state"] == "work_now" and f["state_rule"] not in (RULE, SHORT), (f["state_rule"], f["state_basis"])
        else:
            assert (f["work_state"], f["state_rule"]) == ("done", RULE), (f["state_rule"], f["state_basis"])
    finally:
        lg.close()
        s.close()


def test_a_second_payers_answer_after_another_payer_covers_its_payment_and_the_patients_share(world, tmp_path):
    """Review 2: Blue Cross denied the 99213 as the second payer (claim status 2). Its answer to the corrected claim, also as
    the second payer, was processed after the other payer's (OA-23 $72.00): it allowed $90.00 and paid $18.00. That
    allowed amount holds the other payer's part; what Blue Cross covered is its own $18.00 and the patient's share (none).
    The first version measured the allowed $90.00 against the rate: Done, paid in full. Short of the rate it stays listed,
    worth the $72.00 under it, its words saying what was paid, never what was allowed."""
    store, lg = world
    tk = TS.remit(store, trace=F.check_no(1), paid_on=DENIED_ON, claims=[{
        "pcn": F.claim_id(1), "status": "2", "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [TS.ln("99213", 150, 0, [("CO", "16", 150)], lcn="1", rmk=["N519"])]}])
    TS.item(store, signal="DENIED_MISSING_MODIFIER", carc="16", rarc="N519", actionable="correct_and_resubmit",
            line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, payment_date=DENIED_ON, ema_link=F.link_no(1))
    TS.remit(store, trace=F.check_no(2), paid_on=PAID_ON, claims=[{
        "pcn": F.claim_id(2), "status": "2", "pccn": "PCN-B", "received": "2026-04-02",
        "lines": [TS.ln("99213", 150, 18, [("CO", "45", 60), ("OA", "23", 72)], allowed=90, mods=MOD25, lcn="1")]}])
    TS.load(store, lg, tmp_path, postings(paid=18, contractual=60))
    st = TS.state(store)
    assert (st["work_state"], st["rule"], st.get("size_cents")) == ("work_now", SHORT, 7200), (st["rule"], st["state_basis"])
    assert "paid $18.00" in st["state_basis"] and "allowed" not in st["state_basis"], st["state_basis"]
    x = story.explain(store.conn, "F1", today=TODAY)
    assert "covered $18.00 of its $90.00 rate" in x["next_step"]["action"], x["next_step"]["action"]


@pytest.mark.parametrize("how", ["same_check", "recouping_check", "posted_again_under_the_same_check"])
def test_emas_takeback_of_the_corrected_claims_payment_keeps_it_listed(world, tmp_path, how):
    """Review 3: the corrected claim paid $90.00 on check 2 and EMA posted it to the denied service on Apr 20. On Apr 27 EMA
    posted -$90.00 on the same line: the payer recouped it on check 5, whose remittance is not on file, or EMA took its own
    posting back under check 2 (posted to the wrong service). EMA's line is open again. The first version read EMA's
    positive postings alone: Done on money EMA no longer holds. Control: EMA took its posting back under check 2 and posted
    it again the next day (a correction of its own): the check's postings still net to $90.00, and the item is done."""
    store, lg = world
    denial(store)
    corrected(store)
    rows = postings()
    check = F.check_no(5) if how == "recouping_check" else "000" + F.check_no(2)
    back = [TS.pay(F.link_no(1), check, -90, svc=TS.SVC, posted=D(2026, 4, 27)),
            TS.adj(F.link_no(1), "CO-45", -60, svc=TS.SVC, posted=D(2026, 4, 27), contractual=True)]
    if how == "posted_again_under_the_same_check":
        back += [TS.pay(F.link_no(1), check, 90, svc=TS.SVC, posted=D(2026, 4, 28)),
                 TS.adj(F.link_no(1), "CO-45", 60, svc=TS.SVC, posted=D(2026, 4, 28), contractual=True)]
    TS.load(store, lg, tmp_path, rows[:-1] + back + rows[-1:])
    st = TS.state(store)
    if how == "posted_again_under_the_same_check":
        assert (st["work_state"], st["rule"]) == ("done", RULE), (st["rule"], st["state_basis"])
        assert any(r["source"] == "production" and "$90.00" in r["text"] and "in 3 postings" in r["text"] for r in st["evidence"]), st["evidence"]
    else:
        assert st["rule"] not in (RULE, SHORT) and st["work_state"] == "work_now", (how, st["rule"], st["state_basis"])


def test_the_drawers_reopen_of_this_rules_done_holds_through_the_next_runs(tmp_path, kind):
    """Review 4 through detection runs: the run's Done is a state, never a status, so the item stays To do. A person opens it,
    sees the corrected claim's payment is another visit's and presses Reopen: the page records a change from To do to To
    do (actions.apply_status with the status it showed). The first version read only a change from Paid, Let go or Lost
    as a reopen, so the next run closed it again on the very payment the person rejected. It stays on Work now, that
    payment named, run after run."""
    s = new_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        denial_835(s)
        corrected(s)
        TS.load(s, lg, tmp_path, postings())
        _run(s, "r1")
        (f,) = _denials(s)
        assert (f["work_state"], f["state_rule"], f["status"]) == ("done", RULE, "open"), (f["state_rule"], f["state_basis"])
        assert actions.apply_status(s.conn, f["finding_id"], "open", "Reopened", actor="Biller One", at="2026-04-25T15:00:00+00:00",
                                    seen="open")
        s.conn.commit()
        for run in ("r2", "r3"):
            _run(s, run)
            (f,) = _denials(s)
            assert (f["work_state"], f["state_rule"], f["status"]) == ("work_now", "person_reopened", "open"), (run, f["state_rule"],
                                                                                                                f["state_basis"])
            assert f["state_basis"].startswith("Reopened by Biller One on Apr 25, 2026 after RemitWatch closed it: Paid on the corrected "
                                               "claim"), f["state_basis"]
    finally:
        lg.close()
        s.close()


def _read_at(store, tk: str, at: str) -> None:
    """The remittance file that carried payment `tk`, read by RemitWatch at `at`."""
    sha = f"file-of-{tk}"
    store.conn.execute("INSERT OR REPLACE INTO files (sha256, source_path, source_name, kind, ingested_at, status) VALUES (?,?,?,?,?,?)",
                       (sha, f"in/{tk}.835", f"{tk}.835", "835", at, "ok"))
    store.conn.execute("UPDATE transactions SET file_sha256=? WHERE transaction_key=?", (sha, tk))
    store.conn.commit()


@pytest.mark.parametrize("read", ["before_the_to_do", "after_the_to_do"])
def test_a_to_do_rejects_only_a_corrected_claims_payment_on_file_when_it_was_set(world, tmp_path, read):
    """Review 4, both sides: a person set the item back to To do on Apr 16 at 10:00 AM Eastern. EMA had posted check 2 to the
    service on Apr 14. When the corrected claim's remittance was read before that (Apr 13), the payment was on file when
    the person decided: they rejected it, and the item stays on Work now. When RemitWatch read it only on Apr 17, it came
    after the person's change: new money, and the rule closes the item on it."""
    store, lg = world
    denial(store)
    tk = corrected(store, paid_on="2026-04-10")
    _read_at(store, tk, "2026-04-13T15:00:00+00:00" if read == "before_the_to_do" else "2026-04-17T15:00:00+00:00")
    TS.event(store, "F1", "manual", at="2026-04-16T14:00:00+00:00", frm="open", to="open", note="Reopened")
    TS.load(store, lg, tmp_path, postings(posted=D(2026, 4, 14)))
    st = TS.state(store)
    want = ("work_now", "person_reopened") if read == "before_the_to_do" else ("done", RULE)
    assert (st["work_state"], st["rule"]) == want, (read, st["work_state"], st["rule"], st["state_basis"])


@pytest.mark.parametrize("expected", [None, 0])
def test_an_item_with_no_rate_on_file_is_never_closed_by_this_rule(world, tmp_path, expected):
    """Review, medium: a denial with no rate on file (no yardstick for its code). The corrected claim paid $1.00 of the
    $150.00 charge (no allowed amount on the line) and EMA posted it. The first version called any payment of an item with
    no rate full: Done on $1.00. With nothing to measure the payment by, this rule decides nothing; the base's rules do."""
    store, lg = world
    denial(store, expected_cents=expected, shortfall_cents=expected)
    TS.remit(store, trace=F.check_no(2), paid_on=PAID_ON, claims=[{
        "pcn": F.claim_id(2), "status": "1", "pccn": "PCN-B", "received": "2026-04-02",
        "lines": [TS.ln("99213", 150, 1, [("CO", "45", 149)], allowed=None, mods=MOD25, lcn="1")]}])
    TS.load(store, lg, tmp_path, postings(paid=1, contractual=149))
    st = TS.state(store)
    assert st["rule"] not in (RULE, SHORT), (st["rule"], st["state_basis"])


@pytest.mark.parametrize("code,charge,paid", [("J3301", 400, 1), ("Q4186", 3000, 5)])
def test_a_run_never_closes_a_drug_or_skin_substitute_denial_on_a_token_payment(tmp_path, kind, code, charge, paid):
    """Review, medium, through a detection run: Blue Cross denied one unit of a drug (J3301) or a skin substitute (Q4186);
    the run sizes such a line with no rate (detect.line_expected: their units are doses). The corrected claim, another
    claim id, paid a token $1.00 or $5.00 (no allowed amount on the line), and EMA posted it. The first version closed the
    denial as paid in full on it."""
    s = new_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        TS.remit(s, trace=F.check_no(1), paid_on=DENIED_ON, claims=[{
            "pcn": F.claim_id(1), "status": "1", "pccn": "PCN-A", "received": "2026-03-05",
            "lines": [TS.ln(code, charge, 0, [("CO", "16", charge)], lcn="1", rmk=["N519"])]}])
        TS.remit(s, trace=F.check_no(2), paid_on=PAID_ON, claims=[{
            "pcn": F.claim_id(2), "status": "1", "pccn": "PCN-B", "received": "2026-04-02",
            "lines": [TS.ln(code, charge, paid, [("CO", "45", charge - paid)], allowed=None, mods=MOD25, lcn="1")]}])
        TS.load(s, lg, tmp_path, [TS.charge(F.link_no(1), cpt=code, amount=charge, svc=TS.SVC),
                                  TS.pay(F.link_no(1), F.check_no(1), 0, cpt=code, svc=TS.SVC, posted=D(2026, 3, 31)),
                                  TS.pay(F.link_no(1), "000" + F.check_no(2), paid, cpt=code, svc=TS.SVC, posted=POSTED),
                                  TS.adj(F.link_no(1), "CO-45", charge - paid, cpt=code, svc=TS.SVC, posted=POSTED, contractual=True),
                                  TS.later()])
        _run(s, "r1")
        (f,) = _denials(s)
        assert not (f["work_state"] == "done" and f["state_rule"] == RULE), (f["state_rule"], f["state_basis"])
    finally:
        lg.close()
        s.close()


def _version(store, other: int, fingerprint: str) -> str:
    """One version of check 2's remittance: the corrected claim (claim 2) and another patient's claim `other`."""
    tk = TS.remit(store, trace=F.check_no(2), paid_on=PAID_ON, claims=[
        {"pcn": F.claim_id(2), "status": "1", "pccn": "PCN-B", "received": "2026-04-02",
         "lines": [TS.ln("99213", 150, 90, [("CO", "45", 60)], allowed=90, mods=MOD25, lcn="1")]},
        {"pcn": F.claim_id(other), "status": "1", "pccn": f"PCN-{other}", "received": "2026-04-02",
         "patient_id": f"MEMBER-OTHER-{other}", "lines": [TS.ln("99212", 100, 50, [("CO", "45", 50)], allowed=50, lcn="1")]}])
    store.conn.execute("UPDATE claims SET patient_last='OTHERTEST', patient_first='ECHO' WHERE patient_control_number=?", (F.claim_id(other),))
    store.conn.execute("UPDATE transactions SET content_fingerprint=?, balanced=1, payment_amount_cents=14000 WHERE transaction_key=?",
                       (fingerprint, tk))
    store.conn.commit()
    return tk


def test_a_reversal_of_one_standing_copy_of_the_answer_brings_the_item_back(world, tmp_path):
    """Review, medium: check 2's remittance came twice, each version with a claim the other lacks, so both stand
    (Store.mark_superseded keeps both). Their two copies of the corrected claim's answer are one answer: done on it. Blue
    Cross then reversed that answer on check 3; the reversal pairs with one copy, and the first version let the other copy
    keep paying: still Done. A reversal of one copy reverses the answer: the item is back."""
    store, lg = world
    denial(store)
    _version(store, 5, "fpA")
    _version(store, 6, "fpB")
    assert store.mark_superseded() == 0
    TS.load(store, lg, tmp_path, postings())
    assert TS.state(store)["rule"] == RULE
    TS.remit(store, trace=F.check_no(3), paid_on="2026-04-28", claims=[{
        "pcn": F.claim_id(2), "status": "22", "pccn": "PCN-B", "received": "2026-04-02",
        "lines": [TS.ln("99213", -150, -90, [("CO", "45", -60)], allowed=-90, mods=MOD25, lcn="1")]}])
    st = TS.state(store)
    assert st["work_state"] == "work_now" and st["rule"] not in (RULE, SHORT), (st["rule"], st["state_basis"])
