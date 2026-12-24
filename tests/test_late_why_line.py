"""
The line under "Why" of an item open only under a later window names that window, whatever keeps the item on Work now (the
gate review of the branch, r1left-5).

Past a request's last day another request may still go: a corrected claim after the window to appeal closed, a dispute after
a corrected-claim limit, a dispute window longer than our target. The item's next step names that window and its day under
every rule that works it by it (states.LATE_KIND_RULES), a person's Started too. The verdict's own sentence, the line under
"Why" in the item's panel and Ask's verdict, read it under open_late only: after a Started it said "The window to send a
corrected claim closed on Sep 12, 2026" right under a step that sends one until Apr 1, 2027, and "The appeal window closed on
May 31, 2026" under a step whose dispute window is open until Apr 6, 2027. The date line above it put "Payer's limit: Sep 12,
2026" beside "By Apr 1, 2027". A biller who believes it lets a claim go that can still be sent.

Now the later window's words lead that line under each of those rules (story._verdict_window) and follow what a person checks
first under any other (a billing note nobody could read), and never sit beside "the window closed". A short payment's own
sentence reads the same words. Medicare's denial that another payer answered keeps its own words, which name its windows
already. The payer's limit is shown beside the day to act by only where it is later.

Every claim, patient, payer and amount here is invented (tests/test_corrected_claim_limit_late's post-op visit, tests/
test_dispute_after_corrected_limit's surgery day, tests/test_story's Blue Cross line, tests/test_medicare_window). Detection
runs on the server's store file and on the serverless host's compact store, and the pages read each host's own site.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states, story
from tests import ema_fixtures as F
from tests import test_dispute_after_corrected_limit as surgery
from tests.test_appeal_own_limit_row import _pin
from tests.test_corrected_claim_limit_late import LATE, VISIT, _item, _postop_visit
from tests.test_decided_no_appeal_words import NOTES, _noted
from tests.test_dispute_after_corrected_limit import _surgery_day
from tests.test_expected_amounts import World
from tests.test_late_started_step import _started
from tests.test_medicare_window import _env, medicaid_answer, medicare_denial, store  # noqa: F401  (store: both store kinds)
from tests.test_own_limit_on_the_pages import _date_line, _drawn, _site
from tests.test_story import denied, event, item, line_key

HOSTS = ["server", "serverless"]
APPEAL_LEAD = ("Do not appeal: Anthem / BCBS Medicaid's window to appeal closed on Sep 12, 2026. A corrected claim can still go until "
               "Apr 1, 2027")
FIX_LEAD = "Do not send a corrected claim: UHC Medicare Advantage's limit for one passed on May 31, 2026"
CASES = {"appeal": (_postop_visit, _item, LATE, APPEAL_LEAD, "By Apr 1, 2027 (in 91 days)"),
         "fix": (_surgery_day, surgery._item, surgery.LATE, FIX_LEAD, "By Apr 6, 2027 (in 265 days)")}
SHUT = ("The window to send a corrected claim closed", "The appeal window closed", "The payer's window closed")


def _world(host: str, tmp_path) -> World:
    return World(tmp_path, "file" if host == "server" else "compact")


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("started", [False, True], ids=["untouched", "started"])
@pytest.mark.parametrize("case", CASES)
def test_the_why_line_names_the_window_still_open_before_and_after_a_started(host, case, started, tmp_path, monkeypatch):
    """The review's cases, both ways round: a denial past its window to appeal inside the plan's corrected-claim year, and a
    corrected claim's denial past its limit inside the dispute window. The panel's Why line, Ask's verdict and the date line
    above it say the same window before a person's Started and after the next analysis."""
    from remitwatch import ask_items
    monkeypatch.setattr(ask_items, "mask_question", lambda t: (t, 0))
    build, find, day, lead, line = CASES[case]
    _pin(monkeypatch, day)
    w = _world(host, tmp_path)
    build(w)
    w.run(today=day)
    f = find(w)
    if started:
        f = _started(w, f, day)
    assert f["state_rule"] == ("person_started" if started else "open_late"), f["state_basis"]
    c, page, _row = _site(w, host, tmp_path, monkeypatch, f, day)
    said = page["explain"]["verdict"]["sentence"]
    assert said.startswith(lead), said
    assert not any(x in said for x in SHUT), said
    assert ("Started by Biller One on " in said) is started, said
    told = ask_items.item_answer(f["finding_id"], part="next_step")["verdict"]
    assert told["headline"].startswith(lead.split(":")[0]) and not any(x in f"{told['headline']} {told['more']}" for x in SHUT), told
    drawn = _drawn(c.get("/api/brief").json(), page=page)
    if drawn:
        assert _date_line(drawn["drawer"]) == line, _date_line(drawn["drawer"])


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("day,said_end,line", [
    ("2026-08-20", "The safe date passed on Aug 8, 2026; the payer's own limit is Sep 12, 2026.",
     "By Aug 8, 2026 (passed 12 days ago) · Payer's limit: Sep 12, 2026"),
    ("2026-09-20", None, "By Apr 1, 2027 (in 193 days)"),
], ids=["inside its own last day", "past it"])
@pytest.mark.parametrize("note,rule", [(NOTES["no appeal rights"], "decided_no_appeal"), ("WO per LM", "note_unread")],
                         ids=["a decision to confirm", "a note nobody could read"])
def test_a_billing_note_to_read_first_never_says_the_window_closed_over_one_still_open(host, note, rule, day, said_end, line, tmp_path,
                                                                                      monkeypatch):
    """EMA's note keeps the denial on Work now for a person. Past the appeal's own last day the Why line says a corrected claim
    can still go and until when, and the date line above it that day, as the row does ("Check first, file by Apr 1, 2027"): it
    named only two days gone by, our target and the appeal's own last day. Before it, both say the payer's own limit. Nothing
    may be sent before the person reads the note."""
    _pin(monkeypatch, day)
    w = _world(host, tmp_path)
    _postop_visit(w)
    _noted(w, tmp_path, claim=VISIT, code="99214", charge=210, svc=dt.date(2026, 4, 1), posted=dt.date(2026, 5, 12), note=note,
           on=dt.date(2026, 6, 5))
    w.run(today=day)
    f = _item(w)
    assert (f["work_state"], f["state_rule"]) == ("work_now", rule), (f["state_rule"], f["state_basis"])
    c, page, row = _site(w, host, tmp_path, monkeypatch, f, day)
    said, step = page["explain"]["verdict"]["sentence"], page["explain"]["next_step"]
    assert not any(x in said for x in SHUT), said
    assert not step["appeal_ok"] and step["deadline"] == ("2026-08-08" if said_end else row["closes_on"]), step["deadline"]
    drawn = _drawn(c.get("/api/brief").json(), page=page)
    if drawn:
        assert _date_line(drawn["drawer"]) == line, _date_line(drawn["drawer"])
    if said_end:
        assert said.endswith(said_end) and APPEAL_LEAD not in said, said
    else:
        assert APPEAL_LEAD in said and said.count("can still go until") == 1, said
        # what a person reads first leads the line of a note nobody could read
        assert said.startswith("Read EMA's billing note first") is (rule == "note_unread"), said


@pytest.mark.parametrize("started", [False, True], ids=["untouched", "started"])
def test_a_short_payment_names_the_dispute_window_and_never_that_the_appeal_window_closed(store, started):
    """A line the payer paid short, past our target (Apr 20, 2026) inside its two-year dispute window: its sentence said both
    that the window is open until Mar 28, 2028 and that the appeal window closed on Apr 20."""
    tk = denied(store, reason=("CO", "45"))
    item(store, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, signal="PAID_BELOW_USUAL", category="underpayment",
         carc="45", appeal_deadline="2026-04-20", allowed_cents=8000, paid_cents=8000, expected_cents=12000, shortfall_cents=4000)
    if started:
        event(store, "F1", "manual", at="2026-04-28T09:00:00", frm="open", to="in_progress", actor="Biller One")
        store.conn.execute("UPDATE findings SET status='in_progress', status_changed_at='2026-04-28'")
        store.conn.commit()
    out = story.explain(store.conn, "F1", today="2026-05-01")
    said = out["verdict"]["sentence"]
    assert out["state"]["rule"] == ("person_started" if started else "open_late"), out["state"]["state_basis"]
    assert said.startswith("Its own deadline passed on Apr 20, 2026; the payer's dispute window is open until Mar 28, 2028"), said
    assert "Paid short: " in said and "closed" not in said and ("Started by Biller One" in said) is started, said


def test_medicares_own_denial_keeps_its_own_words_for_its_windows(store):
    """Traditional Medicare's denial another payer answered (medicare_open), past the redetermination and inside the reopening
    year: its verdict names the day to act by and Medicare's window itself, so the later window's words are not said twice."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-07-15", paid_on="2026-07-20")
    out = story.explain(store.conn, "F1", today="2026-08-05")
    st, said = out["state"], out["verdict"]["sentence"]
    assert st["rule"] == "medicare_open" and st["late_window"], (st["rule"], st["state_basis"])
    assert said.startswith("Work now: ") and "Its own deadline passed" not in said and "Medicare" in said, said


def test_the_words_lead_under_every_rule_whose_step_is_that_windows_work():
    """story._verdict_window rule by rule: the later window's words lead under the rules the step reads it under (LATE_RULES),
    less the one whose words name its windows itself, and end the line under any other; without a later window every rule
    ends with the item's own window, as before. Since the hand read of 24 Dec 2026 the day a dispute ends is never called the
    last day for a corrected claim: Plan A's limit for one is in its agreement alone, and the line says so. A plan whose
    limit is on file keeps the older words."""
    f = {"signal": "EM_BUNDLED_MOD24", "actionable": "appeal", "carc": "97", "payer_group": "Plan A", "payer_kind": "commercial",
         "legal_deadline": "2027-04-01", "evidence": {"legal_route": {"process": "corrected", "date": "2027-04-01", "own_limit": "2026-09-12"}}}
    st = {"deadline": "2026-08-08", "legal_deadline": "2026-09-12",
          "late_window": {"process": "corrected", "date": "2027-04-01", "what": "a corrected claim", "basis": "one year from the visit"}}
    words = ("Do not appeal: Plan A's window to appeal closed on Sep 12, 2026. A corrected claim can still go until Apr 1, 2027 (one year from "
             "the visit).")
    own = story._window("2026-08-08", "2026-09-20", "2026-09-12", "corrected")
    assert own == " The window to send a corrected claim closed on Sep 12, 2026."
    not_ours = " Plan A's last day for a corrected claim is in the participation agreement, not on file here."
    known = dict(f, payer_group="UnitedHealthcare", service_date="2026-04-01", payment_date="2026-05-11")
    for rule in sorted(set(states.LATE_KIND_RULES) | {"note_unread", "check_first", "open", "stored"}):
        got = story._verdict_window(f, dict(st, rule=rule), "2026-09-20", "corrected")
        want = ("", not_ours) if rule in story.DATED_WORDS else (words, "") if rule in story.LATE_RULES else ("", f" {words}")
        assert got == want, (rule, got)
        for plan, ends in ((f, not_ours), (known, own)):
            assert story._verdict_window(plan, dict(st, rule=rule, late_window=None), "2026-09-20", "corrected") == ("", ends), (rule, plan)
