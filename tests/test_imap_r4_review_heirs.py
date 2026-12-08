"""Round 4 of the insurer map, decision 2: one review per line set. When a routine-rate review is no longer made (the map
reads its lines in another schedule, or under another label or rate base) and this run's reviews list all of its open
lines, the review that lists them is its heir, through the store's own heir route (detect.Detector.save: finding_heirs,
the heir's evidence 'folded', which selfcheck.check_vanished reads as the item's route out):
- a review nobody worked leaves as replaced, with its heir as its proof: it is on no list, the heir names it, and the day
  it was first listed carries on. So does one the self-check kept beside the map's review of the same claims (an upgrade
  to 43dea2f left the store so): it folds into the review on file;
- a review worked by a fax going out and by a person's decision on an automatic closure passes them to its heir: the fax,
  the history, the person's status and its date, and the decision (the heir's status is never set by an automatic step
  after it), never lost and never overwritten; into a review on file too, whose own status stays;
- a status and a note a person records for the old review after the run replaced it (a page drawn before the run, a
  serverless journal entry folded after it) land on its heir;
- a review a person gave a status or a note keeps its own id and lines (fix7c's worked-review rule): the map lists none of
  its claims in another review, so nothing is listed twice;
- a person's work never goes to a review that lists other claims too: it would pass onto claims nobody worked. That review
  stays, and the self-check lists it with its note until a person decides;
- a review whose claims no review of this run lists is not closed by this route: the self-check keeps it, as before (the
  release's reviews the map no longer makes wait for the owner's acceptance).

The store is built as the release before left it: the map's first run, then its review saved under the id the release's key
gave it (tests/imap_r4_helpers.as_the_release_saved, or kept_beside for 43dea2f's upgrade). The plan is half of its HMO
type, so the map's review has a new id.

Everything is invented: payer, payer id, plan name, claim ids, amounts, the fax number and the person. Both kinds of store."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.actions import apply_fax, apply_status  # noqa: E402
from remitwatch.selfcheck import KEPT_HINT  # noqa: E402
from tests.imap_r4_helpers import (  # noqa: E402
    as_the_release_saved, at_share, claims_of, folded_ids, heir_of, kept_beside, network, reviews, thirds, work_now, world)
from tests.test_plan_rates import many, pcn  # noqa: E402

PLAN = "TEST HMO ONE"
T_CLOSED, T_REOPENED = "2026-06-15T18:00:00+00:00", "2026-06-15T19:00:00+00:00"
# the line the heir's history gets (detect.REVIEW_HEIR_NOTE; the item's panel shows it as "Carried over from an earlier
# item: ...")
HEIR_LINE = "the same claims were listed under another review number before; that review's work carries on here"
ROUTINE = {pcn(660 + k) for k in range(6)}


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _first_run(tmp_path, kind):
    """A named HMO product exactly half of its HMO type (44 of 88 clean lines, the rest HM claims with no contract class,
    all at 80 percent), 6 visits at $42.64: the map's review of them, under a new id."""
    w = world(tmp_path, kind)
    w.remit(network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
            + at_share(2000, thirds(44), 0.8, cfi="HM"), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    [r] = reviews(w)
    return w, r


def _upgraded(tmp_path, kind):
    """The release's review of the 6 visits is on file under its own id; the map's run makes it under a new one."""
    w, r = _first_run(tmp_path, kind)
    new_id = r["finding_id"]
    old = as_the_release_saved(w, r, PLAN)
    assert old != new_id
    return w, old, new_id


def _events(w, fid: str) -> list[tuple]:
    return [tuple(x) for x in w.store.conn.execute(
        "SELECT kind, from_status, to_status, actor, note FROM finding_events WHERE finding_id = ? ORDER BY id", (fid,))]


def _work_on(w, fid: str, fax_key: str = "fax-r4-1") -> None:
    """A person's work on a review whose status stays To do: an automatic closure they set back to To do (their decision:
    the analysis leaves the status alone from then on), and a fax going out to the payer for it."""
    c = w.store.conn
    c.executemany("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note, run_id) "
                  "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  [(fid, T_CLOSED, "paid_on_later_remit", "open", "resolved", 10968, "system", "a later payment", "run-x"),
                   (fid, T_REOPENED, "manual", "resolved", "open", None, "Test Biller", "Not this visit's payment", None)])
    c.execute("UPDATE findings SET status_changed_at = ? WHERE finding_id = ?", (T_REOPENED, fid))
    apply_fax(c, {"fax_key": fax_key, "direction": "out", "finding_id": fid, "payer_group": "Anthem / BCBS",
                  "number": "5555550100", "purpose": "appeal", "level": 1, "status": "queued",
                  "created_at": "2026-06-15T20:00:00+00:00"})
    c.commit()


def _vanished(det) -> dict:
    return next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")


def test_a_review_nobody_worked_leaves_as_replaced_with_its_heir_as_proof(tmp_path, kind):
    w, old, new_id = _upgraded(tmp_path, kind)
    first_seen = w.store.conn.execute("SELECT first_seen FROM findings WHERE finding_id = ?", (old,)).fetchone()[0]
    det = w.run(today="2026-06-16")
    [r] = reviews(w)
    assert r["finding_id"] == new_id and claims_of(r) == ROUTINE and r["shortfall_cents"] == 10968
    assert work_now(w) == (1, 10968)
    # gone from the store (no stale copy), its heir named, and the heir names it as the review it replaced
    assert not w.store.conn.execute("SELECT COUNT(*) FROM findings WHERE finding_id = ?", (old,)).fetchone()[0]
    assert heir_of(w, old) == new_id
    assert folded_ids(r) == [old]
    fold = r["ev"]["folded"][0]
    assert fold["rule"] == "review_replaced" and fold["signal"] == "SECOND_RATE"
    assert r["first_seen"] == first_seen                     # listed since the release's run, not since this one
    # its history says where it came from (the item's panel: "Carried over from an earlier item")
    assert ("signal_changed", "open", "open", "system", HEIR_LINE) in _events(w, new_id)
    assert r.get("hint") != KEPT_HINT
    # the self-check found its route out (a fold) and kept nothing
    assert det.selfcheck["kept"] == 0
    van = _vanished(det)
    assert van["status"] == "ok" and van["n"] == 0, van
    w.store.close()


def test_a_review_worked_by_a_fax_and_a_persons_decision_passes_them_to_its_heir(tmp_path, kind):
    w, old, new_id = _upgraded(tmp_path, kind)
    c = w.store.conn
    _work_on(w, old)
    det = w.run(today="2026-06-16")
    [r] = reviews(w)
    assert r["finding_id"] == new_id and claims_of(r) == ROUTINE
    assert not c.execute("SELECT COUNT(*) FROM findings WHERE finding_id = ?", (old,)).fetchone()[0]
    assert heir_of(w, old) == new_id and old in folded_ids(r)
    # the fax, the history and the person's status (and its date) are the heir's now
    assert [x[0] for x in c.execute("SELECT finding_id FROM faxes WHERE fax_key = 'fax-r4-1'")] == [new_id]
    kinds = [e[0] for e in _events(w, new_id)]
    assert "manual" in kinds and "paid_on_later_remit" in kinds, kinds
    assert not _events(w, old)
    assert r["status"] == "open" and r["status_changed_at"] == T_REOPENED
    # and the person's decision goes with it: an automatic closure never takes the status they set
    assert "override_carried" in kinds, kinds
    assert det.selfcheck["kept"] == 0
    w.store.close()


def test_a_status_and_note_recorded_for_the_replaced_review_land_on_its_heir(tmp_path, kind):
    """A person opened the release's review before the run and pressed Started with a note after it (on Vercel the
    journal entry is folded in after the run): both reach the heir, and the next run keeps them there (the worked-review
    rule), its claims listed once."""
    w, old, new_id = _upgraded(tmp_path, kind)
    c = w.store.conn
    w.run(today="2026-06-16")
    assert apply_status(c, old, "in_progress", "Asked the payer about the plan's rate", actor="Test Biller",
                        at="2026-06-16T15:00:00+00:00", seen="open") is True
    c.commit()
    got = c.execute("SELECT status, notes FROM findings WHERE finding_id = ?", (new_id,)).fetchone()
    assert tuple(got) == ("in_progress", "Asked the payer about the plan's rate"), tuple(got)
    w.run(today="2026-06-17")
    assert [(r["finding_id"], r["status"], r["notes"]) for r in reviews(w)] == \
        [(new_id, "in_progress", "Asked the payer about the plan's rate")]
    assert claims_of(reviews(w)[0]) == ROUTINE
    w.store.close()


def test_a_review_a_person_gave_a_status_and_a_note_keeps_them_and_is_listed_once(tmp_path, kind):
    w, old, new_id = _upgraded(tmp_path, kind)
    c = w.store.conn
    c.execute("UPDATE findings SET status = 'in_progress', notes = ?, status_changed_at = ? WHERE finding_id = ?",
              ("Asked the payer about the plan's rate", T_REOPENED, old))
    c.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note) VALUES (?, ?, 'manual', "
              "'open', 'in_progress', 'Test Biller', NULL)", (old, T_REOPENED))
    c.commit()
    w.run(today="2026-06-16")
    got = [(r["finding_id"], r["status"], r["notes"]) for r in reviews(w)]
    assert got == [(old, "in_progress", "Asked the payer about the plan's rate")], got
    [r] = reviews(w)
    assert claims_of(r) == ROUTINE
    assert heir_of(w, old) is None
    w.store.close()


@pytest.mark.parametrize("worked", [False, True])
def test_a_review_kept_beside_the_maps_review_of_its_claims_folds_into_it(tmp_path, kind, worked):
    """An upgrade to 43dea2f left the release's review kept by the self-check beside the map's review of the same claims.
    Round 4's run folds it into the review on file: one review, its records and number follow (finding_heirs), and a
    person's work on it (a fax, their decision on an automatic closure) goes with them. The heir's own status, notes and
    first day listed stay as they are."""
    w, r = _first_run(tmp_path, kind)
    new_id = r["finding_id"]
    old = kept_beside(w, r, PLAN)
    if worked:
        _work_on(w, old)
    c = w.store.conn
    before = tuple(c.execute("SELECT status, notes, status_changed_at, first_seen FROM findings WHERE finding_id = ?",
                             (new_id,)).fetchone())
    assert work_now(w)[0] == 2                              # listed twice, as 43dea2f's upgrade left it
    det = w.run(today="2026-06-16")
    assert [x["finding_id"] for x in reviews(w)] == [new_id]
    assert work_now(w) == (1, 10968)
    assert not c.execute("SELECT COUNT(*) FROM findings WHERE finding_id = ?", (old,)).fetchone()[0]
    assert heir_of(w, old) == new_id and old in folded_ids(reviews(w)[0])
    assert tuple(c.execute("SELECT status, notes, status_changed_at, first_seen FROM findings WHERE finding_id = ?",
                           (new_id,)).fetchone()) == before
    assert det.selfcheck["kept"] == 0 and _vanished(det)["n"] == 0
    if worked:
        assert [x[0] for x in c.execute("SELECT finding_id FROM faxes WHERE fax_key = 'fax-r4-1'")] == [new_id]
        kinds = [e[0] for e in _events(w, new_id)]
        assert {"manual", "paid_on_later_remit", "override_carried"} <= set(kinds), kinds
        assert ("signal_changed", "open", "open", "system", HEIR_LINE) in _events(w, new_id)
        assert not _events(w, old)
    w.store.close()


def test_a_persons_work_never_goes_to_a_review_that_lists_other_claims_too(tmp_path, kind):
    """The release's review listed 4 of the 6 visits and a fax is going out for it; the map's review lists all 6. Passing
    the fax on would mark 2 visits nobody appealed as appealed: the release's review stays with its fax, and the self-check
    lists it with its note until a person decides. The map's review gets no fax and no history of it."""
    w, old, new_id = _upgraded(tmp_path, kind)
    c = w.store.conn
    ev = json.loads(c.execute("SELECT evidence FROM findings WHERE finding_id = ?", (old,)).fetchone()[0])
    ev["line_keys"], ev["claims"] = ev["line_keys"][:4], ev["claims"][:4]
    c.execute("UPDATE findings SET evidence = ? WHERE finding_id = ?", (json.dumps(ev), old))
    c.commit()
    _work_on(w, old)
    w.run(today="2026-06-16")
    kept = c.execute("SELECT stale, hint FROM findings WHERE finding_id = ?", (old,)).fetchone()
    assert kept is not None and not kept[0] and kept[1] == KEPT_HINT, kept
    assert [x[0] for x in c.execute("SELECT finding_id FROM faxes WHERE fax_key = 'fax-r4-1'")] == [old]
    assert heir_of(w, old) is None
    [r] = [x for x in reviews(w) if x["finding_id"] == new_id]
    assert claims_of(r) == ROUTINE and old not in folded_ids(r)
    assert not [e for e in _events(w, new_id) if e[0] in ("manual", "override_carried", "paid_on_later_remit")]
    w.store.close()


def test_a_review_whose_claims_no_review_lists_is_kept_by_the_self_check(tmp_path, kind):
    """The release listed some of the type's HM claims as short of the network's rate; the map reads them in their type, at
    its own 80 percent, and lists them nowhere. No review of this run lists them, so the heir route does not close it: the
    self-check keeps it, with its note, until a person (or the owner's acceptance of the release) decides."""
    w, old, new_id = _upgraded(tmp_path, kind)
    c = w.store.conn
    # a second review of the release, of 6 HM visits paid $60.92 (the map's type schedule pays exactly that)
    rows = c.execute("""SELECT l.line_key, cl.patient_control_number, l.service_date, l.paid_cents FROM lines l
                        JOIN claims cl ON cl.claim_key = l.claim_key WHERE l.procedure_code = '99213'
                        AND cl.patient_control_number IN (%s) ORDER BY cl.patient_control_number"""
                     % ",".join("?" * 6), [pcn(2014 + k) for k in range(6)]).fetchall()
    assert len(rows) == 6
    src = c.execute("SELECT * FROM findings WHERE finding_id = ?", (old,)).fetchone()
    cols = [d[1] for d in c.execute("PRAGMA table_info(findings)")]
    rec = dict(zip(cols, src))
    ev = json.loads(rec["evidence"])
    ev["line_keys"] = [x[0] for x in rows]
    ev["claims"] = [[x[1], x[2], x[3]] for x in rows]
    ev["key_parts"] = list(ev["key_parts"][:6]) + [6092]
    rec.update(finding_id="bfd1c0ffee0d15ea5e0ff1ce", evidence=json.dumps(ev), shortfall_cents=6 * (7615 - 6092))
    c.execute(f"INSERT INTO findings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [rec[k] for k in cols])
    c.commit()
    w.run(today="2026-06-16")
    kept = c.execute("SELECT stale, hint FROM findings WHERE finding_id = 'bfd1c0ffee0d15ea5e0ff1ce'").fetchone()
    assert kept is not None and not kept[0] and kept[1] == KEPT_HINT, kept
    assert heir_of(w, "bfd1c0ffee0d15ea5e0ff1ce") is None
    # and the review whose claims the map lists is still replaced, not kept
    assert heir_of(w, old) == new_id
    w.store.close()
