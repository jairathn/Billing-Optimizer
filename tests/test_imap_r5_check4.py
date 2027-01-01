"""The insurer map's fix round 5: the claims of check 4 (on round 4, 94dc2f8), each a case a practice's own data can make.

1. The decision log ("Why did this change?") names the heir route: the review that took an old review's place is not a
   new item the run raised, and the old one left by the rule that replaced it (detect:review_replaced).
2. A held run (safe mode) puts a review the run folded into a review on file back with its fax and its history.
3. A pooled 837 group's label is compared only with the schedules of the rate bases its lines lie in: an unrelated payer's
   product spelt the same never moves the plan's review to a new id.
4. The self-check keeps the release's reviews the map no longer makes (decision 8) when the upgrade run also reads the
   day's remittances: a routine-rate review or a repricing request is fingerprinted by its own claims, not by the feed.
5. A repricing request the map moves to another rate base is listed once: the heir route covers both pattern signals.
6. A worked review whose review grows by a claim in the run that moves its label stays on a list, its fax with it.
7. Work recorded for a replaced review after the run (a page drawn before it, a journal entry folded in after it) never
   lands on a review that lists other claims too, and neither does an appeal letter built before it.
8. A second run with nothing new changes nothing, on every store kind and in other processes and hash seeds.

Built as tests/test_imap_r4_*.py build theirs (tests/imap_r4_helpers.py). Everything is invented: payers, payer ids, plan
names, group numbers, claim ids, amounts, fax numbers and people. Both kinds of store; both hosts where the step differs."""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.actions import apply_fax, apply_status  # noqa: E402
from remitwatch.detect import _fid  # noqa: E402
from remitwatch.selfcheck import KEPT_HINT, _save_facts  # noqa: E402
from tests.imap_r4_helpers import (  # noqa: E402
    as_the_release_saved, at_share, claims_of, heir_of, kept_beside, network, release_id, reviews, sbr03, thirds, work_now, world)
from tests.test_imap_r4_review_heirs import _first_run, _work_on  # noqa: E402
from tests.test_imap_r4_two_schedules_one_review import PLAN as UHC_PLAN, _uhc_and_umr  # noqa: E402
from tests.test_plan_rates import claim, many, pcn  # noqa: E402
from tests.test_sizes_and_rates import World, sv  # noqa: E402

PLAN = "TEST HMO ONE"
MINE = {pcn(660 + k) for k in range(6)}         # the product's 6 visits at $42.64: the release's review
OTHERS = {pcn(2100 + k) for k in range(4)}      # 4 HM visits with no contract class, paid the same $42.64


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


# ------------------------------------------------------------------------------------------------ 1. the decision log
def test_the_decision_log_says_the_heir_replaced_the_review(tmp_path, kind):
    """The heir carries the old review's status, first day and history (detect.save), so the log pairs the two as a line's
    heir is paired, under the rule that replaced it, never 'raised' from nothing and 'folded' by archive_rules' fold."""
    w = world(tmp_path, kind)
    w.remit(network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
            + at_share(2000, thirds(44), 0.8, cfi="HM"), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    [r] = reviews(w)
    new_id = r["finding_id"]
    old = as_the_release_saved(w, r, PLAN)
    det = w.run(today="2026-06-16")
    assert heir_of(w, old) == new_id
    rows = {fid: (k, rule, json.loads(change)) for fid, k, rule, change in w.store.conn.execute(
        "SELECT finding_id, kind, rule, change FROM item_decisions WHERE run_id = ? AND finding_id IN (?, ?)",
        (det.run_id, old, new_id))}
    assert rows[new_id][:2] == ("signal_changed", "detect:review_replaced"), rows[new_id]
    assert rows[old][:2] == ("signal_changed", "detect:review_replaced"), rows[old]
    assert rows[new_id][2]["finding_id"] == [old, new_id]
    w.store.close()


def test_the_decision_log_names_the_rule_of_a_review_folded_into_one_on_file(tmp_path, kind):
    """A review folded into a review on file (an upgrade that kept the release's beside the map's): the log names the heir
    route's rule, not archive_rules' fold."""
    w, r = _first_run(tmp_path, kind)
    old = kept_beside(w, r, PLAN)
    det = w.run(today="2026-06-16")
    got = w.store.conn.execute("SELECT kind, rule FROM item_decisions WHERE run_id = ? AND finding_id = ?",
                               (det.run_id, old)).fetchall()
    assert [tuple(x) for x in got] == [("folded", "detect:review_replaced")], got
    w.store.close()


# ------------------------------------------------------------------------------------------------ 2. a held run's folds
@pytest.mark.parametrize("kind,host", [("file", "server"), ("compact", "serverless")])
def test_a_held_run_puts_a_folded_review_back_with_its_fax_and_its_history(tmp_path, kind, host, monkeypatch):
    """The save moves what was recorded on a review folded into a review on file to that review before the self-check
    runs. A held run puts the last good worklist back (the old review listed again, as it was), so what the save moved comes
    back too, and only that: the review on file keeps its own records."""
    monkeypatch.setenv("REMITWATCH_MODE", host)
    w, r = _first_run(tmp_path, kind)
    new_id = r["finding_id"]
    old = kept_beside(w, r, PLAN)
    _work_on(w, old)                                    # a fax going out, and a person's decision on an automatic closure
    c = w.store.conn
    apply_fax(c, {"fax_key": "fax-r5-own", "direction": "out", "finding_id": new_id, "payer_group": "Anthem / BCBS",
                  "number": "5555550101", "purpose": "appeal", "level": 1, "status": "queued",
                  "created_at": "2026-06-15T21:00:00+00:00"})
    own_events = c.execute("SELECT COUNT(*) FROM finding_events WHERE finding_id = ?", (new_id,)).fetchone()[0]
    sc.meta_set(c, sc.K_MONEY, {"checks": [sc._result("ledger_store", [("cell-1", 500, None)])]})
    c.commit()
    w.run(today="2026-06-16")
    assert sc.safe_mode(c)["on"], "the run is held"
    assert c.execute("SELECT COUNT(*) FROM findings WHERE finding_id = ? AND COALESCE(stale, 0) = 0", (old,)).fetchone()[0] == 1
    assert [x[0] for x in c.execute("SELECT finding_id FROM faxes WHERE fax_key = 'fax-r4-1'")] == [old]
    assert "manual" in [x[0] for x in c.execute("SELECT kind FROM finding_events WHERE finding_id = ?", (old,))]
    # the review on file keeps its own fax and history, and gets none of the old one's
    assert [x[0] for x in c.execute("SELECT finding_id FROM faxes WHERE fax_key = 'fax-r5-own'")] == [new_id]
    assert c.execute("SELECT COUNT(*) FROM finding_events WHERE finding_id = ?", (new_id,)).fetchone()[0] == own_events
    w.store.close()


# ------------------------------------------------------------------------------------------------ 3. a pooled group's label
@pytest.mark.parametrize("other_payer", [False, True])
def test_a_pooled_groups_label_does_not_depend_on_an_unrelated_payers_product(tmp_path, kind, other_payer):
    """A plan paid through UHC and UMR, its 837s naming one pooled group on every claim (the group carries the plan's label
    and the UHC review keeps the release's id), and an unrelated payer (Aetna) with a product of its own spelt the same way,
    paid 80 percent of Aetna's network fees on 44 lines: the two share no rate base, so no review key."""
    w = world(tmp_path, kind)
    _uhc_and_umr(w, umr_own=False)
    if other_payer:
        w.remit(network(5000, 40) + at_share(5600, (6, 32, 6), 0.8, cls=UHC_PLAN), "20260601", payer="AETNA",
                payer_id="AETTEST")
    det = w.run(today="2026-06-15")
    ids = {r["finding_id"] for r in reviews(w)}
    assert release_id(UHC_PLAN, base="UnitedHealthcare") in ids, (
        sorted(r["ev"]["key_parts"][1:5] for r in reviews(w)), sorted((k[0], s.dim) for k, s in det.splits.items()))
    w.store.close()


# ------------------------------------------------------------------------------------------------ 4. decision 8 and new 835s
GONE = "bfd1c0ffee0d15ea5e0ff1ce"       # the release's review of 6 HM visits the map lists nowhere


def _upgrade_store(tmp_path, kind):
    """The store as the release left it: its review of the named product's 6 visits under the class's label, and its review
    of 6 HM visits paid $60.92, listed against the network's $76.15 ($91.38), which the map reads in the HMO type at its own
    $60.92 and lists nowhere. The release's run ended as every run does: the items' facts and the input position saved."""
    w = world(tmp_path, kind)
    w.remit(network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
            + at_share(2000, thirds(44), 0.8, cfi="HM"), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    [r] = reviews(w)
    old = as_the_release_saved(w, r, PLAN)
    c = w.store.conn
    rows = c.execute("""SELECT l.line_key, cl.patient_control_number, l.service_date, l.paid_cents FROM lines l
                        JOIN claims cl ON cl.claim_key = l.claim_key WHERE l.procedure_code = '99213'
                        AND cl.patient_control_number IN (%s) ORDER BY cl.patient_control_number"""
                     % ",".join("?" * 6), [pcn(2014 + k) for k in range(6)]).fetchall()
    assert len(rows) == 6
    cols = [d[1] for d in c.execute("PRAGMA table_info(findings)")]
    rec = dict(zip(cols, c.execute("SELECT * FROM findings WHERE finding_id = ?", (old,)).fetchone()))
    ev = json.loads(rec["evidence"])
    ev["line_keys"] = [x[0] for x in rows]
    ev["claims"] = [[x[1], x[2], x[3]] for x in rows]
    ev["key_parts"] = list(ev["key_parts"][:6]) + [6092]
    rec.update(finding_id=GONE, evidence=json.dumps(ev), shortfall_cents=6 * (7615 - 6092))
    c.execute(f"INSERT INTO findings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [rec[k] for k in cols])
    _save_facts(c)
    c.commit()
    return w


def _next_days_835(w, payer: str = "ANTHEM", payer_id: str = "ANTTEST") -> None:
    """The day's ordinary remittance: one biopsy of another patient, paid the network's fee."""
    w.remit(many(5900, 1, "11102", "150.00", "112.74"), "20260616", payer=payer, payer_id=payer_id)


@pytest.mark.parametrize("new_835", [False, True])
def test_the_releases_review_the_map_no_longer_makes_is_kept_on_the_upgrade_run(tmp_path, kind, new_835):
    w = _upgrade_store(tmp_path, kind)
    if new_835:
        _next_days_835(w)
    det = w.run(today="2026-06-16")
    kept = w.store.conn.execute("SELECT stale, hint FROM findings WHERE finding_id = ?", (GONE,)).fetchone()
    assert kept is not None and not kept[0] and kept[1] == KEPT_HINT, (kept, det.selfcheck["kept"])
    w.store.close()


def test_the_releases_own_fingerprints_keep_its_reviews_on_the_upgrade_run(tmp_path, kind):
    """The release before stored each review's fingerprint from the feed as a whole, and no version of the pattern part: on
    the map's first run they are not compared (they were made another way), so a day's remittance excuses no review."""
    w = _upgrade_store(tmp_path, kind)
    c = w.store.conn
    c.execute("DELETE FROM meta WHERE key = ?", (sc.K_FACTS_PATTERN,))
    c.execute("UPDATE selfcheck_facts SET fp = 'release-feed-fp' WHERE finding_id = ?", (GONE,))
    c.commit()
    _next_days_835(w)
    w.run(today="2026-06-16")
    kept = c.execute("SELECT stale, hint FROM findings WHERE finding_id = ?", (GONE,)).fetchone()
    assert kept is not None and not kept[0] and kept[1] == KEPT_HINT, kept
    w.store.close()


def test_a_worked_review_the_map_no_longer_makes_stays_on_a_list_on_the_upgrade_run(tmp_path, kind):
    w = _upgrade_store(tmp_path, kind)
    c = w.store.conn
    apply_fax(c, {"fax_key": "fax-chk4-3", "direction": "out", "finding_id": GONE, "payer_group": "Anthem / BCBS",
                  "number": "5555550100", "purpose": "appeal", "level": 1, "status": "queued",
                  "created_at": "2026-06-15T20:00:00+00:00"})
    c.commit()
    _next_days_835(w)
    det = w.run(today="2026-06-16")
    row = c.execute("SELECT stale, status FROM findings WHERE finding_id = ?", (GONE,)).fetchone()
    assert row is not None and not row[0], (tuple(row) if row else None, det.selfcheck["kept"])
    assert [x[0] for x in c.execute("SELECT finding_id FROM faxes WHERE fax_key = 'fax-chk4-3'")] == [GONE]
    w.store.close()


def test_a_payment_on_a_reviews_own_claim_is_new_facts_on_it(tmp_path, kind):
    """The other side of the fingerprint: a remittance that answers one of the review's own claims again (the payer paid it
    more since) is new facts on the review, so the self-check does not keep a review the rules let go on it."""
    w = _upgrade_store(tmp_path, kind)
    c = w.store.conn
    facts = dict(c.execute("SELECT finding_id, fp FROM selfcheck_facts"))
    _next_days_835(w)
    assert sc._facts_of(c, [r for r in w.rows() if r["finding_id"] == GONE])[GONE] == facts[GONE]
    w.remit([claim(2014, sv("99213", "156.66", "15.23", None, "1"), "156.66", "15.23", cfi="HM")], "20260617",
            payer="ANTHEM", payer_id="ANTTEST")
    assert sc._facts_of(c, [r for r in w.rows() if r["finding_id"] == GONE])[GONE] != facts[GONE]
    w.store.close()


# ------------------------------------------------------------------------------------------------ 5. a repricing request
MA_PLAN = "TEST MEDICARE ADVANTAGE PPO"


def _requests(w) -> list[dict]:
    return w.rows("signal = 'OLD_FEE_SCHEDULE' AND status IN ('open', 'in_progress', 'appealed')")


@pytest.mark.parametrize("new_835", [False, True])
def test_a_repricing_request_the_map_moves_to_the_medicare_advantage_base_is_listed_once(tmp_path, kind, new_835):
    """A plan whose contract class names Medicare Advantage, filed 12 under the payer's commercial name: its 2025 and 2026
    schedules, and 6 January 2026 visits paid on the 2025 one. The release asked for their repricing in the payer's
    commercial base; the map asks in the Medicare Advantage base: one request lists the 6 claims, the release's leaving as
    replaced by it. Both runs fall inside the plan's own 120 days for a dispute (the plan is read as the Medicare Advantage plan
    it is, store.own_plans)."""
    w = world(tmp_path, kind)
    kw = dict(payer="ANTHEM", payer_id="ANTTEST")
    w.remit(many(100, 25, "99213", "156.66", "76.64", cls=MA_PLAN, dos="20250610")
            + many(130, 25, "99214", "223.65", "108.19", cls=MA_PLAN, dos="20250610"), "20250701", **kw)
    w.remit(many(200, 25, "99213", "156.66", "82.36", cls=MA_PLAN, dos="20260105")
            + many(230, 25, "99214", "223.65", "117.58", cls=MA_PLAN, dos="20260105"), "20260310", **kw)
    w.remit(many(900, 6, "99213", "156.66", "76.64", cls=MA_PLAN, dos="20260112"), "20260215", **kw)
    w.run(today="2026-06-01")
    [r] = _requests(w)
    assert r["ev"]["key_parts"] == ["Anthem / BCBS Medicare Advantage", "2026"] and r["shortfall_cents"] == 6 * (8236 - 7664)
    old = _fid("OLD_FEE_SCHEDULE", "Anthem / BCBS", "2026")
    ev = dict(r["ev"], key_parts=["Anthem / BCBS", "2026"])
    c = w.store.conn
    c.execute("UPDATE findings SET finding_id = ?, evidence = ? WHERE finding_id = ?", (old, json.dumps(ev), r["finding_id"]))
    c.execute("UPDATE finding_events SET finding_id = ? WHERE finding_id = ?", (old, r["finding_id"]))
    _save_facts(c)
    c.commit()
    if new_835:
        _next_days_835(w)
    det = w.run(today="2026-06-02")
    got = [(x["finding_id"], x["ev"]["key_parts"][0], x["shortfall_cents"]) for x in _requests(w)]
    claims = [y[0] for x in _requests(w) for y in x["ev"].get("claims") or []]
    assert len(claims) == len(set(claims)) == 6, (got, det.selfcheck["kept"])
    assert [g[0] for g in got] == [r["finding_id"]] and heir_of(w, old) == r["finding_id"]
    w.store.close()


# ------------------------------------------------------------------------------------------------ 6. a worked review grows
GROUP = "G0000009"
SIX = {pcn(680 + k) for k in range(6)}


def _faxed_after_the_label_moved(tmp_path, kind):
    """The map's edge 2 (tests/test_imap_r4_known_edges.py): a plan whose 837 group pays 90 percent, its other claims 80
    percent. A late 837 file moves the plan's label to the group, and a person queues the appeal fax for the plan's review
    of 6 visits at $42.64, now under the rest's label."""
    w = world(tmp_path, kind)
    older = at_share(600, (20, 40, 20), 0.8, cls="TEST PPO HRA") + many(680, 6, "99213", "156.66", "42.64", cls="TEST PPO HRA")
    known = at_share(700, (10, 30, 10), 0.9, cls="TEST PPO HRA") + many(760, 6, "99213", "156.66", "40.00", cls="TEST PPO HRA")
    late = at_share(800, (10, 15, 10), 0.9, cls="TEST PPO HRA")
    w.remit(network(100, 100) + older + known + late, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, list(range(700, 750)) + list(range(760, 766)), GROUP)
    w.run(today="2026-06-15")
    assert {r["ev"]["key_parts"][6]: r["finding_id"] for r in reviews(w)}[4264] == release_id("TEST PPO HRA")
    sbr03(w, range(800, 835), GROUP)                    # a late 837 file: the label moves to the group
    w.run(today="2026-06-16")
    [moved] = reviews(w, 4264)
    assert moved["finding_id"] != release_id("TEST PPO HRA") and claims_of(moved) == SIX
    c = w.store.conn
    apply_fax(c, {"fax_key": "fax-chk4-2", "direction": "out", "finding_id": moved["finding_id"], "payer_group": "Anthem / BCBS",
                  "number": "5555550100", "purpose": "appeal", "level": 1, "status": "queued",
                  "created_at": "2026-06-16T20:00:00+00:00"})
    c.commit()
    return w, moved["finding_id"]


def _fax_item(w) -> str:
    return w.store.conn.execute("SELECT finding_id FROM faxes WHERE fax_key = 'fax-chk4-2'").fetchone()[0]


def test_control_the_fax_passes_when_the_label_moves_back_with_the_same_claims(tmp_path, kind):
    w, _moved = _faxed_after_the_label_moved(tmp_path, kind)
    w.remit(at_share(900, (3, 4, 3), 0.8, cls="TEST PPO HRA"), "20260701", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-07-02")
    [r] = reviews(w, 4264)
    assert r["finding_id"] == release_id("TEST PPO HRA") and claims_of(r) == SIX
    assert _fax_item(w) == r["finding_id"]
    w.store.close()


def test_a_worked_review_is_never_left_on_no_list_when_its_review_grows_by_a_claim(tmp_path, kind):
    """The next 835 brings 10 more of the plan's older claims (the label moves back) and one more visit at $42.64: the review
    of the plan's label lists 7 visits, so the fax for 6 stays on its own review (decision 2), and the self-check keeps that
    review on the list with its note until a person decides."""
    w, moved = _faxed_after_the_label_moved(tmp_path, kind)
    w.remit(at_share(900, (3, 4, 3), 0.8, cls="TEST PPO HRA") + many(950, 1, "99213", "156.66", "42.64", cls="TEST PPO HRA"),
            "20260701", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-07-02")
    listed = {r["finding_id"]: r for r in reviews(w, 4264)}
    assert _fax_item(w) == moved and moved in listed, (sorted(listed), det.selfcheck["kept"])
    assert claims_of(listed[moved]) == SIX and listed[moved]["hint"] == KEPT_HINT
    w.store.close()


# ------------------------------------------------------------------------------------------------ 7. work after the run
def _as_the_release_left_it(tmp_path, kind):
    """A named HMO product exactly half of its HMO type with 6 visits at $42.64, and 4 more HM visits with no contract class
    at $42.64 (the case check 4 confirmed with the release's own code). The release listed the product's 6 visits as one
    review (the class's label) and the 4 others one by one; the map reads all 10 in the HMO type at its $60.92, one review."""
    w = world(tmp_path, kind)
    w.remit(network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
            + at_share(2000, thirds(44), 0.8, cfi="HM") + many(2100, 4, "99213", "156.66", "42.64", cfi="HM"),
            "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    [r] = reviews(w, 4264)
    new_id = r["finding_id"]
    assert claims_of(r) == MINE | OTHERS and r["shortfall_cents"] == 10 * 1828
    old = as_the_release_saved(w, r, PLAN)
    c = w.store.conn
    ev = json.loads(c.execute("SELECT evidence FROM findings WHERE finding_id = ?", (old,)).fetchone()[0])
    keep = [k for k, row in enumerate(ev["claims"]) if row[0] in MINE]
    ev["line_keys"], ev["claims"] = [ev["line_keys"][k] for k in keep], [ev["claims"][k] for k in keep]
    c.execute("UPDATE findings SET evidence = ?, shortfall_cents = ? WHERE finding_id = ?", (json.dumps(ev), 6 * 1828, old))
    c.commit()
    return w, old, new_id


def _upgraded(tmp_path, kind):
    """Then the map's run with no new 835: the release's review leaves the list for the map's review of all 10 visits."""
    w, old, new_id = _as_the_release_left_it(tmp_path, kind)
    w.run(today="2026-06-16")
    [r] = reviews(w, 4264)
    assert r["finding_id"] == new_id and claims_of(r) == MINE | OTHERS
    return w, old, new_id


def _work_now_claims(w) -> set:
    """The claims Work now lists To do: in a routine-rate review, or one by one."""
    out = set()
    for r in w.rows("status = 'open'"):
        if r.get("work_state") != "work_now":
            continue
        out |= claims_of(r) if r["signal"] == "SECOND_RATE" else {r.get("patient_control_number")}
    return out


@pytest.mark.parametrize("status", ["appealed", "dismissed"])
def test_a_status_recorded_for_the_replaced_review_never_reaches_claims_it_did_not_list(tmp_path, kind, status):
    """A biller whose page was drawn before the run presses Sent (or Let go) for the release's review of the 6 visits after
    it: the status is the 6 visits', never the 4 others' that nobody appealed or let go."""
    w, old, new_id = _upgraded(tmp_path, kind)
    c = w.store.conn
    assert work_now(w) == (1, 10 * 1828)
    assert apply_status(c, old, status, "Faxed the appeal for the plan's 6 visits", actor="Test Biller",
                        at="2026-06-16T15:00:00+00:00", seen="open") is True
    c.commit()
    w.run(today="2026-06-17")
    got = c.execute("SELECT status, stale FROM findings WHERE finding_id = ?", (old,)).fetchone()
    assert tuple(got) == (status, 0)
    worked = w.one(f"finding_id = '{old}'")
    assert claims_of(worked) == MINE
    assert OTHERS <= _work_now_claims(w) and not MINE & _work_now_claims(w), (sorted(_work_now_claims(w)), work_now(w))
    w.store.close()


def test_a_fax_queued_for_the_replaced_review_is_not_filed_under_a_review_of_other_claims(tmp_path, kind):
    w, old, new_id = _upgraded(tmp_path, kind)
    c = w.store.conn
    apply_fax(c, {"fax_key": "fax-chk4-1", "direction": "out", "finding_id": old, "payer_group": "Anthem / BCBS",
                  "number": "5555550100", "purpose": "appeal", "level": 1, "status": "queued",
                  "created_at": "2026-06-16T15:00:00+00:00"})
    c.commit()
    assert [x[0] for x in c.execute("SELECT finding_id FROM faxes WHERE fax_key = 'fax-chk4-1'")] == [old]
    w.store.close()


def test_an_appeal_packet_built_before_the_run_is_not_moved_to_a_review_of_other_claims(tmp_path, kind):
    """A biller built the appeal letter for the release's review of the 6 visits (appeal_packets; the review stays To do
    until it is faxed) before the map's run. The letter stays with a review of exactly those visits: the send route reuses an
    item's packet, so under the review of 10 the 6-visit letter would go out and mark all 10 Sent."""
    from remitwatch.notes import ensure_packets
    w, old, new_id = _as_the_release_left_it(tmp_path, kind)
    c = w.store.conn
    ensure_packets(c)
    c.execute("INSERT INTO appeal_packets (packet_id, finding_id, created_at, mode, subject, letter, evidence) "
              "VALUES ('pk-chk4-1', ?, '2026-06-15T20:00:00+00:00', 'letter', 'Appeal', 'The 6 visits listed', '[]')", (old,))
    c.commit()
    w.run(today="2026-06-16")
    on = c.execute("SELECT finding_id FROM appeal_packets WHERE packet_id = 'pk-chk4-1'").fetchone()[0]
    row = c.execute("SELECT evidence FROM findings WHERE finding_id = ?", (on,)).fetchone()
    listed = {x[0] for x in json.loads(row[0]).get("claims") or []} if row else None
    assert listed == MINE, (on, sorted(listed or []))
    w.store.close()


# ------------------------------------------------------------------------------------------------ 8. hosts and a second run
VOLATILE = {"first_seen", "last_seen", "run_id", "status_changed_at", "appealed_at", "recovered_date", "follow_up_on"}


def fingerprint(w: World) -> dict:
    """Every finding (the run's clock left out), finding_heirs, and each finding's history (kinds and notes, no times)."""
    c = w.store.conn
    cols = [d[1] for d in c.execute("PRAGMA table_info(findings)")]
    out = {"findings": [], "heirs": [], "events": []}
    for row in c.execute("SELECT * FROM findings ORDER BY finding_id"):
        r = {k: v for k, v in zip(cols, row) if k not in VOLATILE}
        r["evidence"] = json.loads(r["evidence"]) if r.get("evidence") else {}
        out["findings"].append(r)
    out["heirs"] = sorted(list(x) for x in c.execute("SELECT old_id, new_id FROM finding_heirs"))
    out["events"] = sorted(list(x) for x in c.execute(
        "SELECT finding_id, kind, from_status, to_status, actor, note FROM finding_events"))
    return out


def s_heirs_upgrade(w):
    w.remit(network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
            + at_share(2000, (14, 16, 14), 0.8, cfi="HM"), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    [r] = reviews(w)
    as_the_release_saved(w, r, PLAN)
    w.run(today="2026-06-16")


def s_group_half_upgrade(w):
    plan = "TEST PPO HRA"
    w.remit(network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=plan) + many(660, 6, "99213", "156.66", "42.64", cls=plan)
            + at_share(2000, (14, 16, 14), 0.8), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, list(range(600, 638)) + list(range(660, 666)) + list(range(2000, 2044)), GROUP)
    w.run(today="2026-06-15")
    [r] = reviews(w, 4264)
    as_the_release_saved(w, r, plan)
    w.run(today="2026-06-16")


def s_label_moves(w):
    plan = "TEST PPO HRA"
    older = at_share(600, (20, 40, 20), 0.8, cls=plan) + many(680, 6, "99213", "156.66", "42.64", cls=plan)
    known = at_share(700, (10, 30, 10), 0.9, cls=plan) + many(760, 6, "99213", "156.66", "40.00", cls=plan)
    late = at_share(800, (10, 15, 10), 0.9, cls=plan)
    w.remit(network(100, 100) + older + known + late, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, list(range(700, 750)) + list(range(760, 766)), GROUP)
    w.run(today="2026-06-15")
    sbr03(w, range(800, 835), GROUP)
    w.run(today="2026-06-16")


def s_partial_heir(w):
    w.remit(network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
            + at_share(2000, thirds(44), 0.8, cfi="HM") + many(2100, 4, "99213", "156.66", "42.64", cfi="HM"),
            "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    [r] = reviews(w, 4264)
    old = as_the_release_saved(w, r, PLAN)
    c = w.store.conn
    ev = json.loads(c.execute("SELECT evidence FROM findings WHERE finding_id = ?", (old,)).fetchone()[0])
    keep = [k for k, row in enumerate(ev["claims"]) if row[0] in MINE]
    ev["line_keys"], ev["claims"] = [ev["line_keys"][k] for k in keep], [ev["claims"][k] for k in keep]
    c.execute("UPDATE findings SET evidence = ? WHERE finding_id = ?", (json.dumps(ev), old))
    c.commit()
    w.run(today="2026-06-16")


SCENARIOS = {f.__name__[2:]: f for f in (s_heirs_upgrade, s_group_half_upgrade, s_label_moves, s_partial_heir)}


def run_scenarios(tmp_root: str, kind: str) -> dict:
    """{scenario: {'first': fingerprint, 'again': after one more run with nothing new}}. kind 'image': the serverless round
    trip before every run (the store saved as its image and opened again as cloud.py opens it, Store.from_bytes)."""
    out = {}
    for name in sorted(SCENARIOS):
        tmp = pathlib.Path(tmp_root) / f"{name}-{kind}"
        tmp.mkdir(parents=True, exist_ok=True)
        w = world(tmp, "compact" if kind == "image" else kind)
        if kind == "image":
            orig_run = w.run

            def run_from_image(today="2026-11-24", w=w, orig_run=orig_run):
                from remitwatch.store import Store
                data = w.store.to_bytes()
                w.store.close()
                w.store = Store.from_bytes(bytearray(data))
                return orig_run(today=today)
            w.run = run_from_image
        SCENARIOS[name](w)
        first = fingerprint(w)
        w.run(today="2026-06-17")
        out[name] = {"first": first, "again": fingerprint(w)}
        w.store.close()
    return out


def _subprocess(kind: str, seed: str, tmp_root) -> dict:
    env = dict(os.environ, PYTHONHASHSEED=seed)
    got = subprocess.run([sys.executable, "-m", "tests.test_imap_r5_check4", str(tmp_root), kind],
                         cwd=ROOT, env=env, capture_output=True, text=True, timeout=1200)
    assert got.returncode == 0, got.stderr[-3000:]
    return json.loads(got.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def baseline(tmp_path_factory):
    return _subprocess("file", "0", tmp_path_factory.mktemp("base"))


@pytest.mark.parametrize("kind_,seed", [("compact", "1"), ("image", "777")])
def test_the_same_store_gives_the_same_answer_on_every_host_and_hash_seed(baseline, tmp_path, kind_, seed):
    got = _subprocess(kind_, seed, tmp_path)
    assert got == baseline, sorted(name for name in baseline if got.get(name) != baseline[name])


def test_a_second_run_with_nothing_new_changes_nothing(baseline):
    """The heir keeps naming the review it replaced (its proof, and Results' repeat listings folded into one item) on the
    runs after the one that replaced it."""
    changed = {name: [k for k in ("findings", "heirs", "events") if fp["first"][k] != fp["again"][k]]
               for name, fp in baseline.items()}
    assert not {k: v for k, v in changed.items() if v}, changed


if __name__ == "__main__":
    print(json.dumps(run_scenarios(sys.argv[1], sys.argv[2]), default=str, sort_keys=True))
