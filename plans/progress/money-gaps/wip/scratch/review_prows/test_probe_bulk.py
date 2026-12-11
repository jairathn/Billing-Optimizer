"""Review probe of branch p-rows (invented data only: the fax world of tests/test_fax.py).

Run from a checkout's root: python3 -m pytest -q -p tests.conftest <this file>
It prints what each case does, so the same file runs on the code before the branch and after it.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from tests.test_api_review import XHR, _failed_try, _ready_to_fax
from tests.test_fax import site  # noqa: F401


def _say(tag, **kw):
    print("PROBE", tag, json.dumps(kw, sort_keys=True))


@pytest.mark.parametrize("rule", ["touched_answered", "touched_unsettled"])
def test_bulk_list_and_bulk_send_of_an_item_hindsight_put_back(site, monkeypatch, rule):  # noqa: F811
    """hindsight's two Work now rules leave the route by the signal (an appeal for a rate letter) and no appeal_block, as
    states.decide gives them: is the item on "Appeal everything appealable", on its Left out line, and does a bulk send of
    it (a ticked row on a page drawn before the run, say) go?"""
    fid = _ready_to_fax(site, monkeypatch, status="open", work_state="work_now", appeal_block=None, state_rule=rule)
    a = site.c.get("/api/appeals/appealable").json()
    listed = fid in {i["finding_id"] for i in a["items"]}
    left = fid in {i["finding_id"] for i in a["left_out"]["items"]}
    kinds = {k["key"]: k["n"] for k in site.c.get("/api/worklist/counts").json()["kinds"] if k["n"]}
    r = site.c.post("/api/appeals/send", json={"finding_id": fid, "bulk": True}, headers=XHR).json()
    _say("bulk", rule=rule, listed=listed, left_out=left, counts=kinds, bulk_send=r.get("status"), code=r.get("code"),
         sent=len(site.line.sent))


def test_send_again_once_its_follow_up_came_due(site, monkeypatch):  # noqa: F811
    """An appeal whose every fax failed, marked Sent by that fax, once its follow-up day passed: the run gives it
    follow_up_due with appeal_block 'call' (states._follow). The server sends it again (faxes.js SENT_BLOCKS has 'call')."""
    fid = _ready_to_fax(site, monkeypatch, status="appealed", appealed_at="2026-10-01T10:00:00+00:00", work_state="work_now",
                        appeal_block="call", state_rule="follow_up_due", follow_up_on="2026-11-01")
    _failed_try(site.db, fid)
    r = site.c.post("/api/appeals/send", json={"finding_id": fid}, headers=XHR).json()
    _say("again", status=r.get("status"), code=r.get("code"), sent=len(site.line.sent))


def test_left_out_line_of_items_to_check_first(site, monkeypatch):  # noqa: F811
    """A rate letter's item EMA shows settled (settled_in_ema, a DECIDE rule): the Left out line said 'settled in EMA'."""
    fid = _ready_to_fax(site, monkeypatch, status="open", work_state="work_now", appeal_block="settled_in_ema", state_rule="settled_in_ema")
    a = site.c.get("/api/appeals/appealable").json()
    left = {i["finding_id"]: i["reason"] for i in a["left_out"]["items"]}
    _say("left", in_left=fid in left, reason=left.get(fid), line=a["left_out"]["line"])
    conn = sqlite3.connect(site.db)
    conn.close()
