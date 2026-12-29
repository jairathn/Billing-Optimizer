"""
The trace (remitwatch.hindsight): the net under the named rules. Activity of a handled-evidence kind since an item's
listing evidence holds the item only while it waits for the answer to that activity (the owner, 2 Dec 2026: "If a payer
denied something, it got worked, and the payer denied it again, just because it was worked once doesn't mean it never
needs to be worked again"):
- worked, then denied again: Work now at once, with the new answer and the next step;
- worked, then partly paid: Work now for the rest;
- worked and nothing since: Waiting, visible with its dollars and the day it comes back, and Work now on that day;
- worked twice and denied twice the same way: still listed.
Every open item carries what the trace checked and found (the drawer's block); the miss record names the items that
left the list on evidence dated before they were listed, and the items people closed as already worked or paid.

Every row is invented (tests/ema_fixtures.py, the builders of tests/test_ema_wiring.py). Each case runs on the server's
file store and on the serverless compact image (a store held in memory, as cloud.py makes it).
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import api, hindsight, report, selfcheck, states, story
from remitwatch import ema_ledger as el
from remitwatch import ema_reports as er
from remitwatch.store import Store
from tests.test_ema_wiring import (D, F, S, SALT_HEX, SVC, _env, adj, charge, denial_world, items, load, pay, remit,  # noqa: F401  (_env: autouse)
                                   run)

ANSWER = "2026-04-20"           # the payer's next answer, after the activity of Apr 10


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def world(kind, tmp_path, monkeypatch):
    """A store of the kind asked for and its posting ledger."""
    if kind == "compact":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
        s = Store(":memory:", compact=True)
    else:
        s = Store(str(tmp_path / "store.sqlite"))
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / f"ledger_{kind}.sqlite"))
    yield s, lg
    lg.close()
    s.close()


def open_denial(store, ledger, tmp_path, extra=(), *, svc=SVC, denied_on="2026-03-28", posted=D(2026, 3, 31), as_of=D(2026, 5, 1),
                aging=D(2026, 4, 25), reason="16"):
    """Claim 1 (EMA claim 1): a 99213 charged $150, denied by Blue Cross on Mar 28 (835 trace 1, paid $0, CO-16). EMA
    posted the $0 answer on Mar 31 and left the $150 open. A later charge on EMA claim 99 carries Production's as_of to
    May 1. The A/R pairs claim 1 with EMA claim 1. (The keywords move the service, the denial and the reports' dates, and
    the denial's reason: CO-50, medical necessity, is an appeal with the visit note.)"""
    remit(store, trace=F.check_no(1), paid_on=denied_on,
          claims=[{"pcn": F.claim_id(1), "lines": [(svc.isoformat(), "99213", 150, 0, [("CO", reason, 150)])]}])
    rows = [charge(F.link_no(1), svc=svc), pay(F.link_no(1), F.check_no(1), 0, svc=svc, posted=posted),
            charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=as_of, status="Payment Pending")]
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=0, aging=aging, svc=svc)]
    load(store, ledger, tmp_path, rows + list(extra), ar)


def newer(store, ledger, tmp_path, day, extra=()):
    """EMA's next Production report, of `day`: claim 1 as open_denial left it, with `extra` and nothing done since. "Nothing settled it by
    the day it came back" is a fact only on reports that run to that day (remitwatch.silence, 29 Dec 2026)."""
    load(store, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 3, 31)), *extra,
                                   charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=day, status="Payment Pending")])


def worked(link_no: int = 1, posted=D(2026, 4, 10), cents: float = 20, svc=SVC):
    """The activity: a contractual adjustment EMA posted on the line after the denial (a handled-evidence kind)."""
    return adj(F.link_no(link_no), "CO-45", cents, posted=posted, contractual=True, svc=svc)


def denied_again(store, paid_on: str = ANSWER, reason: str = "16", paid: float = 0):
    """Blue Cross answers the same service again: a denial, or a part payment with the rest denied."""
    adjs = [("CO", reason, 150 - paid)] if not paid else [("CO", "45", 40), ("CO", reason, 150 - paid - 40)]
    remit(store, trace=f"55500{paid_on[-2:]}{reason}", paid_on=paid_on,
          claims=[{"pcn": F.claim_id(1), "lines": [(S, "99213", 150, paid, adjs)]}])


def service_items(store, svc=S):
    return [i for i in items(store, "signal != 'NOT_SENT'") if i["service_date"] == svc and i["status"] in ("open", "in_progress", "appealed")
            and not i["stale"]]


def the_item(store, svc=S):
    got = [i for i in service_items(store, svc) if i["state_rule"] in hindsight.RULES]
    assert len(got) == 1, [(i["signal"], i["work_state"], i["state_rule"]) for i in service_items(store)]
    return got[0]


# ------------------------------------------------------------------------------------------- worked once is never done
def listed_at_once(store):
    """The service's open items after a payer's newer answer: on Work now, none held or closed by the trace."""
    got = service_items(store)
    assert got and all(i["work_state"] == "work_now" and i["state_rule"] not in (hindsight.RULE, hindsight.RULE_SETTLED)
                       for i in got), [(i["signal"], i["work_state"], i["state_rule"]) for i in got]
    return got


def ema_answer(day, *, paid=0, reason="16", check="PAPER-7"):
    """The payer's answer EMA posted under a check no 835 on file carries: the posting, and its reason that day."""
    rows = [pay(F.link_no(1), check, paid, posted=day)]
    return rows + ([adj(F.link_no(1), f"CO-{reason}", 130 - paid, posted=day)] if reason else [])


def test_worked_and_nothing_since_waits_visibly_and_comes_back_on_its_day(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked()])
    run(store, today="2026-05-03")
    it = the_item(store)
    # held, never dropped: on the Waiting list with its dollars, what was found and the day it comes back
    assert (it["work_state"], it["state_rule"], it["follow_up_on"]) == ("waiting", hindsight.RULE, "2026-06-02")
    assert (it["shortfall_cents"] or it["charge_cents"]) == 15000 and it["ema_balance_cents"] == 13000
    assert it["state_basis"].startswith("Something happened on this claim since Mar 28, 2026: a contractual adjustment of $20.00 "
                                        "(CO-45) posted in EMA on Apr 10, 2026. Check it before working it. It comes back on Jun 2, 2026")
    # a later run keeps the day it started (never a new 30 days each run), and on that day it is Work now again
    run(store, today="2026-05-20")
    assert the_item(store)["follow_up_on"] == "2026-06-02"
    # (EMA's reports end on May 1: nobody can say yet that nothing settled it, so it waits for a newer one)
    run(store, today="2026-06-03")
    (r,) = service_items(store)
    assert (r["work_state"], r["state_rule"]) == ("cant_check", "cant_check_files_end")
    # its page says the same, and neither the page nor the next run starts another wait of 30 days
    st = story.explain(store.conn, r["finding_id"], today="2026-06-03")["state"]
    assert (st["rule"], st["state_basis"]) == (r["state_rule"], r["state_basis"]) and "due by Jun 2, 2026" in st["state_basis"], st
    newer(store, lg, tmp_path, D(2026, 6, 2), [worked()])
    run(store, today="2026-06-03")
    it = the_item(store)
    assert (it["work_state"], it["state_rule"]) == ("work_now", hindsight.RULE_BACK)
    assert it["state_basis"].startswith("Nothing settled it by Jun 2, 2026. Something happened on this claim since Mar 28, 2026")


OLD = D(2024, 11, 1)             # a service whose denial (Nov 20, 2024) has two years for a reconsideration: until Nov 20, 2026


def old_denial(store, lg, tmp_path, worked_on):
    """Blue Cross's denial of Nov 20, 2024 (its last window closes on Nov 20, 2026), worked in EMA on `worked_on`."""
    open_denial(store, lg, tmp_path, [worked(posted=worked_on, svc=OLD)], svc=OLD, denied_on="2024-11-20", posted=D(2024, 11, 22),
                as_of=D(2026, 11, 12), aging=D(2026, 11, 12))


def test_a_held_item_is_back_on_work_now_two_weeks_before_its_last_window_and_never_expires_waiting(world, tmp_path):
    store, lg = world
    old_denial(store, lg, tmp_path, D(2026, 10, 25))
    run(store, today="2026-11-01")
    it = the_item(store, OLD.isoformat())
    assert it["closes_on"] == "2026-11-20"
    # the wait is cut to two weeks before the last window (states.FOLLOW_UP_MARGIN), never 30 days past it
    assert (it["work_state"], it["state_rule"], it["follow_up_on"]) == ("waiting", hindsight.RULE, "2026-11-06")
    assert "It comes back on Nov 6, 2026, two weeks before its deadline of Nov 20, 2026, unless something settles it." in it["state_basis"]
    # on its day it is Work now, and it stays there until the window closes: never from Waiting straight to Expired
    for today in ("2026-11-06", "2026-11-13", "2026-11-20"):
        run(store, today=today)
        it = the_item(store, OLD.isoformat())
        assert (it["work_state"], it["state_rule"]) == ("work_now", hindsight.RULE_BACK), today
        assert it["state_basis"].startswith("Its deadline of Nov 20, 2026 is too near to wait for an answer. Something happened on "
                                            "this claim since Nov 20, 2024"), it["state_basis"]


def test_an_item_whose_last_window_closes_within_two_weeks_is_never_held(world, tmp_path):
    store, lg = world
    old_denial(store, lg, tmp_path, D(2026, 11, 10))
    run(store, today="2026-11-12")
    it = the_item(store, OLD.isoformat())
    assert (it["work_state"], it["state_rule"]) == ("work_now", hindsight.RULE_BACK)
    assert it["state_basis"].startswith("Its deadline of Nov 20, 2026 is too near to wait for an answer. Something happened on this claim "
                                        "since Nov 20, 2024"), it["state_basis"]


def priced_denial(store, lg, tmp_path, rows, *, paid_on="2026-03-28", as_of=D(2026, 5, 1)):
    """Blue Cross's $0 answer of Mar 28 on claim 1, with its own write-down: CO-45 $20.00 and CO-16 $130.00. EMA holds the claim's charge
    and `rows`; nobody has worked it."""
    remit(store, trace=F.check_no(1), paid_on=paid_on,
          claims=[{"pcn": F.claim_id(1), "lines": [(S, "99213", 150, 0, [("CO", "45", 20), ("CO", "16", 130)])]}])
    load(store, lg, tmp_path, [charge(F.link_no(1)), *rows,
                               charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=as_of, status="Payment Pending")],
         [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=130, current=0, aging=D(2026, 4, 25))])


@pytest.mark.parametrize("cents, worked_on", [
    (20, False),        # the answer's own $20.00, posted nine days after it
    (25, True),         # more than the answer carries: somebody's adjustment
])
def test_the_write_down_of_a_zero_answer_posted_without_a_check_is_that_answer(world, tmp_path, cents, worked_on):
    """A $0 answer has no check, so EMA shows its write-down with no payment beside it. It is the insurer's own price, posted a week later,
    and nobody's work: the item said "Worked since the payer's answer" and asked for a second-level appeal of a claim nobody had appealed
    (three of the billers' rows, read by hand on 29 Dec 2026)."""
    store, lg = world
    priced_denial(store, lg, tmp_path, [adj(F.link_no(1), "CO-45", cents, posted=D(2026, 4, 6), contractual=True)])
    run(store, today="2026-05-03")
    (it,) = [i for i in service_items(store) if i["signal"] == "DENIED_MISSING_INFO"]
    assert (it["state_rule"] in hindsight.RULES) is worked_on, (it["work_state"], it["state_rule"], it["state_basis"])
    if not worked_on:
        assert it["work_state"] == "work_now" and "orked since" not in it["state_basis"], it["state_basis"]


@pytest.mark.parametrize("reason, listed", [("", True), ("16", False), ("50", False)])
def test_an_answer_only_ema_shows_that_priced_the_service_replaces_the_refusal(world, tmp_path, reason, listed):
    """EMA posted a later $0 answer of the payer whose remittance is not on file, with a write-down and no reason for refusing: the payer
    processed the service and left the rest. The item still asked for what the first answer had wanted (another insurer's EOB, on one of the
    billers' rows): the newer answer is looked up first, for what EMA holds open. One that refuses again leaves the refusal's own work."""
    store, lg = world
    day = D(2026, 4, 20)
    open_denial(store, lg, tmp_path, [*ema_answer(day, reason=reason), adj(F.link_no(1), "OA-23", 90, posted=day, contractual=True)])
    run(store, today="2026-05-03")
    (it,) = [i for i in service_items(store) if i["signal"] == "DENIED_MISSING_INFO"]
    assert it["work_state"] == "work_now"
    if not listed:
        assert it["state_rule"] not in hindsight.RULES, it["state_basis"]
        return
    assert (it["state_rule"], it["shortfall_cents"]) == (hindsight.RULE_ANSWERED, 6000), (it["state_rule"], it["state_basis"])
    said = story.explain(store.conn, it["finding_id"], today="2026-05-03")["next_step"]["action"]
    assert it["state_basis"] == said == (
        "Anthem / BCBS answered again on Apr 20, 2026, after this refusal: EMA shows $0 paid and $90.00 written down (OA-23), and that "
        "remittance is not on file here. Look it up first. What it left to the patient is billed to the patient ($60.00 is open in EMA); a "
        "new refusal is worked by its own reason.")


@pytest.mark.parametrize("days, worked_on", [(0, False), (3, True)])
def test_a_write_down_ema_posted_with_an_answer_not_on_file_is_that_answer(world, tmp_path, days, worked_on):
    """EMA posted another $0 answer of the payer on Apr 20 whose remittance is not on file, its CO-16 and its CO-45 the same day. The CO-45
    came with it. One posted three days later is somebody's adjustment, as before."""
    store, lg = world
    day = D(2026, 4, 20)
    open_denial(store, lg, tmp_path, [*ema_answer(day), adj(F.link_no(1), "CO-45", 20, posted=day + dt.timedelta(days=days), contractual=True)])
    run(store, today="2026-05-03")
    (it,) = service_items(store)
    assert (it["state_rule"] in hindsight.RULES) is worked_on, (it["work_state"], it["state_rule"], it["state_basis"])
    assert it["work_state"] == ("waiting" if worked_on else "work_now"), (it["work_state"], it["state_basis"])


def test_worked_then_denied_again_is_work_now_at_once_with_the_next_step(world, tmp_path):
    store, lg = world
    # the payer's new denial on an 835: the item rests on that answer, Work now with its next step
    open_denial(store, lg, tmp_path, [worked()])
    denied_again(store)
    run(store, today="2026-05-03")
    (it,) = listed_at_once(store)
    assert it["payment_date"] == ANSWER
    assert story.explain(store.conn, it["finding_id"], today="2026-05-03")["next_step"]["action"]


def test_worked_then_denied_again_in_ema_is_work_now_with_that_answer_and_the_next_step(world, tmp_path):
    store, lg = world
    # the payer's new denial only EMA shows (no 835 on file): the trace's own rule lists it with that answer
    open_denial(store, lg, tmp_path, [worked()] + ema_answer(D(2026, 4, 20)))
    run(store, today="2026-05-03")
    listed_at_once(store)
    it = the_item(store)
    assert (it["work_state"], it["state_rule"]) == ("work_now", hindsight.RULE_ANSWERED)
    assert it["state_basis"] == ("Worked since the payer's answer of Mar 28, 2026 (a contractual adjustment of $20.00 (CO-45) posted in "
                                 "EMA on Apr 10, 2026), and Anthem / BCBS answered again on Apr 20, 2026 (CO-16): appeal at the next "
                                 "level, or send a corrected claim if the denial names something to fix.")


@pytest.mark.parametrize("how", ["back", "answered"])
def test_an_item_the_trace_put_back_is_checked_first_and_never_appealed_in_bulk(world, tmp_path, how):
    """The review of 11 Dec 2026: a medical necessity denial (its own route an appeal with the visit note) that the trace put
    back on Work now, after the wait (touched_unsettled) or on the payer's answer since the activity (touched_answered),
    kept its appeal route: no appeal_block, on "Appeal everything appealable" and its bulk send, its next step "Appeal to
    ...", while every list called it a check first. Its words say "Check it before working it": the route is a decision
    (states.route_of), so the run blocks a bulk appeal (states.ROUTE_BLOCKS), and its next step says what happened."""
    store, lg = world
    if how == "back":
        open_denial(store, lg, tmp_path, [worked()], reason="50")
        run(store, today="2026-05-03")
        newer(store, lg, tmp_path, D(2026, 6, 2), [worked()])
        today = "2026-06-03"
    else:
        open_denial(store, lg, tmp_path, [worked()] + ema_answer(D(2026, 4, 20), reason="50"), reason="50")
        today = "2026-05-03"
    run(store, today=today)
    it = the_item(store)
    assert (it["signal"], it["work_state"], it["state_rule"]) == (
        "DENIED_MEDICAL_NECESSITY", "work_now", hindsight.RULE_BACK if how == "back" else hindsight.RULE_ANSWERED)
    assert it["appeal_block"] == "check_first"
    assert store.conn.execute(f"SELECT 1 FROM findings WHERE finding_id=? AND {api.BULK_RULE}", (it["finding_id"], today)).fetchone() is None
    nxt = story.next_step(store.conn, it["finding_id"], today=today)
    assert nxt["route"] == "decide" and nxt["appeal_ok"] is False, nxt
    assert not {"build_packet", "fax_payer"} & set(nxt["buttons"]), nxt["buttons"]
    # the step is what the trace found, never the appeal of the first denial: "Check it before working it" while no payer
    # answered since, "Worked since ..." and the payer's new answer's next step once one did. Either way the steps open with
    # reading in EMA what was done on the claim since it was listed
    assert nxt["action"] == it["state_basis"], (nxt["action"], it["state_basis"])
    quote = {"back": "Check it before working it", "answered": "Worked since"}[how]
    assert quote in nxt["action"] and ("Check it before working it" in nxt["action"]) == (how == "back"), nxt["action"]
    assert nxt["steps"][0].startswith("Open the claim in EMA (and the payer's portal): read what was done on it since it was "
                                      "listed"), nxt["steps"]
    # the operations guide quotes the words this item shows (the review of 13 Dec 2026: it quoted "Check it before working
    # it" for both rules, while an item a payer answered since never says it)
    from pathlib import Path
    guide = " ".join((Path(__file__).resolve().parents[1] / "docs" / "OPERATIONS.md").read_text(encoding="utf-8").split())
    trace = guide[guide.index("So is an item the trace put back on Work now"):]
    trace = trace[:trace.index("Every list, count")]
    assert f'"{quote}' in trace, (quote, trace)
    from remitwatch import insights
    assert insights.work_type(it["signal"], it["actionable"], it["carc"], it["state_rule"]) == "check"


def put_back(store, lg, tmp_path, case):
    """An item the trace put back on Work now after its wait (touched_unsettled), and the day it is: a second payer never
    billed whose line EMA adjusted after it was listed ("second": $10.00 of its $30.00 share taken off; an adjustment that leaves
    the whole share open is no work on it since 24 Dec 2026), or Blue Cross's denial of claim 1 that EMA adjusted
    since, for want of an authorization ("auth", CO-197), as a service the plan does not cover ("noncovered", CO-96) or for
    medical necessity ("appeal", CO-50: its own work an appeal with the visit note)."""
    if case == "second":
        fid = snb_world(store, lg, tmp_path)["finding_id"]
        kw = dict(patient=2, secondary=F.PAYERS["commercial"])
        load(store, lg, tmp_path, [adj(F.link_no(8), "CO-45", 10, posted=D(2026, 5, 10), contractual=True, **kw),
                                   charge(F.link_no(98), cpt="99212", svc=D(2026, 5, 1), posted=D(2026, 5, 11))])
        run(store, today="2026-05-12")
        load(store, lg, tmp_path, [charge(F.link_no(8), **kw), pay(F.link_no(8), "777000222", 90, posted=D(2026, 4, 3), **kw),
                                   adj(F.link_no(8), "CO-45", 30, posted=D(2026, 4, 3), contractual=True, **kw),
                                   adj(F.link_no(8), "CO-45", 10, posted=D(2026, 5, 10), contractual=True, **kw),
                                   charge(F.link_no(98), cpt="99212", svc=D(2026, 5, 1), posted=D(2026, 6, 11))])
        today = "2026-06-12"
    else:
        open_denial(store, lg, tmp_path, [worked()], reason={"auth": "197", "noncovered": "96", "appeal": "50"}[case])
        run(store, today="2026-05-03")
        fid = the_item(store)["finding_id"]
        newer(store, lg, tmp_path, D(2026, 6, 2), [worked()])
        today = "2026-06-03"
    run(store, today=today)
    row = items(store, "finding_id = ?", fid)[0]
    assert (row["work_state"], row["state_rule"], row["appeal_block"]) == ("work_now", hindsight.RULE_BACK, "check_first"), (
        row["state_rule"], row["state_basis"])
    return fid, today


@pytest.mark.parametrize("case", ["second", "auth", "noncovered"])
def test_after_the_check_an_item_the_trace_put_back_says_what_its_own_work_is(world, tmp_path, case):
    """The review of 13 Dec 2026: an item the trace put back on Work now says to read in EMA what happened since it was
    listed, then do its own work. The words for that work knew five kinds (an appeal, a corrected claim, a reprocessing, a
    call, the plan that pays first), and every other read "if not, work it": a second payer never billed whose line EMA
    adjusted since, a denial for want of an authorization, a service the plan does not cover. Each says its own work now:
    the bill to the second payer by name, or, where the work is a decision, the decision's own words in the same step (they
    read "work it as below" until the read of 24 Dec 2026), its steps after it."""
    store, lg = world
    fid, today = put_back(store, lg, tmp_path, case)
    nxt = story.next_step(store.conn, fid, today=today)
    check = "If that settled it, close it with what settled it (Log what happened); if not, "
    if case == "second":
        assert nxt["steps"][1:] == [check + "bill Testcare Health for the share the first payer left."], nxt["steps"]
    else:
        said, own = nxt["steps"][1], nxt["steps"][2:]
        assert said.startswith(check) and "as below" not in said and own, nxt["steps"]
        if case == "auth":
            # (a visit: "find the authorization" sent a biller looking for a paper no visit needs, until the read of 24 Dec 2026)
            assert said.startswith(check + "dispute the denial") and "an office visit seldom needs an authorization of its own" in said and (
                "Anthem / BCBS refused 99213 as not authorized (CO-197)" in said), said
        else:
            assert said == check + ("check benefits: send it to the right payer, bill the patient only where allowed, or let it go "
                                    "with the reason."), said
    # still a check first: no appeal, bill or send is one click away beside "Check it before working it"
    assert nxt["route"] == "decide" and not {"build_packet", "fax_payer", "mark_sent", "mark_billed"} & set(nxt["buttons"]), nxt


@pytest.mark.parametrize("case", ["appeal", "second"])
def test_a_person_who_finds_nothing_settled_presses_started_and_the_items_own_step_follows_with_its_buttons(world, tmp_path, case):
    """The review of 13 Dec 2026 asked for the work's own buttons (a packet, a fax, Mark sent) beside a put-back item's
    check. They stay off it on purpose: the review of 11 Dec 2026 found such an item offered "Appeal to ..." and a bulk
    appeal while every list called it a check first. The way from the check to the work is one click: a person who finds
    nothing settled it presses Started, and the item's own next step follows at once, before any analysis, with its
    buttons (the appeal's packet and Mark sent, the second payer's Mark billed)."""
    store, lg = world
    fid, today = put_back(store, lg, tmp_path, case)
    status(store, fid, "in_progress", f"{today}T15:00:00Z")
    nxt = story.next_step(store.conn, fid, today=today)
    if case == "appeal":
        assert (nxt["route"], nxt["appeal_ok"]) == ("appeal", True) and {"build_packet", "mark_sent"} <= set(nxt["buttons"]), nxt
        assert nxt["action"].startswith("Appeal to Anthem / BCBS"), nxt["action"]
    else:
        assert nxt["route"] == "bill_secondary" and "mark_billed" in nxt["buttons"], nxt
        assert nxt["action"].startswith("Bill Testcare Health for $"), nxt["action"]


REST_CHECK = "555002016"         # the check of Blue Cross's answer of Apr 20 (denied_again's trace for CO-16)


def answer_posted(paid=30, cut=40, posted=D(2026, 4, 23)):
    """EMA's posting of Blue Cross's answer of Apr 20 under its check, three days later: the payment and the posting
    rule's contractual cut (the remittance's own posting, which the trace never reads as work)."""
    return [pay(F.link_no(1), REST_CHECK, paid, posted=posted), adj(F.link_no(1), "CO-45", cut, posted=posted, contractual=True)]


def the_rest(store):
    """The service's one listed item after a part payment: the rest the payer denied again, on Work now at once."""
    (it,) = listed_at_once(store)
    assert json.loads(it["evidence"]).get("rest_denied"), it["state_basis"]
    return it


def test_worked_then_partly_paid_comes_back_for_the_rest(world, tmp_path):
    store, lg = world
    # through a run: after the work (Apr 10), Blue Cross pays $30.00 of the service on Apr 20 and denies $80.00 of it again
    # (CO-16), and EMA posts that answer under its check on Apr 23
    open_denial(store, lg, tmp_path, [worked()] + answer_posted())
    denied_again(store, paid=30)
    run(store, today="2026-05-03")
    # the denial closes as paid for the $30.00 that came, never with the rest
    (first,) = [i for i in items(store, "signal != 'NOT_SENT'") if i["service_date"] == S and i["status"] == "resolved"]
    assert first["recovered_cents"] == 3000
    assert first["auto_note"].endswith("; the $80.00 it denied again is an item of its own (paid in part, the rest denied)"), first["auto_note"]
    # the rest is Work now at once, with its own dollars, the payer's new answer as its evidence and the next step its
    # reason calls for; the trace never holds it (the work came before that answer)
    it = the_rest(store)
    assert (it["status"], it["state_rule"], it["shortfall_cents"], it["payment_date"]) == ("open", "open", 8000, ANSWER)
    assert it["state_basis"].startswith("Paid $30.00 on Apr 20, 2026, and $80.00 of it denied again (CO-16): correct the claim and "
                                        "send it again for the rest"), it["state_basis"]
    ev = json.loads(it["evidence"])
    assert (ev["rest_denied"]["cents"], ev["rest_of"]) == (8000, first["finding_id"])
    assert json.loads(it["trace"])["text"].startswith("The trace found nothing since the payer's answer of Apr 20, 2026"), it["trace"]
    # the precision guard reads that part payment as the closed denial's, not as paying the rest
    assert selfcheck.check_precision_guard(store.conn, "2026-05-03")["status"] == "ok"
    # the dashboard's copy (what Vercel serves) shows the same rest, its words and its trace
    from remitwatch import cloud
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(store.conn, path)
    copy = Store(path)
    try:
        row = copy.conn.execute("SELECT status, work_state, shortfall_cents, state_basis FROM findings WHERE finding_id = ?",
                                (it["finding_id"],)).fetchone()
        assert tuple(row) == ("open", "work_now", 8000, it["state_basis"])
        assert story.explain(copy.conn, it["finding_id"], today="2026-05-03")["trace"]["text"] == json.loads(it["trace"])["text"]
    finally:
        copy.close()
    # the next run keeps it, with the same id, until the payer pays the rest
    run(store, today="2026-05-06")
    assert the_rest(store)["finding_id"] == it["finding_id"]
    # once the payer pays the rest, the rest closes as paid with its proof (never dropped), and each dollar counts once
    remit(store, trace="555000510", paid_on="2026-05-10", claims=[{"pcn": F.claim_id(1), "lines": [(S, "99213", 150, 80, [("CO", "45", 70)])]}])
    run(store, today="2026-05-12")
    assert not service_items(store)
    done = items(store, "finding_id = ?", it["finding_id"])[0]
    assert (done["status"], done["recovered_cents"], done["stale"]) == ("resolved", 8000, 0), done["auto_note"]
    assert items(store, "finding_id = ?", first["finding_id"])[0]["recovered_cents"] == 3000


def test_worked_then_paid_part_of_the_rest_comes_back_for_what_is_still_denied(world, tmp_path):
    store, lg = world
    # the rest of $80.00 is appealed; Blue Cross pays $50.00 of it on May 10 and denies $30.00 again (CO-16): the rest closes
    # for the $50.00, and the $30.00 is Work now at once on that answer
    open_denial(store, lg, tmp_path, [worked()] + answer_posted())
    denied_again(store, paid=30)
    run(store, today="2026-05-03")
    rest = the_rest(store)
    remit(store, trace="555000520", paid_on="2026-05-10",
          claims=[{"pcn": F.claim_id(1), "lines": [(S, "99213", 150, 50, [("CO", "45", 70), ("CO", "16", 30)])]}])
    run(store, today="2026-05-12")
    it = the_rest(store)
    assert it["finding_id"] != rest["finding_id"]
    assert (it["shortfall_cents"], it["payment_date"], json.loads(it["evidence"])["rest_of"]) == (3000, "2026-05-10", rest["finding_id"])
    assert it["state_basis"].startswith("Paid $50.00 on May 10, 2026, and $30.00 of it denied again (CO-16)"), it["state_basis"]
    assert items(store, "finding_id = ?", rest["finding_id"])[0]["status"] == "resolved"


def test_another_payers_part_payment_is_never_a_rest_of_the_denial(world, tmp_path):
    store, lg = world
    # Blue Cross denied the service; a second plan pays $7.30 of it and calls the rest not covered (CO-96): that is the
    # second plan's word on its own share, never Blue Cross denying it again, so no rest is listed
    open_denial(store, lg, tmp_path)
    remit(store, trace="555000530", paid_on=ANSWER, payer="SECOND PLAN TEST",
          claims=[{"pcn": F.claim_id(1), "lines": [(S, "99213", 150, 7.30, [("CO", "96", 29.20), ("CO", "45", 113.50)])]}])
    run(store, today="2026-05-03")
    assert not [i for i in items(store, "signal != 'NOT_SENT'") if json.loads(i["evidence"] or "{}").get("rest_denied")]


def test_a_denial_paid_in_part_with_the_rest_denied_again_stays_listed_for_the_rest(world, tmp_path):
    store, lg = world
    # nobody worked it: the payer's part payment after its denial closes nothing while it denies the rest again (CO-16)
    open_denial(store, lg, tmp_path)
    denied_again(store, paid=30)
    run(store, today="2026-05-03")
    (it,) = listed_at_once(store)
    assert (it["status"], it["state_rule"], it["shortfall_cents"]) == ("open", "open", 8000)
    assert it["state_basis"].startswith("Paid $30.00 on Apr 20, 2026, and $80.00 of it denied again (CO-16): correct the claim and send "
                                        "it again for the rest"), it["state_basis"]
    # a part payment whose rest is only a contractual cut and the patient's share pays the service: it closes as before
    remit(store, trace="555000505", paid_on="2026-05-05", claims=[{"pcn": F.claim_id(1), "lines": [(S, "99213", 150, 80, [("CO", "45", 50), ("PR", "2", 20)])]}])
    run(store, today="2026-05-06")
    assert not service_items(store)


def test_the_precision_guard_never_reads_the_part_payment_of_a_listed_rest_as_paying_it(world, tmp_path):
    store, lg = world
    # the payer pays $100.00 and denies $10.00 again (CO-16): the $100.00 is the part the item says was paid, not its rest
    open_denial(store, lg, tmp_path)
    denied_again(store, paid=100)
    run(store, today="2026-05-03")
    (it,) = listed_at_once(store)
    assert it["shortfall_cents"] == 1000
    assert selfcheck.check_precision_guard(store.conn, "2026-05-03")["status"] == "ok"


def test_the_hook_alone_answers_a_part_payment_with_what_is_left(world, tmp_path):
    store, lg = world
    # the item the trace holds, on each store kind's own facts; then the payer pays part of it after the work
    open_denial(store, lg, tmp_path, [worked()])
    run(store, today="2026-05-03")
    it = the_item(store)
    assert it["work_state"] == "waiting"
    fx = states.facts_of(store.conn, [it], today="2026-05-03")[it["finding_id"]]
    fx["r835"]["rows"].append({"claim_key": "later", "line_key": "later-0", "date": ANSWER, "svc": S, "code": "99213", "ocode": None,
                               "paid": 3000, "status": "1", "payer": "BLUE CROSS TEST", "adj": [("CO", "16", 12000)], "rmk": [],
                               "tk": "TXLATER", "trace": "LATER1"})
    fx.pop("_touches", None)
    st = _decide(fx)
    # never held and never closed: Work now at once with what was paid and the next step for the rest
    assert (st["work_state"], st["rule"]) == ("work_now", hindsight.RULE_ANSWERED)
    assert st["state_basis"] == ("Worked since the payer's answer of Mar 28, 2026 (a contractual adjustment of $20.00 (CO-45) posted in "
                                 "EMA on Apr 10, 2026), and Anthem / BCBS paid $30.00 on Apr 20, 2026: check what is still open "
                                 "($130.00 is still open in EMA) and appeal the rest.")


def test_worked_twice_and_denied_twice_the_same_way_stays_listed(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked(), worked(posted=D(2026, 4, 25), cents=5)] + ema_answer(D(2026, 4, 20))
                + ema_answer(D(2026, 5, 1), check="PAPER-8", reason=None))
    run(store, today="2026-05-03")
    listed_at_once(store)
    it = the_item(store)
    assert (it["work_state"], it["state_rule"]) == ("work_now", hindsight.RULE_ANSWERED)
    assert "answered again on May 1, 2026" in it["state_basis"]
    # and on the next run too: worked twice is never done
    run(store, today="2026-05-10")
    listed_at_once(store)


def test_an_answer_the_same_day_as_the_activity_never_holds_the_item(world, tmp_path):
    store, lg = world
    # (half of the adjustment posted two days earlier: it did not come with the answer)
    open_denial(store, lg, tmp_path, [worked(posted=D(2026, 4, 18), cents=10), worked(posted=D(2026, 4, 20), cents=10)]
                + ema_answer(D(2026, 4, 20)))
    run(store, today="2026-05-03")
    listed_at_once(store)
    assert the_item(store)["state_rule"] == hindsight.RULE_ANSWERED


def status(store, fid, to, at):
    """A person's status, as the page records it (actions.apply)."""
    from remitwatch import actions
    actions.apply(store.conn, {"kind": "status", "finding_id": fid, "status": to, "actor": "biller", "at": at})
    store.conn.commit()


def test_a_persons_to_do_on_a_held_item_is_theirs_and_no_run_holds_it_again_on_what_they_saw(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked()])
    run(store, today="2026-05-03")
    fid = the_item(store)["finding_id"]
    # a person starts the held item, then sets it back to To do: no later run holds it again on the activity they had seen
    status(store, fid, "in_progress", "2026-05-03T15:00:00Z")
    run(store, today="2026-05-04")
    assert items(store, "finding_id = ?", fid)[0]["state_rule"] == "person_started"
    status(store, fid, "open", "2026-05-04T15:00:00Z")
    for today in ("2026-05-05", "2026-06-10"):
        run(store, today=today)
        row = items(store, "finding_id = ?", fid)[0]
        assert (row["status"], row["work_state"]) == ("open", "work_now"), today
        assert row["state_rule"] not in hindsight.RULES and not row["follow_up_on"], (today, row["state_rule"], row["follow_up_on"])
        assert json.loads(row["trace"])["kinds"] == {"ema_contractual": "2026-04-10"}          # what was found is still shown
    # an activity dated after the person's To do is news they have not seen: it holds the item again, with a wait of its own
    load(store, lg, tmp_path, [worked(posted=D(2026, 6, 11), cents=5), charge(F.link_no(98), cpt="99212", svc=D(2026, 6, 1),
                                                                            posted=D(2026, 6, 12))])
    run(store, today="2026-06-13")
    row = the_item(store)
    assert (row["finding_id"], row["work_state"], row["state_rule"], row["follow_up_on"]) == (fid, "waiting", hindsight.RULE, "2026-07-13")


# ------------------------------------------------------------------------------------------------ the next payer's bill
def snb_world(store, lg, tmp_path):
    """Claim 8: a 99213 of March 2 ($150) Blue Cross paid $90 on April 1 (CO-45 $30, coinsurance PR-2 $30). EMA has Testcare
    Health on file as the second payer and $30 open: the run of May 3 lists the bill to Testcare Health (Work now)."""
    remit(store, trace="777000222", paid_on="2026-04-01",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]}])
    kw = dict(patient=2, secondary=F.PAYERS["commercial"])
    rows = [charge(F.link_no(8), **kw), pay(F.link_no(8), "777000222", 90, posted=D(2026, 4, 3), **kw),
            adj(F.link_no(8), "CO-45", 30, posted=D(2026, 4, 3), contractual=True, **kw)]
    ar = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), status="Payment Pending", current=30, aging=D(2026, 4, 3), svc=SVC,
                   patient=2, secondary=F.PAYERS["commercial"])]
    denial_world(store, lg, tmp_path, rows, ar_rows=ar)
    run(store, today="2026-05-03")
    (it,) = items(store, "signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")
    assert (it["work_state"], it["state_rule"]) == ("work_now", "open"), (it["work_state"], it["state_rule"])
    return it


def sent_837(store, payer, payer_id, on, claim=8):
    """The practice's 837 of the claim (8 unless named) to `payer`, sent on `on` (claims_837, as x12_837 reads it)."""
    from remitwatch import x12_837
    x12_837.ensure_schema(store.conn)
    store.conn.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, total_charge_cents, frequency_code,
                          payer_name, payer_id, service_date) VALUES (?,?,?,?,'1',?,?,?)""",
                       (f"K837-{claim}-{payer_id}-{on}", F.claim_id(claim), on, 15000, payer, payer_id, S))
    store.conn.commit()


def test_a_second_payers_bill_a_person_started_says_to_bill_the_second_payer_never_to_appeal_the_first(world, tmp_path):
    """Found while answering the review of 13 Dec 2026: a second payer never billed that a person marked Started said
    "Appeal to Anthem / BCBS", the first payer, which had paid, with the appeal's packet, before the next analysis and
    after it. The route of a person's Started item fell through to an appeal. Its work is still the bill to the second
    payer, with Mark billed."""
    store, lg = world
    fid = snb_world(store, lg, tmp_path)["finding_id"]
    status(store, fid, "in_progress", "2026-05-03T15:00:00Z")
    for today in ("2026-05-03", "2026-05-04"):
        if today == "2026-05-04":
            run(store, today=today)
            assert items(store, "finding_id = ?", fid)[0]["state_rule"] == "person_started"
        nxt = story.next_step(store.conn, fid, today=today)
        assert (nxt["route"], nxt["appeal_ok"]) == ("bill_secondary", False), (today, nxt["route"], nxt["action"])
        assert nxt["action"].startswith("Bill Testcare Health for $30.00"), nxt["action"]
        assert "mark_billed" in nxt["buttons"] and not {"build_packet", "fax_payer"} & set(nxt["buttons"]), nxt["buttons"]


def test_a_second_payers_bill_a_person_reopened_says_to_bill_the_second_payer_never_to_appeal_the_first(world, tmp_path):
    """The release review's states-2. RemitWatch closed a second payer never billed on a payment, and a person reopened it:
    that payment does not pay this line (person_reopened). Its work is still the bill to the second payer, never an appeal
    of the first payer's answer, which paid."""
    store, lg = world
    f = dict(snb_world(store, lg, tmp_path))
    fid = f["finding_id"]
    store.conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note) VALUES (?,?,?,?,?,?,?)",
                       (fid, "2026-05-04T09:00:00", "manual", "resolved", "open", "Biller One", "not this line"))
    store.conn.commit()
    oc = {fid: {"outcome": "open", "person_reopened": True, "paid_after_same": 0, "paid_after_other": 0,
                "rejected_payment": {"date": "2026-04-20", "payer": "Testcare Health", "cents": 3000, "check_tail": "0007"}}}
    st = states.states_of(store.conn, [f], outcomes=oc, today="2026-05-04")[fid]
    assert (st["work_state"], st["rule"]) == ("work_now", "person_reopened"), (st["rule"], st["state_basis"])
    assert st["state_basis"].startswith("Reopened by Biller One on May 4, 2026"), st["state_basis"]
    assert st["route"] == "bill_secondary", (st["route"], st["state_basis"])


def test_the_claim_sent_back_to_the_first_payer_never_holds_an_item_whose_work_is_the_next_payers_bill(world, tmp_path):
    store, lg = world
    fid = snb_world(store, lg, tmp_path)["finding_id"]
    # the claim sent again to Blue Cross, the first payer, on May 5: not the bill to Testcare Health the item asks for
    sent_837(store, "BLUE CROSS TEST", "BC001", "2026-05-05")
    run(store, today="2026-05-06")
    row = items(store, "finding_id = ?", fid)[0]
    assert (row["work_state"], row["state_rule"]) == ("work_now", "open"), (row["state_rule"], row["state_basis"])
    kinds = json.loads(row["trace"])["kinds"]
    assert kinds.get("claim_resent") == "2026-05-05" and "next_payer_billed" not in kinds, kinds
    # the claim sent to Testcare Health, the second payer, is that work: the item waits for its answer, on the Waiting list.
    # The named rule for the second payer's bill (settled.secondary_sends, guard B) decides it with that payer's own answer
    # time, before the trace's last fallback is reached; the trace still records the bill as the next payer's.
    sent_837(store, "TESTCARE HEALTH", "TC001", "2026-05-07")
    run(store, today="2026-05-08")
    row = items(store, "finding_id = ?", fid)[0]
    assert (row["work_state"], row["state_rule"]) == ("waiting", "work_waiting"), (row["state_rule"], row["state_basis"])
    assert "Billed to Testcare Health as the second payer on May 7, 2026" in row["state_basis"], row["state_basis"]
    assert row["follow_up_on"] and row["follow_up_on"] > "2026-05-08", row["follow_up_on"]
    assert json.loads(row["trace"])["kinds"]["next_payer_billed"] == "2026-05-07"


# ----------------------------------------------------------------------------------------- the trace on every item
def test_every_open_item_carries_what_the_trace_checked_and_the_drawer_shows_it(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path)
    run(store, today="2026-05-03")
    listed = [i for i in service_items(store) if i["work_state"] == "work_now"]
    assert listed
    for it in listed:
        tr = json.loads(it["trace"])
        assert tr["since"] == "2026-03-28" and tr["kinds"] == {}
        # an item still listed says the trace found nothing since the payer's answer, source by source
        assert tr["text"].startswith("The trace found nothing since the payer's answer of Mar 28, 2026: 835s from every payer: "
                                     "none since Mar 28, 2026; 837s: none since Mar 28, 2026; EMA postings: none since Mar 31, 2026;")
        assert "A/R notes: none since Mar 28, 2026" in tr["text"]
        got = story.explain(store.conn, it["finding_id"], today="2026-05-03")
        assert got["trace"]["text"] == tr["text"] and "trace" not in got["state"]


def test_the_dashboards_copy_shows_the_runs_trace(world, tmp_path):
    from remitwatch import cloud
    store, lg = world
    open_denial(store, lg, tmp_path, [worked()])
    run(store, today="2026-05-03")
    it = the_item(store)
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(store.conn, path)
    copy = Store(path)
    try:
        got = story.explain(copy.conn, it["finding_id"], today="2026-05-03")
        assert got["trace"]["text"] == json.loads(it["trace"])["text"]
        assert copy.conn.execute("SELECT state_rule FROM findings WHERE finding_id = ?", (it["finding_id"],)).fetchone()[0] == hindsight.RULE
    finally:
        copy.close()


def test_the_trace_names_what_it_found_by_source(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked()] + ema_answer(D(2026, 4, 20)))
    run(store, today="2026-05-03")
    tr = json.loads(the_item(store)["trace"])
    assert tr["found"]["835"] == 0 and tr["found"]["ema"] >= 2 and tr["kinds"]["ema_contractual"] == "2026-04-10"
    assert "835s from every payer: none since Mar 28, 2026" in tr["text"]
    assert "EMA postings: " in tr["text"] and "on Apr 20, 2026" in tr["text"]


# -------------------------------------------------------------------------------------------- settled with its proof
def _decide(fx, today="2026-05-03"):
    """The hook alone (states._decide's last fallback) on hand-made facts: what it puts."""
    res: dict = {}

    def put(state, rule, basis, rows=None, follow=None):
        res.update(work_state=state, rule=rule, state_basis=basis, follow_up_on=follow, evidence=list(rows or []))
        return res
    return hindsight.decide(fx, res, today, put)


PAID_SINCE = {"posted": "2026-04-20", "cents": 13000, "check": "PAPER-1", "payer": "BLUE CROSS TEST"}   # the payer's payment since


def test_a_line_settled_since_the_activity_closes_with_its_proof_and_a_write_off_never_does():
    st = _decide(_fx(lines=[_line(balance=0, ins_paid=130, contractual=20, as_of="2026-05-01")], pays=[PAID_SINCE]))
    assert (st["work_state"], st["rule"]) == ("done", hindsight.RULE_SETTLED)
    assert "charge $150.00 = insurance paid $130.00 + contractual $20.00 + written off $0.00" in st["state_basis"]
    # the same $0 with no money since the listing (the contractual adjustment alone) is money still recoverable, never settled
    assert _decide(_fx(lines=[_line(balance=0, ins_paid=130, contractual=20, as_of="2026-05-01")]))["rule"] == hindsight.RULE
    # nor is a $0 that a write-off on the listing's own posting day reached, though that day is left out of the activities:
    # the payer's payment since is its answer to the work, Work now at once
    st = _decide(_fx(lines=[_line(balance=0, ins_paid=30, contractual=20, nonc=100, as_of="2026-05-01")], pays=[dict(PAID_SINCE, cents=3000)],
                     reasons=[_reason("CO-45", contr=20, cls="routine"), _reason("CO-197", nonc=100, cls="nonroutine", on="2026-03-28")]))
    assert (st["work_state"], st["rule"]) == ("work_now", hindsight.RULE_ANSWERED), st["state_basis"]
    # the same $0 reached by a write-off after the listing is a person's decision, never a settlement
    st = _decide(_fx(lines=[_line(balance=0, ins_paid=0, contractual=20, nonc=130, as_of="2026-05-01")],
                     reasons=[_reason("CO-45", contr=20, cls="routine"), _reason("CO-197", nonc=130, cls="nonroutine")]))
    assert st["rule"] != hindsight.RULE_SETTLED and st["work_state"] == "waiting"
    # a report dated before the activity proves nothing about it, nor does a line still open
    assert _decide(_fx(lines=[_line(balance=0, ins_paid=130, contractual=20, as_of="2026-04-05")]))["work_state"] == "waiting"
    assert _decide(_fx(lines=[_line(balance=50, ins_paid=80, contractual=20, as_of="2026-05-01")]))["work_state"] == "waiting"
    # nothing held at all when no handled evidence came since the listing
    assert _decide(_fx(lines=[], reasons=[])) is None


def _line(*, balance, ins_paid, contractual, nonc=0, as_of):
    return {"charges": 15000, "ins_paid": ins_paid * 100, "contractual": contractual * 100, "noncontractual": nonc * 100,
            "pat_paid_joined": 0, "pat_adj_joined": 0, "balance": balance * 100, "as_of": as_of, "pat_join": "one"}


def _reason(code, *, contr=0, nonc=0, cls, on="2026-04-10"):
    g, c = code.split("-")
    return {"grp": g, "code": c, "contr": contr * 100, "nonc": nonc * 100, "cls": cls, "first": on, "last": on,
            "payer": "BLUE CROSS TEST"}


def _fx(*, lines, reasons=None, pays=()):
    """An 835 denial of Mar 28 (no later answer), and EMA's line and reasons as given: the facts states.decide reads."""
    item = {"finding_id": "f" * 24, "signal": "DENIED_OTHER", "category": "denial", "status": "open", "payer_group": "BCBS",
            "payment_date": "2026-03-28", "service_date": "2026-03-02", "procedure_code": "99213", "shortfall_cents": 15000,
            "expected_cents": 15000, "carc": "CO-197", "evidence": "{}", "appeal_deadline": "2026-09-24"}
    return {"item": item, "outcome": None, "r835": {"rows": [], "plb": [], "bill": None}, "s837": [], "ar": [], "rw": [], "exports": [],
            "ema": {"lines": lines, "pays": list(pays), "reasons": reasons if reasons is not None else [_reason("CO-45", contr=20, cls="routine")],
                    "events": [], "twins": [], "links": []},
            "ctx": {}}


# ---------------------------------------------------------------------------------------------------- the miss record
def test_an_item_that_left_on_evidence_dated_before_its_listing_is_a_miss_with_its_kind(world, tmp_path):
    store, lg = world
    open_denial(store, lg, tmp_path)
    run(store, today="2026-05-03")
    fid = next(i["finding_id"] for i in service_items(store) if i["work_state"] == "work_now")
    # a late feed: EMA's next report brings a contractual adjustment dated Apr 10, before the item was listed (May 3)
    load(store, lg, tmp_path, [worked(), charge(F.link_no(98), cpt="99212", svc=D(2026, 4, 30), posted=D(2026, 5, 4))])
    run(store, today="2026-05-04")
    got = store.conn.execute("SELECT how, kind, kind_date, listed_on, signal, code FROM hindsight_misses WHERE finding_id = ?",
                             (fid,)).fetchall()
    assert [tuple(r) for r in got] == [("rules", "ema_contractual", "2026-04-10", "2026-05-03", the_item(store)["signal"], "99213")]
    # the item it moved has a decision-log row naming the evidence kind and its date
    rows = [json.loads(r[0]) for r in store.conn.execute("SELECT evidence FROM item_decisions WHERE finding_id = ? AND kind = 'state'",
                                                          (fid,))]
    assert any({"source": "hindsight", "kind": "ema_contractual", "day": "2026-04-10"}.items() <= e.items()
               for ev in rows for e in ev if isinstance(e, dict)), rows
    s = hindsight.week_summary(store.conn, "2026-05-04")
    assert s["n"] == 1 and s["by_kind"][0][:2] == ["ema_contractual", 1]
    lines = hindsight.week_lines(s)
    assert lines[1].startswith("Listed but already handled: 1 items, $") and "a contractual adjustment posted in EMA (1)" in lines[1]
    assert report.misses_section(store, "2026-05-04")[:2] == lines[:2]


def listed_with_an_837_elsewhere(store, lg, tmp_path):
    """The denial listed on May 3 (Work now), with the claim sent to another payer on Apr 15 on file: the trace shows that 837,
    which never holds the item (not a handled-evidence kind)."""
    open_denial(store, lg, tmp_path)
    sent_837(store, "TESTCARE HEALTH", "TC001", "2026-04-15", claim=1)
    run(store, today="2026-05-03")
    (it,) = listed_at_once(store)
    assert json.loads(it["trace"])["kinds"].get("claim_sent_other") == "2026-04-15", it["trace"]
    return it["finding_id"]


def misses(store, fid):
    return store.conn.execute("SELECT how, kind, kind_date FROM hindsight_misses WHERE finding_id = ?", (fid,)).fetchall()


def test_an_item_that_left_on_a_persons_sent_is_never_a_miss_of_the_rules(world, tmp_path):
    store, lg = world
    fid = listed_with_an_837_elsewhere(store, lg, tmp_path)
    # a person marks it Sent the day it was listed: the next run takes it off Work now on that status, not on the 837 of Apr 15
    status(store, fid, "appealed", "2026-05-03T15:00:00Z")
    run(store, today="2026-05-04")
    assert items(store, "finding_id = ?", fid)[0]["work_state"] == "waiting"
    assert misses(store, fid) == []


def test_an_item_held_on_work_dated_after_its_listing_is_never_a_miss(world, tmp_path):
    store, lg = world
    fid = listed_with_an_837_elsewhere(store, lg, tmp_path)
    # staff post a contractual adjustment on May 5, after the listing: the item waits on that work, which the rules could not
    # have known on May 3; the 837 of Apr 15 is not what moved it
    load(store, lg, tmp_path, [worked(posted=D(2026, 5, 5)), charge(F.link_no(98), cpt="99212", svc=D(2026, 5, 1), posted=D(2026, 5, 6))])
    run(store, today="2026-05-07")
    assert (the_item(store)["finding_id"], the_item(store)["state_rule"]) == (fid, hindsight.RULE)
    assert misses(store, fid) == []


def test_a_person_closing_an_item_as_already_paid_is_a_miss_and_the_note_is_never_kept(world, tmp_path):
    from remitwatch import actions
    store, lg = world
    open_denial(store, lg, tmp_path)
    run(store, today="2026-05-03")
    fid = next(i["finding_id"] for i in service_items(store) if i["work_state"] == "work_now")
    actions.apply(store.conn, {"kind": "status", "finding_id": fid, "status": "dismissed", "notes": "Already paid in EMA: TESTPATIENT",
                               "actor": "biller", "at": "2026-05-03T15:00:00Z"})
    store.conn.commit()
    run(store, today="2026-05-04")
    got = store.conn.execute("SELECT how, said, kind FROM hindsight_misses WHERE finding_id = ?", (fid,)).fetchall()
    assert [tuple(r) for r in got] == [("person", "already_paid", "none_on_file")]
    dump = json.dumps(hindsight.bundle_part(store.conn, today="2026-05-04"))
    assert fid in dump and "TESTPATIENT" not in dump and "2026-" not in dump


def test_the_waiting_count_line_counts_what_its_list_holds(world, tmp_path, monkeypatch):
    store, lg = world
    open_denial(store, lg, tmp_path, [worked()])
    run(store, today="2026-05-03")
    monkeypatch.setattr(api, "_run_anchor", lambda: None)       # the list as the run stored it (no person's newer status)
    cols = {r[1] for r in store.conn.execute("PRAGMA table_info(findings)")}
    where, params = api._state_sql("traced", cols, "2026-05-03")
    n = store.conn.execute(f"SELECT COUNT(*) FROM findings WHERE {where}", params).fetchone()[0]
    assert n == 1 and ("traced", "traced", None) in api.STATE_TILES



# ---------------------------------------------------------------------------------------------- settled, with its proof
def test_a_denied_rest_adjusted_off_with_a_contractual_code_and_no_money_since_never_closes_as_settled(world, tmp_path):
    store, lg = world
    # the rest of a part payment (Blue Cross paid $30.00 of the service on Apr 20 and denied $80.00 of it again) is listed
    open_denial(store, lg, tmp_path, [worked()] + answer_posted())
    denied_again(store, paid=30)
    run(store, today="2026-05-03")
    fid = the_rest(store)["finding_id"]
    # on May 5 staff adjust what EMA still shows open ($60.00) off with CO-45, a routine contractual code: EMA's line is at $0
    # and reconciles, but no money came in since the payer's answer (the $30.00 is that answer's own): the denied rest is still
    # recoverable money, never settled
    load(store, lg, tmp_path, [adj(F.link_no(1), "CO-45", 60, posted=D(2026, 5, 5), contractual=True),
                               charge(F.link_no(98), cpt="99212", svc=D(2026, 5, 1), posted=D(2026, 5, 6))])
    run(store, today="2026-05-07")
    row = items(store, "finding_id = ?", fid)[0]
    assert (row["status"], row["stale"]) == ("open", 0) and row["work_state"] in ("work_now", "waiting"), (row["work_state"], row["state_rule"],
                                                                                                       row["state_basis"])
    assert row["state_rule"] != hindsight.RULE_SETTLED and row["shortfall_cents"] == 8000
