"""
A Medicaid plan that comes second: what it still owes of the share another insurer's payment left (remitwatch.medicaid_second).

Until 1 Jan 2027 every such share was only counted, for a Medicaid plan pays up to its own price less the first payment, "normally
nothing". What each test holds:
- where the plan's price is known, from what it pays as the only insurer or from a share it paid in part, what is left of it is the amount;
  nothing left, no work, and it is counted;
- where it is not known, a plan that has paid next to none of the shares it answered is not asked; any other is, and the page says that less
  may come, ranked by the plan's own record, else by that of every Medicaid plan;
- a plan that refuses a clinician's claims over enrollment is not asked for theirs, nor is a managed plan whose state's own program does:
  that is the owner's enrollment question, and the site's own check names it so;
- a Medicaid member is never billed, and what a person billed stays theirs.

Every row is invented (tests/ema_fixtures.py, the builders of tests/test_detect_second_payer_more.py). Each test runs on the server's file
store, the compact in-memory store a serverless run works on, and that store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions, every_dollar, states, x12_837
from tests import ema_fixtures as F
from tests.test_deductible_with_a_second_insurer import TODAY, checked, ema_on_patient, item, on_patient, state as its_state
from tests.test_deductible_with_medicaid_second import HORIZONS, KYM, billed, every_text, medicaid_pays, of_the_plan, sends_to_the_patient, told
from tests.test_detect_second_payer_more import _env, w, S, SUP, ema_claim, ema_medicare, first_payer, late, medicare_crossed     # noqa: F401
from tests.test_ema_wiring import pay, remit

D = dt.date
INM = "INDIANA MEDICAID"
PASSPORT = "SAMPLE HEALTH PLAN MEDICAID OF KY"          # a managed plan of Kentucky by the name EMA gives it: the group of many plans
DOC, OTHER = "1999999984", "1888888882"                 # two invented clinicians
ENROLL = ([("CO", "B7", 150)], "N570")                  # not approved to be paid on this day; credentialing data missing
COUNTED = ("snb_medicaid_second", "snb_medicaid_pays_nothing", "snb_medicaid_not_enrolled")


# ------------------------------------------------------------------------------------------------------------ the world
def sent_by(w, npi, *claims, payer="BLUE CROSS TEST"):
    """Our own claims of these numbers, as the claim files hold them: who gave the service."""
    x12_837.ensure_schema(w.conn)
    for cid in claims:
        w.conn.execute("""INSERT OR REPLACE INTO claims_837 (claim_837_key, patient_control_number, rendering_npi, payer_name, payer_resp, frequency_code,
                          bht_created, service_date, total_charge_cents) VALUES (?, ?, ?, ?, 'P', '1', '2026-03-03', ?, 15000)""", (f"K{cid}", cid, npi, payer, S))
    w.conn.commit()


def plan_says(w, n, paid, why=None, remark=None, *, payer="KENTUCKY MEDICAID", on="2026-05-01", code="99213", status="2", svc=S, units=1):
    """A Medicaid plan's own 835 of claim `n`: `paid` dollars of it, or nothing, by `why`."""
    tk = remit(w.s, trace=F.check_no(5000 + n + sum(map(ord, payer))), paid_on=on, payer=payer, status=status,
               claims=[{"pcn": F.claim_id(n), "last": "INVENTED", "first": f"PERSON{n}",
                        "lines": [(svc, code, 150, paid, why or [("CO", "45", 150 - paid)], {"allowed_cents": round(paid * 100), "paid_units": units})]}])
    w.conn.execute("UPDATE claims SET claim_filing_indicator = 'MC' WHERE transaction_key = ?", (tk,))
    for code_ in (remark or "").split():
        lk = w.conn.execute("SELECT line_key, claim_key FROM lines WHERE transaction_key = ?", (tk,)).fetchone()
        w.conn.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code) VALUES (?, ?, ?, 'line', 'HE', ?)",
                       (tk, lk[1], lk[0], code_))
    w.conn.commit()


def shares(w, answers, *, payer="KENTUCKY MEDICAID", code="99214", start=600, left=30):
    """Shares of other patients that Blue Cross left beside its payment, and what the plan said of each: dollars paid, or a reason."""
    for i, got in enumerate(answers):
        n = start + i
        first_payer(w, n, lines=[(S, code, 150, 90, [("CO", "45", 60 - left), ("PR", "2", left)], {"allowed_cents": 9000 + left * 100})],
                    last="INVENTED", first=f"PERSON{n}")
        plan_says(w, n, *((got, None) if isinstance(got, (int, float)) else (0, got)), payer=payer, code=code)


def refusals(w, n, npi=DOC, *, payer="KENTUCKY MEDICAID", on="2026-05-01", start=700, why=ENROLL, paid=0):
    """`n` claims of other patients of clinician `npi` that the plan refused (or paid)."""
    claims = [F.claim_id(start + i) for i in range(n)]
    sent_by(w, npi, *claims, payer=payer)
    for i in range(n):
        plan_says(w, start + i, paid, *((None, None) if paid else why), payer=payer, on=on, status="1" if paid else "4", code="99215")


def a_share(w, *, second=KYM, paid=90, left=30, npi=None, today=TODAY, more=()):
    """Blue Cross paid `paid` of a $150 visit and left `left`; `second` is on file, and nothing from it. Runs, and gives the item."""
    first_payer(w, 8, lines=[(S, "99213", 150, paid, [("CO", "45", 150 - paid - left), ("PR", "2", left)], {"allowed_cents": (paid + left) * 100})])
    if npi:
        sent_by(w, npi, F.claim_id(8))
    w.load(ema_claim(8, second=second, paid=paid, co45=150 - paid - left) + [late(D(2026, 5, 18)), *more])
    w.run(today)
    return item(w)


def counted(w):
    """What the rule's counters hold of Medicaid's shares: {counter: (shares, cents)}."""
    c = w.wiring()
    return {k: (c[k], c[k + "_cents"]) for k in COUNTED if c.get(k)}


def evidence(f):
    return json.loads(f["evidence"])


# ================================================================================ what the first payment left of the plan's price
@pytest.mark.parametrize("price,left_of_it", [(110, 20), (200, 30), (91.5, 1.5)], ids=["less than the share", "more than the share", "a little"])
def test_what_the_payment_left_of_the_plans_own_price_is_asked_for(w, price, left_of_it):
    medicaid_pays(w, price)
    f = a_share(w)
    assert f and its_state(w) == ("work_now", "open", round(left_of_it * 100)), (w.snb(), counted(w))
    ev = evidence(f)
    assert (ev["second_payer"], ev["medicaid_less_paid"], ev["medicaid_price_cents"], ev["share_left_cents"]) == (
        "Medicaid KY", True, round(left_of_it * 100), 3000), ev
    assert "wholly_on_patient" not in ev and not counted(w), (ev, counted(w))
    said = told(w)
    words = f"up to its own price less what the first insurer paid, about ${left_of_it:,.2f} here"
    assert all(words in said[k] for k in ("title", "verdict", "action")), said
    assert "left $30.00" in said["title"] and "left $30.00" in said["verdict"], said
    assert "less what the first payer paid" in said["basis"], said["basis"]
    assert "never billed" in said["steps"] and not sends_to_the_patient(every_text(w)), sends_to_the_patient(every_text(w))


@pytest.mark.parametrize("price", [70, 90, 91])
def test_with_nothing_left_of_its_price_there_is_no_work(w, price):
    medicaid_pays(w, price)
    assert a_share(w) is None and counted(w) == {"snb_medicaid_pays_nothing": (1, 3000)}, (w.snb(), counted(w))
    lists, notes = checked(w)
    assert lists["listed"] == [] and lists["gap"] == [], (lists, notes)


@pytest.mark.parametrize("paid,left,amount", [(90, 30, 12), (80, 40, 22), (100, 20, 2), (102, 18, None)])
def test_a_share_it_paid_in_part_shows_its_price(w, paid, left, amount):
    """It paid $12 of another patient's $30 beside $90: its price is $102."""
    shares(w, [12], code="99213")
    f = a_share(w, paid=paid, left=left)
    if amount is None:
        assert f is None and counted(w) == {"snb_medicaid_pays_nothing": (1, left * 100)}, (w.snb(), counted(w))
        return
    assert f and f["shortfall_cents"] == amount * 100, (w.snb(), counted(w))
    assert "another patient's share of this service shows its price" in evidence(f)["medicaid_price_basis"], evidence(f)


def test_a_share_it_paid_whole_shows_no_price(w):
    """It paid all $30 that was left: its price is $120 or more, nobody can say how much."""
    shares(w, [30], code="99213")
    f = a_share(w, paid=60, left=60)
    assert f and f["shortfall_cents"] == 6000 and not evidence(f)["medicaid_price_cents"], (w.snb(), evidence(f))


@pytest.mark.parametrize("paid,listed", [(90, False), (95, False), (60, True)])
def test_where_it_found_nothing_left_it_finds_nothing_left_again(w, paid, listed):
    """It answered another patient's share beside $90 with its price and the first payment alone: nothing was left of it."""
    shares(w, [[("OA", "23", 90), ("CO", "45", 60)]], code="99213")
    f = a_share(w, paid=paid, left=30)
    assert bool(f) == listed, (w.snb(), counted(w))
    assert listed or counted(w) == {"snb_medicaid_pays_nothing": (1, 3000)}, counted(w)


def test_a_refusal_for_another_reason_says_nothing_of_its_price(w):
    shares(w, [[("CO", "16", 150)]], code="99213")
    assert a_share(w) is not None, counted(w)


def test_another_plans_answers_price_nothing(w):
    shares(w, [12], code="99213", payer="INDIANA MEDICAID")
    f = a_share(w)
    assert f and f["shortfall_cents"] == 3000 and not evidence(f)["medicaid_price_cents"], evidence(f)


def test_a_price_is_of_the_part_billed(w):
    """The reading alone (26) is no price for the whole service."""
    first_payer(w, 600, lines=[(S, "99213", 150, 40, [("CO", "45", 90), ("PR", "2", 20)], {"allowed_cents": 6000, "modifiers": '["26"]'})],
                last="INVENTED", first="PERSON600")
    plan_says(w, 600, 5)
    f = a_share(w)
    assert f and f["shortfall_cents"] == 3000, (w.snb(), counted(w))


# =================================================================================== no price on file: the plan's own record
NO = [("CO", "96", 150)]


@pytest.mark.parametrize("hits,n,listed", [(1, 8, False), (2, 8, True), (0, 7, True), (1, 7, True)],
                         ids=["1 of 8", "2 of 8", "none of 7: too few to say", "1 of 7: too few to say"])
def test_a_plan_that_pays_next_to_none_of_them_is_not_asked(w, hits, n, listed):
    shares(w, [5] * hits + [NO] * (n - hits))
    f = a_share(w)
    assert bool(f) == listed, (w.snb(), counted(w))
    if not listed:
        assert counted(w) == {"snb_medicaid_second": (1, 3000)}, counted(w)
        return
    assert f["shortfall_cents"] == 3000, f
    said = told(w)
    assert all("its price for this code is not on file, so less may come" in said[k] for k in ("title", "verdict", "action")), said
    odds = evidence(f).get("second_odds")
    assert (odds and (odds["level"], odds["paid_n"], odds["n"])) == (("payer", 2, 8) if n == 8 else None), odds
    assert n < 8 or "paid something on 2 of the 8 bills like this one" in said["steps"], said["steps"]


def test_a_plan_with_few_answers_is_ranked_by_every_medicaid_plans_record(w):
    shares(w, [5, 5] + [NO] * 6, payer="INDIANA MEDICAID")
    f = a_share(w)
    odds = evidence(f)["second_odds"]
    assert (odds["level"], odds["own_n"], odds["paid_n"], odds["n"], odds["rate"]) == ("medicaid", 0, 2, 8, 0.25), odds
    assert f["expected_value_cents"] == 750 and "Every Medicaid plan's record" in f["recovery_basis"] and "none of its own on file" in f["recovery_basis"], (
        f["expected_value_cents"], f["recovery_basis"])
    assert "2 of the 8" not in told(w)["steps"], "another plan's record says nothing of this one on its page"


def test_shares_another_kind_of_insurer_left_are_no_record_of_these(w):
    """What it does beside Medicare's payment says nothing of what it does beside a commercial plan's."""
    for i in range(8):
        first_payer(w, 600 + i, payer="MEDICARE TEST REGION", lines=[(S, "99214", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})],
                    last="INVENTED", first=f"PERSON{i}")
        plan_says(w, 600 + i, 0, NO, code="99214")
    f = a_share(w)
    assert f and not evidence(f).get("second_odds"), (w.snb(), counted(w))


# ============================================================================================== a clinician it takes no claim of
AWAY = {"snb_medicaid_not_enrolled": (1, 3000)}


def test_a_clinician_it_refuses_over_enrollment_has_no_claim_to_send(w):
    medicaid_pays(w, 110)
    refusals(w, 1)
    assert a_share(w, npi=DOC) is None and counted(w) == AWAY, (w.snb(), counted(w))


@pytest.mark.parametrize("npi", [OTHER, None], ids=["another clinician", "nobody named"])
def test_its_refusals_speak_of_that_clinician_alone(w, npi):
    refusals(w, 8)
    assert a_share(w, npi=npi) is not None, counted(w)


@pytest.mark.parametrize("why,remark,says", [
    ("208", None, True), ("185", None, True), ("B7", None, True), ("96", "N767", True), ("96", "N198", True), ("96", "N288", True), ("45", "N570", True),
    ("B7", "N288 N570", True),
    # the practice's own specialty code is missing (N255): about the claim, whatever stands beside it, but for a word of the clinician's own
    ("96", "N255", False), ("45", "N255 N570", False), ("B7", "N255 N570", False), ("109", "N255 N36", False), ("16", "N255 N288", False),
    ("96", "N198 N255", True), ("45", "N255 N767", True), ("208", "N255", True),
    ("96", None, False), ("16", "M76", False), ("PR 185", None, False)])
def test_only_a_refusal_over_enrollment_says_so(w, why, remark, says):
    group, reason = why.split() if " " in why else ("CO", why)
    refusals(w, 8, why=([(group, reason, 150)], remark))
    assert (a_share(w, npi=DOC) is None) == says, (w.snb(), counted(w))


def test_claims_refused_for_the_practices_code_hide_no_payment_to_the_clinician(w):
    """1 Jan 2027, seen on a past day: a program paid a clinician's claims and refused those Medicare had forwarded without the practice's own
    specialty code. One in eight of its newest answers was a payment, the clinician was read as not enrolled, and a share it paid later was on no list."""
    refusals(w, 1, on="2026-03-10", start=760, paid=60)
    refusals(w, 12, on="2026-04-20", why=([("CO", "45", 150)], "N255 N570"))
    assert a_share(w, npi=DOC) is not None and not counted(w), counted(w)


def test_a_claim_without_the_practices_code_is_no_sign_it_takes_the_clinician(w):
    """Such a refusal stands under the plan's own price reason (CO-45), and priced nothing: it clears no clinician the program refuses."""
    refusals(w, 8, on="2026-03-10")
    refusals(w, 8, on="2026-04-20", start=760, why=([("CO", "45", 150)], "N255 N570"))
    assert a_share(w, npi=DOC) is None and counted(w) == AWAY, (w.snb(), counted(w))


@pytest.mark.parametrize("paid_since,taken", [(1, False), (2, True)], ids=["1 of its newest 8", "2 of its newest 8"])
def test_a_clinician_enrolled_since_is_taken_again(w, paid_since, taken):
    refusals(w, 20, on="2026-03-10")
    refusals(w, paid_since, on="2026-04-20", start=760, paid=60)
    assert bool(a_share(w, npi=DOC)) == taken, (w.snb(), counted(w))


def test_an_enrollment_that_ended_is_seen_by_its_newest_answers(w):
    refusals(w, 20, on="2026-02-10", start=760, paid=60)
    refusals(w, 8, on="2026-04-20")
    assert a_share(w, npi=DOC) is None and counted(w) == AWAY, (w.snb(), counted(w))


def test_refusals_of_more_than_a_year_before_say_nothing_of_today(w):
    refusals(w, 8, on="2025-03-10")
    refusals(w, 1, OTHER, on="2026-04-20", start=760, paid=60)
    assert a_share(w, npi=DOC) is not None, counted(w)


def test_a_price_answer_shows_the_clinician_is_enrolled(w):
    """It paid nothing, by its price and the first payment alone: it took the claim."""
    refusals(w, 6, on="2026-04-10")
    refusals(w, 3, on="2026-04-20", start=760, why=([("OA", "23", 90), ("CO", "45", 60)], None))
    assert a_share(w, npi=DOC) is not None, counted(w)


@pytest.mark.parametrize("second,away", [(PASSPORT, True), ("SAMPLE HEALTH PLAN MEDICAID OF INDIANA", False), ("SAMPLE HEALTH PLAN MEDICAID", False)],
                         ids=["a plan of that state", "another state's", "no state named"])
def test_the_states_own_program_speaks_for_its_managed_plans(w, second, away):
    refusals(w, 8)
    assert (a_share(w, second=second, npi=DOC) is None) == away, (w.snb(), counted(w))
    assert not away or counted(w) == AWAY, counted(w)


def test_a_managed_plan_that_paid_the_clinician_is_asked_whatever_the_state_says(w):
    refusals(w, 8)
    refusals(w, 1, payer="HUMANA HEALTHY HORIZONS IN KENTUCKY", start=760, paid=60)
    assert a_share(w, second=HORIZONS, npi=DOC) is not None, counted(w)


def test_a_service_put_wholly_on_the_patient_is_not_sent_either(w):
    refusals(w, 8)
    on_patient(w)
    sent_by(w, DOC, F.claim_id(8))
    w.load(ema_on_patient(second=KYM) + [late(D(2026, 5, 18))])
    w.run(TODAY)
    assert item(w) is None and counted(w) == {"snb_medicaid_not_enrolled": (1, 12000)}, (w.snb(), counted(w))
    told = w.audit(TODAY)                       # the weekly check calls it no miss either: it is the owner's enrollment question
    assert [x for x in told["gap"] if x[0].endswith("99213")] == [], told


def test_an_item_listed_before_leaves_by_the_named_rule(w):
    f = a_share(w, npi=DOC)
    assert f, counted(w)
    refusals(w, 8, on="2026-05-10")
    w.run("2026-05-28")
    assert item(w) is None and counted(w) == AWAY, (w.snb(), counted(w))
    gone = w.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (f["finding_id"],)).fetchall()
    assert [tuple(r) for r in gone] == [("detect:snb_medicaid_not_enrolled",)], gone


def test_what_a_person_billed_stays_theirs(w):
    f = billed(w, price=70)
    sent_by(w, DOC, F.claim_id(8))
    refusals(w, 8, on="2026-05-10")
    w.run("2026-05-28")
    got = item(w)
    assert got and (got["finding_id"], got["status"]) == (f["finding_id"], "appealed"), (w.snb(), counted(w))


def marked_billed(w, f, on="2026-05-20"):
    assert actions.apply_status(w.conn, f["finding_id"], "appealed", "Billed: Medicaid", None, "Biller One", at=f"{on}T15:00:00+00:00")
    w.conn.commit()


@pytest.mark.parametrize("where", ["remittance", "EMA"])
def test_billed_and_paid_what_was_left_of_its_price_is_done(w, where):
    medicaid_pays(w, 110)
    f = a_share(w)
    marked_billed(w, f)
    w.run("2026-05-22")
    assert (item(w)["work_state"], evidence(item(w))["medicaid_less_paid"]) == ("waiting", True), item(w)
    assert "less what the first insurer paid, about $20.00 here" in told(w, "2026-05-22")["steps"], told(w, "2026-05-22")
    if where == "EMA":
        w.load([pay(F.link_no(8), F.check_no(208), 20, payer=KYM, posted=D(2026, 6, 10), patient=2, secondary=KYM), late(D(2026, 6, 11))])
    else:
        plan_says(w, 8, 20, on="2026-06-10")
    w.run("2026-06-12")
    got = item(w)
    assert (got["finding_id"], got["status"], got["work_state"]) == (f["finding_id"], "resolved", "done"), got
    assert where != "EMA" or "$20.00, against the $20.00 billed to it" in got["state_basis"], got["state_basis"]


def test_paid_before_anyone_billed_it_leaves_no_item(w):
    medicaid_pays(w, 110)
    f = a_share(w)
    w.load([pay(F.link_no(8), F.check_no(208), 20, payer=KYM, posted=D(2026, 6, 10), patient=2, secondary=KYM), late(D(2026, 6, 11))])
    w.run("2026-06-12")
    assert w.items("finding_id = ?", f["finding_id"]) == [] and w.wiring().get("snb_other_paid_ema") == 1, (w.snb(), w.wiring())


def test_a_payment_ema_shows_between_two_runs_is_held_against_what_was_left_of_its_price():
    f = of_the_plan(price=2000, shortfall_cents=2000, payment_date="2026-04-15")
    f["evidence"] = json.dumps({**json.loads(f["evidence"]), "medicaid_less_paid": True})
    posted = {"cents": 2000, "posted": "2026-06-10", "payer": HORIZONS, "group": "Humana Medicaid", "check_tail": "0208"}
    got = states._second_payer_paid({"item": f, "ema": {"pays": [posted]}})
    assert got and "against the $20.00 left of its own price" in got["text"], got


def test_billed_and_refused_it_is_still_medicaids_and_never_the_patients(w):
    medicaid_pays(w, 110)
    f = a_share(w)
    marked_billed(w, f)
    w.run("2026-05-22")
    plan_says(w, 8, 0, [("CO", "16", 150)], "M76", on="2026-06-10")
    w.run("2026-06-12")
    got = item(w)
    assert (got["finding_id"], got["work_state"], got["shortfall_cents"]) == (f["finding_id"], "work_now", 2000), got
    assert "paid and left $30.00 (coinsurance); billed to Medicaid KY, which answered without paying: $20.00 left" in got["title"], got["title"]
    text = every_text(w, "2026-06-12")
    assert not sends_to_the_patient(text), sends_to_the_patient(text)


# ============================================================================================================ the site's own check
def held_as(w, today=TODAY):
    a = every_dollar.account(w.conn, today)
    return {(part, why): cents for (part, why), (_n, cents) in _rows(a["proved"]).items() if why in ("not_enrolled", "medicaid_rate")}, [
        (g["part"] if isinstance(g, dict) else g.part) for g in a["gap_lines"]]


def _rows(t):
    """A tally's {key: (lines, cents)}, whatever it is made of."""
    got = {}
    for k, v in (t.items() if hasattr(t, "items") else t):
        got[k] = (v[0], v[1]) if isinstance(v, (list, tuple)) else (v["n"], v["cents"])
    return got


@pytest.mark.parametrize("refused", [False, True], ids=["nobody asked it", "it refused the share"])
def test_the_sites_own_check_names_the_enrollment_question(w, refused):
    refusals(w, 8)
    if refused:
        plan_says(w, 8, 0, *ENROLL, on="2026-04-20", status="4")
    a_share(w, npi=DOC)
    proved, gap = held_as(w)
    assert proved == {("share_refused" if refused else "share_unasked", "not_enrolled"): 3000}, (proved, gap)
    assert not any(p.startswith("share") for p in gap), gap


# ======================================================== the plan the first insurer sent the claim on to, where EMA lists another insurer
def sent_on(w, *, remark="N782", carrier="KENTUCKY MEDICAID", second=SUP, today=TODAY):
    """Medicare paid $72 of a $150 visit, left $18, said `remark` of the patient and sent the claim on to `carrier`; EMA lists `second`, and
    nothing came from either. Runs, and gives the item."""
    tk = medicare_crossed(w, 8, carrier=carrier)
    if remark:
        ck = w.conn.execute("SELECT claim_key FROM claims WHERE transaction_key = ?", (tk,)).fetchone()[0]
        w.conn.execute("INSERT INTO remarks (transaction_key, claim_key, level, qualifier, code) VALUES (?, ?, 'claim', 'MOA', ?)", (tk, ck, remark))
    sent_by(w, DOC, F.claim_id(8), payer="MEDICARE TEST")
    w.load(ema_medicare(8, second=second) + [late(D(2026, 5, 18))])
    w.run(today)
    return item(w)


def no_gap(w, today=TODAY):
    """Neither of the site's own checks names the share as money that is on no list; gives what the every-dollar pass has proven of it."""
    assert w.audit(today)["gap"] == []
    proved, gap = held_as(w, today)
    assert not any(p.startswith("share") for p in gap), gap
    return proved


@pytest.mark.parametrize("remark", ["N781", "N782", "N783"])
def test_a_qualified_patients_share_is_nobodys_where_the_plan_it_went_to_refuses_the_clinician(w, remark):
    """A Qualified Medicare Beneficiary's share is Medicaid's alone to pay, whatever insurer EMA lists beside Medicare."""
    refusals(w, 8)
    assert sent_on(w, remark=remark) is None
    assert counted(w) == {"snb_medicaid_not_enrolled": (1, 1800)}, w.snb()
    assert no_gap(w) == {("share_unasked", "not_enrolled"): 1800}


def test_such_an_item_listed_before_leaves_by_the_named_rule(w):
    f = sent_on(w)
    assert f and evidence(f)["second_differs"] and "KENTUCKY MEDICAID" in f["title"], f
    refusals(w, 8, on="2026-05-10")
    w.run("2026-05-28")
    assert item(w) is None and counted(w) == {"snb_medicaid_not_enrolled": (1, 1800)}, (w.snb(), counted(w))
    gone = w.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ?", (f["finding_id"],)).fetchall()
    assert [tuple(r) for r in gone] == [("detect:snb_medicaid_not_enrolled",)], gone


def test_such_a_share_a_person_billed_stays_theirs(w):
    f = sent_on(w)
    marked_billed(w, f)
    refusals(w, 8, on="2026-05-10")
    w.run("2026-05-28")
    got = item(w)
    assert got and (got["finding_id"], got["status"]) == (f["finding_id"], "appealed"), (w.snb(), counted(w))


@pytest.mark.parametrize("day", ["2026-04-20", TODAY], ids=["before the usual 45 days", "after them"])
def test_any_other_patients_share_is_asked_of_the_insurer_ema_lists(w, day):
    """The plan Medicare sent the claim on to takes none of this clinician's: the other insurer never had it, so there is no answer to wait for."""
    refusals(w, 8, on="2026-04-10")
    f = sent_on(w, remark=None, today=day)
    e = evidence(f)
    assert (e["second_name"], bool(e["crossover"]), e.get("second_differs"), e.get("forwarded_to"), f["shortfall_cents"]) == (SUP, False, None, None, 1800), e
    told = every_text(w, day)
    said, rows = told.split('{"story": {"rows": ', 1)
    rows, end = json.JSONDecoder().raw_decode(rows)
    said += told.split('{"story": {"rows": ', 1)[1][end:]
    assert SUP in said and "KENTUCKY" not in said.upper(), said           # (only the remittance's own row still says where it went)


@pytest.mark.parametrize("remark", ["N782", None], ids=["a Qualified Medicare Beneficiary", "any other patient"])
def test_a_plan_that_takes_the_clinicians_claims_is_asked_first(w, remark):
    refusals(w, 8, npi=OTHER)
    e = evidence(sent_on(w, remark=remark))
    assert e["second_differs"] and e["forwarded_to"] == "KENTUCKY MEDICAID" and e["crossover"], e


def test_an_insurer_other_than_medicaid_it_was_sent_to_is_asked_as_before(w):
    refusals(w, 8)
    e = evidence(sent_on(w, carrier="SAMPLE LIFE INSURANCE"))
    assert e["second_differs"] and e["forwarded_to"] == "SAMPLE LIFE INSURANCE", e


# ================================================================================================================ whose plan it is
@pytest.mark.parametrize("name,group", [("HUMANA HEALTHY HORIZONS MEDICAID TEST", "Humana Medicaid"), (HORIZONS, "Humana Medicaid"),
                                        ("UNITEDHEALTHCARE COMMUNITY PLAN MEDICAID TEST", "UnitedHealthcare Medicaid"), (KYM, "Medicaid KY"), (INM, "Medicaid IN"),
                                        (PASSPORT, "Medicaid (other)"), ("STATE MEDICAID PLAN", "Medicaid (other)"), ("MEDICAID", "Medicaid (other)")])
def test_a_companys_medicaid_plan_is_named_by_its_company(w, name, group):
    from remitwatch import ema_reports as er
    assert er.medicaid_payer(w.conn, name) and er.medicaid_group(w.conn, name) == group
