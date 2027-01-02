"""
An item back in Work now after its work was done takes the kind of work its state names, never its first problem's.

The owner, 11 Dec 2026: the practice manager kept meeting items on the lists that were "already worked". A second payer
billed weeks ago with no answer since was listed as "Bill the second payer, bill by ...", a denial with a billing note in EMA
that RemitWatch cannot read as "Get the authorization": the kind of work came from the item's signal alone, while its state
said a follow-up (route_of's 'call' route: "Follow up with the payer", a kind of its own, so "Chase the payer" stays the
claims no payer ever answered) or a check first ('decide') was due. Now every list, count, export and row reads
the kind from the state rule where it names one (states.WORK_AGAIN): insights.work_type, insights.kind_sql, Today's work,
the Worklist's kind counts, the brief's work_again, and the rows (today.js kindFor, desk.js dueOf: tests/worked_row_check.js).

Invented data only, on the server's store and the serverless site's dashboard copy.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import insights, states  # noqa: E402
from tests.test_dispute_after_corrected_limit import _page_line  # noqa: E402
from tests.test_selfcheck import Kind, add_item  # noqa: E402

TODAY = "2026-11-24"
HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------------------------------------- the table
def test_the_table_names_what_route_of_names_for_each_rule():
    """WORK_AGAIN is route_of's own word for these rules: a 'call' rule is a follow-up, a 'decide' rule a check first. A
    person's decision not to appeal (also given with Accepted) keeps its signal's kind."""
    item = {"item": {"signal": "DENIED_AUTH", "category": "denial"}}
    for rule in states.CALL_RULES:
        assert states.route_of(item, {"work_state": "work_now", "rule": rule}) == "call", rule
        assert states.WORK_AGAIN[rule] == "follow", rule
    for rule in states.DECIDE_RULES:
        assert states.route_of(item, {"work_state": "work_now", "rule": rule}) == "decide", rule
        assert states.WORK_AGAIN.get(rule) == (None if rule == "decided_no_appeal" else "check"), rule
    # a bill to the patient given at a follow-up (second_pays_nothing) is a check first, under its own route
    for rule in states.PATIENT_AGAIN_RULES:
        assert rule in states.BILL_PATIENT_RULES and rule not in states.CALL_RULES + states.DECIDE_RULES, rule
        assert states.route_of(item, {"work_state": "work_now", "rule": rule}) == "bill_patient", rule
        assert states.WORK_AGAIN[rule] == "check", rule
    assert set(states.WORK_AGAIN) == set(states.CALL_RULES + states.DECIDE_RULES + states.PATIENT_AGAIN_RULES) - {"decided_no_appeal"}
    from remitwatch import hindsight
    # the trace's two Work now rules say "Check it before working it": a decision first, never their signal's appeal
    assert {hindsight.RULE_BACK, hindsight.RULE_ANSWERED} <= set(states.DECIDE_RULES)
    assert states.WORK_AGAIN[hindsight.RULE_BACK] == "check" and states.WORK_AGAIN[hindsight.RULE_ANSWERED] == "check"
    # never "chase": that kind is the claims no payer ever answered, and Today's step for them opens exactly that kind
    assert "chase" not in set(states.WORK_AGAIN.values())
    kinds = {t["key"] for t in insights.WORK_TYPES}
    assert set(states.WORK_AGAIN.values()) <= kinds


# an appeal with the visit note, a rate letter, a coding-rule appeal, an authorization: their own routes are an appeal, a rate
# request, an appeal and a decision
OWN_ROUTES = [{"signal": "DENIED_MEDICAL_NECESSITY", "category": "denial", "actionable": "appeal", "carc": "50"},
              {"signal": "UNDERPAID_VS_OWN_RATE", "category": "underpayment", "actionable": "appeal"},
              {"signal": "PROCEDURE_BUNDLED", "category": "bundling", "actionable": "appeal", "carc": "97"},
              {"signal": "DENIED_AUTH", "category": "denial", "actionable": "appeal", "carc": "197"}]


@pytest.mark.parametrize("rule", sorted(states.WORK_AGAIN))
def test_every_rule_the_lists_call_a_follow_up_or_a_check_takes_a_route_no_bulk_appeal_takes(rule):
    """The review of 11 Dec 2026: hindsight's two Work now rules kept their signal's route (an appeal, a rate letter), so the
    run gave them no appeal_block and "Appeal everything appealable" could fax an item every list calls a follow-up or a
    check first. Every rule of the table takes the route its kind names ('call' for a follow-up, 'decide' for a check), and
    that route is one a run blocks a bulk appeal by (states.ROUTE_BLOCKS), whatever the item's signal. A bill to the patient
    the lists call a check first (states.PATIENT_AGAIN_RULES) keeps its own route, bill_patient, one such route too."""
    want = "bill_patient" if rule in states.PATIENT_AGAIN_RULES else {"follow": "call", "check": "decide"}[states.WORK_AGAIN[rule]]
    for f in OWN_ROUTES:
        assert states.route_of({"item": f}, {"work_state": "work_now", "rule": rule}) == want, (rule, f["signal"])
    assert want in states.ROUTE_BLOCKS
    # the same items under no such rule keep their own routes, appeals included (the case above is the rule's doing)
    assert [states.route_of({"item": f}, {"work_state": "work_now", "rule": "open"}) for f in OWN_ROUTES] == ["appeal", "rate", "appeal", "decide"]


@pytest.mark.parametrize("rule", sorted(states.WORK_AGAIN) + [None, "", "open", "open_late", "decided_no_appeal", "no_such_rule"])
def test_the_kind_of_work_follows_the_state_rule(rule):
    want = states.WORK_AGAIN.get(rule or "") or "bill"
    assert insights.work_type("SECONDARY_NOT_BILLED", None, None, rule) == want
    assert insights.work_type("DENIED_AUTH", "appeal", "197", rule) == (states.WORK_AGAIN.get(rule or "") or "auth")
    # a claim no payer ever answered (sent and never answered; forwarded and never paid) stays "chase" while its follow-up
    # has had no answer either; answered since, or a check first, it takes what is due now
    for sig in ("NO_ANSWER", "FORWARDED_TO_CARRIER"):
        got = insights.work_type(sig, "review", None, rule)
        assert got == ("chase" if (rule or "") in states.STILL_UNANSWERED or (rule or "") not in states.WORK_AGAIN
                       else states.WORK_AGAIN[rule]), (sig, rule)


def test_the_rules_that_still_mean_no_answer_are_follow_ups():
    """The review of 11 Dec 2026: a claim no payer answered, sent again per EMA and still unanswered (follow_up_due), had
    left "Chase the payer" for "Follow up on work done", so Today's "Chase claims the payer never answered" no longer
    counted it. The rules that still mean no answer are follow-ups ('call') that keep such a claim under "chase"; an answer
    since (work_answered) or a check first never does."""
    assert states.STILL_UNANSWERED == {"work_stale", "follow_up_due", "forwarded_late", "person_reported_follow_up"}
    assert all(states.WORK_AGAIN[r] == "follow" for r in states.STILL_UNANSWERED)
    assert insights.work_type("NO_ANSWER", "review", None, "follow_up_due") == "chase"
    assert insights.work_type("FORWARDED_TO_CARRIER", "review", None, "forwarded_late") == "chase"
    assert insights.work_type("NO_ANSWER", "review", None, "work_answered") == "follow"
    assert insights.work_type("NO_ANSWER", "review", None, "note_unread") == "check"
    # a second payer billed and never answered is a follow-up, never a claim nobody answered
    assert insights.work_type("SECONDARY_NOT_BILLED", None, None, "follow_up_due") == "follow"


# --------------------------------------------------------------------------------------- a count opens what it counted
SIGNALS = [("SECONDARY_NOT_BILLED", None, None), ("DENIED_AUTH", "appeal", "197"), ("NO_ANSWER", "review", None),
           ("FORWARDED_TO_CARRIER", "review", None),
           ("CLAIM_DENIED_UNPAID", "correct_and_resubmit", "16"), ("CLAIM_DENIED_UNPAID", "appeal", "197"),
           ("CLAIM_DENIED_UNPAID", "appeal", "999"), ("NOT_A_KNOWN_SIGNAL", "appeal", None), ("NOT_A_KNOWN_SIGNAL", None, None),
           ("EM_BUNDLED_MOD25", "appeal", "97"), ("REMIT_NOT_POSTED", None, None), (None, None, None)]
RULES = [None, "", "open", "decided_no_appeal", "touched_since"] + sorted(states.WORK_AGAIN)


@pytest.mark.parametrize("with_rule", [True, False])
def test_each_kind_lists_exactly_the_items_it_counts(with_rule):
    """For every kind of work, the rows insights.kind_sql selects are the rows insights.work_type names that kind, so a count
    and the list it opens agree; every row is of exactly one kind. A store that does not keep state_rule yet goes by the
    signal on both sides."""
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE findings (id INTEGER PRIMARY KEY, signal TEXT, actionable TEXT, carc TEXT"
              + (", state_rule TEXT)" if with_rule else ")"))
    rows = []
    for i, ((sig, act, carc), rule) in enumerate(itertools.product(SIGNALS, RULES)):
        if with_rule:
            c.execute("INSERT INTO findings VALUES (?,?,?,?,?)", (i, sig, act, carc, rule))
        else:
            c.execute("INSERT INTO findings VALUES (?,?,?,?)", (i, sig, act, carc))
        rows.append((i, insights.work_type(sig, act, carc, rule if with_rule else None)))
    cols = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
    seen: dict[int, list[str]] = {}
    for t in insights.WORK_TYPES:
        cond, params = insights.kind_sql(t["key"], cols)
        got = {r[0] for r in c.execute(f"SELECT id FROM findings WHERE {cond}", params)}
        assert got == {i for i, k in rows if k == t["key"]}, t["key"]
        for i in got:
            seen.setdefault(i, []).append(t["key"])
    assert all(len(v) == 1 for v in seen.values()) and len(seen) == len(rows)
    # with no columns given, the filter goes by the signal as before (a caller that cannot see the store's columns)
    for t in insights.WORK_TYPES:
        cond, params = insights.kind_sql(t["key"])
        got = {r[0] for r in c.execute(f"SELECT id FROM findings WHERE {cond}", params)}
        assert got == {i for i, ((sig, act, carc), _r) in enumerate(itertools.product(SIGNALS, RULES))
                       if insights.work_type(sig, act, carc) == t["key"]}


# ------------------------------------------------------------------------------------------------ both hosts, end to end
def _world(conn) -> None:
    """Four items in Work now: two second payers never billed (one billed since, a follow-up due), two authorization
    denials (one with a billing note in EMA RemitWatch cannot read)."""
    add_item(conn, "F-bill-open", signal="SECONDARY_NOT_BILLED", category="denial", actionable="bill", carc=None, state_rule="open",
             shortfall_cents=1100, patient_control_number="ZZ00T0011C001")
    add_item(conn, "F-bill-again", signal="SECONDARY_NOT_BILLED", category="denial", actionable="bill", carc=None,
             state_rule="follow_up_due", shortfall_cents=2200, patient_control_number="ZZ00T0012C001",
             state_basis="Nothing came from Otherplan Health by Oct 30, 2026 for its claim of Sep 15, 2026: call Otherplan Health")
    add_item(conn, "F-auth-note", signal="DENIED_AUTH", state_rule="note_unread", shortfall_cents=4400,
             patient_control_number="ZZ00T0013C001",
             state_basis="EMA has a billing note on this line, written after the payer's answer: read it before working")
    add_item(conn, "F-auth-open", signal="DENIED_AUTH", state_rule="open", shortfall_cents=8800, patient_control_number="ZZ00T0014C001")


def _pin_day(monkeypatch) -> None:
    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(TODAY + "T17:00:00+00:00"))


def _site(host: str, tmp_path, monkeypatch, world):
    """The API on `world`'s invented rows: the server's file store, or the serverless site's dashboard copy."""
    from fastapi.testclient import TestClient

    from remitwatch import api, cloud
    if host == "server":
        k = Kind("file", tmp_path)
        world(k.conn)
        path = str(tmp_path / "s.sqlite")
        k.store.close()
        monkeypatch.setattr(api, "DB_PATH", path)
    else:
        from remitwatch.state import LocalState
        k = Kind("compact", tmp_path)
        world(k.conn)
        root = tmp_path / "state"
        cloud.save_serving(LocalState(str(root)), k.conn)
        k.store.close()
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    _pin_day(monkeypatch)
    monkeypatch.setattr(api, "SHOW_PHI", False)
    return TestClient(api.app)


@pytest.fixture(params=["server", "serverless"])
def client(request, tmp_path, monkeypatch):
    return _site(request.param, tmp_path, monkeypatch, _world)


XHR = {"X-Requested-With": "remitwatch"}


def _again_world(conn) -> None:
    """A rate letter the bulk rule would take (open, Work now, nothing blocking, inside its window) under each rule the
    lists call a follow-up or a check first, as a store analysed before its block was given holds it (or a person's
    decision that gave none), and the same letter under no such rule."""
    for i, rule in enumerate(["open"] + sorted(states.WORK_AGAIN)):
        add_item(conn, f"F-again-{i:02d}", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", actionable="appeal", carc="45",
                 state_rule=rule, appeal_block=None, appeal_deadline="2027-03-01", shortfall_cents=1000 + i,
                 claim_key=f"CK-again-{i:02d}", patient_control_number=f"ZZ00T{i:04d}C001")


@pytest.fixture(params=["server", "serverless"])
def again_site(request, tmp_path, monkeypatch):
    return _site(request.param, tmp_path, monkeypatch, _again_world)


def test_an_item_the_lists_call_a_follow_up_or_a_check_is_never_appealed_in_bulk(again_site):
    """The review of 11 Dec 2026 (its first and worst defect): a bulk send re-checked only the bulk rule, so a ticked row on a
    page drawn before a run could fax an item every list now calls a follow-up or a check first. The send refuses every
    rule of states.WORK_AGAIN where the copy keeps the rule, on both hosts, with why; the bulk list never offers them."""
    from remitwatch import api
    rules = ["open"] + sorted(states.WORK_AGAIN)
    for i, rule in enumerate(rules[1:], start=1):
        r = again_site.post("/api/appeals/send", json={"finding_id": f"F-again-{i:02d}", "bulk": True}, headers=XHR).json()
        assert (r["status"], r["code"]) == ("held", "left_out"), (rule, r)
        assert r["reason"] == f"Not sent in bulk: {api.AGAIN_WORDS[states.WORK_AGAIN[rule]]}.", (rule, r)
    listed = {i["finding_id"] for i in again_site.get("/api/appeals/appealable").json()["items"]}
    assert listed == {"F-again-00"}


def _left_world(conn) -> None:
    """_again_world, and two rate letters whose blocks say more than their rule: EMA shows the line settled
    (settled_in_ema), the archive shows it likely paid (check_first)."""
    _again_world(conn)
    for fid, rule, block in (("F-settled", "settled_in_ema", "settled_in_ema"), ("F-likely", "check_first", "likely_paid")):
        add_item(conn, fid, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", actionable="appeal", carc="45", state_rule=rule,
                 appeal_block=block, appeal_deadline="2027-03-01", shortfall_cents=500, claim_key=f"CK-{fid}",
                 patient_control_number="ZZ00T0999C001")


@pytest.fixture(params=["server", "serverless"])
def left_site(request, tmp_path, monkeypatch):
    return _site(request.param, tmp_path, monkeypatch, _left_world)


def test_the_bulk_lists_left_out_line_names_every_item_a_letter_would_settle(left_site):
    """The review of 11 Dec 2026: "Appeal everything appealable" picked its items by the kind the lists show, so an item
    back in Work now after its work was neither listed nor on the Left out line: a rate letter EMA shows settled was named
    nowhere, and "likely paid" could no longer appear. The view picks by the kind the item's signal names, as a person's own
    fax does: every open letter in its window is listed or left out with why, and one the lists call a follow-up or a check
    first is left out under a reason of its own (a block that says more, settled or likely paid, says it)."""
    from remitwatch import api
    a = left_site.get("/api/appeals/appealable").json()
    listed = {i["finding_id"] for i in a["items"]}
    left = {i["finding_id"]: i for i in a["left_out"]["items"]}
    rules = ["open"] + sorted(states.WORK_AGAIN)
    assert listed == {"F-again-00"} and not listed & set(left)
    want = {f"F-again-{i:02d}": ("follow_up" if states.WORK_AGAIN[r] == "follow" else "check_first") for i, r in enumerate(rules) if i}
    want.update({"F-settled": "settled", "F-likely": "likely_paid"})
    assert {k: v["reason"] for k, v in left.items()} == want
    assert all(v["words"] == api.LEFT_OUT_WORDS[v["reason"]] for v in left.values())
    n_follow = sum(1 for r in rules[1:] if states.WORK_AGAIN[r] == "follow")
    n_check = len(rules) - 1 - n_follow
    lo = a["left_out"]
    assert (lo["n"], lo["follow_up"], lo["check_first"], lo["settled"], lo["likely_paid"]) == (len(want), n_follow, n_check, 1, 1)
    assert lo["line"] == (f"Left out: {len(want)} items (settled in EMA 1, likely paid 1, follow-up due {n_follow}, "
                          f"check first {n_check})")


def test_the_lists_counts_and_todays_work_put_a_worked_item_under_what_is_due_now(client):
    ids = lambda kind: sorted(r["finding_id"] for r in client.get(f"/api/findings?kind={kind}&limit=50").json()["items"])  # noqa: E731
    assert ids("bill") == ["F-bill-open"]
    assert ids("follow") == ["F-bill-again"] and ids("chase") == []
    assert ids("check") == ["F-auth-note"]
    assert ids("auth") == ["F-auth-open"]
    counts = client.get("/api/worklist/counts").json()
    kinds = {k["key"]: (k["n"], k["cents"]) for k in counts["kinds"] if k["n"]}
    assert kinds == {"bill": (1, 1100), "follow": (1, 2200), "check": (1, 4400), "auth": (1, 8800)}
    b = client.get("/api/brief").json()
    assert b["work_again"] == states.WORK_AGAIN
    work = {t["key"]: (t["n"], t["cents"]) for t in b["work"]["types"]}
    assert work == {"bill": (1, 1100), "follow": (1, 2200), "check": (1, 4400), "auth": (1, 8800)}
    assert b["no_answer"]["chase"]["n"] == 0             # Today's "Chase claims the payer never answered": none here
    # the Worklist's export says the same in its kind of work column
    import csv
    import io
    got = client.get("/api/findings.csv?view=worklist")
    assert got.status_code == 200
    table = list(csv.DictReader(io.StringIO(got.text)))
    by_kind = sorted((r["Kind of work"], r["Amount ($)"]) for r in table)
    labels = {t["key"]: t["label"] for t in insights.WORK_TYPES}
    assert by_kind == sorted([(labels["bill"], "11.00"), (labels["follow"], "22.00"), (labels["check"], "44.00"), (labels["auth"], "88.00")])


def _chase_world(conn) -> None:
    """Claims no payer ever answered: one nobody worked; one sent again per EMA's A/R and still unanswered (its follow-up
    due); one a payer forwarded to a carrier that never paid (forwarded_late); and one a payer answered since the work
    (work_answered: a follow-up, never a claim nobody answered). Beside them, a second payer billed and never answered."""
    common = dict(category="denial", actionable="review", carc=None, status="open", work_state="work_now", appeal_deadline="2027-06-01")
    add_item(conn, "F-na-open", signal="NO_ANSWER", state_rule="open", shortfall_cents=4400, patient_control_number="ZZ00T0023C001", **common)
    add_item(conn, "F-na-worked", signal="NO_ANSWER", state_rule="follow_up_due", appeal_block="call", shortfall_cents=3300,
             patient_control_number="ZZ00T0022C001", **common)
    add_item(conn, "F-fwd-late", signal="FORWARDED_TO_CARRIER", state_rule="forwarded_late", appeal_block="call", shortfall_cents=2200,
             patient_control_number="ZZ00T0024C001", **common)
    add_item(conn, "F-na-answered", signal="NO_ANSWER", state_rule="work_answered", appeal_block="call", shortfall_cents=1100,
             patient_control_number="ZZ00T0025C001", **common)
    add_item(conn, "F-bill-due", signal="SECONDARY_NOT_BILLED", state_rule="follow_up_due", appeal_block="call", shortfall_cents=500,
             patient_control_number="ZZ00T0026C001", **dict(common, actionable="bill"))


@pytest.fixture(params=["server", "serverless"])
def chase_site(request, tmp_path, monkeypatch):
    return _site(request.param, tmp_path, monkeypatch, _chase_world)


def test_the_chase_step_counts_every_claim_no_payer_answered_worked_once_or_not(chase_site):
    """The review of 11 Dec 2026: Today's "Chase claims the payer never answered" (api._no_answer_summary, the kind
    "chase") counted 1 of 2 never-answered claims: one sent again per EMA and still unanswered had moved to "Follow up on
    work done", which no step of Today's plan lists, and a claim a payer forwarded that the carrier never paid had left
    too. Every claim no payer answered is counted and listed there, on both hosts; one answered since is a follow-up."""
    b = chase_site.get("/api/brief").json()
    assert (b["no_answer"]["chase"]["n"], b["no_answer"]["chase"]["cents"]) == (3, 4400 + 3300 + 2200)
    chase = {r["finding_id"] for r in chase_site.get("/api/findings?kind=chase&status=open,in_progress&deadline=valid&limit=50").json()["items"]}
    assert chase == {"F-na-open", "F-na-worked", "F-fwd-late"}
    follow = {r["finding_id"] for r in chase_site.get("/api/findings?kind=follow&limit=50").json()["items"]}
    assert follow == {"F-na-answered", "F-bill-due"}
    kinds = {k["key"]: k["n"] for k in chase_site.get("/api/worklist/counts").json()["kinds"] if k["n"]}
    assert kinds == {"chase": 3, "follow": 2}
    assert {t["key"]: t["n"] for t in b["work"]["types"]} == {"chase": 3, "follow": 2}
    assert b["still_unanswered"] == sorted(states.STILL_UNANSWERED)            # the rows' copy of the rule (today.js kindFor)


def test_the_follow_up_kind_never_says_the_item_was_worked():
    """The review of 11 Dec 2026: the kind was "Follow up on work done", and its words said "Someone already worked this
    item", on rows, in the export, in Ask and on Today, though under some of its rules nobody at the practice did anything
    (a payer forwarded the claim to a carrier that never paid, an informational remittance's money never came, a payer paid
    short as secondary, the archive's follow-up after a payer took its answer back). Its words say what is due."""
    import re
    follow = next(t for t in insights.WORK_TYPES if t["key"] == "follow")
    assert follow["label"] == "Follow up with the payer"
    words = " ".join(str(follow[k]) for k in ("label", "short", "how", "needs"))
    assert not re.search(r"(?i)\b(already|worked|work done)\b", words), words


def test_the_rows_say_what_is_due_now_and_what_was_done_on_hover(tmp_path):
    """desk.js and today.js with invented rows (tests/worked_row_check.js), the brief's pieces taken from the server's own
    tables: a second payer billed since says Follow up with the payer and Follow up now, the state's words on hover; a note
    EMA holds says Check first; the same kinds with nothing done keep their first problem's kind and date; a denial only
    EMA shows goes by its reason, as on the server (a missing referral: Get the authorization); and no row under a rule
    nobody at the practice acted on says the item was worked. The brief is written in the test's own folder, never the
    machine's shared one (other checkouts' runs use it too: tests/conftest.py)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    brief = {"today": TODAY, "work_types": insights.WORK_TYPES, "work_again": states.WORK_AGAIN,
             "still_unanswered": sorted(states.STILL_UNANSWERED),
             "claim_kinds": {k: sorted(v) for k, v in insights.CLAIM_KIND_CARCS.items()},
             "claim_denials": list(insights.CLAIM_DENIALS),
             "labels": {k: {"label": v[0], "next": v[1], "work": insights.SIGNAL_WORK.get(k), "short": insights.SHORT_LABELS.get(k, v[0])}
                        for k, v in insights.SIGNAL_LABELS.items()}}
    path = tmp_path / "worked_row_brief.json"
    path.write_text(json.dumps(brief))
    r = subprocess.run([node, os.path.join(HERE, "worked_row_check.js"), os.path.join(os.path.dirname(HERE), "remitwatch", "static"), str(path)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


# ------------------------------------------------------------- what to do: the export, Ask and the panel's box say it
def _short(kind: str) -> str:
    return next(t["short"] for t in insights.WORK_TYPES if t["key"] == kind)


STEP_BASIS = {
    "bill": ("Billed to Otherplan Health by a person on Oct 1, 2026; nothing from Otherplan Health by Nov 1, 2026: ask "
             "Otherplan Health whether it received the claim"),
    "touched": "Nothing settled it by Jun 2, 2026. Something happened on this claim since Mar 28, 2026. Check it before working it.",
    "mcr": "A reopening was asked of Medicare on Sep 1, 2026; no answer from the payer by Oct 31, 2026: follow up",
    "chase": "Sent again per EMA on Sep 10, 2026; no answer from the payer by Oct 10, 2026: follow up",
}
STEP_IDS = {k: f"{i:02d}" * 12 for i, k in enumerate(("bill", "touched", "note", "mcr", "chase", "open"), start=1)}
STEP_CLAIMS = {k: f"ZZ00T00{40 + i}C001" for i, k in enumerate(STEP_IDS)}


def _step_world(conn) -> None:
    """Six items in Work now: a second payer a person billed six weeks ago, no answer since (a follow-up); a medical
    necessity denial the trace put back (something happened on its claim since it was listed: a check first); an
    authorization denial with a billing note RemitWatch cannot read, stored with no words of its own (a check first); a
    Medicare correction asked as a reopening and followed up (a follow-up, never Medicare's first route again); a claim no
    payer ever answered, sent again and still unanswered (it stays "Chase the payer"); an authorization denial nobody
    worked."""
    common = dict(status="open", work_state="work_now", appeal_deadline="2027-03-01")
    add_item(conn, STEP_IDS["bill"], signal="SECONDARY_NOT_BILLED", category="denial", actionable="bill", carc=None,
             state_rule="follow_up_due", appeal_block="call", state_basis=STEP_BASIS["bill"], shortfall_cents=2200,
             patient_control_number=STEP_CLAIMS["bill"], **common)
    add_item(conn, STEP_IDS["touched"], signal="DENIED_MEDICAL_NECESSITY", category="denial", actionable="appeal", carc="50",
             state_rule="touched_unsettled", appeal_block="check_first", state_basis=STEP_BASIS["touched"], shortfall_cents=5500,
             patient_control_number=STEP_CLAIMS["touched"], **common)
    add_item(conn, STEP_IDS["note"], signal="DENIED_AUTH", category="denial", actionable="appeal", carc="197", state_rule="note_unread",
             appeal_block="check_first", state_basis=None, shortfall_cents=4400, patient_control_number=STEP_CLAIMS["note"], **common)
    add_item(conn, STEP_IDS["mcr"], signal="DENIED_MISSING_MODIFIER", category="denial", actionable="correct_and_resubmit", carc="4",
             payer_group="Medicare", payer_kind="medicare", deadline_basis="Medicare reopening: a year from the remittance",
             state_rule="follow_up_due", appeal_block="call", state_basis=STEP_BASIS["mcr"], shortfall_cents=3300,
             patient_control_number=STEP_CLAIMS["mcr"], **common)
    add_item(conn, STEP_IDS["chase"], signal="NO_ANSWER", category="denial", actionable="review", carc=None, state_rule="follow_up_due",
             appeal_block="call", state_basis=STEP_BASIS["chase"], shortfall_cents=1100, patient_control_number=STEP_CLAIMS["chase"],
             **common)
    add_item(conn, STEP_IDS["open"], signal="DENIED_AUTH", category="denial", actionable="appeal", carc="197", state_rule="open",
             shortfall_cents=8800, patient_control_number=STEP_CLAIMS["open"], **common)


# what each item's step says, and under which kind: the state's own words under a follow-up or a check first (the kind's
# short words when the run stored none), its signal's step under any other kind (a claim nobody answered stays a chase)
STEP_WANT = {"bill": ("follow", STEP_BASIS["bill"]), "touched": ("check", STEP_BASIS["touched"]), "note": ("check", _short("check")),
             "mcr": ("follow", STEP_BASIS["mcr"]), "chase": ("chase", insights.SIGNAL_LABELS["NO_ANSWER"][1]),
             # (its own step since the read of 24 Dec 2026: a visit needs no authorization to look for)
             "open": ("auth", "Dispute the denial: an office visit seldom needs an authorization of its own. What was given or done that day may.")}


@pytest.mark.parametrize("rule", RULES)
def test_what_to_do_follows_the_kind_the_lists_name(rule):
    """insights.due_now, where the export, Ask and the item's box take what is due now: under every rule of
    states.WORK_AGAIN and every signal, the state's own words (the kind's short words when the run stored none) exactly
    where the item's kind is the rule's; None under any other rule, and for a claim no payer answered whose follow-up had
    no answer either (it stays "Chase the payer", and its chase step says what to do)."""
    for sig, act, carc in SIGNALS:
        kind, again = insights.work_type(sig, act, carc, rule), states.WORK_AGAIN.get(rule or "")
        mine = bool(again) and kind == again
        assert insights.due_now(sig, act, carc, rule, "  Words of the state.  ") == ("Words of the state." if mine else None), (sig, rule)
        assert insights.due_now(sig, act, carc, rule, None) == (_short(kind) if mine else None), (sig, rule)
        if again and not mine:
            assert kind == "chase" and rule in states.STILL_UNANSWERED, (sig, rule)


@pytest.fixture(params=["server", "serverless"])
def step_site(request, tmp_path, monkeypatch):
    return _site(request.param, tmp_path, monkeypatch, _step_world)


def test_the_exports_what_to_do_says_what_is_due_now_under_the_kind_it_names(step_site):
    """The review of 11 Dec 2026 (export-and-ask-step): the Worklist export's "Kind of work" said "Follow up with the payer"
    or "Check first", and its "What to do" beside it the first step of the item's first problem: "Send the claim to the
    second payer" for a second payer a person billed six weeks ago, "Appeal with the visit note" for a denial the trace
    put back to check first. It now says what is due: the state's own words (what happened and what to do, as the row shows
    on hover), or the kind's when the run stored none; a Medicare correction followed up is never Medicare's first route
    again. Every other item keeps its signal's step, a claim no payer answered its chase. On both hosts."""
    import csv
    import io
    labels = {t["key"]: t["label"] for t in insights.WORK_TYPES}
    rows = {r["Claim ID"]: r for r in csv.DictReader(io.StringIO(step_site.get("/api/findings.csv?status=all&view=worklist").text))}
    got = {k: (rows[STEP_CLAIMS[k]]["Kind of work"], rows[STEP_CLAIMS[k]]["What to do"]) for k in STEP_IDS}
    assert got == {k: (labels[kind], words) for k, (kind, words) in STEP_WANT.items()}


def test_the_items_what_to_do_box_says_what_is_due_now(step_site):
    """The item's What to do box, drawn when its next step cannot be worked out (today.js whatToDoHtml), says the finding's
    next_step before its signal's: the same words as the export for an item under a follow-up or a check first."""
    for k, (_kind, words) in STEP_WANT.items():
        f = step_site.get(f"/api/findings/{STEP_IDS[k]}").json()["finding"]
        assert f["next_step"] == (None if k == "chase" else words), k


def test_asks_item_says_what_is_due_now_beside_its_kind(step_site, monkeypatch):
    """Ask's item record (ask_items._base) gave "what_to_do" from the item's signal beside a "kind_of_work" of Follow up
    with the payer or Check first. It gives the first line of the item's own page and when not to do it (since 29 Dec 2026: one wording, never
    a second one beside it), its dates as days from today and its claim id kept out, as every sentence Ask passes on (ask_items._said)."""
    from remitwatch import api, api_chat, ask_items
    from tests.test_chat import FakeClient, text, tool_results, tool_use
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setattr(api, "OWNER_PASSWORD", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT"):
        monkeypatch.delenv(name, raising=False)
    names = {t["name"] for t in ask_items.TOOLS}
    monkeypatch.setattr(api_chat, "TOOLS", [t for t in api_chat.TOOLS if t["name"] not in names] + ask_items.TOOLS)
    monkeypatch.setattr(api_chat, "RUN", dict(api_chat.RUN, **ask_items.RUN))
    monkeypatch.setattr(api_chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    keys = list(STEP_IDS)
    fake = FakeClient([([tool_use("item", {"id": STEP_IDS[k], "part": "route"}, f"t{i}") for i, k in enumerate(keys)], "tool_use"),
                       ([text("Done.")], "end_turn")])
    monkeypatch.setattr(api_chat, "_client", lambda: fake)
    r = step_site.post("/api/chat", json={"messages": [{"role": "user", "text": "What is due on each?"}]}, headers=XHR)
    assert r.status_code == 200, r.text
    results = tool_results(fake.sent)
    assert len(results) == len(keys) and not any(err for err, _got in results), results
    for k, (_err, got) in zip(keys, results):
        assert got["kind_of_work"]["key"] == STEP_WANT[k][0], k
        page = _page_line(step_site, STEP_IDS[k])
        assert got["what_to_do"] == ask_items._said(page, ask_items._secrets(STEP_CLAIMS[k], None)) and page, (k, got["what_to_do"], page)
        assert "2026" not in got["what_to_do"] and got["what_to_do"] != insights.SIGNAL_LABELS["SECONDARY_NOT_BILLED"][1], k
    blob = json.dumps(fake.sent)
    assert not any(c in blob for c in STEP_CLAIMS.values())


def test_every_rows_kind_on_the_page_is_the_servers(client, tmp_path):
    """today.js kindFor against insights.work_type for every signal the labels name (and one they do not), each action, the
    reason codes that decide a whole claim denial's kind, and every state rule (tests/kind_parity_check.js): a row's badge,
    its date's verb and its fax paths say the kind its list and its count put it under. The review of 11 Dec 2026: a denial
    only EMA saw (EMA_DENIED, which the server works like a whole claim denied: insights.CLAIM_DENIALS) took another kind
    on its row. The page reads the server's own brief (GET /api/brief), on both hosts."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    carcs = sorted({c for v in insights.CLAIM_KIND_CARCS.values() for c in v} | {"16", "999"})
    # with each later window's kind (findings.late_kind) for an item open only under it (open_late), and none for the rest:
    # the merge of list/states and list/story put the later window's work (insights.LATE_FIX_FROM, LATE_DISPUTE_FROM) under
    # the state's work again in both readings, so the page and the server must still name one kind for every row
    # and under every other rule route_of reads the later window under (states.LATE_KIND_RULES: a person's Started keeps
    # it, the review of 14 Dec 2026, M1): the page reads them from the brief (late_kind_rules)
    lates = {r: [None, "corrected", "reopening", "appeal", "something_else"] for r in states.LATE_KIND_RULES}
    cases = [[sig, act, carc, rule, insights.work_type(sig, act, carc, rule, late), late]
             for sig in sorted(insights.SIGNAL_LABELS) + ["NOT_A_KNOWN_SIGNAL", None]
             for act in (None, "appeal", "correct_and_resubmit", "review", "bill", "ask_second")
             for carc in ([None, ""] + carcs if sig in insights.CLAIM_DENIALS else [None, "50"])
             for rule in list(dict.fromkeys(RULES + list(states.LATE_KIND_RULES)))
             for late in lates.get(rule, [None])]
    assert {"EMA_DENIED", "CLAIM_DENIED_UNPAID"} <= set(insights.CLAIM_DENIALS)
    # both later windows change some kinds here, so the check reads them
    assert any(c[4] == "fix" != insights.work_type(*c[:3]) for c in cases if c[3] == "open_late" and c[5] == "corrected")
    assert any(c[4] == "fix" != insights.work_type(*c[:3]) for c in cases if c[3] == "open_late" and c[5] == "reopening")
    assert any(c[4] == insights.LATE_DISPUTE_TO and insights.work_type(*c[:3]) == "fix"
               for c in cases if c[3] == "open_late" and c[5] == "appeal")
    assert any(c[4] == insights.LATE_DISPUTE_TO and insights.work_type(*c[:3]) == "fix"
               for c in cases if c[3] == "person_started" and c[5] == "appeal")
    brief, cases_path = tmp_path / "kind_brief.json", tmp_path / "kind_cases.json"
    brief.write_text(json.dumps(client.get("/api/brief").json()))
    cases_path.write_text(json.dumps(cases))
    r = subprocess.run([node, os.path.join(HERE, "kind_parity_check.js"), os.path.join(os.path.dirname(HERE), "remitwatch", "static"),
                        str(brief), str(cases_path)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
