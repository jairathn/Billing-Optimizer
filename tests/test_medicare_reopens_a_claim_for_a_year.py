"""A modifier the claim went out without can be added for a year, long after the window to appeal has closed (2 Jan 2027).

The page of such a refusal asked Medicare "for a reopening to add 25", which Medicare takes for a year from its remittance (42 CFR 405.980: a wrong or
missing modifier is a clerical error). The list gave the same item up the day after the 125 days to appeal. The reruns on past dates and the read of
every item lost to a deadline found 33 such visits of the last year, each beside a surgery whose 57 was on the claim and a smaller procedure whose 25 was
not. What the claim already carried is argued, never corrected, so its appeal's day still closes it. Another payer takes the modifier on a corrected
claim, for as long as its own rule gives one.

Every patient, claim and amount is invented. Each test runs on the server's store and on the dashboard's copy.
"""
from __future__ import annotations

import pytest

from remitwatch import answer_steps, states, surgery_days
from remitwatch.states import day
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import adj, ln  # noqa: F401
from tests.test_step_by_answer import HOSTS, MED, dd, refused as service, told, words
from tests.test_story import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)
from tests.test_surgery_days import refused, run_keeps

ANTHEM = dict(payer_name="ANTHEM BLUE CROSS", payer_group="Anthem / BCBS Medicare Advantage", payer_kind="medicare_advantage")
ANSWERED, APPEAL = 20, 20 + 125                     # (days after the visit: the remittance, and the last day to appeal)
YEAR = ANSWERED + states.REOPENING_DAYS             # the last day to ask for a reopening


def small(code: str, n: int, mods: str | None = None):
    return ln(code, 190, 70, [("CO", "45", 120)], svc=dd(0), lcn=str(n), mods=mods)


# what the claim lacked, and the words of the step that adds it
LACKED = {
    "25 on a visit that carried the flap's 57": (lambda s: refused(s, payer=MED, mods="57", beside=("14060", "17311")), "for a reopening to add 25 to 99213"),
    "24 on a visit inside a surgery's follow-up period": (lambda s: refused(s, payer=MED, mods="57", beside=("14060",), before=((12, "14040"),)),
                                                          "for a reopening to add 24 to 99213"),
    "79 or 58 on a procedure inside that period": (lambda s: refused(s, "11602", payer=MED, signal="PROCEDURE_BUNDLED", before=((12, "14040"),)),
                                                   "for a reopening by"),
    "59 on an add-on whose main code had it": (lambda s: service(s, "17003", "236", payer=MED, signal="ADDON_BUNDLED", category="bundling", actionable="appeal",
                                                                beside=(small("17000", 2, "59"), small("11102", 3, "59")), deadline=dd(APPEAL)),
                                               "for a reopening to add modifier 59 to 17003"),
    "GW on a hospice patient's visit": (lambda s: service(s, "99214", "B9", "N90", payer=MED, signal="DENIED_NONCOVERED", mods="25", deadline=dd(APPEAL)),
                                        "for a reopening to add modifier GW to 99214"),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("what", list(LACKED))
def test_it_stays_work_until_the_reopenings_year_ends(store, ledger, tmp_path, host, what):
    build, asks = LACKED[what]
    build(store)
    run_keeps(store)
    out = told(store, ledger, tmp_path, host, dd(APPEAL + 1))
    assert (out["state"]["work_state"], out["state"]["rule"]) == ("work_now", "open_late"), (out["state"]["rule"], out["state"]["state_basis"])
    act = out["next_step"]["action"]
    assert asks in act and day(dd(YEAR)) in act, act
    assert out["next_step"]["deadline"] == dd(YEAR), out["next_step"]
    # nobody is sent to an appeal whose window has closed
    assert "redetermination" not in act and f"by {day(dd(APPEAL))}" not in words(out), words(out)
    assert told(store, ledger, tmp_path, host, dd(YEAR))["state"]["work_state"] == "work_now"
    assert told(store, ledger, tmp_path, host, dd(YEAR + 1))["state"]["work_state"] == "expired"


ALREADY = {
    "a visit that carried both": lambda s: refused(s, payer=MED, mods="25,57", beside=("14060", "17311")),
    "a visit that carried the 24": lambda s: refused(s, payer=MED, mods="24", signal="EM_BUNDLED_MOD24", before=((12, "14040"),)),
    "a procedure that carried the 79": lambda s: refused(s, "11602", payer=MED, mods="79", signal="PROCEDURE_BUNDLED", before=((12, "14040"),)),
    "an add-on that carried the 59": lambda s: service(s, "17003", "236", payer=MED, signal="ADDON_BUNDLED", category="bundling", actionable="appeal", mods="59",
                                                       beside=(small("17000", 2, "59"),), deadline=dd(APPEAL)),
    "a hospice patient's visit that carried the GW": lambda s: service(s, "99214", "B9", "N90", payer=MED, signal="DENIED_NONCOVERED", mods="25,GW", deadline=dd(APPEAL)),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("what", list(ALREADY))
def test_what_the_claim_carried_is_argued_so_the_appeals_day_closes_it(store, ledger, tmp_path, host, what):
    ALREADY[what](store)
    run_keeps(store)
    assert told(store, ledger, tmp_path, host, dd(APPEAL))["state"]["work_state"] == "work_now"
    out = told(store, ledger, tmp_path, host, dd(APPEAL + 1))
    assert out["state"]["work_state"] == "expired", (out["state"]["rule"], out["state"]["state_basis"])


@pytest.mark.parametrize("host", HOSTS)
def test_before_the_appeals_day_the_page_still_gives_the_appeals_day(store, ledger, tmp_path, host):
    """A reopening Medicare refuses cannot be appealed: while the appeal can still go in, its day is the one to work by."""
    refused(store, payer=MED, mods="57", beside=("14060", "17311"))
    out = told(store, ledger, tmp_path, host, dd(APPEAL))
    assert out["next_step"]["deadline"] == dd(APPEAL) and out["state"]["rule"] == "open", out["state"]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("mods, state", [("57", "work_now"), ("25,57", "expired")])
def test_another_payer_takes_the_modifier_on_a_corrected_claim_by_its_own_rule(store, ledger, tmp_path, host, mods, state):
    """This plan's window to dispute ends 120 days after its remittance, and it takes a corrected claim for a year from the visit."""
    refused(store, payer=ANTHEM, mods=mods, beside=("14060", "17311"), deadline=dd(ANSWERED + 120))
    out = told(store, ledger, tmp_path, host, dd(ANSWERED + 130))
    assert out["state"]["work_state"] == state, (out["state"]["rule"], out["state"]["state_basis"])
    if state == "work_now":
        assert "send a corrected claim with 57 and 25 on 99213" in out["next_step"]["action"] and out["next_step"]["deadline"] == dd(365), out["next_step"]
        assert told(store, ledger, tmp_path, host, dd(366))["state"]["work_state"] == "expired"


def test_what_went_out_on_a_claim_only_emas_books_show_is_not_guessed(store):
    """EMA's posting names no modifier: nobody can say the claim lacked one."""
    refused(store, payer=MED, signal="EMA_DENIED", evidence={"postop": {"procedure": "14040", "procedure_date": dd(-12)}})
    f = dict(store.conn.execute("SELECT * FROM findings").fetchone())
    assert answer_steps.kind(f) == "visit" and not answer_steps.clerical(f)


@pytest.mark.parametrize("carried, lacked", [({"51"}, True), (set(), True), ({"59"}, False), ({"XS"}, False), (None, False)],
                         ids=["another modifier", "none", "59", "XS", "nobody knows"])
def test_a_procedure_refused_as_part_of_another_lacks_what_sets_it_apart(monkeypatch, carried, lacked):
    monkeypatch.setattr(answer_steps, "kind", lambda f, fx=None: "apart")
    monkeypatch.setattr(surgery_days, "_around", lambda f, fx=None: {"mods": carried})
    assert answer_steps.clerical({"procedure_code": "17000"}, {}) is lacked
