"""
The weekly self-audit's 26 weeks, side by side, say where the audit's own rules changed (H3 of the release review).

The first audit made by newer money rules counts lines the older rules never counted, and holds others back. Results' strip
of 26 weeks and Ask's weeks set its figure beside the older weeks' without a word: a step from 91% to 84% read as the
practice's money going wrong, when only the rules had changed. The alert of that first week names the new rules, but the
strip shows the step for half a year.

Each week's entry keeps the rules that counted it. The strip marks the first week of each change and says it in words, and
Ask gives the rules of each week with the same words. Two weeks counted by one version, and entries that hold no version
(the store as an older release left it), say nothing.

Invented data only. Tested on the server's file store, the serverless host's compact store and that store's image opened
again; the page is drawn in Node when it is installed.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from remitwatch import ask_status, selfcheck as sc  # noqa: E402
from tests.test_audit_money_rules import _env, audit, denial, kind, usual  # noqa: E402,F401  (kind, _env: fixtures)
from tests.test_money_review_fixes import PAGE_JS  # noqa: E402

MAY_4, MAY_11, MAY_18, MAY_25 = "2026-05-04", "2026-05-11", "2026-05-18", "2026-05-25"
SAID = ("The self-audit's rules changed in the week of May 11, 2026. The boxes before a change and from it on are not counted "
        "the same way: a step there can come from the rules, not from the money.")


def _by_rules(c, monkeypatch, *runs) -> None:
    """One audit per (day, rules version[, why]), each made by that version of the audit's rules."""
    now = sc.AUDIT_VERSION
    for day, version, *why in runs:
        monkeypatch.setattr(sc, "AUDIT_VERSION", version)
        audit(c, day, *why)
    monkeypatch.setattr(sc, "AUDIT_VERSION", now)


def _world(c) -> None:
    usual(c)
    denial(c, 1, svc="2026-03-02", paid_on="2026-04-01")


def _measured(t: dict) -> list[tuple]:
    return [(w["today"], w["audit_version"], w["rules_changed"]) for w in t["weeks"] if w["measured"]]


# ==================================================================================================== the stored weeks
def test_each_week_keeps_the_rules_that_counted_it_and_a_change_is_said(kind, monkeypatch):
    c = kind.conn
    _world(c)
    _by_rules(c, monkeypatch, (MAY_4, "4"), (MAY_11, "5"), (MAY_18, "5"))
    kind.reopen()
    t = sc.money_table(kind.conn, MAY_18)
    assert _measured(t) == [(MAY_4, "4", False), (MAY_11, "5", True), (MAY_18, "5", False)]
    assert t["words"]["weeks"] == SAID


def test_weeks_counted_by_one_set_of_rules_say_nothing(kind, monkeypatch):
    c = kind.conn
    _world(c)
    _by_rules(c, monkeypatch, (MAY_4, "5"), (MAY_11, "5"))
    kind.reopen()
    t = sc.money_table(kind.conn, MAY_11)
    assert _measured(t) == [(MAY_4, "5", False), (MAY_11, "5", False)] and t["words"]["weeks"] == ""


def test_a_change_across_a_missed_week_is_on_the_first_week_counted_by_the_new_rules(kind, monkeypatch):
    c = kind.conn
    _world(c)
    _by_rules(c, monkeypatch, (MAY_4, "4"), (MAY_18, "5"))
    t = sc.money_table(c, MAY_18)
    assert _measured(t) == [(MAY_4, "4", False), (MAY_18, "5", True)]
    assert "in the week of May 18, 2026." in t["words"]["weeks"]
    hole, = [w for w in t["weeks"] if w["week"] == "2026-W20"]
    assert hole == {"week": "2026-W20", "measured": False}


def test_a_run_by_hand_by_newer_rules_marks_its_own_week(kind, monkeypatch):
    """The release goes out on a Wednesday, after that week's audit, and someone runs the audit by hand: the week's entry is
    the newer run's, so the change is on that week."""
    c = kind.conn
    _world(c)
    _by_rules(c, monkeypatch, (MAY_4, "4"), (MAY_11, "4"), ("2026-05-13", "5", "by hand"))
    kind.reopen()
    t = sc.money_table(kind.conn, "2026-05-13")
    assert _measured(t) == [(MAY_4, "4", False), ("2026-05-13", "5", True)] and t["words"]["weeks"] == SAID


def test_every_change_in_the_26_weeks_is_named(kind, monkeypatch):
    c = kind.conn
    _world(c)
    _by_rules(c, monkeypatch, (MAY_4, "3"), (MAY_11, "4"), (MAY_18, "4"), (MAY_25, "5"))
    t = sc.money_table(c, MAY_25)
    assert [w["today"] for w in t["weeks"] if w.get("rules_changed")] == [MAY_11, MAY_25]
    assert t["words"]["weeks"].startswith("The self-audit's rules changed in the weeks of May 11, 2026 and May 25, 2026. ")


def test_a_change_whose_older_boxes_left_the_strip_is_no_longer_said(kind, monkeypatch):
    c = kind.conn
    _world(c)
    _by_rules(c, monkeypatch, (MAY_4, "4"), (MAY_11, "5"))
    day = dt.date.fromisoformat(MAY_4) + dt.timedelta(weeks=sc.WEEKS_SHOWN - 1)
    assert sc.money_table(c, day)["words"]["weeks"] == SAID                       # May 4 is the strip's oldest box
    t = sc.money_table(c, day + dt.timedelta(weeks=1))                            # May 11 is: nothing older to compare with
    assert _measured(t) == [(MAY_11, "5", False)] and t["words"]["weeks"] == ""


def test_weeks_stored_by_an_older_release_say_nothing_until_the_next_audit_reads_their_rules(kind, monkeypatch):
    """The live release kept no version in its weeks: nothing can be said of them, and nothing breaks. The next audit builds
    every week again from its own summary, which holds the version."""
    c = kind.conn
    _world(c)
    _by_rules(c, monkeypatch, (MAY_4, "4"), (MAY_11, "4"))
    au = sc.meta_get(c, sc.K_AUDIT)
    au["weeks"] = [{k: v for k, v in w.items() if k != "audit_version"} for w in au["weeks"]]
    sc.meta_set(c, sc.K_AUDIT, au)
    c.commit()
    t = sc.money_table(c, MAY_11)
    assert [w["rules_changed"] for w in t["weeks"] if w["measured"]] == [False, False] and t["words"]["weeks"] == ""
    _by_rules(c, monkeypatch, (MAY_18, "5"))
    t = sc.money_table(c, MAY_18)
    assert _measured(t) == [(MAY_4, "4", False), (MAY_11, "4", False), (MAY_18, "5", True)]
    assert "in the week of May 18, 2026." in t["words"]["weeks"]


def test_an_audit_from_before_the_rules_were_numbered_was_counted_by_other_rules(kind, monkeypatch):
    c = kind.conn
    _world(c)
    _by_rules(c, monkeypatch, (MAY_4, "4"))
    aid, s = c.execute("SELECT audit_id, summary FROM selfcheck_audits").fetchone()
    old = {k: v for k, v in json.loads(s).items() if k not in ("audit_version", "rows", "totals")}
    c.execute("UPDATE selfcheck_audits SET summary = ? WHERE audit_id = ?", (json.dumps(old), aid))
    c.commit()
    _by_rules(c, monkeypatch, (MAY_11, "5"))
    t = sc.money_table(c, MAY_11)
    assert _measured(t) == [(MAY_4, None, False), (MAY_11, "5", True)] and t["words"]["weeks"] == SAID


def test_a_store_with_no_audit_has_no_weeks_to_compare(kind):
    t = sc.money_table(kind.conn, MAY_11)
    assert len(t["weeks"]) == 26 and t["words"]["weeks"] == ""


# ================================================================================================================ Ask
def test_ask_gives_each_weeks_rules_and_says_where_they_changed(kind, monkeypatch):
    c = kind.conn
    _world(c)
    monkeypatch.setenv("REMITWATCH_TODAY", MAY_18)
    _by_rules(c, monkeypatch, (MAY_4, "4"), (MAY_11, "5"), (MAY_18, "5"))
    kind.reopen()
    au = ask_status._audit(sc.panel(kind.conn, MAY_18))
    assert [(w["counted_by_rules"], w.get("rules_changed")) for w in au["weeks_newest_first"]] == [(5, None), (5, True), (4, None)]
    assert "rules_changed" in au["weeks_words"] and "can come from the rules, not from the money" in au["weeks_words"]


def test_ask_says_nothing_of_the_rules_where_they_did_not_change(kind, monkeypatch):
    c = kind.conn
    _world(c)
    _by_rules(c, monkeypatch, (MAY_4, "5"), (MAY_11, "5"))
    au = ask_status._audit(sc.panel(c, MAY_11))
    assert "weeks_words" not in au and not [w for w in au["weeks_newest_first"] if "rules_changed" in w]


# =========================================================================================================== the page
def _strip(tmp_path, monkeypatch, *runs) -> tuple[list[str], str]:
    """Results' panel drawn from a store with these audits: the strip's measured boxes and the whole panel."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    from tests.test_audit_money_rules import Kind
    k = Kind("compact", tmp_path)
    try:
        _world(k.conn)
        _by_rules(k.conn, monkeypatch, *runs)
        day = runs[-1][0]
        data = {"t": sc.money_table(k.conn, day), "audit": sc.meta_get(k.conn, sc.K_AUDIT), "lines": sc.panel(k.conn, day)["lines"]}
    finally:
        k.store.close()
    (tmp_path / "d.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "p.js").write_text(PAGE_JS, encoding="utf-8")
    res = subprocess.run([node, str(tmp_path / "p.js"), os.path.join(REPO, "remitwatch", "static"), str(tmp_path / "d.json")],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-3000:]
    panel = json.loads(res.stdout)["panel"]
    boxes = re.findall(r'<div class="rs-week[^"]*" title="[^"]*">', panel)
    assert len(boxes) == 26
    return [b for b in boxes if "not measured" not in b], panel


def test_the_strip_marks_the_week_the_rules_changed_and_says_it_in_words(tmp_path, monkeypatch):
    boxes, panel = _strip(tmp_path, monkeypatch, (MAY_4, "4"), (MAY_11, "5"), (MAY_18, "5"))
    assert ["is-rules" in b for b in boxes] == [False, True, False], boxes
    assert ["counted by other rules than the weeks before it" in b for b in boxes] == [False, True, False], boxes
    said = SAID.replace("'", "&#39;")
    assert said in panel and panel.index("rs-strip") < panel.index(said) < panel.index("Each box is one week")   # under the strip
    css = open(os.path.join(REPO, "remitwatch", "static", "rw.css"), encoding="utf-8").read()
    assert ".rs-week.is-rules" in css                                                     # the mark is drawn, not only named


def test_a_strip_counted_by_one_set_of_rules_has_no_mark_and_no_words(tmp_path, monkeypatch):
    boxes, panel = _strip(tmp_path, monkeypatch, (MAY_4, "5"), (MAY_11, "5"))
    assert len(boxes) == 2 and "is-rules" not in panel and "rules changed" not in panel and "other rules" not in panel
