"""One loss per item when its money gets a new id. Detection gives a line's money a new id when new information changes its
signal, and the heir inherits the old item's status (detect.carry_to_heirs keeps the pair). The scoreboard counted a whole-
claim item (no line key to tell its loss by) lost twice: once on the registry's row of the old id, once on the heir, still
expired, on year_figures' second path. The rule: an item and the ids it had before are one item's money. Its loss counts
once on the chain, in the week it was first counted; money back on the heir takes the loss back; an heir back in Work now
takes its loss back as the item itself would (review E-4), unless a frozen week holds it, and the loss counts again once
the heir closes again. Every claim, payer and amount is invented. Both store kinds."""
from __future__ import annotations

import json

import pytest

from remitwatch import results
from remitwatch.detect import carry_to_heirs
from tests.test_needs_lost_ahead_money import lost_weeks, weeks_listing
from tests.test_results import _env, denial, run  # noqa: F401
from tests.test_scoreboard_year import store  # noqa: F401

LOSS = 9000                     # the denial's dollars short (tests.test_results.denial)
WEEK = "2026-05-11"             # the week its window closed (13 May 2026) and a run saw it expire (14 May)


def _set(s, fid, **cols):
    s.conn.execute(f"UPDATE findings SET {', '.join(f'{k}=?' for k in cols)} WHERE finding_id=?", (*cols.values(), fid))
    s.conn.commit()


def _rename(s, old, new, day):
    """Detection gives the item's money a new id (a new signal) and keeps the pair, as its save does."""
    s.conn.execute("UPDATE findings SET finding_id=?, signal='DENIED_OTHER' WHERE finding_id=?", (new, old))
    carry_to_heirs(s.conn, [(old, new)], f"{day}T10:00:00+00:00", "run-test")
    s.conn.commit()


def _lost_in_work_now(s, line):
    """F1, a denial in Work now whose window closes on 13 May 2026; the run of 14 May sees it expire unworked."""
    denial(s, 1, flagged="2026-05-04", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    if line == "none":
        _set(s, "F1", line_key=None)          # a whole-claim item: no line to tell its loss by
    run(s, today="2026-05-06")
    _set(s, "F1", work_state="expired", state_rule="window_closed")
    run(s, today="2026-05-14")


def _listed(s, sb, day):
    """The week rows whose list names the item under either of its ids."""
    return weeks_listing(s, "F1", sb, day) + weeks_listing(s, "F2", sb, day)


def _frozen(s):
    return {x["week"] for x in results.snapshots(s.conn) if x.get("final")}


def _registry(s):
    """The registry's losses: {id: (dollars, the id that holds them instead, left out while back in Work now)}."""
    out = {}
    for fid, cents, info in s.conn.execute("SELECT finding_id, lost_cents, flag_info FROM results_items WHERE expired_on IS NOT NULL"):
        fi = json.loads(info or "{}")
        out[fid] = (int(cents or 0), fi.get("lost_elsewhere"), bool(fi.get("reopened")))
    return out


@pytest.mark.parametrize("line", ["same", "none"])
@pytest.mark.parametrize("freeze", [True, False], ids=["frozen", "open-week"])
def test_an_heir_of_a_lost_item_is_lost_once(store, line, freeze):
    _lost_in_work_now(store, line)
    run(store, today="2026-06-01" if freeze else "2026-05-20")
    assert (WEEK in _frozen(store)) is freeze
    day = "2026-06-03" if freeze else "2026-05-21"
    _rename(store, "F1", "F2", day)
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    assert sb["since"]["lost_cents"] == LOSS, lost_weeks(sb)
    assert lost_weeks(sb) == {WEEK: LOSS}
    assert _listed(store, sb, day) == [WEEK]


def test_money_back_on_the_heir_takes_back_the_loss_of_its_old_id(store):
    """The payer pays the heir after its old id was lost: the same dollars are money back, never also lost."""
    _lost_in_work_now(store, "none")
    run(store, today="2026-05-20")
    _rename(store, "F1", "F2", "2026-05-21")
    run(store, today="2026-05-21")
    _set(store, "F2", status="resolved", work_state="done", state_rule="paid", recovered_cents=LOSS,
         recovered_date="2026-05-22", auto_note="Paid on the payer's answer")
    run(store, today="2026-05-26")
    sb = results.scoreboard(store.conn, "2026-05-26")
    assert sb["since"]["back_cents"] == LOSS
    assert sb["since"]["lost_cents"] == 0, lost_weeks(sb)


@pytest.mark.parametrize("freeze", [True, False], ids=["frozen", "open-week"])
def test_an_heir_back_in_work_now_is_not_lost_until_it_closes_again(store, freeze):
    """Review E-4 across a new id: the heir back in Work now (a new window) is never lost and at risk at once. A frozen week
    keeps the loss it froze; otherwise the loss is taken back and, when the heir closes again unworked, counted on that day."""
    _lost_in_work_now(store, "none")
    run(store, today="2026-06-01" if freeze else "2026-05-20")
    back = "2026-06-03" if freeze else "2026-05-21"
    _rename(store, "F1", "F2", back)
    _set(store, "F2", work_state="work_now", state_rule="appeal_window", appeal_deadline="2026-07-15", closes_on="2026-07-15")
    run(store, today=back)
    sb = results.scoreboard(store.conn, back)
    assert sb["since"]["lost_cents"] == 0, lost_weeks(sb)
    assert lost_weeks(sb) == ({WEEK: LOSS} if freeze else {})       # a frozen week shows what it froze
    assert _registry(store) == ({"F1": (LOSS, None, True)} if freeze else {})
    _set(store, "F2", work_state="expired", state_rule="window_closed")
    run(store, today="2026-07-16")
    sb = results.scoreboard(store.conn, "2026-07-16")
    assert sb["since"]["lost_cents"] == LOSS, lost_weeks(sb)
    again = WEEK if freeze else "2026-07-13"
    assert lost_weeks(sb) == {again: LOSS}
    # the registry holds the loss once: on the id the frozen week holds it under, or on the heir's own closing
    assert _registry(store) == ({"F1": (LOSS, None, False), "F2": (0, "F1", False)} if freeze else {"F2": (LOSS, None, False)})
    assert _listed(store, sb, "2026-07-16") == [again]


def test_two_losses_an_older_build_recorded_on_one_chain_count_once(store, monkeypatch):
    """A build before this one recorded a loss on each id of one chain (the heir came back to Work now and expired again):
    the chain's first loss counts, once."""
    with monkeypatch.context() as m:
        m.setattr(results, "_heirs", lambda conn: {}, raising=False)      # the build before this one: no chains
        _lost_in_work_now(store, "none")
        run(store, today="2026-05-20")
        _rename(store, "F1", "F2", "2026-05-21")
        _set(store, "F2", work_state="work_now", state_rule="appeal_window", appeal_deadline="2026-07-15", closes_on="2026-07-15")
        run(store, today="2026-05-21")
        _set(store, "F2", work_state="expired", state_rule="window_closed")
        run(store, today="2026-07-16")
    lost = store.conn.execute("SELECT finding_id, lost_cents FROM results_items WHERE expired_on IS NOT NULL ORDER BY 1").fetchall()
    assert [tuple(r) for r in lost] == [("F1", LOSS), ("F2", LOSS)]
    run(store, today="2026-07-17")
    sb = results.scoreboard(store.conn, "2026-07-17")
    assert sb["since"]["lost_cents"] == LOSS, lost_weeks(sb)
    assert lost_weeks(sb) == {WEEK: LOSS}
    assert len(_listed(store, sb, "2026-07-17")) == 1
