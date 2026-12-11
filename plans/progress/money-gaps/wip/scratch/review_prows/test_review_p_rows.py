"""Review of branch p-rows (states.WORK_AGAIN): the cases that fail on it, each with what it should do. Invented data only.

Run from a checkout's root:
  python3 -m pytest -q -p no:cacheprovider -p tests.conftest --rootdir=. <this file>
(the node cases read remitwatch/static; the brief they get is built from the checkout's own tables).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from tests.test_api_review import XHR, _failed_try, _ready_to_fax
from tests.test_fax import site  # noqa: F401
from tests.test_selfcheck import Kind, add_item

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.getcwd(), "remitwatch", "static")
NODE = shutil.which("node")


def _brief_file(tmp_path) -> str:
    from remitwatch import insights, states
    b = {"today": "2026-11-24", "work_types": insights.WORK_TYPES, "work_again": getattr(states, "WORK_AGAIN", {}),
         "claim_kinds": {k: sorted(v) for k, v in insights.CLAIM_KIND_CARCS.items()},
         "labels": {k: {"label": v[0], "next": v[1], "work": insights.SIGNAL_WORK.get(k), "short": insights.SHORT_LABELS.get(k, v[0])}
                    for k, v in insights.SIGNAL_LABELS.items()}}
    p = tmp_path / "brief.json"
    p.write_text(json.dumps(b))
    return str(p)


def _node(script: str, tmp_path) -> dict:
    if not NODE:
        pytest.skip("node is not installed")
    r = subprocess.run([NODE, os.path.join(HERE, script), STATIC, _brief_file(tmp_path)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# 1. The panel: a person's own fax keeps the signal's kind on the server (appeals_send), so the panel offers it too
def test_the_panel_still_offers_send_again_once_the_follow_up_came_due(tmp_path):
    """An appeal whose every fax failed, its follow-up day passed (follow_up_due, appeal_block 'call', which faxes.js
    SENT_BLOCKS lists for exactly this): the server sends it again (test_the_server_sends_it_again below); the panel must
    offer "Send the appeal again". On p-rows kindFor gives 'follow', FAX_KINDS misses it, and the button is gone."""
    out = _node("drawer_again_check.js", tmp_path)
    assert out["again_waiting"]["again"]
    assert out["again_due"]["again"], out


def test_the_server_sends_it_again(site, monkeypatch):  # noqa: F811
    fid = _ready_to_fax(site, monkeypatch, status="appealed", appealed_at="2026-10-01T10:00:00+00:00", work_state="work_now",
                        appeal_block="call", state_rule="follow_up_due", follow_up_on="2026-11-01")
    _failed_try(site.db, fid)
    r = site.c.post("/api/appeals/send", json={"finding_id": fid}, headers=XHR).json()
    assert r["status"] == "sent", r


def test_the_panel_still_offers_a_persons_own_fax_of_an_item_hindsight_put_back(tmp_path):
    """An open rate request hindsight put back (touched_answered: route by its signal, no appeal_block): before p-rows its
    panel's fax box offered "Appeal by fax" (the rate route's next step offers no fax of its own, so that box is the way
    out); on p-rows kindFor gives 'check' and the box is gone, though appeals_send still takes a person's own fax of it."""
    out = _node("drawer_again_check.js", tmp_path)
    assert out["open_plain"]["fax"]
    assert out["open_touched"]["fax"], out


def test_the_fax_preview_of_a_rate_letter_needs_no_packet_whatever_the_state_rule(tmp_path):
    """Latent, behind the fax box above: features.js xpFaxPreview faxes a rate request as its letter, no packet, but reads
    kindFor too, so on p-rows an item hindsight put back is told "Build the packet first", which a rate letter never has."""
    out = _node("fax_preview_check.js", tmp_path)
    assert out["open"]["preview_open"]
    assert out["touched_unsettled"]["preview_open"] and not out["touched_unsettled"]["asked_for_a_packet"], out


# 2. The bulk appeal: never an item the lists name follow or check, and every open item a letter settles accounted for
@pytest.mark.parametrize("rule", ["touched_answered", "touched_unsettled"])
def test_an_item_the_lists_put_under_follow_or_check_is_never_faxed_in_bulk(site, monkeypatch, rule):  # noqa: F811
    """hindsight's two rules leave the route by the signal and no appeal_block (states.decide; tests/test_trace_net makes
    one in a full run), so BULK_RULE holds. On p-rows the Worklist counts the item under follow or check and the bulk list
    leaves it out, but a bulk send of it (a ticked row on a page drawn before the run) still goes."""
    fid = _ready_to_fax(site, monkeypatch, status="open", work_state="work_now", appeal_block=None, state_rule=rule)
    kinds = {k["key"] for k in site.c.get("/api/worklist/counts").json()["kinds"] if k["n"]}
    assert kinds & {"follow", "check"}
    r = site.c.post("/api/appeals/send", json={"finding_id": fid, "bulk": True}, headers=XHR).json()
    assert r["status"] == "held" and site.line.sent == {}, r


@pytest.mark.parametrize("rule,block", [("settled_in_ema", "settled_in_ema"), ("touched_answered", None)])
def test_the_bulk_lists_left_out_line_still_names_an_open_item_a_letter_would_settle(site, monkeypatch, rule, block):  # noqa: F811
    """"Appeal everything appealable" names what it leaves out and why. On p-rows an item under check (EMA shows it
    settled; a payer answered after hindsight's activity) is neither listed nor left out: it vanished from the view."""
    fid = _ready_to_fax(site, monkeypatch, status="open", work_state="work_now", appeal_block=block, state_rule=rule)
    a = site.c.get("/api/appeals/appealable").json()
    listed = {i["finding_id"] for i in a["items"]}
    left = {i["finding_id"] for i in a["left_out"]["items"]}
    assert fid in listed | left, (rule, a["left_out"]["line"])


# 3. Today: "Chase claims the payer never answered" counts the claims no payer answered
def test_the_chase_step_counts_a_never_answered_claim_worked_once(tmp_path, monkeypatch):
    """A claim no payer ever answered, sent again per EMA's A/R since and still unanswered (open, follow_up_due): before
    p-rows the step counted it; on p-rows it is under "Follow up on work done", which no step of Today's plan lists."""
    import datetime as dt

    from fastapi.testclient import TestClient

    from remitwatch import api, runtime
    k = Kind("file", tmp_path)
    add_item(k.conn, "F-na-worked", signal="NO_ANSWER", category="denial", actionable="review", carc=None, status="open",
             work_state="work_now", state_rule="follow_up_due", appeal_block="call", shortfall_cents=3300,
             patient_control_number="ZZ00T0022C001", appeal_deadline="2027-06-01")
    add_item(k.conn, "F-na-open", signal="NO_ANSWER", category="denial", actionable="review", carc=None, status="open",
             work_state="work_now", state_rule="open", shortfall_cents=4400, patient_control_number="ZZ00T0023C001",
             appeal_deadline="2027-06-01")
    k.store.close()
    monkeypatch.setattr(api, "DB_PATH", str(tmp_path / "s.sqlite"))
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat("2026-11-24T17:00:00+00:00"))
    c = TestClient(api.app)
    assert c.get("/api/brief").json()["no_answer"]["chase"]["n"] == 2


# 4. The row's words: "worked before" only where someone worked the item
def test_the_row_says_worked_before_only_where_work_was_done(tmp_path):
    """desk.js dueOf says "worked before" for every WORK_AGAIN rule, and the kind "Follow up on work done" says someone
    already worked the item: false for the archive's probably paid (check_first), EMA's settled line (settled_in_ema), a
    claim a payer forwarded that the carrier never paid (forwarded_late), an informational remittance's missing money
    (payment_never_arrived) and a secondary's short payment (second_role_short)."""
    out = _node("row_words_check.js", tmp_path)
    bad = {k: v for k, v in out.items() if "worked before" in ((v.get("due") or {}).get("l2") or "") or v.get("kind") == "Follow up on work done"}
    assert not bad, bad


def test_the_rows_date_is_the_day_its_counts_use(tmp_path):
    """desk.js dueOf for a row back in Work now picks the latest open day (here the payer's own limit, Jun 30, 2027), while
    its own target (Nov 29, five days on) puts it on "Closes in 7 days" and Today's "Work what closes this week"
    (states.last_day: our target until it passes). Before p-rows the row said "Bill by Nov 29, in 5 days"."""
    if not NODE:
        pytest.skip("node is not installed")
    r = subprocess.run([NODE, os.path.join(HERE, "row_dates_check.js"), STATIC, _brief_file(tmp_path)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert "Nov 29" in (got["l1"] or "") + (got["l2"] or ""), got
