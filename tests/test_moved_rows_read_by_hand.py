"""
The rows of the list whose amount or step changed with rules 2.23, each read against its own remittance and EMA line (29 Dec 2026).

- A claim refused whole in the patient's name because the drug's authorization was turned down (PR-39) told the biller to bill the patient,
  and to undo EMA's write-off of G2211 to bill that too. The authorization is looked up first, and a G2211 EMA wrote off is not billed.
- Refusals known only from EMA counted a line the payer had priced (its price reduction posted, nothing paid) as refused: that price is the
  patient's copay or deductible. Beside a refused line it is no part of what the payer is asked for; alone, the page says what EMA shows.

Invented patients, claims, checks and amounts only, on the server's file store and on the compact image.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from remitwatch import flags, states, story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import _env, P, S, SVC, W, D, first_payer, late  # noqa: F401
from tests.test_states import adj, charge, pay

LINK, PLAN = F.link_no(8), "BLUE CROSS TEST"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path, monkeypatch, _env):  # noqa: F811
    x = W(request.param, tmp_path, monkeypatch)
    yield x
    x.close()


def _page(w, f, today):
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    got = story.explain(w.conn, f["finding_id"], today=today)
    w.conn.row_factory = was
    got = got.get("explain") or got
    return got, got["next_step"], " ".join([got["next_step"]["action"], *got["next_step"]["steps"]])


# ------------------------------------------------------------------------------------------------ an authorization turned down
def _injection(w, *, why="39", g2211_off=True, today="2026-05-20"):
    """The plan refuses the claim whole on Apr 1: the visit priced (its copay), the drug and its injection for the authorization, and G2211
    as not covered; EMA wrote G2211 off the day it posted the answer, or left it open."""
    first_payer(w, 8, paid_on="2026-04-01", status="4", payer=PLAN, lines=[
        (S, "99212", 90, 0, [("CO", "45", 50), ("PR", "3", 40)]), (S, "96372", 30, 0, [("PR", why, 30)]),
        (S, "J1234", 12, 0, [("PR", why, 12)]), (S, "G2211", 25, 0, [("PR", "204", 25)])])
    kw = dict(patient=2, primary=P["bcbs"], status="Denied")
    on = D(2026, 4, 3)
    rows = [charge(LINK, cpt=c, amount=a, **kw) for c, a in (("99212", 90), ("96372", 30), ("J1234", 12), ("G2211", 25))]
    rows += [pay(LINK, F.check_no(108), 0, cpt=c, posted=on, payer=P["bcbs"], **kw) for c in ("99212", "96372", "J1234", "G2211")]
    rows += [adj(LINK, "CO-45", 50, cpt="99212", posted=on, contractual=True, payer=P["bcbs"], **kw)]
    if g2211_off:
        rows += [adj(LINK, "PR-204", 25, cpt="G2211", posted=on, payer=P["bcbs"], **kw)]
    w.load(rows + [late(D(2026, 5, 15))])
    w.run(today)
    (f,) = w.items("signal = 'CLAIM_DENIED_UNPAID' AND COALESCE(stale, 0) = 0")
    return f, *_page(w, f, today)


def test_an_authorization_turned_down_is_looked_up_before_the_patient_is_billed(w):
    f, got, step, words = _injection(w)
    assert (f["work_state"], f["state_rule"], f["shortfall_cents"]) == ("work_now", "bill_patient_denial", 4200), (f["state_basis"], f["shortfall_cents"])
    assert "look for its authorization first" in f["state_basis"] and "PR-204" not in f["state_basis"], f["state_basis"]
    assert step["action"].startswith("Look for the authorization of 96372 and J1234 first"), step["action"]
    assert "Bill the patient $42.00 only if there is none" in step["action"] and step["expected_cents"] == 4200, step["action"]
    assert step["ask_first"] == "authorization" and step["buttons"][0] == "mark_sent", (step.get("ask_first"), step["buttons"])
    assert flags.BILL not in flags.keys_of(f), "no red box says to bill the patient while the page says to look first"
    assert step["deadline"] and "next statement" not in (step["basis"] or ""), (step["deadline"], step["basis"])
    # what EMA wrote off (G2211, which the rules never ask for alone) stays off, and no line says to undo it
    assert "reverse" not in words and "$67.00" not in words, words
    if w.kind == "file":
        assert f["page_step"] == step["action"]


def test_a_g2211_ema_still_shows_open_goes_on_the_bill_with_the_rest(w):
    f, _got, step, _words = _injection(w, why="40", g2211_off=False)
    assert (f["state_rule"], f["shortfall_cents"]) == ("bill_patient_denial", 6700), (f["state_basis"], f["shortfall_cents"])
    assert step["action"].startswith("Bill the patient $67.00") and step["deadline"] is None, step["action"]
    assert flags.BILL in flags.keys_of(f)


@pytest.mark.parametrize("why", ["39", "197", "198", "15", "210"])
def test_every_reason_that_names_an_authorization_asks_for_it_first(why):
    assert states.ask_before_bill({"item": {"carc": why, "payer_group": "Test Plan"}, "r835": {"rows": []}}, {"cents": 100}) == {"ask": "authorization"}


# -------------------------------------------------------------------------------------- priced and nothing paid, in EMA alone
def _ema_only(w, *, refused=True, today="2026-06-20", second=None):
    """No remittance on file: EMA posts the plan's answer of Apr 3 to the injection (11900) with its price reduction and $0 paid, and (where
    `refused`) a $0 with no reason on the visit beside it, whose line the A/R calls Denied."""
    on, PRICED = D(2026, 4, 3), dict(patient=2, primary=P["commercial"], status="Denied", secondary=second)
    rows = [charge(LINK, cpt="11900", amount=60, payer=P["commercial"], **PRICED), pay(LINK, "PAPER-8", 0, cpt="11900", posted=on, payer=P["commercial"], **PRICED),
            adj(LINK, "CO-45", 14, cpt="11900", posted=on, contractual=True, payer=P["commercial"], **PRICED)]
    ar_rows = []
    if refused:
        rows += [charge(LINK, cpt="99212", amount=55, payer=P["commercial"], **PRICED), pay(LINK, "PAPER-8", 0, cpt="99212", posted=on, payer=P["commercial"], **PRICED)]
        ar_rows = [F.ar_row(claim=F.claim_id(8), link=LINK, cpt="99212", svc=SVC, patient=2, primary=P["commercial"], status="Denied", current=0, denial=55.0,
                            aging=on)]
    w.load(rows + [late(D(2026, 6, 15))], ar_rows=ar_rows or None)
    w.run(today)
    return [f for f in w.items("signal = 'EMA_DENIED' AND COALESCE(stale, 0) = 0")], today


def test_a_line_the_payer_priced_is_no_part_of_the_refusal_beside_it(w):
    got, today = _ema_only(w)
    (f,) = got
    ev = json.loads(f["evidence"])
    assert [x[0] for x in ev["lines"]] == ["99212"] and ev["priced_beside"] == [["11900", 4600]], ev
    assert f["shortfall_cents"] <= 5500 and "11900" not in f["title"], (f["shortfall_cents"], f["title"])
    _got, _step, words = _page(w, f, today)
    assert "EMA shows 11900 priced at $46.00 with nothing paid" in words and "copay or deductible" in words, words


@pytest.mark.parametrize("second, whom", [(None, "bill the patient's second insurance with that EOB, or the patient if there is none"),
                                          ("COMMERCIAL - CONFIRM PLAN", "bill the patient's second insurance with that EOB, or the patient if there is none"),
                                          ("ROCK VALLEY MEDICARE SUPPLEMENT", "send ROCK VALLEY MEDICARE SUPPLEMENT the claim with that EOB")],
                         ids=["no second insurer", "a stand-in for one", "a second insurer"])
def test_a_claim_the_payer_priced_whole_says_what_ema_shows(w, second, whom):
    got, today = _ema_only(w, refused=False, second=second)
    (f,) = got
    ev = json.loads(f["evidence"])
    assert [x[0] for x in ev["lines"]] == ["11900"] and ev["priced"] == 4600 and "priced_beside" not in ev, ev
    assert "priced it and paid nothing" in f["title"] and "refused" not in f["title"].lower(), f["title"]
    x, step, words = _page(w, f, today)
    assert "refused" not in x["verdict"]["sentence"] and "$46.00" in x["verdict"]["sentence"], x["verdict"]["sentence"]
    assert step["action"].startswith("Get the EOB: EMA shows that ") and "priced 11900 at $46.00 and paid nothing" in step["action"], step["action"]
    assert "copay or deductible" in words and "refused 11900" not in words and whom in words, words


# ------------------------------------------------------------------------------------------------ what the page says beside its step
@pytest.mark.parametrize("why", ["39", "40"], ids=["the authorization is looked up first", "a bill to the patient"])
def test_a_page_that_bills_the_patient_leaves_out_what_the_payer_never_pays(w, why):
    """The payer's published rule on G2211 is no step of a bill to the patient; what it needs to pay the drug is one only where something
    goes back to it first."""
    _f, _got, step, said = _injection(w, why=why, g2211_off=False)
    assert step["route"] == "bill_patient" and "ill the patient" in said, said
    assert "published rule" not in said and "Stop reporting G2211" not in said, step["steps"]


@pytest.mark.parametrize("paid", [0, 40], ids=["nothing", "a part"])
def test_a_claim_sent_to_another_insurer_that_paid_nothing_is_not_partly_paid(w, paid):
    """The first insurer said the patient had no coverage; the claim went to another insurer, which paid nothing and asked for the first
    one's EOB. The page led with "Partly paid on claim ...: 0 of 1 units"."""
    sub = F.claim_id(8, sub=18)
    first_payer(w, 8, paid_on="2026-04-01", status="4", payer=PLAN, lines=[(S, "99212", 90, 0, [("PR", "200", 90)])])
    cas = [("PR", "A1", 90)] if not paid else [("CO", "45", 50)]
    first_payer(w, 8, trace=F.check_no(701), paid_on="2026-05-10", payer="HUMANA TEST", pcn=sub, lines=[(S, "99212", 90, paid, cas, {"allowed_cents": paid * 100})])
    w.run("2026-06-10")
    got = w.items("signal = 'CLAIM_DENIED_UNPAID' AND COALESCE(stale, 0) = 0")
    assert "0 of 1 units" not in " ".join(f["hint"] or "" for f in got), got
    if not paid:
        (f,) = got
        assert f["hint"] == f"Billed again on claim {sub}, which paid nothing either", f["hint"]
        assert not _page(w, f, "2026-06-10")[0]["verdict"]["sentence"].startswith("Check first: Partly paid")
