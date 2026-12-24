"""What the pages of the contracts are given beside the check itself (remitwatch/contracts.py, the second half): a press answered by how the contract
stands now, the same save sent twice, which contract a payment is checked against where several are for the plan, and the fee a code has today.
On a server's store and on the compact image, with the invented practice of tests/imap_world.py."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from remitwatch import contracts, insurer_map_read as read  # noqa: E402
from remitwatch.insurer_names import CannotSave  # noqa: E402
from remitwatch.mpfs import medicare_amount  # noqa: E402
from tests import imap_world as world, test_contracts as base  # noqa: E402
from tests.test_contracts import AGREED, fees_of, give, one, page, paid, whom  # noqa: E402

conn = base.conn        # the invented practice on both store kinds


def seen(conn, contract: str) -> dict:
    """How a contract stands on a page opened now."""
    c = one(conn, contract)["contract"]
    return {"state": c["contract_state"], "ends": c["ends"]}


# ============================================================================================================= two people, one contract
def test_a_press_is_done_only_on_the_contract_the_page_showed(conn):
    this = give(conn, whom("maple"), AGREED, use=False)
    draft = seen(conn, this)
    contracts.confirm(conn, this, "one person", draft)
    before = conn.execute("SELECT * FROM contract_schedules").fetchall()
    for press in (lambda: contracts.confirm(conn, this, "another", draft), lambda: contracts.remove(conn, this, "another", draft),
                  lambda: contracts.end(conn, this, "2026-06-30", draft)):
        with pytest.raises(contracts.Changed, match="^It was put in use since you opened it. Look at it again.$"):
            press()
    assert conn.execute("SELECT * FROM contract_schedules").fetchall() == before
    page = seen(conn, this)
    contracts.end(conn, this, "2026-12-31", page)
    with pytest.raises(contracts.Changed, match="^Its last day was changed since you opened it. Look at it again.$"):
        contracts.remove(conn, this, "another", page)
    contracts.remove(conn, this, "another", seen(conn, this))
    assert contracts.contracts_answer(conn)["contracts"] == []


def test_the_same_save_a_few_minutes_later_is_the_same_contract(conn, monkeypatch):
    """By the same person, for the same plans, with the same words, days and prices. Whatever else differs, it is another contract; and one taken away
    since, or saved long ago, is added anew."""
    at = {"now": "2026-12-12T10:00:00+00:00"}
    monkeypatch.setattr(contracts, "_now", lambda: at["now"])
    about = {"target": whom("maple"), "kind": "fees", "name": "Ours", "starts": "2026-01-01", "note": "Of the last amendment"}

    def save(who="oda", fees=AGREED, **more) -> str:
        return contracts.save(conn, about | more, fees_of(fees), who)["contract_id"]
    first = save()
    at["now"] = "2026-12-12T10:10:00+00:00"
    assert save() == first and save(pa_np_pct=85) == first, "85 percent is what an empty box means"
    others = [save(**x) for x in ({"who": "somebody else"}, {"name": "Ours too"}, {"starts": "2026-01-02"}, {"ends": "2026-12-31"}, {"note": ""}, {"pa_np_pct": 100},
                                  {"target": whom("maple", "plan")}, {"target": whom("maple", "list")}, {"target": whom("cigna")},
                                  {"fees": AGREED | {"99213": 7501}}, {"fees": AGREED | {"11200": 100}}, {"fees": {k: v for k, v in AGREED.items() if k != "17000"}})]
    assert len({first, *others}) == 1 + len(others)
    # in use since, it is that one all the same; its page says how it stands
    contracts.confirm(conn, first, "oda")
    assert save() == first
    # with a last day given since it is not what was typed any more
    contracts.end(conn, first, "2027-06-30")
    again = save()
    assert again != first
    contracts.remove(conn, again, "oda")
    anew = save()
    assert anew not in (first, again), "taken away on purpose, and added again"
    at["now"] = "2026-12-12T10:20:01+00:00"
    assert save() != anew, "that long after it is a contract of its own"


def test_a_percent_is_the_same_only_with_the_same_terms(conn):
    about = {"target": whom("cigna"), "kind": "percent", "name": "Ours", "starts": "2026-01-01", "pct": 110}
    first = contracts.save(conn, about, None, "oda")["contract_id"]
    assert contracts.save(conn, about, None, "oda")["contract_id"] == first
    for more in ({"pct": 111}, {"medicare_year": "2026"}, {"except": [{"codes": "88305", "pct": 95}]}):
        assert contracts.save(conn, about | more, None, "oda")["contract_id"] != first, more
    with pytest.raises(CannotSave):
        contracts.save(conn, about | {"kind": "fees"}, None, "oda")


# ================================================================================ several contracts for one plan: which of them checks a payment
def on_page(conn, plan: str) -> dict:
    """{the contract: what the plan's page says of it}."""
    return {c["name"]: c for c in page(conn, plan)["contracts"]}


def of(contract_id: str, name: str, lines: int) -> list[dict]:
    return [{"contract_id": contract_id, "name": name, "lines": lines}]


def paid_lines(plans, codes, since: str = "2026-01-01") -> int:
    return sum(1 for l in world.lines() if l.priced and l.plan in plans and l.code in codes and l.served >= since)


def test_payments_a_more_particular_contract_checks_are_said_with_its_name(conn):
    """A plan's own contract and its insurer's, both with a fee for the visit: the plan's own checks every payment of it, so the insurer's has nothing to
    say there. That is not "none is on file"."""
    own = give(conn, whom("maple", "plan"), {"99213": 7200, "99214": 10500}, name="Its own")
    wide = give(conn, whom("maple"), {"99213": 7000}, name="The insurer's")
    n, others = paid_lines(("maple",), ("99213",)), paid_lines(("cedar", "birch"), ("99213",))
    assert n > 20 and others > 20, "the practice is what the test says it is"
    said = on_page(conn, "maple")
    assert (said["The insurer's"]["check"], said["The insurer's"]["elsewhere"]) == (None, of(own, "Its own", n))
    assert said["Its own"]["check"]["lines"] == n + paid_lines(("maple",), ("99214",)) and said["Its own"]["elsewhere"] == []
    assert (on_page(conn, "cedar")["The insurer's"]["check"]["lines"], on_page(conn, "cedar")["The insurer's"]["elsewhere"]) == (paid_lines(("cedar",), ("99213",)), [])
    c = one(conn, wide)["contract"]
    assert (c["check"]["lines"], c["elsewhere"]) == (others, of(own, "Its own", n))
    assert {x["name"]: x["elsewhere"] for x in contracts.contracts_answer(conn)["contracts"]} == {"Its own": [], "The insurer's": c["elsewhere"]}
    # a draft is judged as if it were alone: it hides nothing from the one in use, and nothing is hidden from it
    give(conn, whom("cedar", "plan"), {"99213": 7000}, use=False, name="A draft")
    assert on_page(conn, "cedar")["The insurer's"]["elsewhere"] == []
    draft = one(conn, give(conn, whom("maple", "list"), {"99213": 7000}, use=False, name="Another draft"))["contract"]
    assert draft["elsewhere"] == [] and draft["check"]["lines"] >= n


def test_the_contracts_that_count_first_are_named_by_how_many_payments_each_checks(conn):
    """Three deep: the plan's own until June, the price list's all year. The insurer's is asked about nothing, and says by whom each payment is checked."""
    own = give(conn, whom("maple", "plan"), {"99213": 7200}, name="Its own", ends="2026-06-30")
    prices = give(conn, whom("maple", "list"), {"99213": 7100}, name="The price list's")
    give(conn, whom("maple"), {"99213": 7000}, name="The insurer's")
    late = paid_lines(("maple",), ("99213",), "2026-07-01")
    early = paid_lines(("maple",), ("99213",)) - late
    assert early and late and early != late
    said = on_page(conn, "maple")
    assert said["The price list's"]["check"]["lines"] == late and said["The price list's"]["elsewhere"] == of(own, "Its own", early)
    want = sorted(of(own, "Its own", early) + of(prices, "The price list's", late), key=lambda x: -x["lines"])
    assert said["The insurer's"]["check"] is None and said["The insurer's"]["elsewhere"] == want


def test_a_plan_is_told_its_own_payments_alone_whatever_else_was_read(conn):
    """The list of plans reads the payments of every plan at once, and a plan's page only its own: they say the same of the plan."""
    give(conn, whom("maple", "plan"), {"99213": 7200}, name="Its own")
    give(conn, whom("cedar", "plan"), {"99213": 7100}, name="The other plan's own")
    give(conn, whom("maple"), {"99213": 7000, "17000": 5500}, name="The insurer's")
    plans = read._plans(conn)
    every = contracts.Book(conn, plans)
    every.work()
    said = {p["name"]: every.plan(p) for p in plans}
    assert said == {p["name"]: contracts.Book(conn, plans).plan(p) for p in plans}
    assert sum(len(c["elsewhere"]) for of in said.values() for c in of) == 2, "the practice is what the test says it is"


def test_a_second_procedure_is_checked_nowhere_so_not_elsewhere_either(conn):
    give(conn, whom("maple", "plan"), {"17000": 6000}, name="Its own")
    give(conn, whom("maple"), {"17000": 5900}, name="The insurer's")
    before = on_page(conn, "maple")
    paid(conn, "maple", "17000", 3000, "2026-08-03", 3)
    conn.execute("UPDATE imap_lines SET beside = 1 WHERE line_key LIKE 'more-%'")
    after = on_page(conn, "maple")
    assert after["Its own"]["check"]["half_n"] == before["Its own"]["check"]["half_n"] + 3, "the practice is what the test says it is"
    assert after["The insurer's"]["elsewhere"] == before["The insurer's"]["elsewhere"] != []


def test_a_code_without_a_fee_says_whether_another_contract_has_one(conn):
    """The plan's own contract has a fee for the visit alone, and the insurer's for more. What the first has no fee for is checked against the second:
    only of a code that neither has can the page say that a fee is missing."""
    own = give(conn, whom("maple", "plan"), {"99213": 7200}, name="Its own")
    bare = one(conn, own)
    assert bare["without_n"] == bare["nowhere_n"] == len(bare["without"]) > 3 and {r["elsewhere_n"] for r in bare["without"]} == {0}
    wide = give(conn, whom("maple"), {"99214": 9000, "17000": 5500}, use=False, name="The insurer's")
    assert one(conn, own) == bare | {"others": one(conn, own)["others"]}, "a draft checks nothing"
    every = contracts.Book(conn, read._plans(conn), drafts=True)
    every.work()
    assert {other for _n, _cents, other in every.without[own].values()} == {0}, "nor where the drafts are read beside it"
    contracts.confirm(conn, wide, "oda")
    got = one(conn, own)
    held = {r["code"]: (r["elsewhere_n"], r["lines"]) for r in got["without"]}
    assert held["99214"][0] == held["99214"][1] > 0 and held["17000"][0] == held["17000"][1] > 0 and held["17110"][0] == 0 < held["17110"][1]
    assert got["without_n"] == bare["without_n"] and got["nowhere_n"] == sum(a < n for a, n in held.values()) == bare["without_n"] - 2
    # a draft of the plan's own is told the same: what it has no fee for is checked already
    draft = one(conn, give(conn, whom("maple", "plan"), {"99213": 7200}, use=False, name="A draft", starts="2026-01-02"))
    assert {r["code"]: r["elsewhere_n"] for r in draft["without"]}["17000"] > 0
    # only since July: of the payments before it nobody has a fee
    contracts.remove(conn, wide, "oda")
    give(conn, whom("maple"), {"99214": 9000}, name="Since July", starts="2026-07-01")
    got = one(conn, own)
    r = next(r for r in got["without"] if r["code"] == "99214")
    assert r["elsewhere_n"] == paid_lines(("maple",), ("99214",), "2026-07-01") < r["lines"] and got["nowhere_n"] == got["without_n"]


# ========================================================================================================= the fee on a plan's page: today's
def fee_on_page(conn, plan: str, code: str, clinician: str = "physician", against: str = "medicare") -> tuple:
    """(what "Your contract" shows, its last day where it is not in force today, what the newest payment checked was held to where that is another)."""
    r = next(r for r in page(conn, plan, against)["rows"] if (r["code"], r["clinician"]) == (code, clinician))
    return r["contract_cents"], r["contract_until"], r["contract_held_cents"]


def test_your_contract_shows_the_fee_in_force_today_though_every_payment_is_older(conn):
    """The old contract ended with November and the new one counts since December 1, today being the 12th. Nothing was paid since: the fee today is
    the new one, and the payments on file were held to the old one."""
    give(conn, whom("anthem", "plan"), {"99213": 9000}, name="The old one", ends="2026-11-30")
    assert fee_on_page(conn, "anthem", "99213") == (9000, "2026-11-30", None), "nothing followed it yet"
    new = give(conn, whom("anthem", "plan"), {"99213": 9900}, name="The new one", starts="2026-12-01")
    r = next(r for r in page(conn, "anthem", "contract")["rows"] if (r["code"], r["clinician"]) == ("99213", "physician"))
    assert (r["contract_cents"], r["contract_until"], r["contract_held_cents"]) == (9900, None, 9000) and r["contract_lines"] > 20
    assert r["against_cents"] == 9000, "what the percent beside it is of"
    assert fee_on_page(conn, "anthem", "99213", "pa_np") == (8415, None, 7650)
    # a payment under the new one: then both are the same
    paid(conn, "anthem", "99213", 9900, "2026-12-04", 1)
    assert fee_on_page(conn, "anthem", "99213") == (9900, None, None)
    # the new one ends too, today being its last day, and is taken away: back to the old one's
    contracts.end(conn, new, world.TODAY)
    assert fee_on_page(conn, "anthem", "99213") == (9900, None, None), "in force on its last day"
    contracts.end(conn, new, "2026-12-11")
    assert fee_on_page(conn, "anthem", "99213") == (9900, "2026-12-11", None), "the newest that was in force"
    contracts.remove(conn, new, "oda")
    assert fee_on_page(conn, "anthem", "99213") == (9000, "2026-11-30", None)


def test_the_fee_today_is_of_the_contract_that_counts_first_today(conn):
    """The plan's own contract ended in June and the insurer's goes on: today's fee is the insurer's. Where the insurer's has none for the code, the
    plan's own was the last; and of two that ended on one day it is the one that counted first."""
    give(conn, whom("maple", "plan"), {"99213": 7200, "17000": 6000}, name="Its own", ends="2026-06-30")
    wide = give(conn, whom("maple"), {"99213": 7000}, name="The insurer's")
    assert fee_on_page(conn, "maple", "99213") == (7000, None, None)
    assert fee_on_page(conn, "maple", "17000") == (6000, "2026-06-30", None)
    contracts.end(conn, wide, "2026-06-30")
    assert fee_on_page(conn, "maple", "99213") == (7200, "2026-06-30", None)
    contracts.end(conn, wide, "2026-07-31")
    assert fee_on_page(conn, "maple", "99213") == (7000, "2026-07-31", None)
    # one that starts later agrees nothing yet, and a draft nothing at all
    give(conn, whom("maple", "plan"), {"99213": 8000}, name="Next week's", starts="2026-12-19")
    give(conn, whom("maple", "plan"), {"99213": 8100}, name="A draft", starts="2026-08-01", use=False)
    assert fee_on_page(conn, "maple", "99213") == (7000, "2026-07-31", None)


def test_the_last_fee_was_in_force_though_no_payment_was_checked(conn):
    """A code paid only before the contract's first day: its fee is shown all the same, with its last day; but nothing is compared with it."""
    give(conn, whom("cedar", "plan"), {"17110": 9000}, name="Cedar's", ends="2026-11-30")
    rows = [r for r in page(conn, "cedar", "contract")["rows"] + page(conn, "cedar", "contract")["apart"] if r["contract_cents"]]
    assert not rows, "the practice is what the test says it is: cedar is never paid for this code"
    give(conn, whom("anthem", "plan"), {"99213": 9000}, name="Anthem's", starts="2026-12-01", ends="2026-12-02")
    r = next(r for r in page(conn, "anthem", "contract")["rows"] if (r["code"], r["clinician"]) == ("99213", "physician"))
    assert (r["contract_cents"], r["contract_until"], r["contract_held_cents"], r["contract_lines"]) == (9000, "2026-12-02", None, 0)
    assert (r["against_cents"], r["pct"], r["gain_cents"]) == (None, None, None)


def test_a_percent_of_the_year_of_service_ends_with_the_last_year_that_has_a_fee(conn, monkeypatch):
    """100 percent of Medicare's fee of the year of service. In January Medicare's new fees are not on file yet: the last fee is December's."""
    this = give(conn, whom("maple"), pct=100, medicare_year="")
    now, until, held = fee_on_page(conn, "maple", "99213")
    assert now and (until, held) == (None, None)
    monkeypatch.setattr(contracts.runtime, "practice_today", lambda: "2028-01-05")
    assert "2028" not in contracts.mpfs.MPFS_YEARS, "the practice is what the test says it is"
    later, until, held = fee_on_page(conn, "maple", "99213")
    assert later and until == max(contracts.mpfs.MPFS_YEARS) + "-12-31" and held in (None, now)
    contracts.end(conn, this, "2026-06-30")
    assert fee_on_page(conn, "maple", "99213")[:2] == (now, "2026-06-30")


def test_a_clinician_nobody_names_has_the_lower_fee_on_a_contract_that_ended_too(conn):
    give(conn, whom("maple"), {"99213": 7200}, ends="2026-11-30")
    assert fee_on_page(conn, "maple", "99213", "unnamed")[:2] == (6120, "2026-11-30") and fee_on_page(conn, "maple", "99213")[:2] == (7200, "2026-11-30")


# ======================================================================================================================= the edges of the check
def test_a_contract_is_in_force_on_its_last_day(conn):
    this = give(conn, whom("maple"), AGREED, ends=world.TODAY)
    assert (seen(conn, this)["state"], page(conn, "maple")["contracts"][0]["contract_state"]) == ("now", "now")
    contracts.end(conn, this, "2026-12-11")
    assert seen(conn, this)["state"] == "past"
    # of one day, today
    assert seen(conn, give(conn, whom("anthem"), AGREED, starts=world.TODAY, ends=world.TODAY))["state"] == "now"


def test_a_percent_is_of_medicares_fee_for_the_place_and_for_the_states_of_the_plan(conn):
    """The build has no Medicare fee on a row of few payments. In a facility Medicare pays a clinician less, and of a row whose offices nobody knows
    the plan's own states count, not the practice's."""
    office = {state: i for i, state in conn.execute("SELECT office_id, state FROM imap_offices")}
    states = {world.OFFICES[l.office][1] for l in world.lines() if l.plan == "humana" and l.office}
    assert states == {"KY"} and office.keys() == {"KY", "IN"}, "the practice is what the test says it is"
    paid(conn, "humana", "11104", 3000, "2026-05-05", place="facility", office=office["KY"])
    paid(conn, "humana", "11402", 9000, "2026-05-05")
    fee = {(r["code"], r["place"]): r["fee_cents"] for r in one(conn, give(conn, whom("humana", "plan"), pct=100))["rows"]}
    kentucky = [medicare_amount("2026", "KY", code, facility=inside) for code, inside in (("11104", True), ("11402", False))]
    assert [fee["11104", "facility"], fee["11402", "office"]] == kentucky
    assert kentucky[0] != medicare_amount("2026", "KY", "11104") and kentucky[1] != medicare_amount("2026", "IN", "11402")


def test_of_two_amounts_paid_as_often_the_higher_is_the_usual_one(conn):
    for per, n in ((5000, 2), (6000, 2), (7000, 1)):
        paid(conn, "humana", "11104", per, "2026-05-05", n)
    row = next(r for r in one(conn, give(conn, whom("humana", "plan"), {"11104": 8000}))["rows"] if r["code"] == "11104")
    assert (row["usual_cents"], row["lines"], row["fee_cents"]) == (6000, 5, 8000)


def test_the_page_names_so_many_codes_without_a_fee_and_counts_them_all(conn):
    more = contracts.WITHOUT_MAX + 3
    for i in range(more):
        paid(conn, "humana", str(20000 + i), 10 ** 6 + i, "2026-05-05")
    got = one(conn, give(conn, whom("humana", "plan"), {"99998": 100}))
    assert got["without_n"] > more and got["nowhere_n"] == got["without_n"] and len(got["without"]) == contracts.WITHOUT_MAX
    assert [r["code"] for r in got["without"]] == [str(20000 + i) for i in reversed(range(3, more))], "the most allowed first"


def test_a_drug_held_to_the_practices_own_charge_is_counted_with_the_codes_that_are(conn):
    """The contract agrees more for a dose than the practice asks. A code with such a fee and no payment since the contract began is none of them."""
    drug = next(c for c in world.tables()["imap_cells"] if (c["plan_id"], c["code"]) == (world.MAPLE, "J3301"))
    charge = drug["year_charge_cents"] // drug["year_units"]
    paid(conn, "maple", "J3301", charge - 50, "2026-05-05", 2, charge=charge, clinician=drug["clinician"], group="drugs")
    give(conn, whom("maple", "plan"), {"J3301": charge + 100})
    got = page(conn, "maple", "contract")
    assert got["plan"]["at_charge_n"] == 1 and got["plan"]["gain_cents"] > 0
    assert next(r for r in got["apart"] if r["code"] == "J3301")["at_charge"]
    row = next(p for i in read.list_answer(conn, against="contract", show="all")["insurers"] for p in i["plans"] if p["plan_id"] == world.MAPLE)
    assert row["at_charge_n"] == 1
    paid(conn, "anthem", "11104", 4000, "2026-12-05")
    give(conn, whom("anthem", "plan"), {"99213": 10 ** 5, "11104": 5000}, starts="2026-12-01")
    got = page(conn, "anthem", "contract")
    assert (got["plan"]["at_charge_n"], got["plan"]["compared_codes"]) == (0, 1)
