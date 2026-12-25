"""
An item the self-check keeps is judged by today's rules (remitwatch/detect.py: _restate_kept).

When the analysis stops listing an item and nothing says why, the self-check puts it back (selfcheck._keep_vanished). It did so
just as the item was, on every run after, so a rule mended since never reached it: on 25 Dec 2026 three refusals whose service
the payer had since put on the patient, who had paid it, still said to appeal them or to refund the patient. Invented data only.
"""
from __future__ import annotations


import pytest

from remitwatch import detect, selfcheck
from tests.test_expected_amounts import KINDS, World, usual
from tests.test_refused_procedure_size import CLAIM, PLAN, answer, sv

CODE, DOS = "17000", "20260406"


def _listed(tmp_path, kind):
    w = World(tmp_path, kind)
    w.remit(usual(CODE, "120.00", "60.00", 300, n=25, payer_cfi="16"), "20260320", **PLAN)
    w.remit([answer(CLAIM, sv(CODE, "120.00", "0.00", 1, "CAS*CO*197*120.00~", DOS))], "20260420", **PLAN)
    w.run()
    rows = w.rows("patient_control_number=? AND work_state='work_now'", CLAIM)
    assert len(rows) == 1, [(r["signal"], r["work_state"]) for r in rows]
    return w, rows[0]["finding_id"]


def _dropped(monkeypatch, fid) -> None:
    """The analysis no longer raises the item and says nothing of it (a rule's slip)."""
    real = detect.Detector.save
    monkeypatch.setattr(detect.Detector, "save", lambda self, *a, **k: (self.findings.pop(fid, None), real(self, *a, **k))[1])


def _row(w, fid) -> dict:
    return dict(w.rows("finding_id=?", fid)[0])


@pytest.mark.parametrize("kind", KINDS)
def test_an_item_the_self_check_keeps_has_todays_state_and_words(tmp_path, kind, monkeypatch):
    w, fid = _listed(tmp_path, kind)
    now = _row(w, fid)
    # as an earlier release had left it: another rule, its words and its last day
    w.store.conn.execute("UPDATE findings SET state_rule='patient_paid_co', state_basis='appeal it, or refund the patient', closes_on='2026-05-01', "
                         "appeal_block='credit', notes='asked the plan', status='in_progress' WHERE finding_id=?", (fid,))
    w.store.conn.commit()
    _dropped(monkeypatch, fid)
    for _ in range(2):
        w.run()
        r = _row(w, fid)
        assert r["hint"] == selfcheck.KEPT_HINT and (r["status"], r["notes"]) == ("in_progress", "asked the plan"), (r["hint"], r["status"])
        assert r["state_rule"] != "patient_paid_co" and "refund the patient" not in r["state_basis"], (r["state_rule"], r["state_basis"])
        assert (r["closes_on"], r["appeal_block"]) == (now["closes_on"], now["appeal_block"]), (r["closes_on"], now["closes_on"], r["appeal_block"])
    said = w.store.conn.execute("SELECT rule FROM item_decisions WHERE finding_id=? ORDER BY id DESC LIMIT 1", (fid,)).fetchone()
    assert said and said[0] != "patient_paid_co", said and said[0]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_one_that_todays_rules_close_leaves_the_list_with_its_reason(tmp_path, kind, monkeypatch):
    """What closes it is a rule and its proof, as for every other item, and never that the analysis stopped listing it."""
    from remitwatch import states
    w, fid = _listed(tmp_path, kind)
    _dropped(monkeypatch, fid)
    real = states.states_of
    monkeypatch.setattr(states, "states_of", lambda conn, items, **k: {i: (dict(st, work_state="done", rule="moved_to_patient", state_basis="put on the patient, who paid it")
                                                                           if i == fid else st) for i, st in real(conn, items, **k).items()})
    w.run()
    r = _row(w, fid)
    assert (r["work_state"], r["state_rule"], r["state_basis"]) == ("done", "moved_to_patient", "put on the patient, who paid it"), (r["work_state"], r["state_rule"])
    assert r["stale"] in (0, None)
    w.store.close()


def test_a_held_run_leaves_the_kept_items_as_they_were(tmp_path, monkeypatch):
    """Safe mode puts the last good list back whole: nothing on it is judged again."""
    w, fid = _listed(tmp_path, KINDS[0])
    _dropped(monkeypatch, fid)
    asked = []
    monkeypatch.setattr(detect.Detector, "_restate_kept", lambda self: asked.append(1) or 0)
    real = selfcheck.after_detection
    monkeypatch.setattr(selfcheck, "after_detection", lambda *a, **k: dict(real(*a, **k), held=True))
    w.run()
    assert not asked
    monkeypatch.setattr(selfcheck, "after_detection", real)
    w.run()
    assert asked == [1]
    w.store.close()
