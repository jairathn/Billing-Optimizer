"""
The flags and the default order on the pages (the owner's orders of 8 Dec 2026): what a biller with ten minutes a day sees
on Today and the Worklist, drawn by the pages' own code from the server's own answers on the invented world of
tests/test_flags.py.

  Today: the plan leads with the likeliest wins, unflagged first; every flagged row carries its red box with its label
  in words and the one press beside it; a row whose window closes within 7 days keeps a deadline mark; "Hide flagged"
  hides them in one press, says how many items and dollars it hides, is kept in this browser and in the link, and the
  lists the plan opens put flagged items last (and leave them out while hidden). The same at a phone's width.

  The Worklist: opens on "Most likely to win"; the same red boxes on its rows and a line under each flagged row with the
  one press; the Flags filter (shown, hidden, only one kind) with each count beside it, carried on the list, its counts,
  its tiles and its export; the panel's head carries the red boxes too.

  In a browser (Playwright, through node; tests/flags_browser.js): at a desk's width and a phone's, every red box whole and
  readable, every chance in words whole under its amount (the docked panel open too), no sideways scroll, the press takes
  the row off with Undo, and Hide flagged lasts across a reload.

Every patient, claim, payer and amount is invented.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess

import pytest

from tests.test_flags import FLAGGED_ORDER, NAMES, UNFLAGGED_ORDER, WORKLIST, _open, fid, world  # noqa: F401  (world: a fixture)
from tests.test_states import _env  # noqa: F401  (the states tests' own environment, autouse)

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(HERE), "remitwatch", "static")


def _answers(site) -> dict:
    c = site.c

    def get(path, **params):
        r = c.get(path, params=params)
        assert r.status_code == 200, (path, params, r.text)
        return r.json()
    today = {"category": WORKLIST, "live": 1, "state": "todo", "status": "all", "sort": "likely", "owner": "out"}
    desk = {"category": WORKLIST, "status": "all", "state": "todo", "tileset": "state"}
    lst = {"category": WORKLIST, "live": 1, "status": "all", "state": "todo", "sort": "likely", "limit": 20, "offset": 0, "owner_last": 1}
    return {
        "/api/meta": get("/api/meta"), "/api/brief": get("/api/brief"), "/api/ema/today": get("/api/ema/today"),
        "/api/ema/blind": get("/api/ema/blind"), "/api/payers": get("/api/payers"), "/api/hide": {"rules": []},
        "/api/findings|owner=out|flag=out": get("/api/findings", **today, flag="out", limit=50),
        "/api/findings|owner=out|flag=only": get("/api/findings", **today, flag="only", limit=50),
        "/api/findings|owner_last=1": get("/api/findings", **lst),
        "/api/findings|owner_last=1|flag=out": get("/api/findings", **lst, flag="out"),
        "/api/findings|owner_last=1|flag=skin_sub": get("/api/findings", **lst, flag="skin_sub"),
        "/api/desk": get("/api/desk", **desk), "/api/desk|flag=out": get("/api/desk", **desk, flag="out"),
        "/api/desk|flag=skin_sub": get("/api/desk", **desk, flag="skin_sub"),
        "/api/worklist/counts": get("/api/worklist/counts", category=WORKLIST, live=1, status="all", state="todo"),
        "/api/findings/panel": get(f"/api/findings/{fid('F_77600_UHC')}"),
    }


@pytest.fixture(scope="module")
def drawn(world, tmp_path_factory):
    """What the pages draw on the server's answers (tests/flags_page.js)."""
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    mp = pytest.MonkeyPatch()
    try:
        tmp = tmp_path_factory.mktemp("flagpages")
        site = _open(world, tmp, mp, "server")
        answers = _answers(site)
    finally:
        mp.undo()
    src = tmp / "answers.json"
    src.write_text(json.dumps(answers), encoding="utf-8")
    res = subprocess.run(["node", os.path.join(HERE, "flags_page.js"), STATIC, str(src)], capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout), answers


def names_of(rows) -> list[str]:
    return [NAMES.get(r["id"], r["id"]) for r in rows]


LABELS = {"F_SKIN": ["SKIN SUB"], "F_77600_UHC": ["77600 RADIATION"], "F_77600_BC": ["77600 RADIATION"], "F_RAD": ["RADIATION"],
          "F_BILL": ["BILL THE PATIENT"], "OLD_SKIN": ["SKIN SUB"], "OLD_BILL": ["BILL THE PATIENT"], "OLD_77600": ["77600 RADIATION"]}


# --------------------------------------------------------------------------------------------------------- Today
def test_todays_plan_leads_with_the_likeliest_wins_and_flagged_rows_come_last_with_their_red_boxes(drawn):
    out, _ans = drawn
    w = out["wide"]
    got = names_of(w["rows"])
    unflagged = [n for n in got if n not in LABELS]
    flagged = [n for n in got if n in LABELS]
    assert unflagged and flagged and got == unflagged + flagged, got
    assert unflagged == UNFLAGGED_ORDER[:len(unflagged)] and flagged == FLAGGED_ORDER[:len(flagged)], got
    for r in w["rows"]:
        n = NAMES.get(r["id"])
        if n in LABELS:
            assert r["boxes"] == LABELS[n] and r["flags"], r                         # the red box, in words, on the row
            assert r["button"] == ("Billed the patient" if "BILL THE PATIENT" in LABELS[n] else "Let go"), r
            assert r["button_title"], r
        else:
            assert r["boxes"] == [] and r["button"] is None and not r["flags"], r
    # each row says its chance in words, its basis on hover
    first = w["rows"][0]
    assert NAMES[first["id"]] == "CERT" and first["chance"] == "Money received" and first["chance_title"]
    assert next(r for r in w["rows"] if NAMES.get(r["id"]) == "R95")["chance"] == "Nearly always paid"
    # a window closing within 7 days keeps its mark; one later does not
    r90c = next(r for r in w["rows"] if NAMES.get(r["id"]) == "R90C")
    assert r90c["due"] == "Closes in 3 days" and "due-now" in r90c["due_cls"], r90c
    assert next(r for r in w["rows"] if NAMES.get(r["id"]) == "R95")["due"] is None
    # the plan's one filled button starts the likeliest win; the flagged rows have a heading of their own
    assert w["wins_go"].startswith("Start (") and w["wins_go_primary"]
    assert w["flagged_head"] and w["flagged_head"].startswith("Flagged")
    assert all("flag=out" in p or "flag=only" in p for p in w["calls"]) and any("sort=likely" in p for p in w["calls"])


def test_the_hide_flagged_control_says_what_it_hides_and_one_press_hides_them(drawn):
    out, ans = drawn
    fl = ans["/api/brief"]["flags"]
    dollars = "${:,}".format(round(fl["cents"] / 100))
    assert out["wide"]["ctl"] == {"text": f"Hide flagged ({fl['n']} items, {dollars})", "pressed": "false"}, out["wide"]["ctl"]
    t = out["toggle"]
    assert ["rw:flagged", "hide"] in t["stored"] and any("flagged=hide" in u for u in t["replaced"]) and t["redrawn"], t
    for key in ("hidden", "linked"):
        h = out[key]
        assert h["ctl"] == {"text": f"Show flagged ({fl['n']} items, {dollars} hidden)", "pressed": "true"}, (key, h["ctl"])
        assert names_of(h["rows"]) and not [n for n in names_of(h["rows"]) if n in LABELS], (key, h["rows"])
        assert all("flag=only" not in p for p in h["calls"]), h["calls"]
        # every list the plan opens leaves them out too, and the likeliest-wins list says so
        assert h["wins_goes"]["flag"] == "out" and all(s and s.get("flag") == "out" for s in h["steps"]), (key, h["steps"])
    shows = out["link_shows"]
    assert shows["ctl"]["pressed"] == "false" and [n for n in names_of(shows["rows"]) if n in LABELS]
    # the link says what the page shows: a hide this browser kept is written into it; a link that says it already, or
    # flagged items shown, leave it as it is
    assert [u for u in out["hidden"]["replaced"] if "flagged=hide" in u] and not out["linked"]["replaced"], (out["hidden"]["replaced"], out["linked"]["replaced"])
    assert not [u for u in out["wide"]["replaced"] + shows["replaced"] if "flagged" in u], (out["wide"]["replaced"], shows["replaced"])


def test_the_plans_lists_put_flagged_items_last_and_open_on_the_likeliest_win(drawn):
    out, _ans = drawn
    w = out["wide"]
    assert w["wins_goes"] == {"state": "todo", "status": "all", "deadline": "", "sort": "likely"}, w["wins_goes"]
    assert w["steps"] and all(s and s.get("flags_last") == "1" and "flag" not in s for s in w["steps"]), w["steps"]


def test_with_nothing_flagged_today_says_nothing_of_flags(drawn):
    """No flagged item in Work now, though this browser kept Hide flagged: no control, no flagged heading, no link written,
    and the lists the plan opens carry no flag filter (the Worklist would say "Flagged hidden: 0 items") nor flags last."""
    out, _ans = drawn
    n = out["no_flags"]
    assert n["ctl"] is None and n["flagged_head"] is None and not n["replaced"] and n["rows"], n
    assert n["steps"] and all(s and "flags_last" not in s and "flag" not in s for s in n["steps"]), n["steps"]
    assert all("flag=only" not in p for p in n["calls"]) and n["wins_goes"] == {"state": "todo", "status": "all", "deadline": "", "sort": "likely"}
    # every item in Work now flagged and the flagged ones hidden: the list says so, never that Work now is empty
    assert "Every item in Work now is flagged" in out["all_hidden"]["wins_text"] and "Nothing in Work now" not in out["all_hidden"]["wins_text"]


def test_one_press_on_todays_row_sends_the_flags_own_reason_and_offers_undo(drawn):
    out, ans = drawn
    p = out["press"]
    (sent,) = p["posts"]
    first = next(r for r in out["wide"]["rows"] if r["boxes"])
    a = next(i for i in ans["/api/findings|owner=out|flag=only"]["items"] if i["finding_id"] == first["id"])["flag_action"]
    assert sent == {"path": f"/api/findings/{first['id']}/status", "body": {"status": a["status"], "notes": a["note"], "seen_status": "open"}}
    assert p["toasts"] and p["toasts"][-1]["undo"] and p["toasts"][-1]["text"].startswith(a["said"] + ":") and p["redrawn"]
    # an item changed elsewhere since the page was drawn: nothing saved, said so with no Undo, the page drawn again
    c = out["press_changed"]
    assert c["posts"] == 1 and c["toasts"] and c["toasts"][-1]["text"].startswith("Not saved: ") and not c["toasts"][-1]["undo"], c
    assert c["redrawn"] and c["enabled"], c


def test_at_a_phones_width_every_flagged_row_still_carries_its_box_and_its_press(drawn):
    out, _ans = drawn
    n = out["narrow"]
    flagged = [r for r in n["rows"] if r["boxes"]]
    assert flagged and all(r["button"] for r in flagged)
    assert n["ctl"]["text"].startswith("Hide flagged (")


# ----------------------------------------------------------------------------------------------------- the Worklist
def test_the_worklist_opens_on_the_likeliest_win_with_its_words_and_the_red_boxes(drawn):
    out, _ans = drawn
    w = out["worklist"]
    assert "sort=likely" in w["list_call"] and "flag=" not in w["list_call"], w["list_call"]
    assert [s for s in w["sorts"] if s["selected"]] == [{"value": "likely", "text": "Most likely to win", "selected": True}]
    assert {"value": "value", "text": "Most likely money first", "selected": False} in w["sorts"]
    got = names_of(w["rows"])
    assert got[0] == "CERT" and got[:len(UNFLAGGED_ORDER)] == UNFLAGGED_ORDER, got
    rows = {NAMES.get(r["id"]): r for r in w["rows"]}
    assert rows["CERT"]["likely"] == "Money received" and rows["R90A"]["likely"] == "Paid 9 times in 10"
    assert rows["R90A"]["likely_ph"] == "Paid 9 times in 10"            # the phone's card shows it too
    for n, want in LABELS.items():
        if n in rows:
            assert rows[n]["boxes"] == want and rows[n]["flags"], (n, rows[n])
    subs = {NAMES.get(s["for"]): s for s in w["subrows"]}
    assert set(subs) == {n for n in LABELS if n in rows}, subs
    assert subs["F_77600_UHC"]["boxes"] == ["77600 RADIATION"] and "UnitedHealthcare does not pay 77600" in subs["F_77600_UHC"]["words"]
    assert subs["F_77600_UHC"]["button"] == "Let go" and subs["F_BILL"]["button"] == "Billed the patient"


def test_the_flags_filter_shows_each_count_and_is_carried_on_every_call(drawn):
    out, ans = drawn
    w = out["worklist"]
    counts = ans["/api/desk"]["flags"]
    opts = {o["value"]: o["text"] for o in w["options"]}
    dollars = lambda c: "${:,}".format(round(c / 100))  # noqa: E731
    assert opts[""] == "Flags shown" and opts["out"] == f"Hide flagged · {counts['only']['n']} · {dollars(counts['only']['cents'])}"
    assert opts["only"] == f"Only flagged · {counts['only']['n']} · {dollars(counts['only']['cents'])}"
    assert opts["skin_sub"] == f"Only SKIN SUB · {counts['skin_sub']['n']} · {dollars(counts['skin_sub']['cents'])}"
    assert opts["bill_patient"].startswith("Only BILL THE PATIENT · ")
    h = out["worklist_out"]
    assert "flag=out" in h["list_call"] and "flag=out" in h["desk_call"] and "flag=out" in (h["export_call"] or ""), h
    # Appeal everything appealable counts and sends what the list shows: the flagged items left out with it
    assert "flag=out" in (h["appeal_call"] or "") and w["appeal_call"] and "flag=" not in w["appeal_call"], (h["appeal_call"], w["appeal_call"])
    assert not [r for r in h["rows"] if r["boxes"]] and not h["subrows"]
    assert any(c.startswith("Flagged hidden: ") for c in h["chips"]), h["chips"]
    s = out["worklist_skin"]
    assert "flag=skin_sub" in s["list_call"] and {tuple(r["boxes"]) for r in s["rows"] if r["boxes"]} == {("SKIN SUB",)}
    assert any(c.startswith("Only SKIN SUB") for c in s["chips"]), s["chips"]
    # a list Today's plan opened puts its flagged items last, in its own order, and says so
    last = out["worklist_last"]
    assert "flags_last=1" in last["list_call"] and "sort=deadline" in last["list_call"] and "flag=" not in last["list_call"], last["list_call"]
    assert any(c.startswith("Flagged items last") for c in last["chips"]), last["chips"]


def test_one_press_from_the_worklist_sends_the_flags_own_reason(drawn):
    out, ans = drawn
    (sent,) = out["worklist"]["press"]
    first = out["worklist"]["subrows"][0]["for"]
    a = next(i for i in ans["/api/findings|owner_last=1"]["items"] if i["finding_id"] == first)["flag_action"]
    assert sent["body"] == {"status": a["status"], "notes": a["note"], "seen_status": "open"}


def test_the_panel_head_carries_the_red_boxes_and_the_press(drawn):
    out, ans = drawn
    p = out["panel"]
    assert p["boxes"] == ["77600 RADIATION"] and "UnitedHealthcare does not pay 77600" in p["words"] and p["button"] == "Let go"
    # the press in the panel: the flag's own status and reason, the toast with Undo, and the walk goes on to the next item
    f = ans["/api/findings/panel"]["finding"]
    (sent,) = p["press"]["posts"]
    assert sent == {"path": f"/api/findings/{f['finding_id']}/status", "body": {"status": "dismissed", "notes": "Not pursued: UHC does not pay 77600",
                                                                                "seen_status": "open"}}
    assert p["press"]["toasts"][-1]["undo"] and p["press"]["toasts"][-1]["text"].startswith("Let go: ")
    assert {"open": "next-item"} in p["press"]["went"], p["press"]["went"]


# ------------------------------------------------------------------------------------------------------ in a browser
@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_in_a_browser_the_red_boxes_are_whole_at_a_desk_and_on_a_phone_and_the_press_and_the_control_work(world, tmp_path):
    """Today and the Worklist in Chromium (tests/flags_browser.js), on a server over a copy of the invented world."""
    import socket
    import sys
    import time
    import urllib.request
    if subprocess.run(["node", "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("needs Playwright for node")
    srv_dir = tmp_path / "srv"
    srv_dir.mkdir()
    db = str(srv_dir / "store.sqlite")
    shutil.copy(world, db)
    shutil.copy(os.path.join(os.path.dirname(world), "ema_ledger.sqlite"), str(srv_dir / "ema_ledger.sqlite"))
    c = sqlite3.connect(db)
    try:
        # the world's dates, moved to the browser's own day: its windows stay open (the plan counts from today)
        import datetime as dt
        shift = (dt.date.today() - dt.date(2026, 5, 3)).days
        for col in ("appeal_deadline", "follow_up_on"):
            c.execute(f"UPDATE findings SET {col}=date({col}, '{shift:+d} days') WHERE {col} IS NOT NULL")
        c.commit()
    finally:
        c.close()
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "ANTHROPIC_", "MODMED_", "SMTP_", "VERCEL"))
           and k not in ("REMITWATCH_STATE_DIR", "REMITWATCH_SHOW_PHI", "REMITWATCH_SYNC_INTERVAL_MINUTES", "REPORT_TO", "ALERT_WEBHOOK_URL")}
    env.update(REMITWATCH_MODE="server", REMITWATCH_DB=db, REMITWATCH_PASSWORD="pw-invented-7", REMITWATCH_USER="staff",
               REMITWATCH_TMP=str(tmp_path / "scratch"), PYTHONDONTWRITEBYTECODE="1")
    srv = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "remitwatch.api:app", "--host", "127.0.0.1", "--port", str(port),
                            "--log-level", "warning"], cwd=os.path.dirname(HERE), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        ids = {"skin": fid("F_SKIN"), "uhc": fid("F_77600_UHC"), "bill": fid("F_BILL"), "first": fid("CERT")}
        args = ["node", os.path.join(HERE, "flags_browser.js"), str(port), "staff", "pw-invented-7", json.dumps(ids)]
        if os.environ.get("RW_SHOTS"):                  # a folder for a person's own look at the pages: never committed
            args.append(os.environ["RW_SHOTS"])
        run = subprocess.run(args, capture_output=True, text=True, timeout=600)
        out = json.loads((run.stdout.strip().splitlines() or ["{}"])[-1])
    finally:
        srv.terminate()
        srv.wait(timeout=10)
    assert run.returncode == 0 and out.get("fails") == [], (out, run.stderr[-2000:])
    assert set(out["checks"]) == {"today_boxes", "today_phone", "hide", "hide_kept", "press", "undo", "worklist_boxes", "worklist_phone",
                                  "worklist_chance_whole", "worklist_docked", "panel"}, out["checks"]
