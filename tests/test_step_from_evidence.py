"""
What to do on an item whose evidence says more than its signal, in the Worklist export, Ask and the item's What to do box
(the release review of 22 Dec 2026, states and story).

Release 2 lists items its signals' plain steps do not fit. The drawer read their evidence and said the right thing; the export,
Ask and the box the drawer falls back to said the signal's step, which contradicted it:
- a line the payer's remittance left out, or EMA shows no answer for beside an answered line: "Look the claim up ... If the
  payer has no record of it, send it again", where the payer did answer the claim, and the drawer says to ask for that line;
- a claim EMA last called Rejected or not sent: the same words, where the drawer says to fix it or release it, and send it;
- a denial the payer paid in part since, or may have paid on another claim: "Send what the remark asks for ... and resubmit" or
  "Appeal with the visit note", where the drawer says to check that payment first and ask only for the rest;
- a second payer's share whose first payer is known to EMA alone: "Send the claim to the second payer with the first payer's
  remittance", where no such remittance is on file and the drawer says to get the EOB first;
- a payment whose 835 carries no trace number: "post the payment in EMA under the trace shown", where there is none.

Now each of those steps is worded once (story.short_step and the functions it reads): the drawer says it and adds its detail,
and the export, Ask and the box say the same. The drawer's words did not change.

Every claim, patient, payer, check and amount here is invented (the builders of the tests named). Each test runs on the
server's store file and on the serverless host's compact store and dashboard copy.
"""
from __future__ import annotations

import csv
import io
import json
from types import SimpleNamespace

import pytest

from remitwatch import api, api_chat, appeals, ask_items, detect, insights, states
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import _env  # noqa: F401  (the EMA reports' settings every builder below runs under)
from tests.test_dispute_after_corrected_limit import _send_site
from tests.test_own_limit_on_the_pages import HOSTS, _drawn, _text

LABEL = {k: v[1] for k, v in insights.SIGNAL_LABELS.items()}
BCBS = "Anthem / BCBS"
PART = "ZZ00T0111C002"      # the claim the payer's later, partial payment came under (tests/test_detect_more_money_gaps)
APART = "ZZ00T0222C001"     # a claim of another bill that may have paid the service


# ---------------------------------------------------------------------------------------------------- the invented items
def _kind(host: str) -> str:
    return "file" if host == "server" else "compact"


def _left_out(host, tmp_path, monkeypatch):
    """Blue Cross's remittance of Mar 28 pays the visit's 99214 and does not name its 17110 (tests/test_detect_line_left_out)."""
    from tests import test_detect_line_left_out as lo
    s, lg = lo._world(tmp_path, _kind(host), monkeypatch)
    lo._rates(s, {"17110": (130, 100)})
    lo._visit(s, lg, tmp_path, "both", 401)
    lo._answer(s, 401, [lo.PAID])
    lo.run(s, lg)
    f = lo._items(s, 401)[0]
    lg.close()
    return s, f, lo.TODAY


def _answered_in_ema(host, tmp_path, monkeypatch):
    """EMA posted Blue Cross's paper check on the visit's 99213 on Apr 1, and nothing at all on its 17000."""
    from tests import test_detect_unanswered_more as um
    s, lg = um._world(tmp_path, _kind(host), monkeypatch)
    lk = um._partial_world(s, lg, tmp_path, n=320)
    um.run(s, lg)
    f = um.chases(s)[f"link:{lk}"]
    lg.close()
    return s, f, um.TODAY


def _never_reached(host, tmp_path, monkeypatch):
    """EMA last called the claim Batched for Printing on Apr 20, and no report since shows it."""
    from tests import test_detect_unanswered_more as um
    s, lg = um._world(tmp_path, _kind(host), monkeypatch)
    um._rejected_world(s, lg, tmp_path, n=312, svc=um.D(2026, 4, 6), status="Batched for Printing")
    um.run(s, lg)
    f = um.chases(s)[f"link:{F.link_no(312)}"]
    lg.close()
    return s, f, um.TODAY


def _other_payer_id(host, tmp_path, monkeypatch):
    """The patient's earlier claim went under the same payer ID with no answer, and Humana paid it once it went under another."""
    from tests import test_never_answered_payer_id as pi
    s = pi._world(tmp_path, _kind(host))
    f = pi._chased(s, "t1", today=pi.TODAY)[pi.NEW]
    return s, _by_id(s, f["finding_id"]), pi.TODAY


def _paid_in_part(host, tmp_path, monkeypatch, code="99213", carc="16"):
    """The payer denied the service and later paid $40 of the $90 it brings, on another claim id."""
    from tests import test_detect_more_money_gaps as mg
    from tests import test_selfcheck as ts
    k = ts.Kind(_kind(host), tmp_path)
    mg._denied_then(k.conn, [(code, 150, 40, [("CO", "45", 110)], mg.SVC, {"allowed": 40})], code=code, carc=carc)
    mg.detect(k)
    return k.store, _by_claim(k.store, "ZZ00T0111C001"), ts.TODAY


def _records_denied(host, tmp_path, monkeypatch):
    return _paid_in_part(host, tmp_path, monkeypatch, code="11102", carc="50")


def _perhaps_paid(host, tmp_path, monkeypatch):
    """The same denial, with a payment found that may be its own (detect's "Possibly paid on claim ...")."""
    s, f, today = _paid_in_part(host, tmp_path, monkeypatch)
    ev = {k: v for k, v in json.loads(f["evidence"]).items() if k != "paid_short"}
    s.conn.execute("UPDATE findings SET hint = ?, evidence = ? WHERE finding_id = ?",
                   (f"Possibly paid on claim {APART} (2026-10-20)", json.dumps(ev), f["finding_id"]))
    s.conn.commit()
    _worded_again(s, today)
    return s, _by_claim(s, "ZZ00T0111C001"), today


def _worded_again(s, today):
    """The run's own last step, on an item a test changed after its run: the first line of its page, kept for the lists."""
    detect.Detector(s, run_id="worded-again", today=today)._page_steps()


def _second_payer(host, tmp_path, monkeypatch):
    """Blue Cross's $90 is posted in EMA with no remittance on file; Cigna, the second payer, was never billed for the $30 left."""
    from tests import test_detect_second_payer_more as sp
    from tests import test_second_payer_known_to_ema_alone as ea
    w = sp.W(_kind(host), tmp_path, monkeypatch)
    ea.load(w, sp.ema_claim(8, allowed=120), ar_rows=[sp.ar(8)])
    w.run(ea.LATER)
    f = ea.the_item(w)
    w.lg.close()
    return w.s, f, ea.LATER


def _payment(build):
    """A payment of an 835 with no trace number that EMA never posted (tests/test_detect_unposted_more)."""
    def make(host, tmp_path, monkeypatch):
        from remitwatch import ema_ledger as el
        from remitwatch import ema_reports as er
        from remitwatch.store import Store
        from tests import test_detect_unposted_more as u
        from tests.test_guard_unposted_claims import SALT_HEX
        if host != "server":
            monkeypatch.setenv("REMITWATCH_MODE", "serverless")
            monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
        s = Store(str(tmp_path / "s.sqlite")) if host == "server" else Store(":memory:", compact=True)
        er.ensure_schema(s.conn)
        detect.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        s.conn.commit()
        lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
        tk = build(u, s, lg, tmp_path)
        u.run(s)
        f = u.listed(s, tk)[0]
        lg.close()
        return s, _by_id(s, f["finding_id"]), "2026-05-03"
    return make


def _one_claim(u, s, lg, tmp_path):
    tk = u._no_trace(s, "")
    u.load(s, lg, tmp_path, [u.charge(F.link_no(1)), u.later()], u.pairs(1))
    return tk


def _with_a_copy(u, s, lg, tmp_path):
    """The remittance with no trace pays claim 1, which the payer's traced 835 of the day paid the same, and claim 2."""
    u.remit(s, trace=F.check_no(1), paid_on="2026-03-20", claims=[u._cl(1, 90)])
    tk = u.remit(s, trace="", paid_on="2026-03-20", claims=[u._cl(1, 90), u._cl(2, 70)])
    rows, ar = u._ema(1, 2)
    u.load(s, lg, tmp_path, rows + [u.pay(F.link_no(1), F.check_no(1), 90)], ar)
    return tk


def _rows(s, where: str, args: tuple) -> list[dict]:
    cur = s.conn.cursor()
    cur.row_factory = None
    cur.execute(f"SELECT * FROM findings WHERE {where} AND COALESCE(stale, 0) = 0", args)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _by_claim(s, pcn: str) -> dict:
    got = _rows(s, "patient_control_number = ? AND work_state = 'work_now'", (pcn,))
    assert len(got) == 1, [(g["signal"], g["work_state"]) for g in got]
    return got[0]


def _by_id(s, fid: str) -> dict:
    return _rows(s, "finding_id = ?", (fid,))[0]


# ------------------------------------------------------------------------------------------------------ the four readers
def _says(host, tmp_path, monkeypatch, store, f: dict, today: str) -> dict:
    """What the drawer, the Worklist export, Ask and the drawn What to do box say of one item, on the site of `host`."""
    path = store.conn.execute("PRAGMA database_list").fetchone()[2]
    c = _send_site(SimpleNamespace(store=store), host, tmp_path, monkeypatch, today)
    if host == "server":
        monkeypatch.setattr(api, "DB_PATH", path)
    monkeypatch.setattr(api_chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    page = c.get(f"/api/findings/{f['finding_id']}?story=1").json()
    url = f"/api/findings.csv?view=worklist&status=open,in_progress&signal={f['signal']}"        # the Worklist's "To do and started"
    rows = [r for r in csv.DictReader(io.StringIO(c.get(url).text)) if (r["Claim ID"] or "") == (f["patient_control_number"] or "")]
    assert len(rows) == 1, rows
    ask = ask_items.item_answer(f["finding_id"], "all")
    drawn = _drawn(c.get("/api/brief").json(), page=page)
    box = _text(drawn["box"]) if drawn else f"What to do: {page['finding']['next_step'] or LABEL[f['signal']]} You need"
    return {"drawer": page["explain"]["next_step"]["action"], "steps": page["explain"]["next_step"]["steps"],
            "why": page["explain"]["verdict"]["sentence"],
            "export": rows[0]["What to do"], "export_what": rows[0]["What happened"], "amount": rows[0]["Amount ($)"],
            "ask": ask["what_to_do"], "ask_what": ask["what_happened"],
            "box": box.split("What to do: ", 1)[1].split(" You need", 1)[0]}


IN_PART_LABEL = "The payer answered part of the claim and never the rest"
USUAL = " (That limit is not confirmed for {}: check it with them.)"        # (the usual limit of its kind of payer: unanswered.usual_limit)
# each invented item: how it is built, its amount, the drawer's step, and what happened to it
CASES = {
    "a line the remittance left out": (
        _left_out, "100.00",
        f"{BCBS}'s remittance of Mar 28, 2026 (check ending 0401) answers 99214 and does not name 17110, and no other remittance on file "
        f"answers it: ask {BCBS} whether it has 17110 on this claim and to process it, or send a corrected claim that lists every service "
        "of the visit. Its first-filing limit passed on May 31, 2026: send it with proof it was first sent on time (the clearinghouse "
        f"acceptance report or EMA's submission date), by May 31, 2028.{USUAL.format(BCBS)}", IN_PART_LABEL),
    "a line EMA shows no answer for": (
        _answered_in_ema, "",               # no rate of the payer's for the code on file, so no amount
        f"{BCBS} answered 99213 on Apr 1, 2026, and nothing is posted in EMA for 17000: read that answer (the EOB) first, then post what "
        f"it says, or ask {BCBS} to process 17000.", IN_PART_LABEL),
    "a claim that never reached the payer": (
        _never_reached, "",
        f"Release it from EMA's print batch and send it to {BCBS} as a first claim: EMA last showed it there on Apr 20, 2026, and nothing "
        f"shows it was ever sent. It can go electronically or on paper. It must reach the payer by Jul 5, 2026, its first-filing limit.{USUAL.format(BCBS)}",
        "Rejected or not sent when EMA last showed it, and never answered"),
    "a claim sent under a payer ID that never answers": (
        _other_payer_id, "82.40",
        "Send it again now as a new claim to Humana under payer ID HUX02, not HUX01: this patient's claim of Feb 23, 2026 went under "
        "payer ID HUX01 with no answer, and Humana paid it on May 1, 2026 after it went under HUX02 on Apr 10, 2026. It must reach "
        f"Humana by May 31, 2026, its first-filing limit.{USUAL.format('Humana')}", "Sent, and the payer never answered"),
    "missing information, paid in part since": (
        _paid_in_part, "50.00",
        f"Check first: Partly paid on claim {PART} (Oct 20, 2026): $40.00 of the $90.00 this service brings, $50.00 left. Open Testcare "
        f"Health's answer on claim {PART}: if its contract pays this service no more than that, let it go with that reason; if not, ask "
        f"Testcare Health to reprocess claim {PART} at its rate for the $50.00 left (a reconsideration of that answer).",
        "Denied: information missing"),
    "not medically necessary, paid in part since": (
        _records_denied, "50.00",
        f"Check first: Partly paid on claim {PART} (Oct 20, 2026): $40.00 of the $90.00 this service brings, $50.00 left. Open Testcare "
        f"Health's answer on claim {PART}: if its contract pays this service no more than that, let it go with that reason; if not, ask "
        f"Testcare Health to reprocess claim {PART} at its rate for the $50.00 left (a reconsideration of that answer).",
        "Denied as not medically necessary"),
    "perhaps paid on another claim": (
        _perhaps_paid, "50.00",
        f"Check first: Possibly paid on claim {APART} (Oct 20, 2026). Open that claim and see whether it pays this service; if it does, "
        "mark this item Paid with that payment; if not, work the denial.", "Denied: information missing"),
    "a second payer, the first known to EMA alone": (
        _second_payer, "30.00",
        f"Get {BCBS}'s EOB, then bill Cigna for $30.00 (the patient's share): EMA shows {BCBS} paid (posted Apr 3, 2026), and nothing "
        "from Cigna is on file.", "Second payer never billed"),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("case", list(CASES))
def test_the_export_ask_and_the_box_say_the_drawers_step(case, host, tmp_path, monkeypatch):
    """One sentence for each shape, the drawer's own, in all four, with the day a claim sent now must reach the payer by (a
    never-answered item's File by can be later than its first-filing limit): the export and the box say it as it is, Ask with
    its dates as days from today and its claim numbers kept out. None says the signal's plain step. What happened, in the
    export and Ask, never says a payer that answered part of a claim answered none of it, or that a claim EMA last called
    Rejected or not sent went out."""
    build, amount, step, label = CASES[case]
    store, f, today = build(host, tmp_path, monkeypatch)
    got = _says(host, tmp_path, monkeypatch, store, f, today)
    assert got["drawer"] == step, got["drawer"]
    assert got["export"] == step, got["export"]
    assert got["box"] == step, got["box"]
    assert got["amount"] == amount, got["amount"]
    assert (got["export_what"], got["ask_what"]) == (label, label), (got["export_what"], got["ask_what"])
    assert got["ask"] != LABEL[f["signal"]] and "2026" not in got["ask"], got["ask"]
    # Ask's own words for a day, a check's last four and an id take their places; the rest of the sentence is the same
    pcn = f["patient_control_number"]
    said = ask_items._said(step, ask_items._secrets(pcn, detect.bill_of(pcn) if pcn else None))
    assert got["ask"] == said, (got["ask"], said)
    assert PART not in got["ask"] and APART not in got["ask"], got["ask"]


@pytest.mark.parametrize("host", HOSTS)
def test_an_item_a_person_started_since_the_run_says_it_too(host, tmp_path, monkeypatch):
    """The run left it waiting, and a person pressed Started since: every list has it in Work now at once, so its What to do is
    the evidence's step there too, in the box as in the export and Ask."""
    store, f, today = _left_out(host, tmp_path, monkeypatch)
    store.conn.execute("UPDATE findings SET work_state = 'waiting', state_rule = 'listed_under', status = 'in_progress', "
                       "status_changed_at = ? WHERE finding_id = ?", (f"{today}T18:00:00+00:00", f["finding_id"]))
    store.conn.execute("UPDATE detection_runs SET started_at = ?", (f"{today}T12:00:00+00:00",))
    got = _says(host, tmp_path, monkeypatch, store, _by_id(store, f["finding_id"]), today)
    step = CASES["a line the remittance left out"][2]
    assert got["export"] == got["box"] == step, (got["export"], got["box"])
    assert "does not name 17110" in got["ask"], got["ask"]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("build,deposit,more", [
    (_one_claim, "$90.00", ""),
    (_with_a_copy, "$160.00", f" The 835 also paid $90.00 on 1 claim that the payer's 835 of Mar 20, 2026 (trace ending {F.check_no(1)[-4:]}) "
     "paid the same. That is one payment on two remittances, so it is not in this item: do not post it twice."),
], ids=["one claim", "part of it on another remittance"])
def test_a_payment_with_no_trace_is_found_by_its_date_and_amount(build, deposit, more, host, tmp_path, monkeypatch):
    """The 835 carries no trace number, so nothing can be posted "under the trace shown": the export, Ask and the box say to find
    the deposit by its date and amount, both named (the export has no column for a payment's date), and to post it under its own
    number, as the drawer's steps do. An item for part of the payment names the whole deposit, which is what the bank shows, and
    what another remittance already carries."""
    store, f, today = _payment(build)(host, tmp_path, monkeypatch)
    assert f["signal"] == "REMIT_NOT_POSTED"
    got = _says(host, tmp_path, monkeypatch, store, f, today)
    step = (f"Find the {deposit} deposit of Mar 20, 2026 on the bank statement (or the payer's portal): the 835 carries no trace number, so "
            "its date and amount are the way to find it. Post the payment in EMA under the deposit's own number (the EFT trace or check "
            f"number the bank shows). If EMA already holds the money under another number, there is nothing to post.{more}")
    assert got["export"] == got["box"] == step, (got["export"], got["box"])
    assert "trace shown" not in got["ask"] and "carries no trace number" in got["ask"], got["ask"]
    assert "on Mar 20, 2026" in got["drawer"], got["drawer"]
    steps = " ".join(got["steps"])
    for said in ("the 835 carries no trace number, so its date and amount are the way to find it", more.strip(),
                 "under the deposit's own number (the EFT trace or check number the bank shows)",
                 "If EMA already holds the money under another number, there is nothing to post"):
        assert said in steps, (said, steps)


# ------------------------------------------------------------------------------------------------------ the panel's Why line
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("build,said", [
    (_answered_in_ema, f"Unanswered in part: {BCBS} answered 99213 on Apr 1, 2026, and nothing is posted in EMA for 17000; no answer for it "
                       "in 93 days; "),
    (_left_out, f"Unanswered in part: {BCBS}'s remittance of Mar 28, 2026 answers 99214 and does not name 17110; no answer for it in 93 days; "),
], ids=["in EMA's postings", "on the remittance"])
def test_the_why_line_of_a_claim_answered_in_part_says_so(build, said, host, tmp_path, monkeypatch):
    """The payer answered the visit's other line, and EMA posted that answer: the panel's title and step said so, and its Why
    line said "Unanswered: no answer from any payer in 93 days"."""
    store, f, today = build(host, tmp_path, monkeypatch)
    got = _says(host, tmp_path, monkeypatch, store, f, today)
    assert got["why"].startswith(said), got["why"]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("status,facility,said", [
    ("Batched for Printing", "", "Never left EMA: Batched for Printing since "),
    ("Batched for Printing", "ASC facility claim: ", "ASC facility claim: Never left EMA: Batched for Printing since "),
    ("Rejected", "", "Never reached the payer: Rejected before reaching Cigna (EMA: Rejected): "),
], ids=["not sent", "the surgery center's claim", "rejected"])
def test_the_why_line_of_a_claim_that_never_left_ema_says_so_once(status, facility, said, host, tmp_path, monkeypatch):
    """A second payer's claim still in EMA's print batch: the item's title opens with "Never left EMA", and its Why line put the
    same words before it ("Never left EMA: Never left EMA: Batched for Printing since ..."). A rejected claim's title does not."""
    from tests import test_detect_second_payer_more as sp
    w = sp.W(_kind(host), tmp_path, monkeypatch)
    sp.first_payer(w, 8)
    w.load(sp.ema_claim(8) + [sp.late(sp.D(2026, 5, 8))], sp.second_ar(8, status))
    w.run("2026-05-10")
    f = next(x for x in w.items("COALESCE(stale, 0) = 0") if x["signal"] in ("NOT_SENT", "REJECTED_PRE_PAYER"))
    w.conn.execute("UPDATE findings SET title = ? || title WHERE finding_id = ?", (facility, f["finding_id"]))
    w.conn.commit()
    w.lg.close()
    why = _says(host, tmp_path, monkeypatch, w.s, f, "2026-05-10")["why"]
    assert why.startswith(said) and why.count("Never left EMA") <= 1, why


# ------------------------------------------------------------------------------- where another rule decides, or nothing more is known
def _item(**kw) -> dict:
    return {**dict(signal="NO_ANSWER", payer_group=BCBS, payer_kind="commercial", service_date="2026-03-02", procedure_code="17110",
                   work_state="work_now", state_rule="open", shortfall_cents=10000, evidence={}), **kw}


IN_PART = {"answered_in_part": {"source": "835", "codes": ["99214"], "on": "2026-03-28", "check_tail": "0401"}, "codes": ["17110"]}
SHORT_PAID = {"paid_short": {"claim": PART, "payment_date": "2026-10-20", "paid_cents": 4000, "expected_cents": 9000, "left_cents": 5000}}
PARTLY = f"Partly paid on claim {PART} (2026-10-20): $40.00 of the $90.00 this service brings, $50.00 left"
DENIED = dict(signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", procedure_code="99213", carc="16", hint=PARTLY, evidence=SHORT_PAID)


@pytest.mark.parametrize("rule", sorted(states.STILL_UNANSWERED))
def test_a_claim_sent_again_and_still_unanswered_keeps_its_chase(rule):
    """The drawer follows up on what was sent since ("Follow up with ... on the claim sent again"), never on the answer in part:
    the export, Ask and the box keep the chase they said before."""
    assert appeals.next_step(_item(state_rule=rule, evidence=IN_PART)) is None


@pytest.mark.parametrize("more", [
    dict(evidence={}), dict(evidence="{}"), dict(evidence=None),                                       # nothing more is known
    dict(evidence={"answered_in_part": None, "never_reached": True}),                                   # no status to name
    dict(work_state="waiting"), dict(work_state="done"), dict(work_state="cant_check"),                  # another state's words
    dict(state_rule="ready_for_posting"),                                                               # EMA holds the remittance
    dict(signal="REMIT_NOT_POSTED", evidence={"trace_tail": "0001", "deposit_cents": 9000}),             # a payment with a trace
    dict(signal="REMIT_NOT_POSTED", state_rule="post_backed_out", evidence={"no_trace": True}),          # a check a person makes
    dict(signal="SECONDARY_NOT_BILLED", evidence={"second_payer": "Cigna", "first_payer": BCBS}),        # its remittance is on file
    dict(signal="SECONDARY_NOT_BILLED", state_rule="second_needs_new_answer", evidence={"first_remittance": "not on file"}),
    dict(signal="SECONDARY_NOT_BILLED", state_rule="second_payer_share", evidence={"first_remittance": "not on file"}),
    dict(DENIED, hint="Reprocessed since", evidence={}),                                                # no payment found
    dict(DENIED, carc="22"),                                                                            # another payer pays first
    dict(DENIED, ema_outcome="lost_to_timely_filing"),                                                  # written off for late filing
    dict(DENIED, work_state="done"),
], ids=lambda m: ",".join(f"{k}={str(v)[:24]}" for k, v in m.items() if k not in ("procedure_code", "actionable")))
def test_the_signals_own_step_stands_where_the_drawer_says_something_else(more):
    """The drawer's step rests on something else there (states.route_of and the state's rule), or on nothing the plain step does
    not say: no sentence of the evidence's is said."""
    it = _item(**{"evidence": IN_PART, **more})
    assert appeals.next_step(it) is None, appeals.next_step(it)


@pytest.mark.parametrize("rule,late", [("open", None), ("person_started", None), ("open_late", "corrected"), ("open_late", "appeal"),
                                       ("person_started", "corrected")])
@pytest.mark.parametrize("signal,actionable", [("DENIED_MISSING_INFO", "correct_and_resubmit"), ("DENIED_MEDICAL_NECESSITY", "appeal")])
def test_a_payment_found_is_checked_before_any_windows_work(rule, late, signal, actionable):
    """states.route_of checks the payment before it works the denial by its later window, whoever started it: so do the export,
    Ask and the box ("Do not appeal: ... Send a corrected claim" would send the whole claim for $50 of it)."""
    got = appeals.next_step(_item(**dict(DENIED, signal=signal, actionable=actionable, state_rule=rule, late_kind=late, late_until="2027-01-01")))
    assert got and got.startswith("Check first: Partly paid on claim") and "for the $50.00 left" in got, got


def test_what_may_be_the_answer_already_is_said_first():
    """The remittance answers a code the claim never billed, and EMA calls the claim Rejected: the drawer lists both as its first
    step, so the one sentence begins with them."""
    ip = dict(IN_PART["answered_in_part"], other_codes=[["17111", 13000]], ema_calls={"status": "Rejected", "class": "rejected", "as_of": "2026-06-05"})
    got = appeals.next_step(_item(evidence=dict(IN_PART, answered_in_part=ip)))
    assert got.startswith("The payer also answers 17111 ($130.00), which this claim did not bill: check first whether that is its answer for "
                          "17110. EMA calls the claim Rejected (its report of Jun 5, 2026): read why in EMA first"), got
    assert f"{BCBS}'s remittance of Mar 28, 2026 (check ending 0401) answers 99214 and does not name 17110" in got, got


def test_a_second_payer_of_a_group_of_many_insurers_is_named_by_its_group():
    """The export has no EMA line to name the carrier by: it says the group, as the item's own words do."""
    got = appeals.next_step(_item(signal="SECONDARY_NOT_BILLED", payment_date="2026-04-03", shortfall_cents=3000, evidence={
        "first_payer": "Medicare", "second_payer": "Medicare Supplement", "share": "the patient's share", "first_remittance": "not on file"}))
    assert got == ("Get Medicare's EOB, then bill Medicare Supplement for $30.00 (the patient's share): EMA shows Medicare paid (posted Apr "
                   "3, 2026), and nothing from Medicare Supplement is on file."), got


# ------------------------------------------------------------------------------------------------- one query, never one a row
@pytest.mark.parametrize("host", HOSTS)
def test_the_export_reads_the_evidence_in_one_query(host, tmp_path, monkeypatch):
    """Twelve items whose step rests on their evidence, and one whose step does not: one read of the evidence for the twelve."""
    from tests.test_expected_amounts import World
    w = World(tmp_path, _kind(host))
    w.run(today="2026-06-10")
    names = [r[1] for r in w.store.conn.execute("PRAGMA table_info(findings)")]
    for n in range(13):
        row = dict(_item(evidence=json.dumps(IN_PART)) if n < 6 else _item(**dict(DENIED, evidence=json.dumps(SHORT_PAID))), finding_id=f"{n:024x}",
                   status="open", category="denial", title="Invented", patient_control_number=f"PAPER-{n}", stale=0, severity="high", skin_kind="")
        if n == 12:
            row.update(hint=None, evidence="{}")
        row = {k: v for k, v in row.items() if k in names}
        w.store.conn.execute(f"INSERT INTO findings ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    w.store.conn.commit()
    c = _send_site(w, host, tmp_path, monkeypatch, "2026-06-10")
    asked, real = [], api.rows
    monkeypatch.setattr(api, "rows", lambda sql, *a: (asked.append((sql, a)) if "SELECT finding_id, evidence FROM findings" in sql else None,
                                                      real(sql, *a))[1])
    got = {r["Claim ID"]: r["What to do"] for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text))}
    assert len(got) == 13 and len(asked) == 1 and len(asked[0][1][0]) == 12, (len(got), [len(a[1][0]) for a in asked])
    assert sum("does not name 17110" in t for t in got.values()) == 6 and sum("for the $50.00 left" in t for t in got.values()) == 6, got
    assert got["PAPER-12"] == LABEL["DENIED_MISSING_INFO"]
