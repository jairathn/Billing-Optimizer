"""
The A/R note reader (the owner's decision of 2 Dec 2026): EMA's A/R billing notes are free text, and the keyword reader
leaves most of them with no kind, so work a person did is missed. A lightweight model reads each distinct note once into
fixed facts (what was done, the date of the work, a wait the payer gave, whether it says paid or denied again, one plain
sentence); the rules decide, through the fields they already read (note_kind, note_date, note_wait).

No real AI call is made here: FakeClaude stands in for anthropic.Anthropic() and answers from the note it is sent. Every
patient, claim, note and amount is invented (the builders of tests/test_states.py, tests/test_guard_a.py and
tests/ema_fixtures.py). Each test runs on the server's file store and on the compact in-memory image the serverless site
builds (the store fixture of test_scoreboard_year).
"""
from __future__ import annotations

import contextlib
import json
import re
import socket
import sqlite3
import threading
import time
import types

import pytest

from remitwatch import cloud, note_reader as NR, runlog, states, story
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_cloud import DATA, box  # noqa: F401  (box: a fake Dropbox and its state folder, for a serverless run)
from tests.test_guard_a import ar_line, state
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, SVC, _env, denied, item, ledger, line_key, ln, load, remit  # noqa: F401  (_env, ledger: fixtures)

TOKEN = re.compile(r"\[(D\d+)\]")
CALL_NOTE = "Phoned the insurer 4/27 about this one, they will look at it again"
CALL_SAID = "Phoned the insurer on [D1] about the denial; they will look at it again."
PAID_NOTE = "Rep says the claim was paid 4/25, check is in the mail"
PAID_WORDS = "A note says it was paid; EMA does not show the payment yet: check EMA"


def reading(done, *, date="", wait=0, paid=False, again=False, said="The note records work on the claim."):
    """An answer in the reader's fixed form."""
    return {"done": list(done), "work_date": date, "wait_days": wait, "says_paid": paid, "says_denied_again": again,
            "summary": said}


def first_date(note: str) -> str:
    m = TOKEN.search(note)
    return m.group(1) if m else ""


class FakeClaude:
    """Stands in for anthropic.Anthropic(): keeps every request it is sent and answers from the note in it (answer), or
    with a stop reason (a word, or one worked out from the note: the reader sends several notes at once), a raw text or
    an error."""

    def __init__(self, answer=None, *, stop_reason="end_turn", raises=None, text=None):
        self.answer, self.stop_reason, self.raises, self.text = answer, stop_reason, raises, text
        self.calls: list[dict] = []
        self.messages = self

    def stream(self, **kw):
        self.calls.append(kw)
        if self.raises is not None:
            raise self.raises
        body = self.text if self.text is not None else json.dumps(self.answer(sent(kw)))
        stop = self.stop_reason(sent(kw)) if callable(self.stop_reason) else self.stop_reason
        msg = types.SimpleNamespace(stop_reason=stop, model="claude-haiku-5-5",
                                    content=[types.SimpleNamespace(type="text", text=body)])
        return contextlib.nullcontext(types.SimpleNamespace(get_final_message=lambda: msg))


def sent(kw: dict) -> str:
    return kw["messages"][0]["content"]


@pytest.fixture(autouse=True)
def _no_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("REMITWATCH_AR_NOTES_PER_RUN", raising=False)
    monkeypatch.setattr(NR, "_CLIENT", None)


@pytest.fixture
def claude(monkeypatch):
    """Install a FakeClaude as the note reader's client (the host has a key)."""
    def use(answer=None, **kw):
        fake = FakeClaude(answer, **kw)
        monkeypatch.setattr(NR, "_CLIENT", fake)
        return fake
    return use


@pytest.fixture
def run():
    """A run in progress (its log in memory): what the reader logs, and the run's own count of notes sent."""
    rl = runlog.start_run("cycle", trigger="test", host="server")
    yield rl
    runlog._CURRENT.reset(rl._token)


def bundled(s, carc="B15", paid_on="2026-03-28"):
    """The item: the payer's bundling denial of the line on paid_on (claim 1, 99213, $150)."""
    tk = denied(s, reason=("CO", carc), paid_on=paid_on)
    item(s, signal="PROCEDURE_BUNDLED", category="bundling", carc=carc, payment_date=paid_on, line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    return tk


def ar_rows(notes, aging=D(2026, 4, 28), **kw):
    """A/R lines of the claims 1, 2, 3 ... of the date of service, one note each."""
    return [F.ar_row(claim=F.claim_id(i + 1), link=F.link_no(i + 1), svc=SVC, cpt="99213", current=150.0, denial=150.0,
                     status="Denied", note=n, aging=aging, **kw) for i, n in enumerate(notes)]


def ar_notes(s) -> list[tuple]:
    return [tuple(r) for r in s.conn.execute("""SELECT claim_id, note_by, note_kind, note_date, note_wait, note_said FROM ema_ar
                                                 WHERE has_note = 1 ORDER BY claim_id""")]


# ================================================================================================ the rules read it
def test_a_note_the_keywords_miss_read_as_a_call_holds_the_item_and_a_newer_denial_brings_it_back(store, ledger, tmp_path, claude):
    """The keywords read nothing in "Phoned the insurer 4/27 ...": a person's call, read by the model, holds the item as
    any call does (guard A), on the Waiting list. The payer then denied the line again (May 1): the item is back on Work
    now at once."""
    assert states.classify_note(CALL_NOTE, "2026-04-28")["kinds"] == []
    fake = claude(lambda note: reading(["call"], date=first_date(note), said=CALL_SAID))
    bundled(store)
    ar_line(store, ledger, tmp_path, note=CALL_NOTE)
    assert len(fake.calls) == 1
    held = state(store, "2026-04-30")
    assert (held["work_state"], held["rule"]) == ("waiting", "work_waiting"), held["state_basis"]
    assert (held["work"]["kind"], held["work"]["date"]) == ("call", "2026-04-27")
    remit(store, trace=F.check_no(4), paid_on="2026-05-01", claims=[{"pcn": F.claim_id(1), "received": "2026-04-29",
                                                                    "lines": [ln("99213", 150, 0, [("CO", "B15", 150)], lcn="1")]}])
    back = state(store, "2026-05-02")
    assert back["work_state"] == "work_now", (back["rule"], back["state_basis"])


def test_a_note_read_as_paid_never_closes_the_item_and_its_step_says_check_ema(store, ledger, tmp_path, claude):
    """"Rep says the claim was paid": only a payment on file closes an item. The item stays on Work now, whatever the day,
    with a check of EMA as its step, and no appeal goes in bulk."""
    claude(lambda note: reading(["call", "payer_says_paid"], date=first_date(note), paid=True,
                                said="The payer's representative says the claim was paid on [D1]."))
    bundled(store)
    ar_line(store, ledger, tmp_path, note=PAID_NOTE)
    for day in ("2026-04-30", "2026-07-30", "2027-09-30"):
        st = state(store, day)
        assert (st["work_state"], st["rule"]) == ("work_now", "note_says_paid"), (day, st["state_basis"])
        assert st["state_basis"].startswith(PAID_WORDS) and st["appeal_block"] == "note_paid"
    nx = story.next_step(store.conn, "F1", today="2026-04-30")
    assert PAID_WORDS in nx["action"], nx["action"]
    assert not {"build_packet", "fax_payer", "let_go"} & set(nx["buttons"]), nx["buttons"]


def test_a_note_read_as_a_write_off_is_not_a_write_off(store, ledger, tmp_path, claude):
    """Only EMA's posting of a write-off is one (guard A's staff write-off rule). A note read as a write-off is a person's
    decision on file, as the keyword reader's "written off" is: the item stays on Work now, never accepted or closed."""
    note = "Adjusted the balance per the office manager, not worth chasing"
    assert states.classify_note(note, "2026-04-28")["kinds"] == []
    claude(lambda n: reading(["write_off"], said="The balance was adjusted off; the office chose not to pursue it."))
    bundled(store)
    ar_line(store, ledger, tmp_path, note=note)
    st = state(store, "2026-04-30")
    assert (st["work_state"], st["rule"]) == ("work_now", "decided_no_appeal"), st["state_basis"]


def test_a_note_read_once_is_never_sent_again(store, ledger, tmp_path, claude):
    """The reading is kept by the note's hash: a newer A/R with the same note on the line takes it from the store."""
    fake = claude(lambda n: reading(["appeal"], date=first_date(n), said="Appeal mailed on [D1] with the visit note."))
    note = "Appeal letter mailed 4/20 with the visit note"
    bundled(store)
    ar_line(store, ledger, tmp_path, note=note)
    load(store, ledger, tmp_path, [], ar_rows=ar_rows([note], aging=D(2026, 5, 5)))
    assert len(fake.calls) == 1
    assert ar_notes(store) == [(F.claim_id(1), "ai", "appeal", "2026-04-20", None, "Appeal mailed on 4/20 with the visit note.")]
    assert store.conn.execute("SELECT COUNT(*) FROM ema_note_readings").fetchone()[0] == 1


def test_the_readings_go_with_the_store_image_and_a_note_is_never_sent_on_the_next_run(tmp_path, ledger, claude):
    """The serverless site saves its whole store as an image at the end of a run and loads it at the next: the readings
    (ema_note_readings) and the key the notes are hashed with go with it, so the next run's A/R takes the note's reading
    from the image and sends nothing."""
    from tests.test_runlog import compact_store
    fake = claude(lambda n: reading(["call"], date=first_date(n), said=CALL_SAID))
    first = compact_store()
    try:
        load(first, ledger, tmp_path, [], ar_rows=ar_rows([CALL_NOTE]))
        image = first.to_bytes()
    finally:
        first.close()
    assert len(fake.calls) == 1
    nxt = Store.from_bytes(image)
    try:
        load(nxt, ledger, tmp_path, [], ar_rows=ar_rows([CALL_NOTE], aging=D(2026, 5, 5)))
        assert len(fake.calls) == 1
        assert {r[1] for r in ar_notes(nxt)} == {"ai"} and [tuple(r) for r in nxt.conn.execute("SELECT model FROM ema_note_readings")] == [("claude-haiku-5-5",)]
    finally:
        nxt.close()


# ================================================================================================ what is sent
def test_the_patients_identifiers_and_every_date_stay_out_of_the_request(store, ledger, tmp_path, claude):
    """The row's own name, record number and claim id, an id of any shape, a phone, and every date (a birth date too)
    never reach the request: dates go as tokens the answer names."""
    name, _dob, mrn = F.PATIENTS[0]
    last, first = [p.strip() for p in name.split(",")]
    note = (f"Spoke w/ {first} {last}'s daughter, DOB 01/02/1950, born Jan 2, 1950, member W123456789, MRN {mrn}, claim "
            f"{F.claim_id(1)}, cb 502-555-0142, SSN 123-45-6789. Appeal faxed 4/20, allow 45 days")
    # the birth dates are removed as [DOB] before dates become tokens, so the work's date is the note's first token
    fake = claude(lambda n: reading(["appeal"], date="D1", wait=45, said="Appeal faxed on [D1]; allow 45 days."))
    bundled(store)
    ar_line(store, ledger, tmp_path, note=note)
    assert len(fake.calls) == 1
    out = json.dumps(fake.calls, default=str, ensure_ascii=False)
    for planted in (last, first, "01/02/1950", "Jan 2", "1950", "W123456789", mrn, F.claim_id(1), str(F.link_no(1)),
                    "502-555-0142", "123-45-6789", "4/20"):
        assert planted not in out, planted
    assert "Appeal faxed [D1], allow 45 days" in sent(fake.calls[0]) and sent(fake.calls[0]).count("[DOB]") == 2
    (row,) = ar_notes(store)
    assert row[1:5] == ("ai", "appeal", "2026-04-20", 45)


@pytest.mark.parametrize("note, aging, want", [
    ("Rang the plan 12/30 about the denial", D(2027, 1, 5), "2026-12-30"),       # a year-end date on a January A/R
    ("Rang the plan 12-30-26 about the denial", D(2027, 1, 5), "2026-12-30"),
    ("Rang the plan 2/29 about the denial", D(2028, 3, 2), "2028-02-29"),        # a leap day
    ("Rang the plan Feb 29, 2028 about the denial", D(2028, 3, 2), "2028-02-29"),
])
def test_the_works_date_is_the_reports_own_across_a_year_end_and_a_leap_day(store, ledger, tmp_path, claude, monkeypatch, note,
                                                                          aging, want):
    """The model names only the token of the work's date; RemitWatch resolves it on the A/R's own date, as the keyword
    reader does: a December date on a January report is last year's, and a leap day stays the leap day. The report is
    read the day after its own date."""
    import datetime as _dt
    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: _dt.datetime(aging.year, aging.month, aging.day, 18, tzinfo=_dt.timezone.utc)
                        + _dt.timedelta(days=1))
    fake = claude(lambda n: reading(["call"], date=first_date(n), said="Rang the plan on [D1] about the denial."))
    load(store, ledger, tmp_path, [], ar_rows=ar_rows([note], aging=aging))
    assert "12/30" not in sent(fake.calls[0]) and "29" not in sent(fake.calls[0])
    assert ar_notes(store)[0][1:4] == ("ai", "call", want)


def test_unicode_empty_and_very_long_notes(store, ledger, tmp_path, claude):
    """A note in Spanish with accents and a check mark is read and shown as it is; a blank note is no note (nothing is
    sent); a note of about 100,000 characters is sent as its first and last parts, once."""
    fake = claude(lambda n: reading(["appeal"], date=first_date(n), said="Reconsideración enviada el [D1] ✓"))
    long_note = "Appeal sent 4/20 with records. " + "Waiting on the payer, nothing new. " * 3000
    rows = ar_rows(["Llamé a la aseguradora el 4/27: reconsideración enviada por Ñandúvezka ✓", "   ", long_note])
    rows[0].update({"Patient Name": "Ñandúvezka, Zoë", "Patient MRN": "TSTMRN0042"})
    load(store, ledger, tmp_path, [], ar_rows=rows)
    assert len(fake.calls) == 2
    texts = [sent(c) for c in fake.calls]
    assert not any("Ñandúvezka" in t or "Zoë" in t for t in texts)
    assert "reconsideración enviada por [REDACTED] ✓" in texts[0] or "reconsideración enviada por [REDACTED] ✓" in texts[1]
    assert max(len(t) for t in texts) <= NR.MAX_NOTE_CHARS + 200
    got = {r[0]: r[1:] for r in ar_notes(store)}
    assert set(got) == {F.claim_id(1), F.claim_id(3)}
    assert got[F.claim_id(1)][4] == "Reconsideración enviada el 4/27 ✓"
    assert got[F.claim_id(3)][:3] == ("ai", "appeal", "2026-04-20")


# ================================================================================================ the keywords stand
FAILS = {"api_error": dict(raises=ConnectionError("the API could not be reached")),
         "refused": dict(stop_reason="refusal"),
         "cut_short": dict(stop_reason="max_tokens"),
         "not_json": dict(text="I read the note: it records a call."),
         "not_the_form": dict(answer=lambda n: {"done": ["teleported"], "work_date": "", "wait_days": 0, "says_paid": False,
                                                "says_denied_again": False, "summary": "?"})}
WHY = {"api_error": "api_error", "refused": "refused", "cut_short": "cut_short", "not_json": "bad_answer",
       "not_the_form": "bad_answer"}


@pytest.mark.parametrize("case", ["no_key"] + sorted(FAILS))
def test_without_a_reading_the_keywords_stand_and_the_data_tab_counts_it(store, ledger, tmp_path, claude, run, case):
    """No key, an API error, a refusal, an answer cut short or one not in the fixed form: the keyword reader's call holds
    the item as it always did, the note is counted as read by keywords only on the Data tab, the reason is logged and
    no word of the note reaches the log."""
    note = "spoke with rep Quorbantine, sent for reprocessing, allow 5 days"
    fake = None
    if case != "no_key":
        kw = dict(FAILS[case])
        fake = claude(kw.pop("answer", lambda n: reading(["call"])), **kw)
    bundled(store)
    ar_line(store, ledger, tmp_path, note=note)
    st = state(store, "2026-04-30")
    assert (st["work_state"], st["rule"], st["follow_up_on"]) == ("waiting", "work_waiting", "2026-05-03"), st["state_basis"]
    assert ar_notes(store)[0][1] == "keywords"
    line = NR.notes_line(store.conn)
    assert (line["notes"], line["ai"], line["keywords"]) == (1, 0, 1), line
    if case == "no_key":
        assert line["no_key"] and line["failed"] == {} and line["sent"] == 0
        # no exception to catch here: the run's log says why the AI read nothing, as the Data tab does
        assert [(e["counts"], e["detail"]) for e in run.events if e.get("step") == NR.STEP and e.get("event") == "notes_not_read"] \
            == [({"unread": 1}, {"why": "no_key"})], run.events
    else:
        assert len(fake.calls) == 1 and not line["no_key"] and line["failed"] == {WHY[case]: 1}, line
        assert any(e.get("step") == NR.STEP and e.get("event") == "error" for e in run.events)
    logged = json.dumps(run.events, default=str)
    assert "Quorbantine" not in logged and "reprocessing" not in logged
    assert "(read by keywords only)" in " ".join(r["text"] for r in story.item_story(store.conn, "F1", today="2026-04-30")["rows"])


def test_a_note_not_read_is_tried_again_when_the_next_a_r_brings_it(store, ledger, tmp_path, claude):
    """A note the model could not read keeps no reading: the next A/R that carries it sends it again."""
    note = "Phoned the insurer 4/27, they will look at it again"
    fake = claude(stop_reason="refusal")
    bundled(store)
    ar_line(store, ledger, tmp_path, note=note)
    fake.stop_reason, fake.answer = "end_turn", (lambda n: reading(["call"], date=first_date(n), said=CALL_SAID))
    load(store, ledger, tmp_path, [], ar_rows=ar_rows([note], aging=D(2026, 5, 5)))
    assert len(fake.calls) == 2
    assert ar_notes(store)[0][1:4] == ("ai", "call", "2026-04-27")


def test_the_data_tab_says_how_many_notes_were_read_by_keywords_only_on_both_hosts(tmp_path, ledger, claude, monkeypatch):
    """The Data tab's EMA panel carries the notes line on the server (the store) and on the serverless site (the
    dashboard's copy): two notes on the A/R, one read by the model, one refused and read by keywords only."""
    from tests.test_ema_pages2 import _site
    from tests.test_states import new_store
    db = str(tmp_path / "store.sqlite")
    s = new_store(db)
    claude(lambda n: reading(["call"], said="Called the payer."), stop_reason=lambda n: "end_turn" if "first" in n else "refusal")
    load(s, ledger, tmp_path, [], ar_rows=ar_rows(["Called them, the first claim", "Called them, the second claim"]))
    s.close()
    want = {"notes": 2, "ai": 1, "keywords": 1, "failed": {"refused": 1}, "no_key": False, "left": 0}
    for serverless in (False, True):
        d = _site(monkeypatch, db, serverless=serverless, tmp=tmp_path / ("sl" if serverless else "sv")).get("/api/ema/data").json()
        got = {k: d["notes"][k] for k in want}
        assert got == want, (serverless, d.get("notes"))


def test_a_run_reads_at_most_the_set_number_of_new_notes_and_the_rest_wait_for_the_next(store, ledger, tmp_path, claude, run, monkeypatch):
    """REMITWATCH_AR_NOTES_PER_RUN=2 and three new notes: two are read, one waits (the Data tab says so). A second A/R in
    the same run sends nothing more; the next run's A/R reads the one left."""
    monkeypatch.setenv("REMITWATCH_AR_NOTES_PER_RUN", "2")
    fake = claude(lambda n: reading(["call"], said="Called the payer."))
    notes = ["Phoned insurer re claim one", "Phoned insurer re claim two", "Phoned insurer re claim three"]
    load(store, ledger, tmp_path, [], ar_rows=ar_rows(notes))
    assert len(fake.calls) == 2
    line = NR.notes_line(store.conn)
    assert (line["notes"], line["ai"], line["keywords"], line["left"], line["per_run"]) == (3, 2, 1, 1, 2), line
    load(store, ledger, tmp_path, [], ar_rows=ar_rows(notes, aging=D(2026, 5, 1)))
    assert len(fake.calls) == 2
    runlog._CURRENT.reset(run._token)
    nxt = runlog.start_run("cycle", trigger="test", host="server")
    try:
        load(store, ledger, tmp_path, [], ar_rows=ar_rows(notes, aging=D(2026, 5, 5)))
    finally:
        runlog._CURRENT.reset(nxt._token)
        run._token = runlog._CURRENT.set(run)
    assert len(fake.calls) == 3
    line = NR.notes_line(store.conn)
    assert (line["notes"], line["ai"], line["keywords"], line["left"]) == (3, 3, 0, 0), line


def test_a_limit_of_zero_turns_the_reading_off_and_the_data_tab_says_so(store, ledger, tmp_path, claude, monkeypatch, run):
    """REMITWATCH_AR_NOTES_PER_RUN=0 on a site with a key: nothing is sent, every note keeps the keywords' reading, and the
    Data tab says the reading is off there (never that notes wait for a next report that will not read them either)."""
    monkeypatch.setenv("REMITWATCH_AR_NOTES_PER_RUN", "0")
    fake = claude(lambda n: reading(["call"], said="Called the payer."))
    load(store, ledger, tmp_path, [], ar_rows=ar_rows(["Phoned insurer re claim one", "Phoned insurer re claim two"]))
    assert fake.calls == []
    line = NR.notes_line(store.conn)
    assert (line["notes"], line["ai"], line["keywords"], line["off"], line["left"], line["no_key"]) == (2, 0, 2, True, 0, False), line
    assert [(e["counts"], e["detail"]) for e in run.events if e.get("step") == NR.STEP and e.get("event") == "notes_not_read"] \
        == [({"unread": 2}, {"why": "off"})], run.events


@pytest.mark.parametrize("why", ["api_error", "no_key", "off"])
def test_notes_read_on_an_earlier_run_are_never_counted_as_not_read(store, ledger, tmp_path, claude, run, monkeypatch, why):
    """Two notes were read on an earlier run. The next A/R carries them again with one new note, and this run cannot
    read: the client cannot be made, the site has no key, or the reading is off. Only the new note has no reading: the
    Data tab counts one failure (the client) and the run's log one note not read, never the three notes on the A/R."""
    fake = claude(lambda n: reading(["call"], said="Called the payer."))
    first = ["Called them, the first claim", "Called them, the second claim"]
    load(store, ledger, tmp_path, [], ar_rows=ar_rows(first))
    assert len(fake.calls) == 2
    if why == "api_error":
        def cannot_be_made(client=None):
            raise RuntimeError("the SDK cannot be made here")
        monkeypatch.setattr(NR, "client_for_host", cannot_be_made)
    elif why == "no_key":
        monkeypatch.setattr(NR, "_CLIENT", None)    # no stand-in client and no ANTHROPIC_API_KEY (the autouse fixture)
    else:
        monkeypatch.setenv("REMITWATCH_AR_NOTES_PER_RUN", "0")
    load(store, ledger, tmp_path, [], ar_rows=ar_rows(first + ["Called them, the third claim"], aging=D(2026, 5, 5)))
    assert len(fake.calls) == 2
    line = NR.notes_line(store.conn)
    assert (line["notes"], line["ai"], line["keywords"]) == (3, 2, 1), line
    assert line["failed"] == ({"api_error": 1} if why == "api_error" else {}), line
    if why != "api_error":
        got = [e["counts"] for e in run.events if e.get("step") == NR.STEP and e.get("event") == "notes_not_read"]
        assert got[-1:] == [{"unread": 1}], got


def test_the_ai_sentence_of_a_note_reaches_the_drawer_only_never_the_state_the_decision_log_or_the_bundle(store, ledger, tmp_path,
                                                                                                      claude, run):
    """The AI reads an A/R note into a sentence in the note's own words (here an invented word, as a name or a payer's own
    remark would be: lower case, so that no scrubber masks it and only the paths themselves are tested). A person reads it
    in the drawer, which story.py builds when the page asks. Nothing the rules keep
    carries it: not the item's state, basis or trace (the decision log scrubs a basis but keeps its words), not the
    decision log, not the trace's record of items listed but already handled (remitwatch.hindsight), not the bundle."""
    from remitwatch import diagnose, hindsight
    word = "vorquellane"        # lower case: the scrubber masks a capitalized word it does not know as a name, not this
    fake = claude(lambda note: reading(["call"], date=first_date(note), said=f"Called the payer about the {word} letter on [D1]."))
    bundled(store)
    before = runlog.snapshot_items(store.conn)                         # Detector.run: the items as this run starts
    ar_line(store, ledger, tmp_path, note=CALL_NOTE)
    assert len(fake.calls) == 1
    assert any(word in (r[5] or "") for r in ar_notes(store)), "the reading is on file"
    assert word in json.dumps(story.item_story(store.conn, "F1"), default=str), "the drawer shows the reading"
    st = state(store, "2026-04-30")
    assert st["work_state"] == "waiting", st["state_basis"]                # a person's call holds the item (guard A)
    assert word not in json.dumps(st, default=str), st["rule"]
    # Detector's save: the state and the trace on the item, then the run's decision log, then the trace's record
    store.conn.execute("UPDATE findings SET work_state=?, follow_up_on=?, state_basis=?, state_rule=?, trace=? WHERE finding_id='F1'",
                       (st["work_state"], st.get("follow_up_on"), (st.get("state_basis") or "")[:300] or None, st.get("rule"),
                        json.dumps(st["trace"], default=str) if st.get("trace") else None))
    refs = {"F1": [{"source": "hindsight", "kind": st["touched"].get("kind"), "day": st["touched"].get("date")}]} \
        if st.get("touched") else None
    got = runlog.record_decisions(store.conn, "run-2", before, rules={"F1": st.get("rule")}, rule_version="x", state_refs=refs)
    hindsight.record(store.conn, today="2026-04-30", run_id="run-2")
    store.conn.commit()
    decisions = store.conn.execute("SELECT * FROM item_decisions WHERE finding_id='F1'").fetchall()
    assert decisions, got                                                # the state change is in the decision log
    kept = {t: json.dumps([list(r) for r in store.conn.execute(f"SELECT * FROM {t}")], default=str)
            for t in ("findings", "item_decisions", "hindsight_listed", "hindsight_misses")}
    assert not [t for t, text in kept.items() if word in text], kept
    files = diagnose.unpack(diagnose.build_bundle(conn=store.conn, days=2)["bytes"])
    assert not diagnose.scan_bytes(files, [word])


def test_an_api_outage_stops_the_reading_after_one_failed_round_and_the_rest_wait(store, ledger, tmp_path, claude):
    """The API fails every note of the first round (eight at once): the reader stops there instead of waiting on each of
    twenty notes in turn, and the twelve not sent wait for the next A/R report, as the Data tab says."""
    fake = claude(raises=ConnectionError("the API could not be reached"))
    load(store, ledger, tmp_path, [], ar_rows=ar_rows([f"Phoned insurer re claim {i}" for i in range(20)]))
    assert len(fake.calls) == NR.WORKERS == 8
    line = NR.notes_line(store.conn)
    assert (line["notes"], line["ai"], line["keywords"], line["failed"], line["stopped"]) == (20, 0, 20, {"api_error": 8}, 12), line


def test_one_a_r_reading_stops_when_its_time_is_up_and_the_rest_wait(store, ledger, tmp_path, claude, monkeypatch):
    """A slow API (a minute an answer): the reading of one A/R has its own time (90 seconds here, a serverless host's), so
    the first round goes and the rest wait for the next A/R report: a huge first report never stalls a run."""
    clock = [0.0]
    monkeypatch.setattr(NR, "_clock", lambda: clock[0])
    monkeypatch.setattr(NR, "SECONDS", {"server": 90, "serverless": 90})

    def slow(note):
        clock[0] += 60
        return reading(["call"], said="Called the payer.")
    fake = claude(slow)
    load(store, ledger, tmp_path, [], ar_rows=ar_rows([f"Phoned insurer re claim {i}" for i in range(12)]))
    assert len(fake.calls) == 8
    line = NR.notes_line(store.conn)
    assert (line["notes"], line["ai"], line["keywords"], line["stopped"]) == (12, 8, 4, 4), line


def test_no_request_waits_longer_than_the_reading_has_left(store, ledger, tmp_path, claude, monkeypatch):
    """A round cannot be cut short once it is sent, so each request's own time limit is what the reading has left (a
    minute at most, five seconds at least): a round that starts with ten seconds left can never hold the run for minutes."""
    import threading
    clock, lock = [0.0], threading.Lock()
    monkeypatch.setattr(NR, "_clock", lambda: clock[0])
    monkeypatch.setattr(NR, "SECONDS", {"server": 90, "serverless": 90})

    def slow(note):
        with lock:
            clock[0] += 10
        return reading(["call"], said="Called the payer.")
    fake = claude(slow)
    load(store, ledger, tmp_path, [], ar_rows=ar_rows([f"Phoned insurer re claim {i}" for i in range(12)]))
    assert [c["timeout"] for c in fake.calls] == [NR.TIMEOUT_S] * 8 + [10] * 4


@pytest.mark.parametrize("left_s, sent", [(30, 8), (-5, 0)])
def test_the_reading_ends_by_the_runs_own_deadline_and_the_rest_wait(store, ledger, tmp_path, claude, monkeypatch, left_s, sent):
    """A serverless run gives the reading of its files a deadline (half of its time) so that it can still save what it
    read. A first report read late in the run has its notes read only until then, though the reading's own time is not
    up: one round when 30 seconds are left, none when the deadline has passed. The rest wait for the next A/R report, and
    the A/R itself is applied all the same."""
    import time as _time
    from remitwatch import ema_reports as er
    clock = [0.0]
    monkeypatch.setattr(NR, "_clock", lambda: clock[0])

    def slow(note):
        clock[0] += 20
        return reading(["call"], said="Called the payer.")
    fake = claude(slow)
    p = F.write(str(tmp_path / "ar_late.xlsx"), F.ar_xlsx(ar_rows([f"Phoned insurer re claim {i}" for i in range(12)])))
    r = er.ingest_file(store, p, via="test", deadline=_time.time() + left_s, log=lambda *a, **k: None)
    assert r["status"] == "current", r
    assert len(fake.calls) == sent
    line = NR.notes_line(store.conn)
    assert (line["notes"], line["ai"], line["keywords"], line["stopped"]) == (12, sent, 12 - sent, 12 - sent), line


@pytest.mark.parametrize("when", [1, NR.WORKERS + 1], ids=["first_round", "second_round"])
def test_the_store_stays_free_for_the_web_app_while_the_notes_are_read(store, ledger, tmp_path, claude, when):
    """The notes are read over the network, eight at a time, and no transaction of the cycle may stay open meanwhile. On a
    server the web process writes the same store file: a person's action saved while a note is being read (during the
    first round, or the second, once the first round's readings are kept) goes through at once, and the A/R is applied
    all the same with every reading kept. On the serverless image (one connection) no transaction is open either."""
    path = store.conn.execute("PRAGMA database_list").fetchone()[2]      # '' for the compact image held in memory
    seen, lock, calls = {}, threading.Lock(), [0]

    def answer(note):
        with lock:
            calls[0] += 1
            n = calls[0]
        if n == when:
            seen["open"] = store.conn.in_transaction
            if path:
                web = sqlite3.connect(path, timeout=0.5)    # as the web process opens the store, waiting a moment at most
                try:
                    web.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('test:web_action', 'saved')")
                    web.commit()
                    seen["web"] = "saved"
                except sqlite3.OperationalError as exc:
                    seen["web"] = str(exc)
                finally:
                    web.close()
        return reading(["call"], said="Called the payer.")
    claude(answer)
    load(store, ledger, tmp_path, [], ar_rows=ar_rows([f"Phoned insurer re claim {i}" for i in range(16)]))
    assert (seen["open"], seen.get("web")) == (False, "saved" if path else None), seen
    if path:
        assert store.conn.execute("SELECT value FROM meta WHERE key = 'test:web_action'").fetchone()[0] == "saved"
    assert store.conn.execute("SELECT COUNT(*) FROM ema_note_readings").fetchone()[0] == 16
    line = NR.notes_line(store.conn)
    assert (line["notes"], line["ai"], line["keywords"]) == (16, 16, 0), line


@pytest.mark.parametrize("how", ["loose", "first_load_zip"])
def test_a_serverless_run_reads_the_notes_of_an_a_r_in_dropbox_only_within_its_time_for_files(box, claude, how):
    """A serverless run reads its files in the first half of its time and keeps the rest to analyse and to save its store
    image (the platform ends a function at its maximum duration, and a run ended before it saves loses all it read). An
    A/R in the Dropbox folder, the usual way on Vercel, has its notes read within that half too, whether it lies there on
    its own or in the archive a first load reads in one download: no request waits past it."""
    import io
    import zipfile
    root, client, state_dir = box
    fake = claude(lambda n: reading(["call"], said="Called the payer."))
    (root / DATA).mkdir(parents=True)
    data = F.ar_xlsx(ar_rows(["Phoned insurer about the denial"]))
    if how == "loose":
        (root / DATA / "AR 2026.xlsx").write_bytes(data)
    else:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("AR 2026.xlsx", data)
        (root / DATA / "Trizetto.zip").write_bytes(buf.getvalue())
    budget = 100
    cloud.run_cloud_cycle(state_dir, client, budget_s=budget, email=False, log=lambda *a: None)
    assert len(fake.calls) == 1
    assert fake.calls[0]["timeout"] <= budget / 2, fake.calls[0]["timeout"]


def test_a_report_read_again_has_its_notes_read_only_within_the_runs_time_for_files(store, tmp_path, claude):
    """A report kept waiting (an upload a run had no time for, or one a person chose to apply) is read again by a later
    run: its notes are read within that run's time for reading files, as an upload's or a Dropbox file's are."""
    from remitwatch import ema_reports as er
    from remitwatch.state import LocalState
    fake = claude(lambda n: reading(["call"], said="Called the payer."))
    folder = LocalState(str(tmp_path / "state"))
    kept = "uploads/" + "ab" * 16 + "__AR 2026.xlsx"
    folder.put(kept, F.ar_xlsx(ar_rows(["Phoned insurer about the denial"])))
    er.record_waiting(store.conn, file_id="ab" * 32, report="ar_report", source_name="AR 2026.xlsx", via="upload",
                      origin={"state_path": kept, "name": "AR 2026.xlsx"}, reason="Waiting to be read.")
    out = cloud.reread_waiting(store, None, folder, None, deadline=time.time() + 20, log=lambda *a, **k: None)
    assert (out["read"], out["ema"]) == (1, 1), out
    assert len(fake.calls) == 1
    assert fake.calls[0]["timeout"] <= 20, fake.calls[0]["timeout"]


def test_a_request_the_api_never_answers_is_sent_once_and_ends_within_its_own_time(monkeypatch):
    """The SDK sends a request that timed out twice more by itself, so a request given a minute could hold a round three
    minutes and more. The reader's client sends each note once: its own rounds are the retries (a note not read is sent
    again with the next A/R report). Checked with the real client against a local server that accepts and never answers:
    nothing leaves this machine."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    held: list = []

    def accept():
        while True:
            try:
                held.append(srv.accept()[0])
            except OSError:
                return
    threading.Thread(target=accept, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{srv.getsockname()[1]}")
    try:
        client = NR.client_for_host()
        assert client.base_url.host == "127.0.0.1"          # never Anthropic's own API
        t = time.monotonic()
        with pytest.raises(Exception) as got:
            NR.read_note("Phoned the insurer 4/27", [], client=client, timeout=0.5)
        took = time.monotonic() - t
        for _ in range(100):
            if held:
                break
            time.sleep(0.01)
        time.sleep(0.2)
        assert "Timeout" in type(got.value).__name__, type(got.value).__name__
        assert (len(held), took < 1.4) == (1, True), (len(held), took)
    finally:
        srv.close()
        for c in held:
            c.close()


# ================================================================================================ shown on the item
def test_the_reading_is_shown_on_the_item_on_both_hosts(store, ledger, tmp_path, claude):
    """The drawer's story says what the note was read as, and by what: on the store (the server) and on the dashboard's
    copy (the serverless site)."""
    claude(lambda n: reading(["call"], date=first_date(n), said=CALL_SAID))
    bundled(store)
    ar_line(store, ledger, tmp_path, note=CALL_NOTE)
    want = "Note of Apr 27, 2026 read as: Phoned the insurer on 4/27 about the denial; they will look at it again. (read by the AI)"
    copy = str(tmp_path / "serving.sqlite")
    cloud.build_serving(store.conn, copy)
    served = Store(copy)
    try:
        for where, conn in (("store", store.conn), ("dashboard's copy", served.conn)):
            rows = story.item_story(conn, "F1", today="2026-04-30")["rows"]
            assert any(want in r["text"] for r in rows if r["source"] == "ar"), (where, [r["text"] for r in rows])
    finally:
        served.close()
