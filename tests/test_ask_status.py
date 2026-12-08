"""Ask's tools for Today, the Data tab and the Alerts page (remitwatch/ask_status.py): each tool's figures are the page
route's own figures on the same store, on a server's store and on Vercel's dashboard copy; nothing patient-level reaches
the model (no name, record number, member id, claim id, check or trace number, EMA claim link or example item), and a day
goes out as days from today, the tools' one form for a date; the pages are everyone's, as their routes are; a bad input is
told to the model in words; the tools use the pages' own words.

Invented data only: the world of tests/test_ema_pages.py (tests/ema_fixtures.py), with invented items in every step of
Today's plan, the owner's lines, alerts of each kind, the weekly self-audit, safe mode and a failing check added."""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import shutil
import sqlite3

import pytest

from tests import ema_fixtures as F
from tests.conftest import _own_scratch_folder  # noqa: F401
from tests.test_chat import FakeClient, text, tool_results, tool_use
from tests.test_ema_pages import _site, world  # noqa: F401

STATIC = pathlib.Path(__file__).resolve().parent.parent / "remitwatch" / "static"
H = {"X-Requested-With": "remitwatch"}
CTX = {"files": []}
ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
FID = re.compile(r"\b[0-9a-f]{24}\b")
OWNER_PW = "owner-invented-password-for-tests-42"


def D(cents) -> float:
    return round((cents or 0) / 100, 2)


def _day(off: int) -> str:
    from remitwatch import runtime
    return runtime.practice_today(off)


def _fid(i: int) -> str:
    return f"ab{i:022x}"


# the invented items' days of service and payment: they go out as days from today, never as written
SVC_OFF, PAID_OFF = -60, -47
# an id, a trace number and a patient's name the store holds (the world's own 835 patient), put where they must not go
PLANTED = ("ZZ00T0999C001", "TRACE000000777", "TESTPATIENT")


def _invent(path: str) -> None:
    """Invented additions to a copy of the world: one item for each step of Today's plan and each state, the owner's work,
    the skin substitute policy, a person's change this week, alerts of each kind (with example ids and a planted name in
    places the whitelist must drop or mask), the weekly self-audit, the blind spot as the run stores it, safe mode, a
    failing check with its example items and its history, the money checks and money given up."""
    from remitwatch import alerts, selfcheck
    from remitwatch.states import SKIN_RULE
    c = sqlite3.connect(path)
    have = {r[1] for r in c.execute("PRAGMA table_info(findings)")}
    now = dt.datetime.now(dt.timezone.utc)
    stamp = now.isoformat(timespec="seconds")
    n = [0]

    def add(signal, category, **kw):
        n[0] += 1
        row = dict(finding_id=_fid(n[0]), signal=signal, category=category, severity="medium", actionable="appeal",
                   title="An invented item", payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", procedure_code="99214",
                   shortfall_cents=10000, status="open", work_state="work_now", appeal_deadline=_day(20), legal_deadline=_day(60),
                   service_date=_day(SVC_OFF), payment_date=_day(PAID_OFF), year=_day(SVC_OFF)[:4], month=_day(SVC_OFF)[:7], stale=0,
                   first_seen=stamp, last_seen=stamp, service_family="other", patient_control_number=F.claim_id(200 + n[0]),
                   deadline_basis="The payer's appeal window")
        row.update(kw)
        row = {k: v for k, v in row.items() if k in have}
        c.execute(f"INSERT INTO findings ({','.join(row)}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        return row["finding_id"]
    due7 = add("DENIED_MEDICAL_NECESSITY", "denial", appeal_deadline=_day(3), legal_deadline=_day(40), shortfall_cents=22365)
    add("EM_BUNDLED_MOD25", "bundling", status="in_progress", payer_group="Testcare Health", payer_name="TESTCARE HEALTH")
    add("DENIED_AUTH", "denial", appeal_deadline=_day(60), shortfall_cents=15000, written_off_cents=15000, written_off_on=_day(-10))
    add("NO_ANSWER", "denial", appeal_deadline=_day(45), shortfall_cents=30000)
    add("REJECTED_PRE_PAYER", "denial", actionable="correct_and_resubmit", appeal_deadline=_day(25), shortfall_cents=5000)
    sent = (now - dt.timedelta(days=40)).isoformat(timespec="seconds")
    sent_id = add("DENIED_CODING", "denial", status="appealed", work_state="waiting", appealed_at=sent, status_changed_at=sent,
                  follow_up_on=_day(-2), appeal_deadline=_day(90), shortfall_cents=8000)
    add("DENIED_NONCOVERED", "denial", actionable="review", appeal_deadline=None, legal_deadline=None, payment_date=_day(-30), shortfall_cents=4000)
    add("CODE_CHANGED", "downcoding", actionable="review", appeal_deadline=None, legal_deadline=None, payment_date=_day(-200), shortfall_cents=3000)
    add("CONTRACT_RATE_GAP", "underpayment", actionable="review", appeal_deadline=None, legal_deadline=None, shortfall_cents=50000,
        payer_group="Testcare Health")
    add("DENIED_MEDICAL_NECESSITY", "denial", procedure_code="Q4186", work_state="accepted", state_rule=SKIN_RULE,
        service_family="skin_substitute", appeal_deadline=_day(30), shortfall_cents=70000)
    add("DENIED_MEDICAL_NECESSITY", "denial", procedure_code="77427", service_family="radiation", appeal_deadline=_day(10), shortfall_cents=12345)
    add("DENIED_FREQUENCY", "denial", work_state="expired", appeal_deadline=_day(-5), legal_deadline=_day(-5), shortfall_cents=2500)
    add("DENIED_OTHER", "denial", work_state="accepted", shortfall_cents=1500)
    add("DENIED_PROVIDER", "denial", work_state="cant_check", shortfall_cents=1000)
    c.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor) VALUES (?,?,?,?,?,?,?)",
              (sent_id, stamp, "manual", "open", "appealed", 8000, F.STAFF[0]))

    # alerts of each kind, as alerts.py writes them; ids, examples and a name planted where the whitelist must drop or mask them
    c.executescript(alerts.ALERTS_DDL)
    ago = lambda d: (now - dt.timedelta(days=d)).isoformat(timespec="seconds")     # noqa: E731
    paid = _day(PAID_OFF)
    rows = [
        ("RATE_CUT", "medium", "Anthem / BCBS cut its usual allowed amount on 1 code by 14% from about Mar 28, 2026 (99214 $127.80 to $110.00), "
                               "roughly $2,600 a year at current volume",
         {"codes": [{"code": "99214", "tier": "md", "pos_class": "office", "old_cents": 12780, "new_cents": 11000, "pct": -0.1393,
                     "since": paid, "recent_lines": 30, "baseline_lines": 120, "annual_cents": 260000}],
          "since": paid, "annual_cents": 260000, "claim": PLANTED[0],
          "note": "No contract change explains this unless the payer sent notice; ask for the fee schedule in effect."},
         "Anthem / BCBS", "rate", None, None, None, 30, 260000, "new", 3),
        ("PROVIDER_TARGETED", "high", f"Testcare Health is downcoding {F.CLINICIANS[0]} far more than the rest of the practice: 6 of 20 level 4 "
                                      "and 5 visits (30%) in 90 days against 2.5% for everyone else",
         {"npi": "1888888882", "provider": F.CLINICIANS[0], "count": 6, "visits": 20, "others_count": 2, "others_visits": 80,
          "dollars": 45000, "p_value": 0.001, "window": [_day(-90), _day(0)]},
         "Testcare Health", "downcoding", "1888888882", 0.3, 0.025, 6, 45000, "new", 5),
        ("RAMP", "medium", "Anthem / BCBS is ramping up visit downcoding: 5 of 40 lines (12.5%) in the last 28 days against 1.5% over the "
                           "prior six months, worth $500",
         {"recent_count": 5, "recent_lines": 40, "baseline_count": 3, "baseline_lines": 200, "recent_dollars": 50000,
          "signals": {"DOWNCODE_SVC06": 5}, "recent_window": [_day(-28), _day(0)], "baseline_window": [_day(-210), _day(-28)],
          "recent_rate": 0.125, "baseline_rate": 0.015, "p_value": 0.0001,
          "breakdown": [{"code": "99214", "reason": "150", "n": 5, "cents": 50000, "claim": PLANTED[0]}]},
         "Anthem / BCBS", "downcoding", None, 0.125, 0.015, 5, 50000, "acknowledged", 9),
        ("CHECK_FAILED", "high", "Self-check: the check 'Every automatic closure carries its proof' failed for 2 items ($90). "
                                 f"Look at {PLANTED[2]} and {PLANTED[0]}.",
         {"check": "closure_proof", "examples": [due7, PLANTED[0]], "info": {"error": PLANTED[2]}},
         None, "selfcheck", None, None, None, 2, 9000, "new", 1),
        ("STALE_FEED", "high", f"No new remittances: the remittances on file reach Apr 1, 2026 for most payers (250 days ago) and the last "
                               f"new file arrived {paid}. Check the TriZetto download and the Dropbox upload.",
         {"newest_payment": paid, "days_behind": 250, "last_file_ingested": paid, "days_since_ingest": 47, "gap": None},
         None, "feed", None, 250, 10, None, None, "new", 2),
        ("NEW_REASON_CODE", "medium", f"Testcare Health started using reason code B11 (the claim is not covered by this payer): 6 lines, "
                                      f"$1,200 since {paid}",
         {"reason_code": "B11", "text": "The claim/service has been transferred to the proper payer.", "lines": 6, "cents": 120000,
          "first_seen": paid},
         "Testcare Health", "reason_code", "B11", None, None, 6, 120000, "new", 4),
        ("DEADLINE", "medium", f"2 open findings worth $300 reach their filing deadline by {_day(30)}: Anthem / BCBS $300",
         {"count": 2, "cents": 30000, "horizon": _day(30), "by_payer": [{"payer_group": "Anthem / BCBS", "n": 2, "cents": 30000,
                                                                          "first": _day(3)}], "owner_work": {"n": 0, "cents": 0}},
         None, "deadline", None, None, None, 2, 30000, "new", 0),
        ("SWING", "high", "220 more open items, far more than an analysis normally does",
         {"action": "Check the new items before working them.", "lines": [f"Open items: 10 at the analysis before ({ago(8)}), 230 after."]},
         None, "swing", "run-x", None, None, 220, None, "cleared", 8),
    ]
    for kind, sev, title, detail, payer, fam, scope, metric, base, k, cents, status, days in rows:
        c.execute("""INSERT INTO alerts (alert_id, kind, severity, title, detail, payer_group, family, scope, metric, baseline, n_recent,
                     cents_recent, window_start, window_end, first_seen, last_seen, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (f"al{kind.lower()}"[:20], kind, sev, title, json.dumps(detail), payer, fam, scope, metric, base, k, cents,
                   _day(-28), _day(0), ago(days), stamp, status))
    c.commit()

    # the self-check's figures the run stores (meta): the weekly self-audit, money given up, the blind spot, safe mode, a failing
    # critical check with its example items and its history, and the money checks
    selfcheck.self_audit(c, force=True)
    selfcheck.given_up(c)
    selfcheck.blindness(c)
    last = selfcheck.meta_get(c, selfcheck.K_LAST, {}) or {}
    for ch in last.get("checks") or []:
        if ch.get("id") == "closure_proof":
            ch.update(status="fail", n=2, cents=9000, examples=[due7, PLANTED[0]], text=f"{ch['title']}: no. 2 items ($90)")
    selfcheck.meta_set(c, selfcheck.K_LAST, last)
    selfcheck.meta_set(c, selfcheck.K_HISTORY, [{"checks": {"closure_proof": "ok", "state_valid": "ok"}},
                                                {"checks": {"closure_proof": "fail", "state_valid": "ok"}}])
    selfcheck.meta_set(c, selfcheck.K_SAFE, {"on": True, "at": stamp, "run_id": "c1", "since": stamp, "runs_held": 1,
                                             "text": f"Safe mode since {_day(0)}: the newest run is held.",
                                             "new_line": "It found 220 new items worth $4,500, kept apart.",
                                             "checks": [{"id": "closure_proof", "title": "Every automatic closure carries its proof",
                                                         "n": 2, "cents": 9000}]})
    selfcheck.meta_set(c, selfcheck.K_MONEY, {"at": stamp, "ledger_seq": 3, "gaps": {"posted_drop_cents": 0, "cells_off_cents": 4321,
                                                                                    "unlinked_since_cents": 0, "ar_above_cents": 0,
                                                                                    "postings_above_cents": 0, "left_ar_cents": 0,
                                                                                    "not_in_postings_cents": 0, "total_cents": 4321}})
    # two versions of one remittance that differ: the Data tab's checklist names its trace number and payment date
    from remitwatch.store import DIFFER_META
    selfcheck.meta_set(c, DIFFER_META, [{"payer": "BLUE CROSS TEST", "trace": PLANTED[1], "payment_date": paid,
                                         "payments_cents": [10000, 12000], "claims_on_both": 2, "cents_counted_twice": 5000}])
    c.commit()
    c.close()


@pytest.fixture(scope="module")
def rich(world, tmp_path_factory):  # noqa: F811
    d = tmp_path_factory.mktemp("askstatus")
    path = str(d / "store.sqlite")
    shutil.copy(world, path)
    shutil.copy(os.path.join(os.path.dirname(world), "ema_ledger.sqlite"), str(d / "ema_ledger.sqlite"))
    _invent(path)
    return path


def _registered(site, monkeypatch):
    from remitwatch import api_chat
    from remitwatch import ask_status as mod
    mine = {t["name"] for t in mod.TOOLS}           # Ask registers the module; its own tools, by name, whatever a test changed
    monkeypatch.setattr(api_chat, "TOOLS", [t for t in api_chat.TOOLS if t["name"] not in mine] + mod.TOOLS)
    monkeypatch.setattr(api_chat, "RUN", dict(api_chat.RUN, **mod.RUN))
    # the names the masker learned belong to this store, not to an earlier test's
    monkeypatch.setattr(api_chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    site.chat, site.monkeypatch = api_chat, monkeypatch
    return site


def _one_day(world_path, tmp_path, monkeypatch, mode):
    """The world's site (tests/test_ema_pages.py _site) on one day: the practice's own today, which Today's plan
    (insights) and every count both read, not the world's fixed day _site gives the lists alone."""
    import remitwatch.api as api
    real = api._day
    site = _site(world_path, tmp_path, monkeypatch, mode)
    monkeypatch.setattr(api, "_day", real)
    return site


@pytest.fixture(params=["server", "serverless"])
def site(request, rich, tmp_path, monkeypatch):
    return _registered(_one_day(rich, tmp_path, monkeypatch, request.param), monkeypatch)


@pytest.fixture(params=["server", "serverless"])
def plain(request, world, tmp_path, monkeypatch):  # noqa: F811
    return _registered(_one_day(world, tmp_path, monkeypatch, request.param), monkeypatch)


def call(site, name, args=None):
    out, err = site.chat.run_tool(name, args or {}, dict(CTX))
    assert not err, out
    return out


def get(site, path):
    r = site.c.get(path)
    assert r.status_code == 200, (path, r.status_code, r.text[:300])
    return r.json()


def nd(x) -> dict:
    return {"items": x["n"], "dollars": D(x["cents"])}


# ------------------------------------------------------------------------------------------------------------ Today
def test_today_gives_todays_own_figures_on_both_hosts(site):
    b, td = get(site, "/api/brief"), get(site, "/api/ema/today")
    got = call(site, "today")
    assert got["ready"] is True and set(got) == {"ready", "counts", "plan", "batches", "week", "owner", "blind_spot"}
    st, cn = td["states"], got["counts"]
    # the strip: Work now, its new part and its follow-ups due, what closes in 7 days (To do and Started), by service
    wn, todo, fu = cn["work_now"], st["todo"], st["followup_due"]
    assert {k: wn[k] for k in ("items", "dollars")} == nd(todo) and todo["n"] > 0
    assert wn["follow_ups_due"]["items"] == fu["n"] > 0 and wn["follow_ups_due"]["dollars"] == D(fu["cents"])
    assert wn["new"] == {"items": max(0, todo["n"] - fu["n"]), "dollars": D(max(0, todo["cents"] - fu["cents"]))}
    assert {k: wn["closes_within_7_days"][k] for k in ("items", "dollars")} == nd(todo["due7"]) and todo["due7"]["n"] > 0
    assert [(p["service"], p["words"], p["items"], p["dollars"]) for p in wn["by_service"]] == \
        [(p["family"], p["label"], p["n"], D(p["cents"])) for p in todo["parts"]]
    assert {p["service"] for p in wn["by_service"]} >= {"other", "radiation"}
    assert cn["waiting"] == nd(st["waiting"])
    for k in ("done", "accepted", "expired", "cant_check"):
        assert cn["not_on_todays_list"][k] == dict(nd(st[k]), words=st[k]["label"]) and st[k]["n"] > 0, k
    assert cn["payments_to_post_in_ema"] == {"payments": td["other"]["post"]["n"], "dollars": D(td["other"]["post"]["cents"])}
    assert cn["credits_to_refund"] == {"credits": td["other"]["refund"]["n"], "dollars": D(td["other"]["refund"]["cents"])}
    assert {k: cn["nobody_has_worked"][k] for k in ("items", "dollars")} == nd(td["unworked"])
    assert {k: cn["auto_write_offs_still_appealable"][k] for k in ("items", "dollars")} == nd(td["auto_written_off"])
    rj = b["no_answer"]["rejected"]
    assert (cn["never_reached_the_payer"]["claims"], cn["never_reached_the_payer"]["dollars"]) == (rj["n"], D(rj["cents"])) and rj["n"] > 0
    # the red number on each tab, named as the tabs are
    assert {k: v for k, v in cn["red_counts"].items()} == \
        {{"denial": "Denials", "bundling": "Bundling & modifiers", "downcoding": "Downcoding",
          "underpayment": "Contracts & underpayment"}[k]: nd(v) for k, v in b["badges"].items()}
    assert cn["red_counts"]["Denials"]["items"] > 0


def test_todays_plan_is_the_pages_plan_step_by_step(site):
    from remitwatch import ask_status as mod
    b, td = get(site, "/api/brief"), get(site, "/api/ema/today")
    plan = call(site, "today", {"part": "plan"})
    assert set(plan) == {"ready", "plan", "blind_spot"}
    # step 1 never says all clear while a feed is behind: the plan knows what the page's blind spot says
    assert plan["plan"]["blind"] is td["blind"]["blind"] is True
    steps = {s["title"]: s for s in plan["plan"]["steps"]}
    assert [s["step"] for s in plan["plan"]["steps"]] == list(range(1, len(steps) + 1))
    w, kinds = b["work"]["total"], {t["key"]: t["label"] for t in b["work_types"]}
    s1 = steps[mod.STEP_WORDS["due7"]]
    assert (s1["items"], s1["dollars"]) == (w["due7_n"], D(w["due7_cents"])) and w["due7_n"] > 0
    assert sorted((k["kind"], k["items"], k["dollars"]) for k in s1["by_kind"]) == \
        sorted((kinds[t["key"]], t["due7_n"], D(t["due7_cents"])) for t in b["work"]["types"] if t["due7_n"])
    wo = b["written_off"]
    s = steps[mod.STEP_WORDS["written_off"]]
    assert (s["items"], s["dollars"], s["written_off_in_ema_dollars"]) == (wo["n"], D(wo["cents"]), D(wo["written_off_cents"])) and wo["n"]
    assert [(p["payer"], p["items"], p["dollars"]) for p in s["payers"]] == [(p["payer_group"], p["n"], D(p["cents"])) for p in wo["payers"]]
    assert s["first_written_off_days_ago"] == 10
    na = b["no_answer"]["chase"]
    s = steps[mod.STEP_WORDS["chase"]]
    assert (s["claims"], s["dollars"]) == (na["n"], D(na["cents"])) and na["n"]
    assert s["soonest_must_be_filed_in_days"] == (dt.date.fromisoformat(na["first_deadline"]) - dt.date.fromisoformat(_day(0))).days
    fu = b["follow_ups"]
    s = steps[mod.STEP_WORDS["follow_up"]]
    assert (s["items"], s["dollars"], s["sent_more_than_days_ago"]) == (fu["n"], D(fu["cents"]), fu["days"]) and fu["n"]
    top = b["batches"][0]
    s = steps[mod.STEP_WORDS["batch"]]
    assert (s["kind"], s["payer"], s["claims"], s["items"], s["dollars"], s["mostly_code"]) == \
        (kinds[top["kind"]], top["payer_group"], top["claims"], top["n"], D(top["cents"]), top["top_code"])
    dec = b["decide"]
    s = steps[mod.STEP_WORDS["decide"]]
    assert (s["items"], s["dollars"], s["paid_in_the_last_days"]) == (dec["n"], D(dec["cents"]), dec["days"]) and dec["n"]
    assert s["older_with_no_filing_date"] == {"items": b["work"]["undated_n"] - dec["n"],
                                              "dollars": D(b["work"]["undated_cents"] - dec["cents"])}
    assert s["older_with_no_filing_date"]["items"] > 0
    g = dec["groups"][0]
    assert s["biggest"] == {"type": b["labels"][g["signal"]]["label"], "payer": g["payer_group"], "items": g["n"], "dollars": D(g["cents"])}


def test_todays_batches_week_and_owners_lines_are_the_pages(site):
    b, td = get(site, "/api/brief"), get(site, "/api/ema/today")
    got = call(site, "today", {"part": "batches"})["batches"]
    kinds = {t["key"]: t["label"] for t in b["work_types"]}
    rows = got["batches"]
    assert rows and got["count"] == len(b["batches"]) and got["shown"] == len(rows) and got["left_out"] == len(b["batches"]) - len(rows)
    assert got["inside_a_filing_window_dollars"] == D(b["work"]["total"]["cents"])
    assert [(r["kind"], r["payer"], r["items"], r["claims"], r["dollars"], r["closing_within_14_days"], r["started"], r["sent"])
            for r in rows] == [(kinds[x["kind"]], x["payer_group"], x["n"], x["claims"], D(x["cents"]), x["due14_n"], x["started_n"], x["sent_n"])
                               for x in b["batches"][:len(rows)]]
    week = call(site, "today", {"part": "week"})["week"]
    done, sw = b["done"], b["score_week"]
    assert week["sent_or_paid_this_week"] == {"items": done["week_n"], "dollars": D(done["week_cents"])} and done["week_n"] > 0
    assert week["changed_today"] == done["today_n"] and week["week_started_days_ago"] == \
        (dt.date.fromisoformat(_day(0)) - dt.date.fromisoformat(done["week_start"])).days
    assert week["came_back_after_flagging_this_week_dollars"] == D(sw["after_flag_cents"])
    assert week["lost_to_deadlines_this_week_dollars"] == D(sw["lost_cents"])
    own = call(site, "today", {"part": "owner"})["owner"]
    ow = b["owner_work"]
    assert own["owner_line"]["words"] == ow["label"] == "Contract questions for the owner"
    assert (own["owner_line"]["items"], own["owner_line"]["dollars"]) == (ow["n"], D(ow["cents"])) and ow["n"] > 0
    sk = b["skin_policy"]
    got_sk = own["skin_substitutes_not_pursued"]
    assert (got_sk["items"], got_sk["dollars"], got_sk["policy_on"]) == (sk["n"], D(sk["cents"]), sk["on"]) and sk["n"] > 0
    assert got_sk["still_inside_a_window"] == {"items": sk["recoverable_n"], "dollars": D(sk["recoverable_cents"])}
    dc = td["decide"]
    assert own["write_off_patterns_waiting_for_the_owner"]["patterns"] == dc["patterns"]
    assert own["write_off_patterns_waiting_for_the_owner"]["dollars"] == D(dc["cents"])


def test_a_store_not_analysed_yet_says_so(tmp_path, monkeypatch):
    """Before the first analysis every tool answers, as the pages do: Today says nothing is analysed yet, the Data tab's
    parts say what has not run, and there is no alert."""
    import remitwatch.api as api
    from remitwatch import ask_status as mod
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setattr(api, "DB_PATH", str(tmp_path / "empty.sqlite"))
    sqlite3.connect(str(tmp_path / "empty.sqlite")).close()
    out = mod.tool_today({}, dict(CTX))
    assert out["ready"] is False and "Nothing is analysed yet" in out["message"]
    got = mod.tool_alerts({}, dict(CTX))
    assert got["alerts"] == [] and got["counts"] == {"new": 0, "acknowledged": 0, "cleared": 0}
    assert mod.tool_health({"part": "data_health"}, dict(CTX))["data_health"] == {"not_ok": 0, "ok": 0, "items": []}
    every = mod.tool_health({}, dict(CTX))
    assert every["feeds"]["blind_spot"] == {"blind": False, "feeds": []} and every["audit"]["ran"] is False
    assert every["checks"]["checks"] == [] and every["run"]["safe_mode"] == {"on": False, "says": None}


# ------------------------------------------------------------------------------------------------------- the Data tab
def test_the_feeds_and_the_blind_spot_are_the_data_tabs_own(site):
    td, ex = get(site, "/api/ema/today"), get(site, "/api/ema/exports")
    blind = get(site, "/api/ema/blind")
    got = call(site, "health", {"part": "feeds"})["feeds"]
    bs = got["blind_spot"]
    # the run's own figure (selfcheck.blindness, stored): the dollars, each part, the banner's lines with days for dates
    assert blind["source"] == "selfcheck" and bs["blind"] is True
    assert bs["dollars_the_site_cannot_check"] == D(blind["cents"]) == D(td["blind"]["cents"])
    # drawn as its total and its lines (its EMA parts count the same items once in the total): no parts to add up wrongly
    assert "parts" not in bs and len(blind["sources"]) > 1
    assert len(bs["lines"]) == len(blind["lines"]) and all("days" in x or "today" in x for x in bs["lines"])
    assert [(f["feed"], f["days_old"], f["stale"]) for f in bs["feeds"]] == [(f["feed"], f["days"], f["stale"]) for f in blind["feeds"]]
    fr = td["fresh"]
    assert got["ema_reports"]["ar_report"]["days_old"] == fr["ar_days"] and got["ema_reports"]["production_report"]["days_old"] == fr["production_days"]
    assert [(e["title"], e["days_old"], e["overdue"]) for e in got["ema_exports"]] == \
        [(e["title"], e["age_days"], e["overdue"]) for e in ex["exports"]]
    rm = td["remits_missing"]
    assert got["payments_with_no_remittance_last_month"]["month"] == rm["month"]
    assert got["payments_with_no_remittance_last_month"]["dollars"] == D(rm["cents"])
    assert got["ema_reports_held_for_a_decision"] == td["reports_held"]
    feed = next(h for h in get(site, "/api/brief")["health"] if h["key"] == "feed")
    assert got["remittances"]["days_behind"] == feed["days"] and got["remittances"]["current"] is feed["ok"]


def test_the_blind_spot_worked_out_on_the_page_has_its_parts(plain):
    """With no figure stored by the run, the blind spot is worked out where it is read (api_ema.blind_spot): its parts carry
    their words and what they rest on."""
    blind = get(plain, "/api/ema/blind")
    bs = call(plain, "health", {"part": "feeds"})["feeds"]["blind_spot"]
    assert blind["source"] == "run" and blind["blind"] is True and bs["blind"] is True
    assert bs["dollars_the_site_cannot_check"] == D(blind["cents"])
    assert bs["parts"] == [{"feed": p["feed"], "dollars": D(p["cents"]), "words": p["words"], "basis": p["basis"]} for p in blind["parts"]]
    assert all(not ISO_DAY.search(x) and not re.search(r"[A-Z][a-z]{2} \d{1,2}, \d{4}", x) for x in bs["lines"])


def test_the_run_safe_mode_and_the_checks_are_running_on_its_owns(site):
    panel, sync, meta = get(site, "/api/ops/selfcheck"), get(site, "/api/sync/status"), get(site, "/api/meta")
    run = call(site, "health", {"part": "run"})["run"]
    assert run["host"] == site.mode and run["running"] is sync["running"]
    assert run["safe_mode"]["on"] is True and panel["safe_mode"]["on"] is True and "Safe mode since today" in run["safe_mode"]["says"]
    assert meta["banner"]["level"] == "safe_mode" and run["banner"].startswith("Safe mode: the worklist is the one from before")
    assert len(run["lines"]) == len(panel["lines"]) and run["lines"]
    if site.mode == "server":
        assert run["newest_payment_days_ago"] == sync["days_behind"]
    else:
        panels = get(site, "/api/ops/panels")
        assert panels["analysis"]["press_only"] is True and run["analysis_on_this_site"]["says"] == panels["analysis"]["text"]
        lists = panels["analysis"]["lists"]
        assert run["analysis_on_this_site"]["on_its_lists"] == {"open_items": lists["n"], "dollars": D(lists["cents"])}
    checks = call(site, "health", {"part": "checks"})["checks"]
    want = panel["checks"]
    assert [c["title"] for c in checks["checks"]] == [c["title"] for c in want]
    words = {"ok": "Passed", "fail": "Failing", "error": "Could not run", "skip": "Not checked", "warn": "Warning"}
    for g, w in zip(checks["checks"], want):
        assert (g["status"], g["items"], g["dollars"]) == (words.get(w["status"], w["status"]), w["n"], D(w["cents"]))
        assert g["last_runs_newest_first"] == [words.get(h, "No result" if h == "-" else h) for h in reversed(w["history"])]
    assert (checks["passed"], checks["failing"]) == (sum(c["status"] == "ok" for c in want), sum(c["status"] == "fail" for c in want))
    proof = next(c for c in checks["checks"] if c["title"] == "Every automatic closure carries its proof")
    assert proof["status"] == "Failing" and proof["items"] == 2 and proof["dollars"] == 90.0 and "what_to_check" in proof
    assert proof["last_runs_newest_first"][:2] == ["Failing", "Passed"]


def test_the_weekly_self_audit_and_the_money_are_running_on_its_owns(site):
    panel = get(site, "/api/ops/selfcheck")
    la = panel["audit"]["latest"]
    au = call(site, "health", {"part": "audit"})["audit"]
    assert au["ran"] is True and au["days_ago"] == 0
    assert au["coverage"]["share"] == la["coverage"]["share"] and au["precision"]["share"] == la["precision"]["share"]
    assert au["precision"]["work_now_items"] == la["precision"]["work_now"]
    gap = au["lines_with_money_and_no_item"]
    assert (gap["lines"], gap["dollars"]) == (la["gaps_n"], D(la["gaps_cents"]))
    assert [(x["category"], x["lines"], x["dollars"]) for x in gap["by_category"]] == \
        [(x["category"], x["n"], D(x["cents"])) for x in la["gaps_by_category"]]
    assert [(x["payer"], x["lines"], x["dollars"]) for x in gap["by_payer"]] == \
        [(x["payer_group"], x["n"], D(x["cents"])) for x in la["gaps_by_payer"]]
    assert (au["work_now_items_that_look_settled"]["items"], au["work_now_items_that_look_settled"]["dollars"]) == \
        (la["wasted_n"], D(la["wasted_cents"]))
    weeks = panel["audit"]["weeks"]
    assert [w["lines_with_no_item"] for w in au["weeks_newest_first"]] == [w["gaps_n"] for w in reversed(weeks)][:13]
    money = call(site, "health", {"part": "money"})["money"]
    assert money["money_the_checks_could_not_tie_dollars"] == D(panel["money"]["gaps"]["total_cents"]) == 43.21
    gu = panel["given_up"]
    assert money["written_off_with_no_decision"]["dollars"] == D(gu["cents"])
    assert money["written_off_with_no_decision"]["still_appealable_dollars"] == D(gu["recoverable_cents"])
    # the default: the headlines of each part, with only the checks and the checklist entries that are not well
    every = call(site, "health")
    assert set(every) == {"part", "feeds", "run", "checks", "audit", "money", "data_health"}
    assert [c["title"] for c in every["checks"]["checks"]] == [c["title"] for c in panel["checks"] if c["status"] != "ok"]
    assert every["audit"]["coverage"] == au["coverage"] and "weeks_newest_first" not in every["audit"]


def test_the_data_health_checklist_is_the_data_tabs(site):
    health = get(site, "/api/brief")["health"]
    got = call(site, "health", {"part": "data_health"})["data_health"]
    assert [(h["key"], h["ok"]) for h in got["items"]] == [(h["key"], h["ok"]) for h in health]
    assert got["not_ok"] == sum(1 for h in health if not h["ok"]) > 0
    for g, h in zip(got["items"], health):
        assert g["title"] and not ISO_DAY.search(g["title"])
        for k in ("n", "days", "share"):
            if isinstance(h.get(k), (int, float)) and not isinstance(h.get(k), bool):
                assert g[k] == h[k], (h["key"], k)
        if isinstance(h.get("cents"), int):
            assert g["dollars"] == D(h["cents"]), h["key"]


# ------------------------------------------------------------------------------------------------------------ Alerts
@pytest.mark.parametrize("status", ["active", "new", "cleared", "all"])
def test_the_alerts_are_the_alerts_pages_own(site, status):
    from remitwatch import ask_status as mod
    from remitwatch.runtime import practice_date
    page = get(site, f"/api/alerts?status={status}")
    got = call(site, "alerts", {"status": status})
    assert got["counts"] == {s: page["counts"].get(s, 0) for s in ("new", "acknowledged", "cleared")}
    assert got["matching"] == len(page["items"]) and got["shown"] == len(got["alerts"])
    for g, a in zip(got["alerts"], page["items"]):
        assert (g["kind"], g["severity"], g["status"], g.get("payer")) == (a["kind"], a["severity"], a["status"], a["payer_group"])
        assert g["kind_words"] == mod.ALERT_KIND.get(a["kind"], a["kind"])
        assert g.get("count") == a["n_recent"] and g.get("dollars") == (D(a["cents_recent"]) if a["cents_recent"] is not None else None)
        assert g["first_seen_days_ago"] == (dt.date.fromisoformat(_day(0)) - dt.date.fromisoformat(practice_date(a["first_seen"]))).days
    by = {g["kind"]: g for g in got["alerts"]}
    if status in ("active", "all"):
        cut = by["RATE_CUT"]["detail"]
        assert cut["codes"][0]["old_dollars"] == 127.8 and cut["codes"][0]["new_dollars"] == 110.0 and cut["annual_dollars"] == 2600.0
        assert cut["codes"][0]["since_month"] == _day(PAID_OFF)[:7] and cut["since_month"] == _day(PAID_OFF)[:7]
        assert "claim" not in cut and cut["since_days_ago"] == -PAID_OFF
        pt = by["PROVIDER_TARGETED"]
        assert pt["detail"]["dollars"] == 450.0 and (pt["recent_rate"], pt["baseline_rate"]) == (0.3, 0.025)
        assert F.CLINICIANS[0] in pt["title"] and "npi" not in pt["detail"]
        ramp = by["RAMP"]
        assert ramp["detail"]["recent_dollars"] == 500.0 and ramp["detail"]["signals"] == {"DOWNCODE_SVC06": 5}
        assert ramp["detail"]["recent_window_days_ago"] == [28, 0] and ramp["detail"]["breakdown"] == \
            [{"code": "99214", "reason": "150", "n": 5, "dollars": 500.0}]
        assert by["CHECK_FAILED"]["detail"] == {"check": "closure_proof"}
        assert (by["STALE_FEED"]["days_behind"], by["STALE_FEED"]["limit_days"]) == (250, 10)
        assert by["NEW_REASON_CODE"]["detail"]["reason_code"] == "B11" and by["NEW_REASON_CODE"]["detail"]["dollars"] == 1200.0
        assert by["DEADLINE"]["detail"]["by_payer"] == [{"payer_group": "Anthem / BCBS", "n": 2, "dollars": 300.0}]
        assert by["DEADLINE"]["detail"]["horizon_in_days"] == 30 and "within 30 days" in by["DEADLINE"]["title"]
    if status in ("cleared", "all"):
        assert by["SWING"]["kind_words"] == "Big change in one run" and by["SWING"]["detail"]["lines"]


def test_the_alerts_narrow_by_kind_and_payer(site):
    page = get(site, "/api/alerts?status=all")
    got = call(site, "alerts", {"status": "all", "kind": "rate_cut"})
    assert [a["kind"] for a in got["alerts"]] == ["RATE_CUT"] and got["matching"] == 1
    got = call(site, "alerts", {"status": "all", "payer": "testcare health"})
    assert [a["kind"] for a in got["alerts"]] == [a["kind"] for a in page["items"] if a["payer_group"] == "Testcare Health"]
    assert got["alerts"]


# --------------------------------------------------------------------------------------------------------- privacy
def _secrets() -> list[str]:
    """Every patient-level value of the invented store: names, record numbers, member ids, claim ids, EMA claim numbers and
    links, check and trace numbers, notes and birth dates; and the days of one claim (service, payment, posting, filing) as
    written, which go out as days from today instead (the tools' one form for a date: with today's date in Ask's
    instructions that tells the date, which the pages show too)."""
    out = [p[0] for p in F.PATIENTS] + [p[2] for p in F.PATIENTS] + [p[0].split(",")[0].upper() for p in F.PATIENTS]
    out += ["TESTPATIENT", "BRAVO", "CHARLIE", "MEMBER000001", "777000111", "PAPER-1", F.TEST_HOST] + list(F.NOTES) + list(PLANTED)
    out += [F.claim_id(i) for i in (1, 2, 3, 4, 7, 99)] + [F.claim_id(200 + i) for i in range(1, 16)]
    out += [str(F.link_no(i)) for i in (1, 2, 4, 99)] + [F.check_no(i) for i in (1, 3)] + ["TRACE0"]
    out += F.SECRET_DATES + ["2026-03-02", "2026-03-20", "2026-03-28", "2026-04-01", "2026-03-31", "2026-04-20", "2026-04-10",
                             "2026-05-01", "2026-04-25", _day(SVC_OFF), _day(PAID_OFF), _day(-10), _day(3), _day(-30), _day(-200)]
    return out


def test_nothing_patient_level_reaches_the_model(site):
    calls = [tool_use("today", {}, "t1"), tool_use("health", {}, "t2"), tool_use("alerts", {"status": "all"}, "t3")]
    calls += [tool_use("today", {"part": p}, f"tp{p}") for p in ("counts", "plan", "batches", "week", "owner")]
    calls += [tool_use("health", {"part": p}, f"hp{p}") for p in ("feeds", "run", "checks", "audit", "money", "data_health")]
    fake = FakeClient([(calls, "tool_use"), ([text("Here is where things stand.")], "end_turn")])
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    site.monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": "How do things stand today?"}]}, headers=H)
    assert r.status_code == 200, r.text
    results = tool_results(fake.sent)
    assert len(results) == len(calls) and not any(err for err, _out in results), [o for e, o in results if e]
    shown = json.dumps([out for _err, out in results])
    seen = json.dumps(fake.sent)
    for secret in _secrets():          # as the store and EMA write them (a lowercase 'example' is a word in a rule's sentence)
        assert secret not in shown, secret
        assert secret not in seen, secret
    # no date as written in what the tools give (days from today, their one form for a date), no item id, no example list
    assert not ISO_DAY.search(shown), ISO_DAY.search(shown)
    assert not re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}, \d{4}", shown)
    assert not FID.search(shown) and '"examples"' not in shown and '"finding_id"' not in shown
    assert "_cents" not in shown                 # every amount in dollars


def test_the_pages_are_everyones_as_their_routes_are(site):
    """Today, the Data tab and the Alerts page open with the sign-in alone: no tool asks for the owner's password, and Ask
    answers the same whether the question comes with it or not."""
    site.monkeypatch.setattr(site.api, "OWNER_PASSWORD", OWNER_PW)
    site.monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    assert site.c.get("/api/brief").status_code == 200 and site.c.get("/api/alerts").status_code == 200
    calls = [("today", {"part": "counts"}), ("health", {"part": "checks"}), ("alerts", {})]
    answers = []
    for headers in ({}, {"X-Owner-Password": OWNER_PW}):
        fake = FakeClient([([tool_use(n, a, f"t{i}") for i, (n, a) in enumerate(calls)], "tool_use"), ([text("Here.")], "end_turn")])
        site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
        r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": "How do things stand?"}]}, headers=dict(H, **headers))
        assert r.status_code == 200, r.text
        got = tool_results(fake.sent)
        assert len(got) == len(calls) and not any(e for e, _ in got), got
        answers.append([out for _e, out in got])
    assert json.dumps(answers[0]) == json.dumps(answers[1])


# ------------------------------------------------------------------------------------------------------ bad inputs
@pytest.mark.parametrize("call_", [("today", {"part": "everything"}), ("today", {"part": 7}), ("health", {"part": "logs"}),
                                   ("alerts", {"status": "open"}), ("alerts", {"kind": "1; DROP TABLE alerts"}),
                                   ("alerts", {"payer": "x" * 200}), ("alerts", {"payer": "Anthem\n/ BCBS"})])
def test_a_bad_input_is_told_to_the_model(site, call_):
    fake = FakeClient([([tool_use(*call_)], "tool_use"), ([text("That is not one I have.")], "end_turn")])
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    site.monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": "Show me."}]}, headers=H)
    assert r.status_code == 200, r.text
    (err, got), = tool_results(fake.sent)
    assert err is True and got["error"]


def test_a_page_that_cannot_answer_is_told_in_its_own_words(site):
    from fastapi import HTTPException
    words = "The site could not reach its storage in Dropbox just now. Reload the page in a minute."

    def down(*a, **k):
        raise HTTPException(status_code=503, detail=words)
    site.monkeypatch.setattr(site.api, "brief", down)
    site.monkeypatch.setattr(site.api, "alerts_list", down)
    for name in ("today", "alerts"):
        out, err = site.chat.run_tool(name, {}, dict(CTX))
        assert err is True and out == {"error": words}, name


# --------------------------------------------------------------------------------------------- the pages' own words
def test_the_tools_use_the_pages_own_words():
    from remitwatch import alerts
    from remitwatch import ask_status as mod
    today = (STATIC / "today.js").read_text(encoding="utf-8")
    steps = today[today.index("function tdSteps("):today.index("function tdPlanHead(")]
    for w in list(mod.STEP_WORDS.values()) + list(mod.STEP_LINES.values()):
        # where the page puts its own figure or word, the line holds a place for it
        js = w.replace("{them}", "${na.n===1?'it':'them'}").replace("{days}", "${fu.days}")
        assert js in steps, w
    assert mod.DUE7_WORDS in today
    for w in mod.TILE_WORDS.values():
        label, hint = w.split(": ", 1)
        assert f"'{label}'" in today and (f"'{hint}'" in today or f'"{hint}"' in today), w
    ops = (STATIC / "ops.js").read_text(encoding="utf-8")
    line = re.search(r"const OP_STATUS = \{(.*?)\};", ops, re.S).group(1)
    assert dict(re.findall(r"(\w+): \['([^']+)'", line)) == mod.CHECK_STATUS
    feats = (STATIC / "features.js").read_text(encoding="utf-8")
    assert mod.ALERTS_WORDS in feats
    kinds = re.search(r"const ALERT_KIND = \{(.*?)\};", feats, re.S).group(1)
    assert dict(re.findall(r"(\w+):'([^']+)'", kinds)) == mod.ALERT_KIND
    # every kind alerts.py and the self-check raise means something in alerts.py's own list, but the one it says apart
    raised = set(re.findall(r'_raise\("([A-Z_]+)"', (pathlib.Path(alerts.__file__)).read_text(encoding="utf-8")))
    raised |= set(re.findall(r'"kind": "([A-Z_]+)"', (pathlib.Path(alerts.__file__).parent / "selfcheck.py").read_text(encoding="utf-8")))
    assert raised - {"SWING"} <= set(mod.KIND_MEANS), raised - set(mod.KIND_MEANS)
    assert mod.KIND_MEANS["RATE_CUT"] == "a payer's usual allowed amount for a code dropped"


def test_the_tools_plug_into_ask():
    from remitwatch import ask_status as mod
    assert [t["name"] for t in mod.TOOLS] == list(mod.RUN) == ["today", "health", "alerts"]
    for t in mod.TOOLS:
        assert set(t) == {"name", "description", "input_schema"} and t["input_schema"]["additionalProperties"] is False
        assert "\u2014" not in t["description"] and len(t["description"]) < 1600
        json.dumps(t)


@pytest.mark.parametrize("written,want", [("2026-04-01", "{n} days ago"), ("Apr 1, 2026", "{n} days ago"), ("4/1/2026", "{n} days ago"),
                                          ("2026-04-01T17:30:18+00:00", "{n} days ago"), ("2026-02-30", "a day")])
def test_a_written_day_becomes_days_from_today(written, want):
    from remitwatch import ask_status as mod
    n = (dt.date.fromisoformat(_day(0)) - dt.date(2026, 4, 1)).days
    assert mod._undate(f"after {written} it") == f"after {want.format(n=f'{n:,}')} it"
    assert mod._undate(f"on {_day(0)} and {_day(1)} and {_day(-1)}") == "on today and tomorrow and yesterday"
    assert mod._undate("in 2026-03 and week 2026-W14") == "in 2026-03 and week 2026-W14"       # a month and a week stay


def test_a_sentence_keeps_codes_and_dollars_and_masks_the_rest(monkeypatch):
    from remitwatch import api_chat, name_mask
    from remitwatch import ask_status as mod
    monkeypatch.setattr(api_chat, "_masks", lambda: name_mask.Masks())          # a store whose patients hold no name yet
    said = mod._say("DOB 3/4/1960, claim ZZ00T0001C001, trace TRACE000000001, check 880000001, $1,234.56 on 99213-25, CO-197, N386")
    for gone in ("1960", "ZZ00T0001C001", "TRACE000000001", "880000001"):
        assert gone not in said, (gone, said)
    assert "[a birth date]" in said and all(k in said for k in ("$1,234.56", "99213-25", "CO-197", "N386"))
    assert mod._say("Check 880000001. Then 1,234,567 lines and $123,456.78.") == "Check [a number]. Then 1,234,567 lines and $123,456.78."
    # a patient's name the store holds is masked where it is written as a name; the same letters as a word in a rule's
    # sentence stay
    monkeypatch.setattr(api_chat, "_masks", lambda: name_mask.Masks.of({"testpatient", "sample", "will"}, ()))
    assert mod._say("TESTPATIENT and Testpatient's claim: a sample of the lines will wait.") == \
        "[a name] and [a name] claim: a sample of the lines will wait."
    assert mod._say("") is None and mod._say(None) is None
