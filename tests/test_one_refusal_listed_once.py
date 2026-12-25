"""One refusal is one row on the billers' list (the read of every item, 24 Dec 2026).

- A remittance printed one service twice, refused for two reasons, and both refusals were rows of their own: together they stayed
  under the line's charge, so the rule that holds a line's items to what it can still owe said nothing.
- A second insurer's two offices each refused the share the first insurer had left: two rows for one share.
- A whole claim's refusal stood beside its visit's own row, from the same answer.
What stays two rows: two units each refused once, two insurers' refusals of one service, and a row a person works.

Everything here is invented. Each test runs on the server's store file and on the compact in-memory store."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import once  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.test_expected_amounts import _ema_line  # noqa: E402

KINDS = ["file", "compact"]
DAY, CODE, LINK = "2026-03-02", "17110", 9021
BILL = "AB12CDEF3"
PLAN, OTHER = "Humana Medicaid", "Anthem / BCBS"


@pytest.fixture(params=KINDS)
def conn(request, tmp_path):
    s = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    s.conn.commit()
    yield s.conn
    s.close()


def ema(conn, charges, *, paid=0, patient=0, contractual=0, balance=None, refused=0, code=CODE, link=LINK):
    """EMA's one line of the service; `refused`: what it took off for a refusal's reason."""
    _ema_line(conn, link, code, None, group=PLAN, person=5, svc=DAY, charges=charges)
    conn.execute("UPDATE ema_lines SET ins_paid=?, pat_paid_joined=?, contractual=?, balance=?, noncontractual=?, nonroutine=? WHERE link=? AND cpt=?",
                 (paid, patient, contractual, charges if balance is None else balance, refused, refused, link, code))
    conn.commit()


def refusal(fid, cents, *, charge=18000, on="2026-04-10", carc="252", payer=PLAN, code=CODE, status="open", ev=None, sub="C024", **more):
    return dict({"finding_id": fid, "signal": "DENIED_MISSING_INFO", "category": "denial", "status": status, "stale": 0, "line_key": "L" + fid,
                 "ema_link": LINK, "service_date": DAY, "procedure_code": code, "charge_cents": charge, "shortfall_cents": cents, "carc": carc,
                 "payment_date": on, "payer_group": payer, "payer_name": payer, "patient_control_number": BILL + sub,
                 "evidence": json.dumps(ev or {})}, **more)


def after(items, conn, **states):
    got = {f["finding_id"]: dict({"work_state": "work_now", "rule": "open"}, **states.get(f["finding_id"], {})) for f in items}
    once.listed_once(items, got, "2026-07-01", conn)
    return {k: (v["work_state"], v.get("listed_under")) for k, v in got.items()}


LISTED = ("work_now", None)


def test_a_service_printed_twice_on_one_remittance_is_one_row_the_one_that_asks_for_something(conn):
    """One 17110 sent once ($180.00); the plan's answer prints it twice, refused for late filing and for a missing document, at
    its usual $60.00 each: $120.00 together, under the charge. One row, the one that says what to send."""
    ema(conn, 18000)
    items = [refusal("aa", 6000, carc="29"), refusal("bb", 6000, carc="252")]
    assert after(items, conn) == {"bb": LISTED, "aa": ("waiting", "bb")}


def test_an_answer_given_again_leaves_the_newest_ones_row(conn):
    ema(conn, 18000)
    items = [refusal("aa", 6000, on="2026-04-10"), refusal("bb", 5000, on="2026-05-20", carc="16", sub="C031")]
    assert after(items, conn) == {"bb": LISTED, "aa": ("waiting", "bb")}


@pytest.mark.parametrize("charges, unit", [(36000, 18000), (35990, 18000)])
def test_two_units_each_refused_once_stay_two_rows(conn, charges, unit):
    """Two lesions, each billed at $180.00 and refused; EMA's one line holds both (its own total a few cents off)."""
    ema(conn, charges)
    items = [refusal("aa", 6000, charge=unit), refusal("bb", 6000, charge=unit, carc="16")]
    assert after(items, conn) == {"aa": LISTED, "bb": LISTED}


def test_three_answers_to_two_units_leave_two_rows(conn):
    ema(conn, 36000)
    items = [refusal("aa", 6000, on="2026-04-10"), refusal("bb", 6000, on="2026-05-20"), refusal("cc", 6000, on="2026-05-20", carc="16")]
    got = after(items, conn)
    assert sorted(v for v in got.values()) == sorted([LISTED, LISTED, ("waiting", max(k for k, v in got.items() if v == LISTED))]), got
    assert got["aa"][0] == "waiting", got          # (the older answer of the two that say the same)


def test_two_companies_refusals_of_one_service_are_two_pieces_of_work(conn):
    """The first insurer refused the visit, then the second refused it too: each has its own answer to give, up to what the line
    can still be owed."""
    ema(conn, 18000)
    items = [refusal("aa", 6000, payer=OTHER, sub="C017"), refusal("bb", 5000, on="2026-05-20")]
    assert after(items, conn) == {"aa": LISTED, "bb": LISTED}


SHARE = {"archive_rule": {"rule": "other_payer_paid_first", "patient_share_left_cents": 3500}}
SHARE2 = {"second_share": {"left_cents": 3500, "first_payer": "Aetna"}}


@pytest.mark.parametrize("first, second", [(SHARE, SHARE2), (SHARE2, SHARE), (SHARE, SHARE)])
def test_one_share_refused_by_two_offices_of_the_second_plan_is_one_row(conn, first, second):
    """Aetna left a $35.00 copay. Two administrators of the second plan each refused it, two days apart, each for the whole share:
    one row, the newest answer's. (EMA charges $223.65 for the visit: two charges together are more than one, or not, as each
    office was sent the visit alone.)"""
    ema(conn, 22365, paid=5896, contractual=12969, balance=3500)
    items = [refusal("aa", 3500, charge=9000, on="2026-04-03", carc="96", payer="UMR", ev=first),
             refusal("bb", 3500, charge=9000, on="2026-04-05", carc="228", payer="Wausau", ev=second)]
    assert after(items, conn) == {"bb": LISTED, "aa": ("waiting", "bb")}


def test_two_parts_of_a_share_refused_apart_stay_two_rows(conn):
    """The $35.00 share refused in two parts, $15.00 and $20.00: together they are the share, each its own refusal."""
    ema(conn, 22365, paid=5896, contractual=12969, balance=3500)
    items = [refusal("aa", 1500, charge=9000, payer="UMR", ev=SHARE), refusal("bb", 2000, charge=9000, payer="Wausau", ev=SHARE)]
    assert after(items, conn) == {"aa": LISTED, "bb": LISTED}


def own(cents):
    """One lesion's own share, as detection keeps it where the first insurer left each line its own."""
    return {"second_share": {"left_cents": cents, "share_cents": cents, "by_line": True}, **{"archive_rule": dict(SHARE["archive_rule"], patient_share_left_cents=cents)}}


@pytest.mark.parametrize("balance", [6000, 0], ids=["open", "written_off"])
def test_two_lesions_one_answer_refused_keep_their_own_shares(conn, balance):
    """Two lesions, $40.00 and $20.00 left, and the second plan refused both on one remittance: $60.00 of work on two rows, whether
    EMA's line still shows it or took it off for the refusal's reason (never compared with one lesion's share)."""
    ema(conn, 30000, paid=18000, contractual=6000, balance=balance, refused=6000 - balance)
    items = [refusal("aa", 4000, charge=15000, payer="UMR", ev=own(4000)), refusal("bb", 2000, charge=15000, payer="UMR", ev=own(2000))]
    assert after(items, conn) == {"aa": LISTED, "bb": LISTED}


@pytest.mark.parametrize("plans", [("UMR", "Wausau"), ("UMR", "UMR")], ids=["two_plans", "one_plan"])
def test_two_lesions_refused_again_leave_the_newest_answers_two_rows(conn, plans):
    """The two lesions' shares refused on one remittance, and both again on the next, by another plan or the same: the newest answer's
    two rows stay, and the two older ones wait (together they ask for $120.00 where $60.00 was left)."""
    ema(conn, 30000, paid=18000, contractual=6000, balance=6000)
    items = [refusal(f"{n}{i}", cents, charge=5000, on=on, payer=plan, sub=sub, ev=own(cents))
             for n, on, sub, plan in (("a", "2026-04-10", "C024", plans[0]), ("b", "2026-05-20", "C031", plans[1])) for i, cents in enumerate((4000, 2000))]
    got = after(items, conn)
    assert {k: v[0] for k, v in got.items()} == {"a0": "waiting", "a1": "waiting", "b0": "work_now", "b1": "work_now"}, got


def test_a_plan_that_refused_one_of_two_lesions_shares_stands_for_that_one(conn):
    """One plan refused both lesions' shares, $40.00 and $20.00, and another plan has refused the $20.00 since: the newest answer's row and
    the $40.00 are the $60.00 that was left, and the older $20.00 waits."""
    ema(conn, 30000, paid=18000, contractual=6000, balance=6000)
    items = [refusal("a0", 4000, charge=5000, on="2026-04-10", payer="UMR", ev=own(4000)), refusal("a1", 2000, charge=5000, on="2026-04-10", payer="UMR", ev=own(2000)),
             refusal("bb", 2000, charge=5000, on="2026-05-20", payer="Wausau", sub="C031", ev=own(2000))]
    assert after(items, conn) == {"a0": LISTED, "a1": ("waiting", "bb"), "bb": LISTED}


@pytest.mark.parametrize("balance", [5000, None], ids=["ema", "no_ema"])
def test_a_second_lesion_refused_on_a_later_answer_is_a_row_of_its_own(conn, balance):
    """One lesion's last $20.00 refused, then the other one's $30.00 on a claim of its own, by the same plan: detection has told the two
    apart, and EMA's line, where there is one, holds both. Two rows, though neither share alone is $50.00. Another plan that refused
    the $30.00 before is the same money: its row waits, and the $20.00 stays."""
    if balance:
        ema(conn, 30000, paid=19000, contractual=6000, balance=balance)
    link = {} if balance else {"ema_link": None}
    items = [refusal("aa", 2000, charge=9000, on="2026-05-01", payer="UMR", ev=own(2000), **link),
             refusal("bb", 3000, charge=9000, on="2026-05-20", payer="UMR", sub="C031", ev=own(3000), **link)]
    assert after(items, conn) == {"aa": LISTED, "bb": LISTED}
    items.append(refusal("cc", 3000, charge=9000, on="2026-04-20", payer="Wausau", sub="C031", ev=own(3000), **link))
    assert after(items, conn) == {"aa": LISTED, "bb": LISTED, "cc": ("waiting", "bb")}


@pytest.mark.parametrize("balance, refused, rows", [(1500, 0, 1), (3000, 0, 2), (2950, 0, 2), (1500, 1500, 2), (0, 0, 2)],
                         ids=["one_open", "both_open", "a_few_cents_off", "one_written_off", "closed"])
def test_two_units_one_answer_refused_are_as_many_rows_as_the_line_still_holds(conn, balance, refused, rows):
    """Two units, $15.00 of each left, and the second plan refused both on one answer. EMA's line shows only $15.00 still open: one
    unit's share is settled and one row is left. Where the line holds both, or took the other off for the refusal (money a denial can
    still bring back), or is closed and says nothing, both stay."""
    ema(conn, 37400, paid=12000, contractual=22400, balance=balance, refused=refused)
    items = [refusal("aa", 1500, charge=18700, payer="UMR", ev=own(1500)), refusal("bb", 1500, charge=18700, payer="UMR", ev=own(1500))]
    got = after(items, conn)
    assert got["bb"] == LISTED and got["aa"] == (LISTED if rows == 2 else ("waiting", "bb")), got


@pytest.mark.parametrize("person", ["in_progress", "appealed", "state"])
def test_a_row_a_person_works_is_never_put_away(conn, person):
    ema(conn, 18000)
    items = [refusal("aa", 6000, carc="29", status="open" if person == "state" else person), refusal("bb", 6000)]
    got = after(items, conn, **({"aa": {"person": True}} if person == "state" else {}))
    assert got["aa"] == LISTED, got


def test_with_no_line_of_emas_a_repeat_by_one_company_says_nothing_of_the_units(conn):
    """No EMA line says how many were billed: two refusals of one code may be two lesions. Both stay."""
    items = [refusal("aa", 6000, ema_link=None), refusal("bb", 6000, carc="16", ema_link=None)]
    assert after(items, conn) == {"aa": LISTED, "bb": LISTED}


# ------------------------------------------------------------------------------------------- the claim beside its lines
VISIT, ADD_ON, CHANGED = "99214", "G2211", "96910"


def whole(cents=8800, *, on="2026-04-10", codes=(VISIT, ADD_ON), alone=(ADD_ON,), never=(), rates=None, payer=OTHER, **more):
    ev = {"codes": list(codes), "unpaid": [[c, DAY] for c in codes], "not_pursued_alone": [[c, DAY] for c in alone],
          "rate_expected": rates if rates is not None else {f"{VISIT} {DAY}": 6400, f"{ADD_ON} {DAY}": 2400}}
    if never:
        ev["never_paid"] = list(never)
    return dict(refusal("ww", cents, charge=25000, on=on, carc="97", payer=payer, code=None, ev=ev, sub="C017"), signal="CLAIM_DENIED_UNPAID",
                line_key=None, **more)


def visit(cents=6400, *, fid="vv", on="2026-04-10", code=VISIT, payer=OTHER, **more):
    return dict(refusal(fid, cents, charge=22000, on=on, carc="97", payer=payer, code=code, sub="C017"), signal="CODE_CHANGED", **more)


@pytest.mark.parametrize("alone, never", [((ADD_ON,), ()), ((), (ADD_ON,))])
def test_a_whole_claims_refusal_waits_under_its_visits_own_row(conn, alone, never):
    """One answer refused a visit and its add-on (G2211). The visit has a row of its own, which says what to do; the claim's row
    held the same $64.00 and the add-on nobody pursues alone."""
    ema(conn, 22000, code=VISIT)
    assert after([whole(alone=alone, never=never), visit()], conn) == {"vv": LISTED, "ww": ("waiting", "vv")}


@pytest.mark.parametrize("what", ["an older answer's row", "another payer's row", "a service with no row", "a service nothing prices", "less money",
                                  "a person's row"])
def test_a_whole_claims_refusal_stays_where_its_lines_rows_do_not_carry_it(conn, what):
    ema(conn, 22000, code=VISIT)
    claim, line = whole(), visit()
    if what == "an older answer's row":
        line = visit(on="2026-04-01")
    elif what == "another payer's row":
        line = visit(payer=PLAN)
    elif what == "a service with no row":
        claim = whole(codes=(VISIT, ADD_ON, "11102"), rates={f"{VISIT} {DAY}": 6400, f"{ADD_ON} {DAY}": 2400, f"11102 {DAY}": 9000}, cents=17800)
    elif what == "a service nothing prices":
        claim = whole(codes=(VISIT, ADD_ON, "99070"))           # (its supply has no price on file, and no row of its own)
    elif what == "less money":
        claim = whole(cents=15200, rates={f"{VISIT} {DAY}": 12800, f"{ADD_ON} {DAY}": 2400})        # (two visits refused, one with a row)
    else:
        claim = whole(status="in_progress")
    assert after([claim, line], conn)["ww"] == LISTED



@pytest.mark.parametrize("worked, kept", [((), "w3"), (("w1",), "w1"), (("w2",), "w2"), (("w1", "w2"), "w2")],
                         ids=["nobody works one", "the first worked", "the second worked", "both older ones worked"])
def test_a_whole_claim_refused_three_times_is_one_row_the_one_a_person_works(conn, worked, kept):
    """Three refusals of one whole claim: the newest carries it, unless a person works an older one. Every other row nobody works waits under
    the row that stays, never under one that waits itself; a second row a person works stays theirs."""
    items = [refusal(fid, 9000, on=on, carc="16", code=None, ev={"codes": ["99213", "17110"]}, signal="CLAIM_DENIED_UNPAID", line_key=None, claim_key="C" + fid,
                     status="appealed" if fid in worked else "open") for fid, on in (("w1", "2026-04-10"), ("w2", "2026-05-10"), ("w3", "2026-06-10"))]
    got = after(items, conn)
    assert got == {fid: LISTED if fid == kept or fid in worked else ("waiting", kept) for fid in ("w1", "w2", "w3")}, got


def test_a_whole_claims_refusal_by_another_insurer_is_not_put_under_the_one_a_person_works(conn):
    whole = dict(carc="16", code=None, ev={"codes": ["99213"]}, signal="CLAIM_DENIED_UNPAID", line_key=None)
    items = [refusal("w1", 9000, on="2026-04-10", status="appealed", claim_key="C1", **whole),
             refusal("w2", 9000, on="2026-05-10", payer=OTHER, claim_key="C2", **whole)]
    assert after(items, conn) == {"w1": LISTED, "w2": LISTED}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
