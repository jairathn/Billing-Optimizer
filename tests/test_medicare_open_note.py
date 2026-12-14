"""
Traditional Medicare's denial that another payer answered since is read against a billing note first, never appealed blind.

The judge's reads of 11 Dec 2026: Medicare denied a visit billed with modifier 57 beside a major procedure, its supplement
answered the crossover with nothing paid, and the visit's line on EMA's A/R carried a billing note no reader could
classify (its date unknown: it was already on the first A/R). The owner's rule for Medicare's own denial (29 Nov 2026)
kept the item on Work now while Medicare's window was open (states._medicare_open), and that rule set no appeal block:
the item's appeal route let it into a bulk appeal, though the note may record a reopening or a redetermination already
sent. A note RemitWatch cannot read is a person's work of a kind nobody knows; its own rule (states._note_or_follow) has it
read first, and never appealed in bulk.

Now Medicare's open denial with such a note on its line is read first (note_unread, block 'note'), with Medicare's
windows kept in its words; a note written after the denial waits a month as any such note does. Without a note, or with
a note the reader classified, the owner's rule stands as before. Invented data only (the builders of tests/test_states.py),
on the file store and the compact image, with the drawer's next step.
"""
from __future__ import annotations

import pytest

from remitwatch import states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, charge, item, later, ledger, ln, load, new_store, remit  # noqa: F401
from tests.test_story import dashboard_copy

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"
SUPPLEMENT = "BLUE CROSS TEST"
CODE = "99215"
VISIT = D(2026, 2, 16)
PAY = "2026-03-20"              # Medicare's denial
OWN = "2026-07-23"              # its redetermination window (125 days after the remittance)
TODAY = "2026-05-12"
UNREAD = "Test note: fixture claim reviewed"          # no kind the keyword reader knows


def _world(s, ledger, tmp_path, *, note: str | None = UNREAD, kind: str | None = "unread", note_date: str | None = None,
           ar_day: D = D(2026, 4, 24)) -> None:
    """Medicare's $0 answer of the visit (CO-97, crossed over to the supplement, MA18) and the supplement's $0 answer of the
    crossover; the visit's A/R row (its first A/R on `ar_day`) with `note`. kind: 'unread' leaves the note as the keyword
    reader read it (no kind), else the kinds written in as a reader would."""
    svc = VISIT.isoformat()
    tk = remit(s, trace=F.check_no(1), paid_on=PAY, payer=MEDICARE,
               claims=[{"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-02-27", "crossover": "SUPPLEMENT TEST",
                        "lines": [ln(CODE, 210, 0, [("CO", "97", 210)], svc=svc, lcn="1", mods="57", rmk=["MA18"])]}])
    remit(s, trace="T2", paid_on="2026-03-31", payer=SUPPLEMENT,
          claims=[{"pcn": F.claim_id(1), "cfi": "12", "status": "1", "received": "2026-03-24",
                   "lines": [ln(CODE, 210, 0, [("CO", "45", 210)], svc=svc, lcn="1", mods="57")]}])
    item(s, signal="EM_BUNDLED_MOD57_MAJOR", category="bundling", carc="97", actionable="appeal", procedure_code=CODE,
         billed_code=CODE, modifiers="57", charge_cents=21000, expected_cents=13300, shortfall_cents=13300, service_date=svc,
         payment_date=PAY, payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", appeal_deadline=OWN,
         deadline_basis="Medicare Part B: redetermination within 120 days of receipt of the remittance",
         line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk)
    mc = P["medicare"]
    if note is not None:
        ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=VISIT, cpt=CODE, current=210, denial=210, status="Denied",
                       aging=ar_day, primary=mc, note=note)]
        load(s, ledger, tmp_path, [charge(F.link_no(1), cpt=CODE, amount=210, svc=VISIT, status="Denied", primary=mc, payer=mc),
                                   later(posted=ar_day)], ar_rows=ar)
        if kind != "unread":
            s.conn.execute("UPDATE ema_ar SET note_kind=?, note_date=?", (kind, note_date))
            s.conn.commit()


def _state(s, today: str = TODAY) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.decide(states.facts_of(s.conn, [f], today=today)["F1"], today, s.conn)


def test_medicares_open_denial_with_a_note_nobody_can_read_is_read_first_never_bulk_appealed(store, ledger, tmp_path):
    _world(store, ledger, tmp_path)
    st = _state(store)
    assert (st["work_state"], st["rule"], st["appeal_block"]) == ("work_now", "note_unread", "note"), \
        (st["work_state"], st["rule"], st["appeal_block"], st["state_basis"])
    assert "read it before working" in st["state_basis"], st["state_basis"]
    # Medicare's denial and its window stay in the words: what is worked once the note is read
    assert "Medicare's denial still stands" in st["state_basis"] and "Jul 23, 2026" in st["state_basis"], st["state_basis"]
    assert st["medicare_window"]["date"] == OWN
    nxt = story.next_step(store.conn, "F1", today=TODAY)
    assert nxt["action"].startswith("Read EMA's billing note on this claim first"), nxt["action"]
    assert not nxt["appeal_ok"] and nxt["deadline"] == OWN, (nxt["appeal_ok"], nxt["deadline"])


def test_a_note_written_after_medicares_answer_waits_a_month_as_any_such_note(store, ledger, tmp_path):
    """A note dated after the denial (the date it states) is a person's work in progress: the item waits 30 days from it,
    then is read first."""
    _world(store, ledger, tmp_path, kind="", note_date="2026-04-28", ar_day=D(2026, 5, 4))
    store.conn.execute("UPDATE ema_ar SET note_kind=NULL")
    store.conn.commit()
    st = _state(store)
    assert (st["work_state"], st["rule"], st["follow_up_on"]) == ("waiting", "note_waiting", "2026-05-28"), \
        (st["work_state"], st["rule"], st["follow_up_on"], st["state_basis"])
    later_ = _state(store, "2026-06-02")
    assert (later_["work_state"], later_["rule"], later_["appeal_block"]) == ("work_now", "note_unread", "note"), later_["state_basis"]


def test_a_note_written_near_the_end_of_medicares_window_never_holds_the_item_past_it(store, ledger, tmp_path):
    """The review of 11 Dec 2026 (M3): a note written after the denial holds the item a month, but never past the margin
    before Medicare's last window, as any follow-up of work nobody can confirm (states.margin_cap). A note dated 8 days before
    the window closes is read now, on Work now, while the window is open; it is never Waiting until after the window. A
    note written earlier still holds the item its month (the test above)."""
    _world(store, ledger, tmp_path, kind="", note_date="2026-07-15", ar_day=D(2026, 7, 17))
    store.conn.execute("UPDATE ema_ar SET note_kind=NULL")
    store.conn.commit()
    st = _state(store, "2026-07-18")
    assert (st["work_state"], st["rule"], st["appeal_block"]) == ("work_now", "note_unread", "note"), \
        (st["work_state"], st["rule"], st["follow_up_on"], st["state_basis"])
    assert "Jul 23, 2026" in st["state_basis"], st["state_basis"]


def test_without_a_note_the_owners_rule_for_medicares_denial_stands(store, ledger, tmp_path):
    _world(store, ledger, tmp_path, note=None)
    st = _state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "medicare_open"), st["state_basis"]


def test_a_note_the_reader_classified_is_worked_as_its_kind_says(store, ledger, tmp_path):
    """A note read as a call (its kind on file) is known work: it holds the item as that work does, never 'read it first'."""
    _world(store, ledger, tmp_path, kind="call", note_date="2026-04-27", ar_day=D(2026, 4, 30))
    st = _state(store)
    assert st["rule"] != "note_unread" and st["work_state"] == "waiting", (st["work_state"], st["rule"], st["state_basis"])


@pytest.mark.parametrize("host", ["server", "dashboard copy"])
def test_the_drawer_reads_the_note_first_on_the_server_and_on_the_dashboards_copy(tmp_path, host):
    """The drawer on the server's store, and on the dashboard's copy of what the run saved (no ledger, no keys)."""
    from remitwatch import ema_ledger as el
    s = new_store(str(tmp_path / "store.sqlite"))
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        _world(s, lg, tmp_path)
        if host == "server":
            out = story.explain(s.conn, "F1", ledger=lg, today=TODAY)
        else:
            st = _state(s)
            s.conn.execute("UPDATE findings SET work_state=?, follow_up_on=?, state_basis=?, state_rule=?, appeal_block=?, closes_on=? "
                           "WHERE finding_id='F1'", (st["work_state"], st["follow_up_on"], st["state_basis"], st["rule"],
                                                     st["appeal_block"], states.saved_last_day(st)))
            s.conn.commit()
            mem = dashboard_copy(s, tmp_path)
            try:
                out = story.explain(mem.conn, "F1", today=TODAY)
            finally:
                mem.close()
    finally:
        lg.close()
        s.close()
    n = out["next_step"]
    assert (out["state"]["work_state"], out["state"]["rule"]) == ("work_now", "note_unread"), out["state"]
    assert n["action"].startswith("Read EMA's billing note on this claim first") and not n["appeal_ok"], n["action"]
    assert "Medicare's denial still stands" in n["action"], n["action"]
