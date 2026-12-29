"""
The list, its export and Ask say of an item what the item's own page says (29 Dec 2026).

On 28 Dec 2026 the billers' list called 198 shares of a second payer ($8,103) "Second payer never billed", and its export and Ask said "Send
the claim to the second payer with the first payer's remittance." On each of them the first payer had sent the claim on, and the item's page
said so: ask that insurer for its answer, or look for its payment in EMA. A biller working from the list or the export would have sent 198
claims the insurers already had. The claims had been read by hand on their pages; the words outside the page never were.

Who has the claim now travels with the row (findings.actionable 'ask_second', second_payer.action_of), and the step the page gives is kept
by the run (findings.page_step), so no other place words it a second time.

Every row is invented (tests/ema_fixtures.py, tests/test_detect_second_payer_more.py). The Detector runs as the cycle runs it, on the server's
file store and on the compact in-memory store; the pages are read on both hosts.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re

import pytest

from remitwatch import actions, ask_items, detect, insights, runtime, second_payer, silence, story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import (_env, MED835, S, W, ema_medicare, first_payer, late, medicare_crossed)  # noqa: F401
from tests.test_second_payer_read_by_hand import item

D = dt.date
KINDS = ["file", "compact"]
TODAY = "2026-06-10"
NEVER = "never billed"


@pytest.fixture(params=KINDS)
def w(request, tmp_path, monkeypatch, _env):  # noqa: F811
    x = W(request.param, tmp_path, monkeypatch)
    yield x
    x.close()


def _share(w, sent_on: bool, reports_to: dt.date = D(2026, 6, 8)) -> None:
    """Medicare paid $72 and left $18; it sent the claim on to the supplement by itself, or says nothing of that."""
    if sent_on:
        medicare_crossed(w, 8)
    else:
        first_payer(w, 8, payer=MED835, lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    w.load(ema_medicare(8) + [late(reports_to)])


def _kind(f: dict) -> str:
    return insights.work_type(f["signal"], f["actionable"], f["carc"], f["state_rule"], f.get("late_kind"))


# ============================================================ who has the claim
def test_a_share_the_first_payer_sent_on_is_asked_about_never_called_never_billed(w):
    _share(w, True)
    w.run(TODAY)
    f = item(w)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "open"), f["state_basis"]
    assert f["actionable"] == second_payer.ASK and _kind(f) == "follow", (f["actionable"], _kind(f))
    assert NEVER not in insights.what_happened(f).lower() and "second payer" in insights.what_happened(f).lower(), insights.what_happened(f)
    assert NEVER not in f["title"], f["title"]


def test_a_share_nobody_billed_is_sent_to_the_second_payer_as_before(w):
    _share(w, False)
    w.run(TODAY)
    f = item(w)
    assert (f["work_state"], f["state_rule"]) == ("work_now", "open"), f["state_basis"]
    assert f["actionable"] == "review" and _kind(f) == "bill" and NEVER in insights.what_happened(f), (f["actionable"], _kind(f))


def test_a_share_a_person_billed_is_asked_about_from_then_on(w):
    """Mark billed on May 6: the item waits, and once the answer is overdue it is a follow-up. Its title went on saying "never billed"."""
    _share(w, False)
    w.run("2026-05-05")
    fid = item(w)["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed the second payer", actor="Biller One", at="2026-05-06T15:00:00+00:00")
    w.conn.commit()
    seen = {}
    for day, end in (("2026-05-10", None), ("2026-08-20", D(2026, 8, 18))):
        if end:
            w.load([late(end)])
        w.run(day)
        f = item(w)
        seen[f["work_state"]] = f["state_rule"]
        assert f["actionable"] == second_payer.ASK, (day, f["state_rule"], f["actionable"])
        for words in (f["title"], insights.what_happened(f), f["hint"]):
            assert NEVER not in words and not words.startswith("Bill "), (day, words)
    assert set(seen) == {"waiting", "work_now"}, seen


@pytest.mark.parametrize("rule,st,want", [
    ("open", {}, "review"), ("open_late", {}, "review"),
    ("second_rejected", {"work": {"kind": "secondary", "date": "2026-04-01"}}, "review"),              # it never reached them: send it again
    ("second_rejected_in_ema", {"work": {"kind": "secondary", "date": "2026-04-01"}}, "review"),
    ("second_needs_new_answer", {"work": {"kind": "secondary", "date": "2026-04-01"}}, "review"),      # the first payer's new answer goes to them
    ("second_claim_not_seen", {}, "ask_second"),
    ("follow_up_due", {"work": {"kind": "billed", "date": "2026-04-01"}}, "ask_second"),
    ("follow_up_due", {"work": {"kind": "call", "date": "2026-04-01"}}, "review"),                     # a call is no bill
    (silence.RULE, {"work": {"kind": "sent", "date": "2026-04-01"}}, "ask_second"),
])
def test_who_has_the_claim_by_what_is_on_file(rule, st, want):
    f = {"signal": "SECONDARY_NOT_BILLED", "evidence": "{}", "payment_date": "2026-04-01"}
    assert second_payer.action_of(f, dict(st, rule=rule)) == want
    assert second_payer.action_of(dict(f, signal="DENIED_AUTH"), dict(st, rule=rule)) is None        # no other item's action changes


def test_the_first_payers_sending_it_on_counts_unless_the_claim_has_to_go_again():
    f = {"signal": "SECONDARY_NOT_BILLED", "evidence": json.dumps({"crossover": True, "forwarded_on": "2026-04-01"}), "payment_date": "2026-04-01"}
    assert second_payer.action_of(f, {"rule": "open"}) == "ask_second"
    assert second_payer.action_of(f, {"rule": "second_rejected"}) == "review"


def test_the_words_of_a_row_are_true_of_what_is_on_file():
    """One label for every rule a live share can be under; "never billed" only where nothing says the claim ever went."""
    row = lambda rule, act="review", ws="work_now": {"signal": "SECONDARY_NOT_BILLED", "state_rule": rule, "actionable": act, "work_state": ws}  # noqa: E731
    for rule in ("second_answered_zero", "second_left_this_line", "second_rejected", "second_rejected_in_ema", "second_needs_new_answer",
                 "second_claim_not_seen", "second_skips_deductible", "second_pays_nothing", "second_bill_wait"):
        long, short = second_payer.label(row(rule))
        assert NEVER not in long and NEVER not in short and "econd payer" in long, (rule, long, short)
    assert second_payer.label(row("open"))[0] == "Second payer never billed"
    for rule, ws in (("open", "work_now"), ("follow_up_due", "work_now"), ("work_waiting", "waiting"), (silence.RULE, "cant_check")):
        assert NEVER not in second_payer.label(row(rule, second_payer.ASK, ws))[0], rule
    # held for a newer report: nobody can say that it was never billed
    assert NEVER not in second_payer.label(row(silence.RULE, "review", "cant_check"))[0]
    # closed: the problem's own name, never what was still open
    general = insights.SIGNAL_LABELS["SECONDARY_NOT_BILLED"][0]
    assert NEVER not in general and insights.what_happened(row("second_payer_paid", second_payer.ASK, "done")) == general


def test_the_lists_filter_counts_it_with_the_follow_ups(w):
    _share(w, True)
    w.run(TODAY)
    cols = {r[1] for r in w.conn.execute("PRAGMA table_info(findings)")}
    got = {}
    for k in [t["key"] for t in insights.WORK_TYPES]:
        sql, params = insights.kind_sql(k, cols)
        got[k] = w.conn.execute(f"SELECT COUNT(*) FROM findings WHERE signal='SECONDARY_NOT_BILLED' AND {sql}", params).fetchone()[0]
    assert {k: n for k, n in got.items() if n} == {"follow": 1}, got


# ============================================================ one wording: the page's
def _on(monkeypatch, day: str) -> None:
    """The pages are opened on this day, at noon where the practice is."""
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(day + "T17:00:00+00:00"))


def _words(text: str) -> list[str]:
    """The words of a step, as Ask may say them too (a day of one claim as so many days ago, a cut at its first colon)."""
    return re.findall(r"\w+", ask_items._said(text, ()).lower())


def _open(monkeypatch, tmp_path, sent_on: bool, *, change=None):
    """The store after one run of TODAY, `change` applied to it, then the two hosts that serve it."""
    from tests.test_owner_work import hosts
    x = W("file", tmp_path, monkeypatch)
    _share(x, sent_on)
    x.run(TODAY)
    f = item(x)
    if change:
        change(x, f)
        x.conn.commit()
    x.close()
    (tmp_path / "ema_ledger_file.sqlite").rename(tmp_path / "ema_ledger.sqlite")
    _on(monkeypatch, TODAY)
    return f, hosts(monkeypatch, str(tmp_path / "store.sqlite"), tmp_path)


def _said(c, fid: str) -> dict:
    """What a biller reads of one item: its row, its line in the export, its page and Ask's answer."""
    row = next(r for r in c.get("/api/findings", params={"state": "todo", "status": "all", "limit": 200}).json()["items"] if r["finding_id"] == fid)
    text = c.get("/api/findings.csv", params={"view": "worklist", "state": "todo", "status": "all"}).text.lstrip("\ufeff")
    line = next(r for r in csv.DictReader(io.StringIO(text)) if r["Claim ID"] == row["patient_control_number"])
    page = c.get(f"/api/findings/{fid}?story=1").json()
    return {"row": row, "export": line, "box": page["finding"]["next_step"], "page": page["explain"]["next_step"]["action"], "ask": ask_items.item_answer(fid)}


@pytest.mark.parametrize("sent_on", [True, False], ids=["the_first_payer_sent_it_on", "never_billed"])
def test_the_export_ask_and_the_box_say_the_pages_own_step(tmp_path, monkeypatch, _env, sent_on):  # noqa: F811
    f, sites = _open(monkeypatch, tmp_path, sent_on)
    for host, c in sites:
        got = _said(c, f["finding_id"])
        assert got["page"].startswith("Ask " if sent_on else "Bill "), (host, got["page"])
        assert got["export"]["What to do"] == got["box"] == got["page"], (host, got["export"]["What to do"], got["page"])
        assert got["row"]["page_step"] == got["page"] and "page_step_to" not in got["row"], (host, got["row"]["page_step"])
        assert _words(got["ask"]["what_to_do"]) == _words(got["page"]), (host, got["ask"]["what_to_do"])
        never = NEVER in got["export"]["What happened"]
        assert never is not sent_on and (NEVER in got["ask"]["what_happened"]) is never, (host, got["export"], got["ask"]["what_happened"])
        assert (NEVER in (got["row"].get("said") or {}).get("short", "")) is never, (host, got["row"].get("said"))
        assert got["export"]["Kind of work"] == ("Follow up with the payer" if sent_on else "Bill the second payer"), (host, got["export"]["Kind of work"])


# ------------------------------------------------------------ the other lists, and what a person did since the run
SHARE = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
WORK = ("Appeal", "Send ", "Bill ", "Ask ")


def _four(monkeypatch, tmp_path):
    """Four shares nobody had billed, each of its own patient; a person marked one Sent, one Paid and one Let go before the last run.
    Returns ({what the person pressed: its item}, the two hosts)."""
    from tests.test_owner_work import hosts
    x = W("file", tmp_path, monkeypatch)
    rows = []
    for n, who in ((8, 2), (9, 0), (11, 1), (12, 3)):
        last, first = F.x12_name(who)
        first_payer(x, n, payer=MED835, lines=SHARE, last=last, first=first)
        rows += ema_medicare(n, patient=who)
    x.load(rows + [late(D(2026, 6, 8))])
    x.run("2026-06-01")
    ids = {f["patient_control_number"]: f["finding_id"] for f in x.items("signal = 'SECONDARY_NOT_BILLED'")}
    assert len(ids) == 4, ids
    got = {}
    for n, press in ((8, None), (9, "appealed"), (11, "resolved"), (12, "dismissed")):
        got[press] = ids[F.claim_id(n)]
        if press:
            assert actions.apply_status(x.conn, got[press], press, actor="Biller One", at="2026-06-02T15:00:00+00:00")
    x.conn.commit()
    x.run(TODAY)
    kept = {f["finding_id"]: f["page_step"] for f in x.items()}
    assert [bool(kept[got[k]]) for k in (None, "appealed", "resolved", "dismissed")] == [True, True, False, False], kept
    x.conn.execute("UPDATE detection_runs SET started_at='2026-06-10T08:00:00+00:00'")      # (a press the same second would count as before it)
    x.conn.commit()
    x.close()
    _on(monkeypatch, TODAY)
    return got, hosts(monkeypatch, str(tmp_path / "store.sqlite"), tmp_path)


def _sheet(c, state: str) -> dict:
    """The export of one state: {claim id: what to do}."""
    text = c.get("/api/findings.csv", params={"view": "worklist", "state": state, "status": "all"}).text.lstrip("\ufeff")
    return {r["Claim ID"]: r["What to do"] for r in csv.DictReader(io.StringIO(text))}


def test_an_item_that_waits_or_is_finished_is_never_told_to_be_worked(tmp_path, monkeypatch, _env):  # noqa: F811
    """The export of the finished, waiting and let go lists said "Appeal with the visit note" of claims that were paid."""
    got, sites = _four(monkeypatch, tmp_path)
    for host, c in sites:
        page = lambda k: c.get(f"/api/findings/{got[k]}?story=1").json()  # noqa: E731
        for press, state, claim in ((None, "work_now", 8), ("appealed", "waiting", 9), ("resolved", "done", 11), ("dismissed", "accepted", 12)):
            said, p = _sheet(c, state)[F.claim_id(claim)], page(press)
            action = p["explain"]["next_step"]["action"]
            assert said == p["finding"]["next_step"], (host, state, said, p["finding"]["next_step"])
            assert said.startswith(WORK) is (state == "work_now"), (host, state, said)
            if state in ("work_now", "waiting"):
                assert said == action, (host, state, said, action)
            else:
                assert said.startswith("Nothing to do: ") and action.startswith("Nothing to do: "), (host, state, said, action)
            ask = ask_items.item_answer(got[press])["what_to_do"]
            assert _words(ask) == _words(action), (host, state, ask, action)


def test_what_a_person_did_since_the_run_ends_the_words_the_run_kept(tmp_path, monkeypatch, _env):  # noqa: F811
    """Sent a moment ago: until the next run the export says to wait, never what the page said before the press."""
    got, sites = _four(monkeypatch, tmp_path)
    host, c = next(iter(sites))
    assert host == "server"
    was = _sheet(c, "work_now")[F.claim_id(8)]
    assert was.startswith("Bill ")
    r = c.post(f"/api/findings/{got[None]}/status", json={"status": "appealed", "actor": "Biller One", "note": "Sent"}, headers={"X-Requested-With": "remitwatch"})
    assert r.status_code == 200, r.text
    assert F.claim_id(8) not in _sheet(c, "work_now")
    assert _sheet(c, "waiting")[F.claim_id(8)] == insights.SENT_WAIT
    row = next(x for x in c.get("/api/findings", params={"state": "waiting", "status": "all"}).json()["items"] if x["finding_id"] == got[None])
    assert row["page_step"] is None
    page = c.get(f"/api/findings/{got[None]}?story=1").json()["finding"]
    assert page["next_step"] == insights.SENT_WAIT and page["state_by_status"], page["next_step"]


def test_a_store_no_run_has_worded_yet_shows_its_lists_as_before(tmp_path, monkeypatch, _env):  # noqa: F811
    """The first minutes after an update: the store has no such column until the next run."""
    def older(x, f):
        for c in ("page_step", "page_step_to"):
            x.conn.execute(f"ALTER TABLE findings DROP COLUMN {c}")
    f, sites = _open(monkeypatch, tmp_path, False, change=older)
    for host, c in sites:
        got = _said(c, f["finding_id"])
        assert got["export"]["What to do"].startswith("Ask the second payer for its payment, or send it") and got["box"] is None, (host, got)
        assert got["row"]["page_step"] is None and got["page"].startswith("Bill "), (host, got["page"])


# ------------------------------------------------------------ when an item is not to be worked
FULL = "The argument, in full: 99213 was billed with modifier 58 (ch. 12 sec. 40.2). Only if the note shows it was unrelated, 79 takes its place. " \
       "If it was part of that surgery's own care, let it go."


@pytest.mark.parametrize("action,steps,want", [
    ("Appeal to Plan A: 99213 was separate.", ["Read the note.", "The note shows none of it (only the surgery's own work): let it go. The same where it "
                                               "was already planned."], "If the note shows none of it (only the surgery's own work): let it go."),
    # the step from its start: a sentence taken out of it can say the wrong thing
    ("Ask Plan A to allow the 12 units it left out.", ["Check the note first: it should show the 13 units billed. If it shows only the 1 the payer allowed, let "
                                                       "it go."], "Check the note first: it should show the 13 units billed. If it shows only the 1 the payer allowed, let it go."),
    ("The patient paid more than their share: refund them $25.00.", ["Before you refund the patient: the second insurer says they owe $25.00. Ask it whether that is "
                                                                     "right. If they do owe it, do not refund them: write that down and let this go."],
     "Before you refund the patient: the second insurer says they owe $25.00. Ask it whether that is right. If they do owe it, do not refund them: write that down "
     "and let this go."),
    ("Ask Plan A which fee schedule priced 11102.", ["Then ask Plan A, once for the whole claim, which fee schedule priced it. The practice's contract for this plan: the "
                                                     "price stands, let it go. Another one: send the request."],
     "Then ask Plan A, once for the whole claim, which fee schedule priced it. The practice's contract for this plan: the price stands, let it go."),
    ("Find Plan A's authorization for the whole radiation course.", ["No authorization lists 77387 for that day: Plan A's own rule lets the refusal stand. Do not ask "
                                                                     "for one after the fact: let the line go with that reason. Tell the front desk."],
     "If no authorization lists 77387 for that day: Plan A's own rule lets the refusal stand. Do not ask for one after the fact: let the line go with that reason."),
    # an argument cut at its first sentence: the rest of it, where its conditions stand (an abbreviation's period ends nothing)
    ("Appeal to Plan A: 99213 was billed with modifier 58 (ch. 12 sec. 40.2).", ["Build the appeal packet.", FULL],
     "Only if the note shows it was unrelated, 79 takes its place. If it was part of that surgery's own care, let it go."),
    # the conditions of the request the first line makes, before those of another request a step names
    ("Do not send a corrected claim: its limit has passed. Dispute it with Plan A: 99213 was billed with modifier 58 (ch. 12 sec. 40.2).",
     ["First check the corrected-claim limit in Plan A's participation agreement. If it has not passed, send the corrected claim instead: add 79; if the note shows "
      "none of these, let it go. If it has, file the dispute.", FULL],
     "Only if the note shows it was unrelated, 79 takes its place. If it was part of that surgery's own care, let it go."),
    # the first line says it itself; the owner's step about the pattern says nothing of the item; no step says it
    ("Read the note: if it shows none, let it go.", ["The note shows none of it: let it go."], ""),
    ("Appeal to Plan A.", ["If the owner accepts these write-offs as policy, Accept this pattern (Plan A, 99213). A single item is let go only by a person. Let it go."], ""),
    ("Appeal to Plan A.", ["Build the appeal packet.", "Read the letter, then send it."], ""), ("Appeal to Plan A.", None, ""),
], ids=["a_step", "points_back", "before_a_refund", "how_to_ask_first", "never_the_order_alone", "an_argument", "the_requests_own", "says_it_itself", "the_owners_step", "no_step", "no_steps"])
def test_a_lists_line_says_when_not_to_work_the_item(action, steps, want):
    """A biller who works from the export has no steps to read: an appeal the note does not support costs more than the claim."""
    assert story.when_not(action, steps) == want
    assert story.list_line({"signal": "EM_BUNDLED_MOD25"}, {"action": action, "steps": steps}) == f"{action} {want}".strip()


@pytest.mark.parametrize("step,line", [
    ("There is none: let it go.", "If there is none: let it go."),
    ("There is none, or it leaves out 77436: ask Plan A whether it can still be added. It cannot: let the line go.",
     "If there is none, or it leaves out 77436: ask Plan A whether it can still be added. It cannot: let the line go."),
    ("It has none: ask what it pays; let it go only if that is nothing.", "If it has none: ask what it pays; let it go only if that is nothing."),
    ("It gives another reason: let it go where the payer is right.", "If it gives another reason: let it go where the payer is right."),
    ("It was only part of the injection (the fluid): let it go.", "If it was only part of the injection (the fluid): let it go."),
    ("No start date that far back: let it go with that reason.", "If there is no start date that far back: let it go with that reason."),
    ("No report shows it: let go with that reason.", "If no report shows it: let go with that reason."),
    ("No referral comes, or the window has closed: let it go.", "If no referral comes, or the window has closed: let it go."),
    ("The plan does want one for visits: let it go.", "If the plan does want one for visits: let it go."),
    ("Neither: Let go with the reason.", "If neither can be had: Let go with the reason."),
    ("Nothing on file: every window has closed. Let it go.", "If nothing is on file: every window has closed. Let it go."),
    ("Denied again, or nothing on file: let it go.", "If it is denied again, or nothing is on file: let it go."),
    ("A service the plan leaves out: let it go.", "If the plan leaves the service out: let it go."),
    *((f"The {x}: let it go.", f"If the {x}: let it go.") for x in (
        "note does not meet the policy", "note supports only the level it paid", "record does not support G6001", "record shows neither", "reason is right",
        "service was not needed again, or the units were wrong", "visit was only the check before 17311", "product is not approved for what the note treats")),
    # a fact stays one, and so does a sentence that already says if
    ("No other service of that day is on file here: ask Plan A which one it counted it in. Same lesion: let it go.",
     "No other service of that day is on file here: ask Plan A which one it counted it in. Same lesion: let it go."),
    ("If the note shows none: let it go.", "If the note shows none: let it go."), ("Any other insurer: nothing to send. Let this go.", "Any other insurer: nothing to send. Let this go."),
])
def test_a_condition_never_reads_as_a_fact_in_a_list(step, line):
    """Under its steps "There is none: let it go" answers the step above it; alone at the end of a list's line it said that there was none
    (29 Dec 2026: about 390 lines)."""
    assert story.when_not("Send Plan A the record.", ["Read the record.", step]) == line


def test_a_lists_line_says_what_changes_on_the_claim_before_anything_is_sent():
    """A dispute sent while the modifier the payer names is still missing comes back refused: the change stands beside the request, and
    before the words that say when to let the line go."""
    steps = ["Humana Medicare Advantage also says a modifier is missing (N822). Before anything goes out, add 25 to 99213 if the note shows a problem of its own.",
             "The record shows one lesion, or no need for the second service: let that line go."]
    f, action = {"signal": "DENIED_FREQUENCY"}, "Dispute the denial with the record that shows why 99213 was needed."
    line = f"{action} {steps[0]}"
    assert story.list_line(f, {"action": action, "steps": steps[:1]}) == line
    assert story.list_line(f, {"action": action, "steps": steps}) == f"{line} {story.when_not(line, steps)}".strip()
    # said once: a first line that has it already does not get it again, and a step that names no change adds nothing
    assert story.list_line(f, {"action": line, "steps": steps[:1]}) == line
    assert story.list_line(f, {"action": action, "steps": ["Build the appeal packet."]}) == action
    assert story.list_line(f, {"action": "", "steps": steps}) == ""


# ------------------------------------------------------------ how long the words hold
def test_the_words_end_with_the_first_day_that_was_ahead():
    """"Appeal by Jun 12" is wrong on Jun 13: the row is read again by then, until the next run words it."""
    hold = lambda **kw: detect._words_hold_to(kw, "2026-06-10")  # noqa: E731
    assert hold() is None and hold(appeal_deadline="2026-06-09") is None                        # (over before the run: the words know it)
    assert hold(appeal_deadline="2026-06-12", closes_on="2026-07-01") == "2026-06-12"
    assert hold(appeal_deadline="2026-06-01", late_until="2026-06-30") == "2026-06-30"
    assert hold(legal_deadline="2026-06-10") == "2026-06-10"                                    # its last day is still open that day
    assert hold(follow_up_on="2026-06-20", appeal_deadline="2026-08-01") == "2026-06-19"         # the day it is due it is due, not waiting
    assert hold(follow_up_on="2026-06-10") is None
    # a day the words themselves name: the first of the claims an item stands for closes before the item's own day (29 Dec 2026)
    words = "If it did, correct the charge on 2 claims, the first by Jun 20, 2026: Test Plan answered on May 1, 2026"
    assert detect._words_hold_to({"closes_on": "2026-09-28"}, "2026-06-10", words) == "2026-06-20"
    assert detect._words_hold_to({"closes_on": "2026-06-15"}, "2026-06-10", words) == "2026-06-15"
    assert detect._words_hold_to({}, "2026-06-20", words) == "2026-06-20" and detect._words_hold_to({}, "2026-06-21", words) is None
    item = {"page_step": "Appeal by Jun 12, 2026.", "page_step_to": "2026-06-12", "signal": "DENIED_AUTH"}
    assert insights.page_step(item, "work_now", "2026-06-12") == "Appeal by Jun 12, 2026."
    assert insights.page_step(item, "work_now", "2026-06-13") is None
    assert insights.page_step(dict(item, page_step_to=None), "cant_check", "2027-01-01") == "Appeal by Jun 12, 2026."
    for state in ("done", "accepted", "expired", None):
        assert insights.page_step(item, state, "2026-06-11") is None, state
    assert insights.page_step(dict(item, state_by_status=True), "work_now", "2026-06-11") is None


def test_an_item_that_waits_says_so_with_or_without_the_runs_words():
    say = lambda basis, back=None: insights.due_now("DENIED_AUTH", "appeal", "197", "work_waiting", basis, state="waiting",  # noqa: E731
                                                    item={"follow_up_on": back}, today="2026-06-10")
    assert say("Appealed on May 20, 2026: the payer has until Jun 30", "2026-06-30") == "Wait. Appealed on May 20, 2026: the payer has until Jun 30"
    assert say(None) == insights.SENT_WAIT
    assert say("Appealed on May 1, 2026", "2026-06-10") == "Appealed on May 1, 2026"            # its day has come: the lists show it as due
    assert say(None, "2026-06-01").startswith("Ask the payer where it stands")
    close = lambda basis: insights.due_now("DENIED_AUTH", "appeal", "197", "auto_closed", basis, state="done")  # noqa: E731
    assert (close("Paid on a later remittance."), close(None)) == ("Nothing to do: Paid on a later remittance.", "Nothing to do.")


# ------------------------------------------------------------ the run's last step
def test_the_run_words_every_open_item_and_no_other(w):
    _share(w, True)
    w.run(TODAY)
    f = item(w)
    if w.kind == "compact":
        assert f["page_step"] is None           # a serverless run has no time for it
        return
    said = story.explain(w.conn, f["finding_id"], today=TODAY)["next_step"]["action"]
    assert f["page_step"] == said and said.startswith("Ask "), (f["page_step"], said)
    assert f["page_step_to"] is None or f["page_step_to"] >= TODAY
    # once it is closed nothing of it stays, even where the row was put back with an older run's words
    det = detect.Detector(w.s, run_id="r-again", today=TODAY)
    w.conn.execute("UPDATE findings SET work_state='done'")
    w.conn.commit()
    det._page_steps()
    assert item(w)["page_step"] is None and item(w)["page_step_to"] is None
    assert not w.conn.in_transaction


def test_an_item_whose_page_cannot_be_put_together_never_costs_the_others_theirs(tmp_path, monkeypatch, _env):  # noqa: F811
    x = W("file", tmp_path, monkeypatch)
    rows = []
    for n, who in ((8, 2), (9, 0)):
        last, first = F.x12_name(who)
        first_payer(x, n, payer=MED835, lines=SHARE, last=last, first=first)
        rows += ema_medicare(n, patient=who)
    x.load(rows + [late(D(2026, 6, 8))])
    real = story._explained

    def one_fails(conn, f, *a):
        if f["patient_control_number"] == F.claim_id(9):
            raise KeyError("a fact is missing")
        return real(conn, f, *a)
    monkeypatch.setattr(story, "_explained", one_fails)
    counted, count = [], detect.Detector._finish_unseen
    monkeypatch.setattr(detect.Detector, "_finish_unseen", lambda self: counted.append(1) or count(self))
    det = detect.Detector(x.s, run_id="r1", today=TODAY)
    det.run()
    said = {f["patient_control_number"]: f["page_step"] for f in x.items("signal = 'SECONDARY_NOT_BILLED'")}
    assert said[F.claim_id(8)].startswith("Bill ") and said[F.claim_id(9)] is None, said
    assert [e["step"] for e in det.ema_errors] == ["page_steps"], det.ema_errors
    told = json.loads(x.conn.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()[0])
    assert [e["step"] for e in told["errors"]] == ["page_steps"] and "a fact is missing" not in json.dumps(told), told["errors"]
    assert told["counts"]["page_steps"] == len([f for f in x.items() if f["page_step"]]) >= 1
    assert counted == [1], "the record is written again, and nothing else of the run is counted again"
    x.close()


def test_a_run_whose_last_step_fails_whole_keeps_its_analysis_and_says_so(tmp_path, monkeypatch, _env):  # noqa: F811
    monkeypatch.delenv("REMITWATCH_EMA_STRICT")
    x = W("file", tmp_path, monkeypatch)
    _share(x, False)

    def fails(*a, **kw):
        raise ValueError("no words today")
    monkeypatch.setattr(story, "page_steps", fails)
    det = detect.Detector(x.s, run_id="r1", today=TODAY)
    det.run()
    f = item(x)
    assert (f["work_state"], f["page_step"]) == ("work_now", None) and not x.conn.in_transaction
    told = json.loads(x.conn.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()[0])
    assert [e["step"] for e in told["errors"]] == ["page_steps"], told["errors"]
    x.close()


# ------------------------------------------------------------ the counts that read the action
def test_a_share_to_ask_about_is_counted_with_the_items_a_person_decides(tmp_path, monkeypatch, _env):  # noqa: F811
    """Today's "decide" and its list read items with no filing date whose action is a look first: one whose second payer has the claim
    is one of them as before, and never among the "older ones" beside it."""
    def undated(x, f):
        x.conn.execute("UPDATE findings SET appeal_deadline=NULL, legal_deadline=NULL, payment_date='2026-05-20'")
        got = insights.to_decide(x.conn, "2026-05-20", today=TODAY)
        assert (got["n"], got["cents"]) == (1, 1800), got
    f, sites = _open(monkeypatch, tmp_path, True, change=undated)
    assert f["actionable"] == second_payer.ASK
    for host, c in sites:
        ids = lambda d: {r["finding_id"] for r in c.get("/api/findings", params={"deadline": d, "status": "all"}).json()["items"]}  # noqa: E731
        assert f["finding_id"] in ids("decide") and f["finding_id"] not in ids("older"), host
