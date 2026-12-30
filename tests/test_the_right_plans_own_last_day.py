"""
A claim that has to go to another plan is dated by that plan's own last day, on the page and in the list.

The hand check of 29 Dec 2026: Medicare had refused a visit because its coverage had not started, EMA listed a federal employees' plan as the
first payer, and no claim had gone to it. That plan takes a claim until December 31 of the year after the service: two days away. The page said
only "the right plan's own filing limit counts" and gave no day, and the list said "Window closed", the day Medicare's own appeal had ended.

The same day, another: Railroad Medicare had refused two visits of one patient and named the right plan, by its legal name and its contract
number. The page dated them by Original Medicare's year ("282 days") and the list by Railroad's own appeal ("55 days"), though many plans take a
first claim for only 90 days: seven days were left.

- The filing table holds that first plan's December 31 (codes.FILING_RULES), not confirmed for a provider in its network.
- The page names the day of the plan the claim goes to wherever the table has a rule of that plan's own.
- For any other plan it gives the next of the limits plans commonly set: 90 days from the visit, the day to be safe; then "send it now", by 180
  days, by a year. Original Medicare's year is told only where Original Medicare may be the plan.
- While nobody knows the plan, the refusing payer's own window still counts where it is sooner, and still ends the search.
- A plan the remittance names by its Medicare Advantage contract is told with that number, and the company behind it where a source gives it.
- A claim whose plan is known never closes with the refusing payer's window. Three claims, worth about $500, stood closed that way: the practice
  had taken the charge off the refused claim and put it under the right plan in EMA, and no claim to that plan was ever created.
- The list, the export and Ask are dated by the same day as the page, never by the appeal of the payer that said the claim is not its own.

Invented patients, claims, checks and amounts only, on the server's store and on the dashboard's copy.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import api, codes, states
from remitwatch.detect import Detector
from tests import ema_fixtures as F
from tests.test_706_worked_rules import other_row
from tests.test_guard_a import send_837
from tests.test_merge_last_day import _due
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import P, charge, later, load, pay
from tests.test_step_by_answer import ANT, HOSTS, MED, RAILROAD, dd, refused, told, words
from tests.test_story import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)

MHBP = ("MHBP", "Mhbp", "other")                                    # (the name EMA writes, and the group RemitWatch keeps it under)
UNKNOWN = ("HOLLOWAY MUTUAL", "Holloway Mutual", "other")           # (a plan the filing table holds no rule for)
ADVANTAGE = ("HUMANA TEST MEDICARE ADVANTAGE", "Humana Medicare Advantage", "medicare_advantage")
SOON, OWN_LAST = dd(60), "2027-12-31"                               # (the invented visit is of Mar 2, 2026)


def _other_plan(store, ledger, tmp_path, plan: tuple, *, payer: dict = MED, carc: str = "26", sent: str | None = None) -> None:  # noqa: F811
    """`payer` refused the visit for want of coverage that day while EMA lists `plan` as the claim's first payer. sent: the name on the claim
    file that went out before that answer."""
    refused(store, "99203", carc, payer=payer, signal="DENIED_COVERAGE_DATES", group="PR", evidence={"carc_group": "PR"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99203", amount=210, payer=P["medicare"]), later()])
    store.conn.execute("UPDATE ema_lines SET primary_payer=?, payer_group=?, payer_kind=? WHERE link=?", (*plan, F.link_no(1)))
    if sent:
        send_837(store, day=dd(2), payer=sent, payer_id="PAYER1", code="99203")
    store.conn.commit()


def _row(store, today: str) -> dict:  # noqa: F811
    """The item's row as the run's own state step keeps it for the list."""
    row = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    Detector(store, run_id="r1", today=today)._set_states([row])
    return row


@pytest.mark.parametrize("service,last", [("2025-09-02", "2026-12-31"), ("2025-01-01", "2026-12-31"), ("2025-12-31", "2026-12-31"),
                                          ("2026-01-01", "2027-12-31"), ("2028-02-29", "2029-12-31")])
def test_the_filing_table_knows_the_plans_december_31(service, last):
    """The year after the year of the service, whatever its day: January 1, December 31 and February 29 with the rest."""
    for name in ("MHBP", "Mhbp", "Mail Handlers"):
        rule = codes.filing_rule(name, "other")
        assert codes.window_end(service, rule) == last, (name, rule["label"])
        assert not rule["verified"] and rule["earliest"] == 90 and "can be 90 days" in rule["label"], rule      # (its agreement is not on file)
    assert codes.window_end(None, rule) is None and codes.window_end("not a date", rule) is None


def test_only_a_rule_of_the_plans_own_gives_a_day():
    """codes.own_filing_rule: a rule of that very payer. The common limit of its kind is a guess, and gives no day."""
    for name, kind, known in (("Mhbp", "other", True), ("Geha", "other", True), ("Humana Medicare Advantage", "medicare_advantage", True),
                              ("Medicare KY (CGS J15)", "medicare", True), ("Holloway Mutual", "other", False), ("Humana", "commercial", False),
                              ("Mhbp Of Another Kind", "other", True), ("Not Mhbp", "other", False), ("", "other", False), (None, None, False)):
        assert bool(codes.own_filing_rule(name, kind)) is known, (name, kind)


@pytest.mark.parametrize("host", HOSTS)
def test_the_page_and_the_list_give_the_day_of_the_plan_the_claim_goes_to(store, ledger, tmp_path, host):  # noqa: F811
    _other_plan(store, ledger, tmp_path, MHBP)
    out = told(store, ledger, tmp_path, host, SOON)
    st, nx, said = out["state"], out["next_step"], words(out)
    assert (st["rule"], nx["route"]) == ("rebill_covering_payer", "cob"), (st["rule"], nx["route"])
    assert nx["action"].startswith("Send Mhbp one new claim for the whole visit of Mar 2, 2026, to reach it by Dec 31, 2027: Medicare KY"), nx["action"]
    assert nx["deadline"] == OWN_LAST and nx["basis"].startswith("MHBP (Federal Employees Health Benefits)"), (nx["deadline"], nx["basis"])
    step = next(s for s in nx["steps"] if "own filing limit" in s)
    assert step.startswith("Mhbp's own filing limit counts: it takes a first claim for this visit until Dec 31, 2027 (") and "can be 90 days" in step, step
    assert "Past it, ask for an exception and send this refusal as proof the claim went out in time to Medicare KY (CGS J15)." in step, step
    assert "Original Medicare" not in said and "many plans give only 90 days" not in said, said
    assert "inside its filing limit (Dec 31, 2027)" in st["state_basis"], st["state_basis"]


@pytest.mark.parametrize("today", [SOON, dd(200), "2027-12-30", OWN_LAST])
def test_the_row_is_dated_by_that_plan_and_never_says_closed(store, ledger, tmp_path, today):  # noqa: F811
    """While Medicare's own appeal is open, once it has closed, and on the plan's last days: the row's day is the plan's, and every count above it
    reads the same one (states.last_day)."""
    _other_plan(store, ledger, tmp_path, MHBP)
    row = _row(store, today)
    assert (row["work_state"], row["state_rule"]) == ("work_now", "rebill_covering_payer"), (row["state_rule"], row["state_basis"])
    assert (row["appeal_deadline"], row["legal_deadline"], row["closes_on"]) == (OWN_LAST, None, OWN_LAST), row["appeal_deadline"]
    assert row["deadline_basis"].startswith("MHBP (Federal Employees Health Benefits)") and "not confirmed" in row["deadline_basis"], row["deadline_basis"]
    assert states.last_day(row["appeal_deadline"], row["legal_deadline"], today, row["closes_on"]) == OWN_LAST == api.file_by_day(row, today)
    cell = _due([row], tmp_path, today)[0]
    assert cell["l1"].endswith("by Dec 31" if today >= "2027" else "by Dec 31, 2027") and not cell.get("closed"), cell
    assert "closed" not in (cell["l1"] + cell["l2"]).lower() and "an estimated rule" in cell["title"], cell


@pytest.mark.parametrize("host", HOSTS)
def test_once_that_day_has_passed_nothing_says_it_is_still_open(store, ledger, tmp_path, host):  # noqa: F811
    """Its rule is not confirmed for a provider in its network, so the item stays (a guess never makes a claim a loss): the page says the day has
    passed and what is left to do, and names no day to act by."""
    _other_plan(store, ledger, tmp_path, MHBP)
    out = told(store, ledger, tmp_path, host, "2028-01-10")
    nx, said = out["next_step"], words(out)
    assert out["state"]["rule"] == "rebill_covering_payer" and not nx["deadline"], (out["state"]["rule"], nx["deadline"])
    assert "to reach it by" not in nx["action"] and "it took a first claim for this visit until Dec 31, 2027" in said, said
    assert "ask for an exception and send this refusal as proof" in said, said


HALF, YEAR = dd(180), "2027-03-02"
SAFE = "many plans give only 90 days, so send it by May 31, 2026 to be safe. Others give 180 days, and some give a year, until Mar 2, 2027. Past that, "
NOW = ("many plans give only 90 days, which ended on May 31, 2026, so send it now. Others give 180 days, until Aug 29, 2026, and some give a year, "
       "until Mar 2, 2027. Past that, ")
LATE = ("the 90 days many plans give and the 180 days others give have passed (May 31, 2026 and Aug 29, 2026), so send it now. Some give a year, until "
        "Mar 2, 2027. Past that, ")


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("today,by,says", [(dd(60), dd(90), SAFE), (dd(90), dd(90), SAFE), (dd(91), HALF, NOW), (HALF, HALF, NOW), (dd(181), YEAR, LATE), (YEAR, YEAR, LATE)],
                         ids=["ahead", "the 90th day", "the day after", "the 180th day", "past it too", "the year's last day"])
def test_a_plan_the_table_does_not_know_goes_by_the_next_usual_limit(store, ledger, tmp_path, host, today, by, says):  # noqa: F811
    """Its own limit is not on file, and the page says so. The claim goes out within 90 days of the visit, the shortest limit plans commonly set;
    past that, now, by the next one. Medicare said its coverage had not started: its year is no day of this claim."""
    _other_plan(store, ledger, tmp_path, UNKNOWN)
    out, row = told(store, ledger, tmp_path, host, today), _row(store, today)
    nx, said = out["next_step"], words(out)
    step = next(s for s in nx["steps"] if "own filing limit" in s)
    assert "Send Holloway Mutual one new claim for the whole visit of Mar 2, 2026, " + ("to reach it by May 31, 2026: " if by == dd(90) else "now: ") in nx["action"], nx["action"]
    assert step.startswith("The right plan's own filing limit counts, from the day of service: " + says), step
    assert "Original Medicare" not in said and "inside its filing limit;" in out["state"]["state_basis"], (said, out["state"]["state_basis"])
    assert (nx["deadline"], row["appeal_deadline"], row["closes_on"]) == (by, by, by), (nx["deadline"], row["appeal_deadline"], row["closes_on"])
    assert "not confirmed" in nx["basis"] and "an estimated rule" in _due([row], tmp_path, today)[0]["title"], nx["basis"]


@pytest.mark.parametrize("host", HOSTS)
def test_past_a_year_no_day_is_left_and_the_page_asks_for_an_exception(store, ledger, tmp_path, host):  # noqa: F811
    _other_plan(store, ledger, tmp_path, UNKNOWN)
    out = told(store, ledger, tmp_path, host, "2027-03-03")
    assert ("The right plan's own filing limit counts, from the day of service: the year some plans give, the longest one, ended on Mar 2, 2027. Send it "
            "now, ask for an exception and send this refusal as proof the claim went out in time to ") in words(out), words(out)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("today,page,row_day", [
    (dd(60), dd(90), dd(90)), (dd(90), dd(90), dd(90)), (dd(91), dd(180), dd(180)), (dd(180), dd(180), dd(180)),
    (dd(181), dd(200), dd(200)), (dd(200), dd(200), dd(200)),       # (the refusing plan's own 180 days from its answer: sooner than the year)
    (dd(201), "2027-03-02", "2027-03-02"), ("2027-03-02", "2027-03-02", "2027-03-02"), ("2027-03-04", None, dd(200))],
    ids=["within 90 days", "the 90th day", "past it", "the 180th day", "past it too", "the refusing plan's last day", "past every one but the year",
         "the year's last day", "the year has passed"])
def test_a_plan_to_be_found_is_dated_by_the_next_day_that_counts_with_any_plan(store, ledger, tmp_path, host, today, page, row_day):  # noqa: F811
    """The refused claim had gone to the only plan EMA holds, so the right one has to be found: by the day that is safe with any plan, then by the
    next usual limit, or the refusing plan's own window where that is sooner (it can still be asked to process the claim), last by the day
    Original Medicare would still take it. The list said "Window closed" (six rows). Past that year the row keeps the refusing plan's days."""
    _other_plan(store, ledger, tmp_path, ("HUMANA TEST", "Humana", "medicare_advantage"), payer=ANT, carc="27", sent="HUMANA TEST")
    out, row = told(store, ledger, tmp_path, host, today), _row(store, today)
    nx = out["next_step"]
    assert "Find the plan that covered the patient on Mar 2, 2026 and bill it" in nx["action"], nx["action"]
    assert nx["deadline"] == page and row["appeal_deadline"] == row_day, (nx["deadline"], row["appeal_deadline"])
    cell, step = _due([row], tmp_path, today)[0], next(s for s in nx["steps"] if "own filing limit" in s)
    assert not page or not cell.get("closed") and "late" not in cell["l2"], cell
    assert ("Original Medicare takes a claim until Mar 2, 2027, one year from the service" if today <= "2027-03-02" else
            "the year Original Medicare gives, the longest one, ended on Mar 2, 2027. Send it now, ask for an exception") in step, step


@pytest.mark.parametrize("host", HOSTS)
def test_a_claim_medicare_calls_another_plans_is_dated_by_the_plan_named(store, ledger, tmp_path, host):  # noqa: F811
    """Medicare's OA-109 where EMA lists a Medicare Advantage plan the table knows: that plan's own year, by its own rule."""
    refused(store, "99203", "109", payer=MED, signal="DENIED_NONCOVERED", group="OA", actionable="review", evidence={"carc_group": "OA"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99203", amount=210, payer=P["medicare"]), later()])
    store.conn.execute("UPDATE ema_lines SET primary_payer='KY MEDICARE TEST', secondary_payer=? WHERE link=?", (ADVANTAGE[0], F.link_no(1)))
    store.conn.commit()
    out = told(store, ledger, tmp_path, host, SOON)
    nx, said = out["next_step"], words(out)
    assert nx["action"].startswith("Send the claim to Humana Medicare Advantage: "), nx["action"]
    assert nx["deadline"] == "2027-03-02" and nx["basis"].startswith("Humana Medicare Advantage: 1 year from the date of service"), (nx["deadline"], nx["basis"])
    assert "Humana Medicare Advantage's own filing limit counts: it takes a first claim for this visit until Mar 2, 2027" in said, said
    assert "Original Medicare takes a claim until" not in said, said


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("second", [None, "TESTCARE HEALTH"], ids=["the only other plan", "one of two"])
def test_an_insurers_refusal_names_the_only_other_plans_day(store, ledger, tmp_path, host, second):  # noqa: F811
    """A commercial insurer said the coverage had ended, no claim went to the other plan EMA holds: its own limit is told beside "check whether
    it was active". With two other plans nobody knows which one it is, so no plan's own day is told."""
    _other_plan(store, ledger, tmp_path, MHBP, payer=ANT, carc="27")
    if second:
        store.conn.execute("UPDATE ema_lines SET secondary_payer=? WHERE link=?", (second, F.link_no(1)))
        store.conn.commit()
    out, row = told(store, ledger, tmp_path, host, SOON), _row(store, SOON)
    nx, said = out["next_step"], words(out)
    assert nx["action"].startswith("Find the plan that covered the patient on Mar 2, 2026 and bill it"), nx["action"]
    assert (nx["deadline"], "Mhbp's own filing limit counts" in said) == ((OWN_LAST, True) if not second else (dd(90), False)), nx["deadline"]
    assert row["appeal_deadline"] == (OWN_LAST if not second else dd(90)), row["appeal_deadline"]


def _named(store, ledger, tmp_path, name: str, number: str | None, *, payer: dict = RAILROAD, carc: str = "109") -> None:  # noqa: F811
    """`payer` refused the visit as another plan's, and its remittance gives the right one: its name and its number."""
    refused(store, "99203", carc, "N418", payer=payer, signal="DENIED_NONCOVERED", group="CO", actionable="review", evidence={"carc_group": "CO"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99203", amount=210, payer=P["medicare"]), later()])
    store.conn.execute("UPDATE ema_lines SET primary_payer=?, secondary_payer=NULL WHERE link=?", (payer["payer_name"], F.link_no(1)))
    store.conn.execute("UPDATE claims SET corrected_payer_name=?, corrected_payer_id=?", (name, number))
    store.conn.commit()


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("number,says", [
    ("H5253", " (Medicare Advantage contract H5253: UnitedHealthcare Medicare Advantage's)"),
    ("h5253 ", " (Medicare Advantage contract H5253: UnitedHealthcare Medicare Advantage's)"),
    ("H0000", " (Medicare Advantage contract H0000: the eligibility check names the company that runs it)"),
    ("S0106", ""), ("H52530", ""), ("00000", ""), ("", ""), (None, "")])
def test_a_plan_named_by_its_contract_is_told_with_it(store, ledger, tmp_path, host, number, says):  # noqa: F811
    """Only a Medicare Advantage contract (a letter H, R or E and four digits): a drug plan's number (S), a filler (all zeros) or a longer number says
    nothing. The company is named only where a source confirms it (codes.MA_CONTRACTS)."""
    _named(store, ledger, tmp_path, "OLDNAME TEST PLAN", number)
    out = told(store, ledger, tmp_path, host, dd(83))
    nx = out["next_step"]
    step = next(s for s in nx["steps"] if s.startswith("The remittance names "))
    assert step.startswith(f"The remittance names OLDNAME TEST PLAN{says} for this patient. Check that it was active on Mar 2, 2026"), step
    assert "Send the claim to OLDNAME TEST PLAN: Railroad Medicare covers only railroad retirees" in nx["action"], nx["action"]
    assert nx["deadline"] == dd(90) == _row(store, dd(83))["appeal_deadline"], nx["deadline"]


@pytest.mark.parametrize("host", HOSTS)
def test_past_the_safe_day_a_named_plan_gets_the_claim_now(store, ledger, tmp_path, host):  # noqa: F811
    """Its page said "By Mar 2, 2027", the year of Original Medicare, to which nobody will send it. The next usual limit, and now."""
    _named(store, ledger, tmp_path, "OLDNAME TEST PLAN", "H0000")
    out, row = told(store, ledger, tmp_path, host, dd(119)), _row(store, dd(119))
    nx, said = out["next_step"], words(out)
    assert nx["action"].startswith("Send the claim to OLDNAME TEST PLAN now: ") and NOW in said and "Original Medicare" not in said, (nx["action"], said)
    assert nx["deadline"] == row["appeal_deadline"] == HALF, (nx["deadline"], row["appeal_deadline"])


@pytest.mark.parametrize("carc,maybe", [("24", False), ("109", True)], ids=["a managed care plan had the patient", "another payer's claim"])
def test_medicares_year_is_told_only_where_medicare_may_be_the_plan(store, ledger, tmp_path, carc, maybe):  # noqa: F811
    """A contractor's OA-109 may mean another state's contractor. CO-24 means a Medicare Advantage plan, never Original Medicare."""
    refused(store, "99203", carc, payer=MED, signal="DENIED_NONCOVERED", group="CO", actionable="review", evidence={"carc_group": "CO"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99203", amount=210, payer=P["medicare"]), later()])
    store.conn.execute("UPDATE ema_lines SET primary_payer='KY MEDICARE TEST', secondary_payer=NULL WHERE link=?", (F.link_no(1),))
    store.conn.commit()
    for today, page in ((dd(60), dd(90)), (dd(120), dd(145))):              # (Medicare's own window, sooner than 180 days: nobody knows the plan)
        out = told(store, ledger, tmp_path, "server", today)
        nx, said = out["next_step"], words(out)
        assert nx["deadline"] == page, (today, nx["deadline"])
        assert ("Original Medicare takes a claim until Mar 2, 2027" in said) is maybe, said


def test_a_guessed_limit_never_closes_the_claim(store, ledger, tmp_path):  # noqa: F811
    """The covering plan is a commercial insurer whose agreement is not on file: the common 90 days had passed, and the claim was called lost by a
    limit nobody stated. It stays with "send it to the plan" (settled.payer_limit)."""
    _other_plan(store, ledger, tmp_path, ("CIGNA TEST", "Cigna", "commercial"))
    row = _row(store, dd(250))
    assert (row["work_state"], row["state_rule"]) == ("work_now", "rebill_covering_payer"), (row["state_rule"], row["state_basis"])


def test_ask_counts_to_the_same_day(store, ledger, tmp_path, monkeypatch):  # noqa: F811
    """Ask reads the row as the list does, on the practice's own day."""
    from remitwatch import api_chat, runtime
    _other_plan(store, ledger, tmp_path, MHBP)
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime(2027, 12, 29, 17, 0, tzinfo=dt.timezone.utc))
    said = str(api_chat.due_words(_row(store, "2027-12-29")))
    assert "2 days" in said and "closed" not in said, said


# -- a charge the practice moved to the right plan in EMA, with no claim to it -------------------------------------------------------------------

MOVED = {                                   # (the name EMA writes, how the page names the plan, the refusal's remark, its own last day)
    "Railroad Medicare": ("RAILROAD MEDICARE TEST", "Railroad Medicare", "N105", "2027-03-02"),
    "another state's contractor": ("INDIANA MEDICARE TEST", "Medicare IN (WPS J8)", "N104", "2027-03-02"),
    "a Medicare Advantage plan": ("HUMANA TEST MEDICARE ADVANTAGE", "Humana Medicare Advantage", "", "2027-03-02"),
    "a plan with no rule on file": ("HOLLOWAY MUTUAL", "Holloway Mutual", "", "2027-03-02")}
CLOSED = dd(300)                            # (Medicare's own window to appeal closed on day 145)


def _moved(store, ledger, tmp_path, to: str | None, remark: str = "", *, sent: int | None = None, stays: bool = False,  # noqa: F811
           until: dt.date = dt.date(2026, 5, 1)) -> None:
    """Medicare refused the visit as another payer's (CO-109). Since then the practice took the charge off that claim in EMA: it stands under
    `to`, on no claim, or on the patient's account where `to` is None. sent: a claim file went to `to` that many days after the visit.
    stays: EMA still holds the charge on the refused claim. until: the day EMA's report runs to."""
    refused(store, "99203", "109", remark, payer=MED, signal="DENIED_NONCOVERED", actionable="review")
    first = to or MED["payer_name"]
    rows = [pay(F.link_no(1), F.check_no(1), 0, cpt="99203", primary=first, payer=P["medicare"], posted=dt.date(2026, 3, 25), status="Resolved/Other")]
    rows.append(charge(F.link_no(1), cpt="99203", amount=210, payer=P["medicare"], primary=first, status="Denied") if stays else
                charge(None, cpt="99203", amount=210, payer=to, primary=to) if to else
                F.production_row(payer="Patient", link=None, cpt="99203", charges=210, svc=dt.date(2026, 3, 2), posted=dt.date(2026, 4, 1)))
    load(store, ledger, tmp_path, [*rows, later(posted=until)])
    if sent is not None:
        send_837(store, day=dd(sent), payer=to, payer_id="PAYER1", code="99203")
        store.conn.execute("UPDATE claims_837 SET payer_resp='P'")      # (every real claim file says which place it gives its payer)
    store.conn.commit()


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("which", list(MOVED))
def test_a_claim_whose_plan_is_known_never_closes_with_the_refusing_payers_window(store, ledger, tmp_path, host, which):  # noqa: F811
    """The last window closed", said the state, though the plan EMA lists still takes the claim and none was sent to it."""
    to, named, remark, last = MOVED[which]
    _moved(store, ledger, tmp_path, to, remark)
    out = told(store, ledger, tmp_path, host, CLOSED)
    nx, says = out["next_step"], out["verdict"]["sentence"]
    since = f"EMA has moved the charge to {named} since, with no claim to it on file"
    store.conn.execute("UPDATE findings SET legal_deadline='2027-03-22' WHERE finding_id='F1'")         # (a later window Medicare's own rule gives)
    store.conn.commit()
    row = _row(store, CLOSED)
    assert (row["work_state"], row["state_rule"], out["verdict"]["state"]) == ("work_now", "open", "work_now"), (row["state_basis"], out["verdict"])
    assert f"Send the claim to {named}" in nx["action"] and nx["deadline"] == last, (nx["action"], nx["deadline"])
    assert row["appeal_deadline"] == row["closes_on"] == last and not row["legal_deadline"], (row["appeal_deadline"], row["closes_on"])
    assert row["state_basis"].startswith(f"Not paid; {since}") and row["state_basis"].endswith("act by Mar 2, 2027"), row["state_basis"]
    assert says.startswith("Unpaid: Medicare KY (CGS J15) answered") and f". {since}." in says, says
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    assert states.state_of(store.conn, f, today=CLOSED)["last_window"]["date"] == last        # (Medicare's year to reopen, to Mar 22, is no window of it)
    for wrong in ("nobody has worked it", "the line closed", "no payment on it", "window has closed", "the odds are", "redetermination"):
        assert wrong not in words(out) and wrong not in row["state_basis"], (wrong, words(out), row["state_basis"])


@pytest.mark.parametrize("host", HOSTS)
def test_past_the_plans_own_last_day_the_claim_does_close(store, ledger, tmp_path, host):  # noqa: F811
    """A known plan keeps the claim open for its own time, not for ever."""
    _moved(store, ledger, tmp_path, *MOVED["Railroad Medicare"][::2])
    for today, state in (("2027-03-02", "work_now"), ("2027-04-20", "expired")):
        assert _row(store, today)["work_state"] == state, today
    assert told(store, ledger, tmp_path, host, "2027-04-20")["verdict"]["state"] == "expired"


@pytest.mark.parametrize("which", list(MOVED))
def test_a_claim_closes_by_the_last_day_its_plan_took_it_never_by_the_refusing_payers(store, ledger, tmp_path, which):  # noqa: F811
    """On the list with "act by Mar 2, 2027", it closed the next day as lost on the day in July Medicare's appeal had ended: the week's count of
    money lost to deadlines missed it (29 Dec 2026)."""
    to, _named_, remark, last = MOVED[which]
    _moved(store, ledger, tmp_path, to, remark)
    assert _row(store, last)["work_state"] == "work_now"
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    for today in ("2027-03-03", "2027-09-01"):
        got, row = states.state_of(store.conn, f, today=today), _row(store, today)
        assert (got["work_state"], got["closed_on"], row["closes_on"]) == ("expired", last, last), (got["work_state"], got["closed_on"], row["closes_on"])
        assert row["state_basis"].startswith("The last window closed on Mar 2, 2027 ("), row["state_basis"]
        assert "redetermination" not in str(got["closed_basis"]), got["closed_basis"]


@pytest.mark.parametrize("actionable", ["review", "correct_and_resubmit"])
def test_a_plan_whose_time_is_over_first_leaves_the_refusing_payers_window_open(store, ledger, tmp_path, actionable):  # noqa: F811
    """The right plan's 180 days end while the payer that refused the claim can still be asked: the item stays until that window ends too, for
    an exception the plan may make."""
    refused(store, "99203", "109", payer=ANT, signal="DENIED_NONCOVERED", actionable=actionable, deadline=dd(300))
    first = "OPTUM VA CCN TEST"
    load(store, ledger, tmp_path, [pay(F.link_no(1), F.check_no(1), 0, cpt="99203", primary=first, payer=P["bcbs"], posted=dt.date(2026, 3, 25),
                                       status="Resolved/Other"), charge(None, cpt="99203", amount=210, payer=first, primary=first), later()])
    before = _row(store, dd(170))       # (while the plan still takes the claim, its day is the last one: nobody will use the other payer's)
    assert (before["appeal_deadline"], before["closes_on"]) == (dd(180), dd(180)), (before["appeal_deadline"], before["closes_on"])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    assert states.state_of(store.conn, f, today=dd(170))["last_window"]["date"] == dd(180)          # (what its page counts to)
    ends = "2028-03-22"                 # (the two years that payer gives to dispute its answer)
    for day_, state in ((dd(200), "work_now"), (ends, "work_now"), ("2028-03-23", "expired")):
        row = _row(store, day_)
        assert (row["work_state"], row["closes_on"]) == (state, ends), (day_, row["closes_on"], row["state_basis"])
        assert row["appeal_deadline"] == dd(300), (day_, row["appeal_deadline"])           # (never the plan's day, which is over)
    assert states.state_of(store.conn, f, today="2028-03-23")["closed_on"] == ends


@pytest.mark.parametrize("host", HOSTS)
def test_while_nobody_knows_the_plan_the_refusing_payers_window_still_ends_the_search(store, ledger, tmp_path, host):  # noqa: F811
    """The charge stands on the patient's account and nothing names another plan: nothing says who would take the claim."""
    _moved(store, ledger, tmp_path, None)
    before, after = _row(store, SOON), _row(store, CLOSED)
    assert (before["work_state"], after["work_state"]) == ("work_now", "expired"), (before["state_basis"], after["state_basis"])
    assert after["appeal_deadline"] == dd(145), after["appeal_deadline"]       # (a closed row keeps the day it closed by, never a plan's to come)
    out = told(store, ledger, tmp_path, host, SOON)
    for text in (before["state_basis"], out["verdict"]["sentence"]):
        assert "EMA has moved the charge to the patient's account since" in text, text
    assert "nobody has worked it" not in before["state_basis"] and "on file" not in before["state_basis"], before["state_basis"]
    # the state names the page's day too: the day that is safe with any plan, not Medicare's own
    assert before["state_basis"].endswith("act by May 31, 2026") and out["next_step"]["deadline"] == dd(90), (before["state_basis"], out["next_step"]["deadline"])


@pytest.mark.parametrize("host", HOSTS)
def test_a_later_window_of_the_refusing_payers_keeps_the_search_open_and_names_the_pages_day(store, ledger, tmp_path, host):  # noqa: F811
    """Past its appeal that payer may still take another request (Medicare's year to reopen): the item stays, and its state, its row and its
    page name one day. The state said "act by" that payer's day beside a page that gave the right plan's."""
    _moved(store, ledger, tmp_path, None)
    store.conn.execute("UPDATE findings SET legal_deadline='2027-03-22' WHERE finding_id='F1'")
    store.conn.commit()
    out, row = told(store, ledger, tmp_path, host, CLOSED), _row(store, CLOSED)
    assert (row["work_state"], row["appeal_deadline"], out["next_step"]["deadline"]) == ("work_now", "2027-03-02", "2027-03-02"), (row["state_basis"], out["next_step"])
    assert row["state_basis"].endswith("act by Mar 2, 2027"), row["state_basis"]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("today,rule", [(SOON, "work_waiting"), (dd(120), "follow_up_due")], ids=["its answer is not due", "nothing came by then"])
def test_once_a_claim_went_to_the_right_plan_that_plan_is_the_one_to_ask(store, ledger, tmp_path, host, today, rule):  # noqa: F811
    """The page said to wait for, and then to call, the payer that had refused the claim as another plan's (four waiting claims, 29 Dec 2026)."""
    _moved(store, ledger, tmp_path, *MOVED["Railroad Medicare"][::2], sent=40, until=dt.date(2026, 7, 1))
    out, row = told(store, ledger, tmp_path, host, today), _row(store, today)
    nx, basis = out["next_step"], row["state_basis"]
    assert row["state_rule"] == rule and "Billed to Railroad Medicare on Apr 11, 2026" in basis and "has moved the charge" not in basis, (row["state_rule"], basis)
    assert nx["action"].startswith(("Wait for Railroad Medicare's answer to the claim sent to it on Apr 11, 2026; follow up with Railroad Medicare on "
                                    if rule == "work_waiting" else "Ask Railroad Medicare for its answer to the claim sent to it on Apr 11, 2026: ")), nx["action"]
    said = " ".join([nx["action"], *nx["steps"]])
    assert "Not on file: send it there again by Mar 2, 2027, with Medicare KY (CGS J15)'s refusal as proof it was first sent on time." in said, said
    assert "Do not ask Medicare KY (CGS J15): by its answer the claim belongs to another plan." in said and "resubmitted claim" not in said, said
    assert "Medicare KY (CGS J15)'s portal" not in said and "call Medicare KY" not in said and "Call Medicare KY" not in said, said


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc,remark,says,never", [
    ("16", "MA130,MA114", "Do not ask Medicare KY (CGS J15): it returned the claim without deciding it.", "as proof it was first sent"),
    ("22", "", "Medicare KY (CGS J15) pays nothing before that answer: once it is here, send Medicare KY (CGS J15) the EOB.", "Do not ask"),
    ("16", "N479", "Medicare KY (CGS J15) pays nothing before that answer: once it is here, send Medicare KY (CGS J15) the EOB.", "Do not ask")],
    ids=["it returned the claim", "another plan pays first", "it wants the other plan's EOB"])
def test_what_the_refusing_payer_still_has_to_say_is_told(store, ledger, tmp_path, host, carc, remark, says, never):  # noqa: F811
    _moved(store, ledger, tmp_path, *MOVED["Railroad Medicare"][::2], sent=40, until=dt.date(2026, 7, 1))
    store.conn.execute("UPDATE findings SET carc=?, rarc=? WHERE finding_id='F1'", (carc, remark))
    if "MA130" in remark:       # (as detection dates a claim Medicare returned: codes.CORRECTED_RULES)
        store.conn.execute("UPDATE findings SET appeal_deadline='2027-03-02', deadline_basis='returned as unprocessable (MA130): a new claim within a year' "
                           "WHERE finding_id='F1'")
    store.conn.commit()
    nx = told(store, ledger, tmp_path, host, SOON)["next_step"]
    said = " ".join([nx["action"], *nx["steps"]])
    assert nx["action"].startswith("Wait for Railroad Medicare's answer to the claim sent to it on Apr 11, 2026") and says in said and never not in said, said


@pytest.mark.parametrize("host", HOSTS)
def test_a_returned_claim_whose_new_one_went_elsewhere_is_asked_about_there(store, ledger, tmp_path, host):  # noqa: F811
    """Its answer is late: the page asked Medicare KY, which had only returned the claim, and told the biller to send the other contractor a new one."""
    _moved(store, ledger, tmp_path, *MOVED["Railroad Medicare"][::2], sent=40, until=dt.date(2026, 7, 1))
    store.conn.execute("""UPDATE findings SET carc='16', rarc='MA130,MA114', appeal_deadline='2027-03-02',
                          deadline_basis='returned as unprocessable (MA130): a new claim within a year' WHERE finding_id='F1'""")
    store.conn.commit()
    nx = told(store, ledger, tmp_path, host, "2026-06-20")["next_step"]
    said = " ".join([nx["action"], *nx["steps"]])
    assert nx["action"].startswith("Ask Railroad Medicare for its answer to the claim sent to it on Apr 11, 2026: "), said
    assert "Medicare KY (CGS J15) may have paid it" not in said and "send it there again by Mar 2, 2027." in said, said


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("today,says", [("2027-03-01", "Not on file: send it there again by Mar 2, 2027."), ("2027-03-10", "Not on file: send it there again. ")])
def test_a_claim_on_its_way_past_the_last_day_names_no_day_gone_by(store, ledger, tmp_path, host, today, says):  # noqa: F811
    """Sent six days before Medicare's year for a first claim ended, it is waited for past that day."""
    _moved(store, ledger, tmp_path, *MOVED["Railroad Medicare"][::2], sent=359, until=dt.date(2026, 7, 1))
    store.conn.execute("""UPDATE findings SET carc='16', rarc='MA130,MA114', appeal_deadline='2027-03-02',
                          deadline_basis='returned as unprocessable (MA130): a new claim within a year' WHERE finding_id='F1'""")
    store.conn.commit()
    nx = told(store, ledger, tmp_path, host, today)["next_step"]
    said = " ".join([nx["action"], *nx["steps"]])
    assert nx["action"].startswith("Wait for Railroad Medicare's answer") and says in said and ("by Mar 2, 2027" in said) is (today < "2027-03-02"), said


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc", ["109", "26"], ids=["another payer's claim", "no coverage that day"])
@pytest.mark.parametrize("way", ["a claim file of the visit went to it", "EMA's A/R shows a claim to it"])
@pytest.mark.parametrize("which", ["Railroad Medicare", "another state's contractor"])
def test_a_plan_that_already_got_the_claim_is_never_called_unbilled(store, ledger, tmp_path, host, which, way, carc):  # noqa: F811
    """"With no claim to it on file" and "send it one new claim for the whole visit" would send the claim a second time, which that plan
    refuses as a duplicate. Whichever source shows the first one, the page asks about it before anything else goes."""
    to, named = MOVED[which][:2]
    by_file = way.startswith("a claim file")
    _moved(store, ledger, tmp_path, to, until=dt.date(2026, 4, 1))
    if by_file:         # (with the visit's other service only: a claim file that carried this one is what the item waits on, the test above)
        send_837(store, day=dd(25), payer=to, payer_id="PAYER1", code="17110")
        store.conn.execute("UPDATE claims_837 SET payer_resp='P'")
    store.conn.execute("UPDATE findings SET carc=? WHERE finding_id='F1'", (carc,))
    store.conn.execute("UPDATE adjustments SET reason_code=? WHERE reason_code='109'", (carc,))
    store.conn.commit()
    if not by_file:
        for on, rows in ((dt.date(2026, 4, 5), []), (dt.date(2026, 4, 20), [
                F.ar_row(claim=F.claim_id(1, sub=2), link=F.link_no(1), svc=dt.date(2026, 3, 2), cpt="99203", coverage="Primary", status="Denied",
                         current=210, aging=dt.date(2026, 4, 20), primary=to, secondary="None")])):
            load(store, ledger, tmp_path, [later(posted=on)], ar_rows=[*rows, other_row(on)])
    out, row = told(store, ledger, tmp_path, host, SOON), _row(store, SOON)
    said = " ".join([row["state_basis"], out["verdict"]["sentence"], words(out)])
    assert row["state_rule"] == "open", (row["state_rule"], row["state_basis"])
    for wrong in ("with no claim to it on file", "one new claim for the whole visit", "First look in EMA for a claim"):
        assert wrong not in said, (wrong, said)
    if carc == "109":
        asks = f"A claim file went to {named} on Mar 27, 2026" if by_file else f"EMA's A/R shows a claim to {named} since Apr 20, 2026"
        assert f"{asks} and no answer is on file: ask it about that claim before sending another." in said, said
    else:
        assert "check whether it was active, and that this claim has not gone to it already" in said, said


@pytest.mark.parametrize("host", HOSTS)
def test_what_the_refusing_payer_paid_before_says_nothing_of_the_right_plan(store, ledger, tmp_path, host, monkeypatch):  # noqa: F811
    """Seven pages said Medicare "later paid 14 of 20 earlier items like this: the odds are good, so file it now", of claims Medicare will not get."""
    monkeypatch.setattr(states, "recovery_of", lambda conn, f: {"rate": 0.7, "paid": 14, "n": 20, "asked": 20, "agreed": 14, "basis": "its record"})
    _moved(store, ledger, tmp_path, *MOVED["Railroad Medicare"][::2])
    assert "earlier items like this" not in words(told(store, ledger, tmp_path, host, SOON))
    store.conn.execute("UPDATE findings SET carc='16', rarc='N382', signal='DENIED_MISSING_INFO', actionable='correct_and_resubmit' WHERE finding_id='F1'")
    store.conn.commit()
    assert "Medicare KY (CGS J15) later paid 14 of 20 earlier items like this" in words(told(store, ledger, tmp_path, host, SOON))        # (its own claim)


@pytest.mark.parametrize("host", HOSTS)
def test_a_charge_still_on_the_refused_claim_has_not_been_moved(store, ledger, tmp_path, host):  # noqa: F811
    _moved(store, ledger, tmp_path, *MOVED["Railroad Medicare"][::2], stays=True)
    out, row = told(store, ledger, tmp_path, host, SOON), _row(store, SOON)
    assert "has moved the charge" not in " ".join([row["state_basis"], words(out)]), (row["state_basis"], words(out))
    assert "EMA shows $210.00 still open" in out["verdict"]["sentence"], out["verdict"]["sentence"]


@pytest.mark.parametrize("carc,signal,remark,payer,last", [
    ("197", "DENIED_AUTH", "", MED, 145), ("50", "DENIED_MEDICAL_NECESSITY", "", MED, 145),
    ("16", "DENIED_MISSING_INFO", "N382", ANT, 200)], ids=["authorization", "necessity", "a corrected claim, due sooner"])
def test_a_refusal_for_any_other_reason_keeps_its_own_window(store, ledger, tmp_path, carc, signal, remark, payer, last):  # noqa: F811
    """The payer decided the claim: its appeal is what counts, whatever EMA lists today."""
    refused(store, "99203", carc, remark, payer=payer, signal=signal, actionable="correct_and_resubmit" if carc == "16" else "appeal")
    load(store, ledger, tmp_path, [pay(F.link_no(1), F.check_no(1), 0, cpt="99203", primary="RAILROAD MEDICARE TEST", payer=P["medicare"],
                                       posted=dt.date(2026, 3, 25), status="Resolved/Other"),
                                   charge(None, cpt="99203", amount=210, payer="RAILROAD MEDICARE TEST", primary="RAILROAD MEDICARE TEST"), later()])
    store.conn.commit()
    row = _row(store, SOON)
    assert row["appeal_deadline"] == dd(last) and "has moved the charge" not in row["state_basis"], (row["appeal_deadline"], row["state_basis"])


def test_a_row_kept_with_the_right_plans_day_is_dated_again_on_a_later_day(store, ledger, tmp_path):  # noqa: F811
    """A page decides the stored row again, days after the run: the next usual limit, never the day the run had written."""
    _other_plan(store, ledger, tmp_path, UNKNOWN)
    for today, last in ((SOON, dd(90)), (dd(91), dd(180)), (dd(181), "2027-03-02")):
        row = _row(store, today)
        assert (row["work_state"], row["appeal_deadline"]) == ("work_now", last), (today, row["work_state"], row["appeal_deadline"])
        store.conn.execute("UPDATE findings SET appeal_deadline=?, deadline_basis=?, legal_deadline=?, closes_on=? WHERE finding_id='F1'",
                           (row["appeal_deadline"], row["deadline_basis"], row["legal_deadline"], row["closes_on"]))
        store.conn.commit()


def test_the_refusing_payers_own_day_is_found_again_under_the_right_plans(store, ledger, tmp_path):  # noqa: F811
    """answer_steps.refusers_day: the item's own column until a run has dated the item by the right plan's day, then the remittance's."""
    from remitwatch import answer_steps as A
    _other_plan(store, ledger, tmp_path, UNKNOWN)
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    assert A.refusers_day(f) == (dd(145), f["deadline_basis"])
    for basis in (A.USUAL_WORDS[90] + A.NOT_KNOWN, A.MEDICARES_YEAR, codes.own_filing_rule("Mhbp", "other")["label"]):
        got = A.refusers_day(dict(f, appeal_deadline="2027-03-02", deadline_basis=basis))
        assert got[0] == dd(145) and "redetermination within 120 days" in got[1], (basis, got)
    assert A.refusers_day(dict(f, payment_date=None, appeal_deadline=None, deadline_basis=None)) == (None, "")


def test_the_year_is_a_calendar_year_and_the_shorter_limits_are_counted_in_days():
    """A leap day inside the year, a service on one, and no day of service at all."""
    from remitwatch import answer_steps as A
    for service, days in (("2027-06-01", ("2027-08-30", "2027-11-28", "2028-06-01")), ("2028-02-29", ("2028-05-29", "2028-08-27", "2029-02-28")),
                          ("2026-12-31", ("2027-03-31", "2027-06-29", "2027-12-31"))):
        assert tuple(A._usual_day(dict(service_date=service), n) for n in A.USUAL_LIMITS) == days, service
    f = dict(service_date=None, payment_date=None, payer_group="Medicare KY (CGS J15)", payer_kind="medicare", carc="109", signal="DENIED_NONCOVERED")
    assert [A._usual_day(f, n) for n in A.USUAL_LIMITS] == [None, None, None] and A._right_plan_until(f, "2026-05-01") == (None, None)
    assert A._limit_step(f, "2026-05-01", "the plan") == ("The right plan's own filing limit counts, from the day of service. Past it, ask for an "
                                                          "exception and send this refusal as proof the claim went out in time to the plan.")


def test_another_plans_claim_has_no_window_of_the_refusing_payer():
    """states.windows: Medicare's year to reopen, its appeal and the limit of a corrected claim are no days of a claim another plan gets."""
    f = dict(payer_group="Medicare KY (CGS J15)", payer_kind="medicare", signal="DENIED_NONCOVERED", category="denial", actionable="review", carc="109",
             service_date="2026-03-02", payment_date="2026-03-22", appeal_deadline="2026-07-25", deadline_basis="x", legal_deadline="2027-03-22")
    assert len(states.windows(f, "2026-07-25", "x")) > 1
    assert [w["date"] for w in states.windows(dict(f, another_plans=True), "2026-07-25", "x")] == ["2026-07-25"]


def test_a_whole_run_keeps_the_moved_charge_on_the_list_for_its_right_plan(store, ledger, tmp_path):  # noqa: F811
    """As the daily run finds it, on both hosts: Medicare refused the visit most of a year ago as another payer's, and the charge stands in EMA
    under Railroad Medicare with no claim to it."""
    from tests.test_ema_wiring import S, one, remit, run
    paid = [("CO", "45", 100), ("PR", "2", 22)]
    for k in range(50, 58):
        remit(store, trace=F.check_no(k), paid_on="2026-03-20", payer=MED["payer_name"], claims=[{"pcn": F.claim_id(k), "lines": [(S, "99203", 210, 88, paid)]}])
    remit(store, trace=F.check_no(1), paid_on="2026-03-22", payer=MED["payer_name"], claims=[{"pcn": F.claim_id(1), "lines": [(S, "99203", 210, 0, [("CO", "109", 210)])]}])
    to = MOVED["Railroad Medicare"][0]
    load(store, ledger, tmp_path, [pay(F.link_no(1), F.check_no(1), 0, cpt="99203", primary=to, payer=P["medicare"], posted=dt.date(2026, 3, 25),
                                       status="Resolved/Other"), charge(None, cpt="99203", amount=210, payer=to, primary=to), later()])
    for today, state, last in ((SOON, "work_now", "2027-03-02"), (CLOSED, "work_now", "2027-03-02"), ("2027-04-20", "expired", None)):
        run(store, today)
        f = one(store, "patient_control_number=?", F.claim_id(1))
        assert (f["work_state"], f["state_rule"]) == (state, "open" if last else "expired"), (today, f["work_state"], f["state_rule"], f["state_basis"])
        assert not last or (f["appeal_deadline"], f["closes_on"]) == (last, last), (today, f["appeal_deadline"], f["closes_on"])
        assert not last or "EMA has moved the charge to Railroad Medicare since, with no claim to it on file" in f["state_basis"], f["state_basis"]
