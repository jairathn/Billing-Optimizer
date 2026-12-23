"""Ask's tools for one item, a payer's rules and the clinicians (remitwatch/ask_items.py). Each tool's figures are the
page route's own on the same invented store, read through the route, on the server's file store and on the serverless
dashboard copy; nothing patient-level reaches the model (names, claim ids, member ids, check tails, fax numbers and notes
planted where the rules and the people write them, nor any column the query tool withholds with names off), and a date
goes out as days from today, the tools' one form for a date; Ask is open to everyone signed in, so the clinicians' figures
and the lessons' clinicians answer anyone, whatever password comes with the question, though the Providers tab and the
lessons route keep theirs; a view answers only for the inputs it takes; a bad input, and a site before its first analysis
or before its provider tables, are told to the model in words, never a 500. The model is a scripted stand-in
(tests/test_chat.py's FakeClient): no call leaves the test. Invented data only."""
import datetime
import json
import re
import sqlite3
import types

import pytest
from fastapi.testclient import TestClient

from tests.test_chat import FakeClient, text, tool_results, tool_use
from tests.test_features import PATIENT_SECRETS, patient_store

H = {"X-Requested-With": "remitwatch"}
OWNER_PW = "owner-invented-password-for-tests-42"
OWNER = {"X-Owner-Password": OWNER_PW}
# what the invented patient store holds of its patients, beyond PATIENT_SECRETS: the claim ids and payer claim numbers of
# the denied visits and the remittance's trace number and file name; and the days of one claim (service, payment, filing)
# as written, which go out as days from today, the tools' one form for a date (with today's date in Ask's instructions that
# tells the date, which the pages show too: Ask reads what the person asking may see, the owner's decision of 7 Dec 2026)
CLAIM_SECRETS = ("CB0000", "CB0000300C017", "CB0000305C017", "CB0000300", "PC300", "PC301", "PC302", "PC303", "PC304", "PC305",
                 "TRACE0000", "R0001.RMT", "W55500300", "2026-04-01", "APR 1, 2026", "04/01/2026", "2026-04-15", "APR 15, 2026",
                 "04/15/2026", "2026-10-12", "OCT 12, 2026", "2028-04-15", "APR 15, 2028")
# planted by the tests below where people and the rules write free text
PLANTED = ("ORCHARD, LEE", "CB0000301C017", "MEMB999888", "CHK000123456", "4821", "77Q1", "MARCH 3, 2025", "502-555-1234",
           "5025551234", "8005550142", "555-0142", "555-0199", "PAID AT THE DESK")


def leaks(blob, secrets):
    """The secrets a text holds: one of five characters or more anywhere, a shorter one as a whole word (a name like LEE
    inside another word is not that name)."""
    up = blob.upper()
    return [s for s in secrets if (s.upper() in up if len(s) >= 5 else re.search(rf"(?<![A-Z0-9]){re.escape(s.upper())}(?![A-Z0-9])", up))]


def days(d):
    """Days from the practice's today to a date (what the tools give in place of a date)."""
    from remitwatch import runtime
    if not d:
        return None
    return (datetime.date.fromisoformat(str(d)[:10]) - datetime.date.fromisoformat(runtime.practice_today())).days


def dollars(cents):
    return round((cents or 0) / 100, 2)


@pytest.fixture
def register(monkeypatch):
    """The module registered as api_chat._plug registers it: its tools replace the ones of the same name."""
    from remitwatch import api_chat
    from remitwatch import ask_items as mod
    names = {t["name"] for t in mod.TOOLS}
    monkeypatch.setattr(api_chat, "TOOLS", [t for t in api_chat.TOOLS if t["name"] not in names] + mod.TOOLS)
    monkeypatch.setattr(api_chat, "RUN", dict(api_chat.RUN, **mod.RUN))
    monkeypatch.setattr(api_chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    return mod


def _chat_env(monkeypatch, api_mod):
    monkeypatch.setattr(api_mod, "PASSWORD", "")
    monkeypatch.setattr(api_mod, "OWNER_PASSWORD", "")
    monkeypatch.setattr(api_mod, "SHOW_PHI", False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT", "REMITWATCH_MODE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def site(tmp_path, monkeypatch, register):
    """Six invented patients with one denied visit each (tests/test_features.patient_store), analysed, on a server."""
    patient_store(tmp_path)
    import remitwatch.api as api_mod
    from remitwatch import api_chat
    monkeypatch.setattr(api_mod, "DB_PATH", str(tmp_path / "s.sqlite"))
    _chat_env(monkeypatch, api_mod)
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, mod=register, mp=monkeypatch,
                                 db=str(tmp_path / "s.sqlite"), tmp=tmp_path)


@pytest.fixture
def clinic(tmp_path, monkeypatch, register):
    """The Providers tab's invented clinicians (tests/test_activity.py) with their remittances and EMA's charge rows, analysed."""
    import remitwatch.api as api_mod
    from remitwatch import api_chat
    from remitwatch.detect import run_detection
    from remitwatch.store import Store
    from tests.test_activity import ema_rows, write_files
    db = str(tmp_path / "s.sqlite")
    store = Store(db)
    store.ingest_835_paths(write_files(tmp_path))
    store.ingest_ema_rows(ema_rows())
    store.close()
    run_detection(db)
    monkeypatch.setattr(api_mod, "DB_PATH", db)
    _chat_env(monkeypatch, api_mod)
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, mod=register, mp=monkeypatch, db=db, tmp=tmp_path)


def ask(site, calls, headers=None, question="Tell me about it."):
    """One question whose model calls the given tools once, then answers: [(is_error, result)] and what it was sent."""
    fake = FakeClient([([tool_use(n, a, f"t{i}") for i, (n, a) in enumerate(calls)], "tool_use"), ([text("Done.")], "end_turn")])
    site.mp.setattr(site.chat, "_client", lambda: fake)
    r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": question}]}, headers=dict(H, **(headers or {})))
    assert r.status_code == 200, r.text
    return tool_results(fake.sent), fake.seen()


def one(site, name, args, headers=None):
    (err, got), = ask(site, [(name, args)], headers)[0]
    assert not err, got
    return got


def served(site):
    """The same store as the serverless site serves it: the dashboard's copy a run publishes to its state folder
    (cloud.save_serving), read by the API in serverless mode."""
    from remitwatch import cloud
    from remitwatch.state import LocalState
    from remitwatch.store import Store
    root = site.tmp / "state"
    store = Store(site.db)
    try:
        cloud.save_serving(LocalState(str(root)), store.conn)
    finally:
        store.close()
    site.mp.setenv("REMITWATCH_MODE", "serverless")
    site.mp.setenv("REMITWATCH_STATE_DIR", str(root))
    site.mp.setenv("REMITWATCH_TMP", str(site.tmp / "scratch"))
    site.mp.setenv("REMITWATCH_ALLOW_OPEN", "1")
    site.mp.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    site.mp.setattr(site.chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    from remitwatch import runtime
    assert runtime.serverless() and site.c.get("/api/health").json()["mode"] == "serverless"
    return site


def fids(site, where="signal='DENIED_MEDICAL_NECESSITY'"):
    c = sqlite3.connect(site.db)
    try:
        return [r[0] for r in c.execute(f"SELECT finding_id FROM findings WHERE {where} ORDER BY finding_id")]
    finally:
        c.close()


def run_sql(site, sql, params=()):
    c = sqlite3.connect(site.db)
    try:
        c.execute(sql, params)
        c.commit()
    finally:
        c.close()


# ------------------------------------------------------------------------------------------------- the definitions
def test_the_tools_are_well_formed_and_replace_the_ones_of_the_same_name(register):
    from remitwatch import api_chat
    names = [t["name"] for t in register.TOOLS]
    assert names == ["item", "payer_rules", "providers", "provider"] and set(register.RUN) == set(names)
    for t in register.TOOLS:
        assert t["description"] and t["input_schema"]["type"] == "object" and t["input_schema"]["additionalProperties"] is False
        assert "\u2014" not in t["description"], t["name"]     # house style: no em dashes
    assert [t["name"] for t in api_chat.TOOLS].count("item") == 1 and api_chat.RUN["item"] is register.tool_item
    assert api_chat.RUN["providers"] is register.tool_providers and api_chat.RUN["provider"] is register.tool_provider


def test_the_requests_the_payer_rules_tool_names_are_the_researched_tables(register):
    from remitwatch import routes
    words = next(t["description"] for t in register.TOOLS if t["name"] == "payer_rules")
    named = re.search(r"\(request: ([a-z_, ]+);", words).group(1).split(", ")
    assert sorted(named) == sorted(routes.table()["requests"])


def test_the_pages_own_words_are_read_from_their_scripts(register):
    """The labels only a page script holds are read from that script: every button the rules can name, every kind and
    decision of an incoming fax, every fax sent, the payer kinds and the trend's metrics. A script that changes its
    tables fails here, so the reading is mended with it."""
    from remitwatch import activity, fax, story
    w = register.page_words
    assert set(story.BUTTONS) | {"decide"} <= set(w("features.js", "XP_BUTTON")) and w("features.js", "XP_BUTTON")["mark_sent"] == "Mark sent"
    assert set(w("features.js", "XP_BY_STATUS")) == {"waiting", "accepted", "done", "work_now"}
    assert set(w("features.js", "XP_STRENGTH")) == {"proven", "one_source", "inferred"}
    assert set(w("features.js", "XP_NO_FAX")) == {"paid", "credit", "reprocessed", "waiting"}
    assert set(w("features.js", "XP_OUTCOME")) >= {"auto_written_off", "lost_to_timely_filing"}
    assert set(fax.INBOUND_SCHEMA["properties"]["document_type"]["enum"]) <= set(w("faxes.js", "FAX_DOC"))
    assert set(fax.INBOUND_SCHEMA["properties"]["decision"]["enum"]) - {"none"} <= set(w("faxes.js", "FAX_DECISION"))
    assert set(fax.PURPOSE_WORDS) <= set(w("faxes.js", "FAX_PURPOSE"))
    assert set(w("providers.js", "PV_METRICS")) <= set(register.SERIES_KEYS) | {"allowed_per_patient"}
    assert {"medicare", "medicare_advantage", "commercial", "medicaid"} <= set(w("providers.js", "PAYER_LABEL"))
    assert 0 < register.page_number("desk.js", "LOW_CHANCE") < register.page_number("desk.js", "HIGH_CHANCE") < 1
    assert activity.COMPLETE_SHARE and w("features.js", "NO_SUCH_TABLE") == {}


def test_a_sentence_keeps_its_codes_and_dollars_and_loses_its_dates_ids_and_tails(site):
    said = site.mod._said
    today = datetime.date.fromisoformat(__import__("remitwatch.runtime", fromlist=["x"]).practice_today())
    ahead = (today + datetime.timedelta(days=30)).isoformat()
    got = said(f"ORCHARD, Lee's claim CB0000301C017 (row 2) paid $1,234.56 on Apr 1, 2026 and {ahead}, check ending 4821, "
               "CO-197 with N386 on 17311 and 99213-25.", ("CB0000301C017",))
    assert "$1,234.56" in got and "CO-197" in got and "N386" in got and "17311" in got and "99213-25" in got
    assert "[in 30 days]" in got and f"[{-days('2026-04-01')} days ago]" in got
    assert not leaks(got, ("ORCHARD", "LEE", "CB0000301", "4821", "2026", "(ROW 2)")), got


def test_an_owners_question_is_called_the_owners(site):
    """A contract question is on the owner's list, and the item tool labelled it Work now, the billers' list."""
    fid = fids(site)[0]
    assert (one(site, "item", {"id": fid})["state"], one(site, "item", {"id": fid})["state_label"]) == ("work_now", "Work now")
    run_sql(site, "UPDATE findings SET signal='CONTRACT_RATE_GAP', category='contract', actionable='renegotiate' WHERE finding_id=?", (fid,))
    got = one(site, "item", {"id": fid})
    assert (got["state"], got["state_label"], got["owner_line"]) == ("owner_line", "For the owner", True)
    run_sql(site, "UPDATE findings SET work_state='done' WHERE finding_id=?", (fid,))
    assert (one(site, "item", {"id": fid})["state"], one(site, "item", {"id": fid})["state_label"]) == ("done", "Done")


# ------------------------------------------------------------------------------------------------------ one item
def check_item(site, got, fid):
    """The item tool's figures against the panel's own routes (GET /api/findings/{id}?story=1 and /decisions)."""
    page = site.c.get(f"/api/findings/{fid}?story=1").json()
    f, ex = page["finding"], page["explain"]
    v, nx, card = ex["verdict"], ex["next_step"], page["route_card"]
    assert (got["id"], got["state"], got["status"], got["type"], got["payer"], got["code"]) == \
        (fid, f["work_state"], f["status"], f["signal"], f["payer_group"], f["procedure_code"])
    assert got["dollars"] == dollars(f["shortfall_cents"]) and got["state_label"] == "Work now" and got["status_label"] == "To do"
    assert (got["days_left"], got["last_day_days"], got["due_days"]) == (days(f["appeal_deadline"]), days(f["legal_deadline"]), days(f["closes_on"]))
    assert (got["verdict"]["state"], got["verdict"]["label"], got["verdict"]["strength"]) == (v["state"], v["label"], v["strength"])
    assert got["verdict"]["strength_words"] == site.mod.page_words("features.js", "XP_STRENGTH")[v["strength"]]
    assert (got["next_step"]["route"], got["next_step"]["appeal_ok"], got["next_step"]["expected_dollars"]) == \
        (nx["route"], nx["appeal_ok"], dollars(nx["expected_cents"]))
    assert got["next_step"]["buttons"] == [site.mod.page_words("features.js", "XP_BUTTON")[b] for b in nx["buttons"]]
    assert got["next_step"]["days_left"] == days(nx["deadline"]) and len(got["next_step"]["needs"]) == len(nx["needs"])
    # every step the panel lists, in its words: asked what to do, Ask wrote steps of its own and left out the checks to make first
    assert nx["steps"] and got["next_step"]["steps"] == [site.mod._said(s) for s in nx["steps"]]
    assert got["kind_of_work"]["label"] == "Appeal with the visit note"
    assert got["why_ranked"]["likely_worth"] == dollars(f["expected_value_cents"]) and got["why_ranked"]["chance"] == f["recovery_rate"]
    assert (got["route"]["request"], got["route"]["time_limit"], got["route"]["best"]["name"], got["route"]["best"]["where"]) == \
        (card["request"], card["time_limit"], card["best"]["name"], card["best"]["where"])
    assert [o["name"] for o in got["route"]["others"]] == [o["name"] for o in card["others"]]
    adj = [a for a in page["adjustments"] if a["line_key"] == f["line_key"] or a["level"] == "claim"]
    assert [(a["code"], a["dollars"]) for a in got["reason_codes"]["adjustments"]] == \
        [(f"{a['group_code']}-{a['reason_code']}", dollars(a["amount_cents"])) for a in adj]
    assert got["reason_codes"]["reason_words"] == f["carc_text"]
    dec = site.c.get(f"/api/findings/{fid}/decisions").json()["items"]
    assert dec and [(d["kind"], d["rule"]) for d in got["history"]["automatic"]] == [(d["kind"], d["rule"]) for d in dec[:10]]
    assert len(got["history"]["people"]) == min(10, len(page["events"]))
    return page


def test_one_item_is_its_panels_own_figures_and_words(site):
    fid = fids(site)[0]
    got = one(site, "item", {"id": fid})
    check_item(site, got, fid)
    # the rules' sentences come through, with the claim's dates as days from today and its codes kept
    assert "CO-50" in got["verdict"]["headline"] and got["next_step"]["headline"]
    assert "days" in got["state_basis"] and "Apr" not in got["state_basis"]
    assert got["route"]["best"]["sources"] and got["route"]["best"]["attachments"]
    assert "fields" not in got["route"]["best"] and "facts" not in got["route"]["best"] and "copy_all" not in got["route"]
    # one part only, when asked
    part = one(site, "item", {"id": fid, "part": "route"})
    assert part["route"] == got["route"] and "verdict" not in part and "history" not in part and part["state"] == got["state"]


def test_one_item_on_the_serverless_dashboard_copy(site):
    fid = fids(site)[1]
    served(site)
    got, blob = ask(site, [("item", {"id": fid})])
    (err, got), = got
    assert not err, got
    check_item(site, got, fid)
    assert not leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS)


def test_a_status_a_person_just_set_is_the_state_and_the_step_ask_gives(site):
    """A person marks an item Sent: the lists and the panel show it Waiting at once (api._report_state), and the panel's
    words follow the person (features.js xpEffective) until the next analysis; Ask says the same, and never their note."""
    fid = fids(site)[2]
    # the analysis ran an hour ago: the person's status is newer than the state it stored
    hour_ago = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=1)).replace(microsecond=0).isoformat()
    run_sql(site, "UPDATE detection_runs SET started_at=?", (hour_ago,))
    r = site.c.post(f"/api/findings/{fid}/status", json={"status": "appealed", "notes": "Faxed for ORCHARD, Lee, claim CB0000301C017"},
                    headers=dict(H, **{"X-RemitWatch-Person": "Priya"}))
    assert r.status_code == 200, r.text
    page = site.c.get(f"/api/findings/{fid}").json()["finding"]
    assert page["work_state"] == "waiting" and page["state_by_status"] is True
    (err, got), = ask(site, [("item", {"id": fid})])[0]
    assert not err and (got["state"], got["state_label"], got["status_label"]) == ("waiting", "Waiting", "Sent")
    action, buttons = site.mod.page_words("features.js", "XP_BY_STATUS")["waiting"]
    assert got["next_step"]["headline"] == action
    assert got["next_step"]["buttons"] == [site.mod.page_words("features.js", "XP_BUTTON")[b] for b in buttons]
    assert got["verdict"]["headline"] == "Sent by Priya [today]." and got["worked_by"] == "Priya"
    events = site.c.get(f"/api/findings/{fid}").json()["events"]
    assert got["history"]["people"][0] == {"kind": "manual", "from": "To do", "to": "Sent", "dollars": dollars(events[0]["amount_cents"]),
                                           "by": "Priya", "days_ago": 0}
    assert not leaks(json.dumps(got), ("ORCHARD", "LEE", "CB0000301", "FAXED FOR"))


def test_a_report_in_force_and_the_items_faxes_say_what_the_panel_says_and_no_more(site):
    fid, other = fids(site)[3], fids(site)[4]
    r = site.c.post(f"/api/findings/{fid}/report", json={"reason": "other", "note": "Paid at the desk by ORCHARD, Lee"},
                    headers=dict(H, **{"X-RemitWatch-Person": "Ines"}))
    assert r.status_code == 200, r.text
    from remitwatch import actions
    c = sqlite3.connect(site.db)
    try:
        actions.ensure_fax_tables(c)
        now = datetime.datetime.now(datetime.timezone.utc)
        rows = [("fx1", "out", other, "Anthem / BCBS", "8005550142", "appeal", 1, "sent", 4, None, (now - datetime.timedelta(days=3)).isoformat(),
                 json.dumps({"subject": "Appeal for ORCHARD, LEE claim CB0000301C017"})),
                ("fx2", "out", other, "Anthem / BCBS", "8005550142", "appeal", 1, "failed", 3, "Busy line at 502-555-1234 for ORCHARD",
                 (now - datetime.timedelta(days=2)).isoformat(), None),
                ("fx3", "in", other, "Anthem / BCBS", "8005550199", "appeal_decision", 1, "received", 2, None, now.isoformat(),
                 json.dumps({"document_type": "appeal_decision", "decision": "upheld", "summary": "Upheld for ORCHARD, LEE, claim CB0000301C017",
                             "patient_last": "ORCHARD", "patient_first": "LEE", "claim_numbers": ["CB0000301C017"], "member_ids": ["MEMB999888"]}))]
        c.executemany("INSERT INTO faxes (fax_key, direction, finding_id, payer_group, number, purpose, level, status, pages, error, created_at, doc) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        c.commit()
    finally:
        c.close()
    results, blob = ask(site, [("item", {"id": fid}), ("item", {"id": other, "part": "faxes"})])
    (e1, rep), (e2, fx) = results
    assert not e1 and not e2
    panel = site.c.get(f"/api/findings/{fid}").json()
    assert panel["report"]["label"] == "Something else" and rep["already_worked_or_paid"]["report_in_force"] == {
        "choice": "Something else", "reason": "other", "by": "Ines", "days_ago": 0, "follow_up_in_days": days(panel["report"]["follow_up_on"]),
        "source": "button"}
    assert rep["state"] == panel["finding"]["work_state"]
    page = site.c.get(f"/api/findings/{other}").json()
    assert [(x["direction"], x["status"]) for x in page["faxes"]] == [("in", "received"), ("out", "failed"), ("out", "sent")]
    assert [(x["direction"], x["what"], x["status"], x["pages"], x["decision"], x["days_ago"]) for x in fx["faxes"]["faxes"]] == [
        ("from the payer", "Decision", None, 2, "Upheld", 0), ("to the payer", "Appeal", "failed", 3, None, 2),
        ("to the payer", "Appeal", "sent", 4, None, 3)]
    assert fx["faxes"]["first_fax_went_days_ago"] == 3
    assert not leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS + PLANTED), leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS + PLANTED)


def test_planted_names_claim_ids_and_tails_never_reach_the_model_and_a_date_goes_as_days(site):
    """Every free-text field the rules, EMA's reports and the route card write is planted with patient detail: what the
    model is sent holds none of it, a date written there goes out as days from today, and the codes and dollars beside it
    come through."""
    from remitwatch import ema_checks, routes, story
    fid = fids(site)[5]
    plant = "ORCHARD, Lee's claim CB0000301C017 (member MEMB999888) paid on March 3, 2025, check ending 4821 and trace ending 77Q1; call 502-555-1234"
    real_explain, real_card, real_block = story.explain, routes.card, ema_checks.claim_block

    def explain(conn, finding_id, **kw):
        out = real_explain(conn, finding_id, **kw)
        for part in ("verdict", "next_step"):
            for k in ("sentence", "headline", "why", "rule", "action", "who", "basis", "expected_basis", "state_basis"):
                if k in out[part]:
                    out[part][k] = f"{out[part][k] or ''} {plant}."
        for k in ("needs", "steps"):
            out["next_step"][k] = [*(out["next_step"].get(k) or []), plant]
        out["why_unpaid"] = [{"code": "99214", "payer_group": "Anthem / BCBS", "title": "Why Anthem / BCBS does not pay 99214", "verdict": None,
                              "verdict_text": plant, "condition": plant, "evidence": {"answered": 25, "paid": 1, "reasons": [[plant, 3]]},
                              "evidence_text": [plant], "as_of": "2026-12-01T00:00:00+00:00", "sources": []}]
        return out

    def card(conn, finding_id, **kw):
        out = real_card(conn, finding_id, **kw)
        for k in ("request_why", "variant_why", "deadline_note", "fallback"):
            out[k] = plant
        out["copy_all"] = plant
        out["best"]["fields"] = [{"label": "Member", "value": "MEMB999888 ORCHARD, Lee"}]
        out["best"]["facts"] = [{"label": "EMA claim ID", "value": "CB0000301C017"}]
        return out

    def block(conn, **kw):
        out = real_block(conn, **kw)
        out.update(links=[123456789], lines=[{"code": "99214", "charges_cents": 22365, "ins_paid_cents": 0, "balance_cents": 22365, "status": plant,
                                               "action": plant, "payments": [{"posted": "2025-03-03", "payer": "ORCHARD", "cents": 500,
                                                                              "check_tail": "4821", "remittance": "no 835"}]}],
                   ar=[{"claim_id": "CB0000301C017", "code": "99214", "balance_cents": 22365, "status": plant, "worked_how": plant,
                        "worked_on": "2025-03-03", "first_seen": "2025-03-03", "has_note": 1}],
                   writeoffs=[{"group": "CO", "reason": "45", "payer": "ORCHARD, LEE", "contractual_cents": 100, "first_posted": "2025-03-03",
                               "last_posted": "2025-03-03"}],
                   postings=[{"posted": "2025-03-03", "cpt": "99214", "check_no": "CHK000123456", "pccn": "PC305", "kind": "Payment",
                              "ins_paid": 500, "payer": "ORCHARD"}])
        return out
    site.mp.setattr(story, "explain", explain)
    site.mp.setattr(routes, "card", card)
    site.mp.setattr(ema_checks, "claim_block", block)
    run_sql(site, "UPDATE findings SET state_basis=?, recovery_basis=?, ema_status=?, ema_worked_how=?, written_off_kind=?, "
                  "written_off_when=? WHERE finding_id=?", (plant, plant, plant, plant, plant, plant, fid))
    results, blob = ask(site, [("item", {"id": fid})])
    (err, got), = results
    assert not err, got
    found = leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS + PLANTED)
    assert not found, found
    # what stands beside the planted words still comes through: codes, dollars and the payments' days
    assert "CO-50" in got["verdict"]["headline"] and got["ema"]["lines"][0]["payments"][0]["dollars"] == 5.0
    assert got["ema"]["lines"][0]["payments"][0]["days_ago"] == -days("2025-03-03")
    assert got["why_unpaid"][0]["answered_lines"] == 25 and "reasons" not in json.dumps(got["why_unpaid"])
    assert got["route"]["why_this_request"] and "[a name]" in got["route"]["why_this_request"]


def test_with_names_shown_on_the_pages_the_model_still_gets_none(site):
    """A site with names switched on (REMITWATCH_SHOW_PHI) shows the patient, the member number and the payer's letters in
    full on its pages: what Ask sends the model is built from the same lists of fields, so none of it goes."""
    site.mp.setattr(site.api, "SHOW_PHI", True)
    _faxes(site)
    fid = fids(site)[0]
    page = site.c.get(f"/api/findings/{fid}?story=1").json()
    assert leaks(json.dumps(page), PATIENT_SECRETS) and leaks(json.dumps(site.c.get("/api/faxes").json()), ("ORCHARD", "CB0000301C017"))
    results, blob = ask(site, [("item", {"id": f}) for f in fids(site)] + [("payer_rules", {"view": "faxes"}),
                                                                             ("payer_rules", {"payer": "Anthem / BCBS", "request": "reconsideration_or_first_appeal"})])
    assert not any(e for e, _ in results)
    found = leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS + PLANTED)
    assert not found, found


def test_the_item_gives_nothing_the_query_tool_withholds_with_names_off(site):
    """The item tool takes the place of api_chat's: with patients' names switched off (REMITWATCH_SHOW_PHI, the default)
    it gives no value of a column the query tool withholds then (ask_query.PHI_COLUMNS: names, member, record,
    authorization, group and policy numbers, a takeback's reference, the notes people typed) or ever (NEVER_COLUMNS: free
    references, bank details, tax ids, file names), on the server's store and on the dashboard copy. A word is planted
    in each such column the store holds; the replaced tool's own identifiers (claim ids, payer claim, trace and check
    numbers, file names) are CLAIM_SECRETS, checked by the tests above."""
    from remitwatch.ask_query import NEVER_COLUMNS, PHI_COLUMNS
    withheld = {t: set(PHI_COLUMNS.get(t, ())) | set(NEVER_COLUMNS.get(t, ())) for t in set(PHI_COLUMNS) | set(NEVER_COLUMNS)}
    planted = {}
    c = sqlite3.connect(site.db)
    try:
        from remitwatch import actions
        actions.ensure_fax_tables(c)
        for table in sorted(withheld):
            have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            for col in sorted(withheld[table] & have):
                n = len(planted)
                word = "Phiplant" + chr(97 + n // 26) + chr(97 + n % 26)       # a plain word: no shape a masker knows
                if (table, col) == ("findings", "state_basis"):
                    # the rules' own sentence, which the item gives: what is withheld is the note it quotes (planted above it)
                    c.execute("UPDATE findings SET state_basis = 'Let go by A person on Mar 3, 2026: ' || notes")
                    continue
                # an item's evidence is JSON the pages read: the word goes where a takeback's reference is copied
                c.execute(f"UPDATE {table} SET {col} = ?", (json.dumps({"reference": word}) if (table, col) == ("findings", "evidence")
                                                            else word,))
                planted[f"{table}.{col}"] = word
        # and a status note a person wrote on an item, where people write them
        fid = fids(site)[0]
        c.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note) VALUES (?,?,?,?,?,?,?)",
                  (fid, "2026-12-01T10:00:00+00:00", "manual", "open", "in_progress", "Priya", planted.get("finding_events.note", "")))
        c.commit()
    finally:
        c.close()
    assert {"claims.patient_last", "claims.patient_id", "claims.medical_record_number", "findings.notes",
            "finding_events.note", "claims.other_refs", "transactions.payee_tin"} <= set(planted), sorted(planted)
    ids = fids(site, "1=1")
    for host in ("server", "serverless"):
        if host == "serverless":
            served(site)
        assert not site.api.SHOW_PHI
        results, blob = ask(site, [("item", {"id": f}) for f in ids])
        assert len(results) == len(ids) and not any(e for e, _ in results), [g for e, g in results if e]
        found = sorted(k for k, w in planted.items() if w.upper() in blob.upper())
        assert not found, (host, found)


@pytest.mark.parametrize("names", [False, True])
@pytest.mark.parametrize("host", ["server", "serverless"])
def test_no_sentence_about_an_item_repeats_the_note_a_person_typed(site, host, names):
    """The check of 23 Dec 2026: the state's sentence of an item let go, lost or done quotes the person's note, and Ask gave it with only
    the names the store holds masked: a relative's name went to the model. The rest of each sentence stays, the rules' words too."""
    from remitwatch import actions, states
    from remitwatch.detect import Detector
    from remitwatch.store import Store
    typed = "Spoke with QUILLFEATHER's mother on 3/5/2026:\nshe has the new card"
    long = typed + " and will send it" * 40                        # the state's sentence keeps 300 characters
    ids, store = fids(site), Store(site.db)
    pressed = (("dismissed", typed), ("resolved", f"{states.DONE_NOTE}: {typed}"), ("lost", long), ("in_progress", typed), ("appealed", typed),
               ("dismissed", "QUILLFEATHER"))
    for i, (status, note) in enumerate(pressed):
        assert actions.apply(store.conn, {"kind": "status", "finding_id": ids[i], "status": status, "notes": note, "actor": "Priya",
                                          "at": f"2026-04-20T15:0{i}:00+00:00", "change": f"c{i}", **({"recovered_cents": 0} if i == 1 else {})})
    store.conn.commit()
    Detector(store, run_id="t2").run()
    quoted = [r[0] for r in store.conn.execute("SELECT finding_id FROM findings WHERE state_basis LIKE '%QUILLFEATHER%'")]
    assert {ids[0], ids[1], ids[2], ids[5]} <= set(quoted), quoted
    # a claim sent whose sentence quotes the note, then says in the rules' words what is due
    store.conn.execute("UPDATE findings SET state_basis = ? WHERE finding_id = ?",
                       (f"Marked Sent by Priya on Apr 20, 2026: {typed}; no answer from the payer by Jun 4, 2026: follow up", ids[4]))
    store.conn.commit()
    store.close()
    if host == "serverless":
        served(site)
    site.mp.setattr(site.api, "SHOW_PHI", names)
    results, blob = ask(site, [("item", {"id": f}) for f in ids])
    assert not any(e for e, _ in results), results

    def told(x, at=""):
        """Where in an answer the note stands."""
        if isinstance(x, (dict, list)):
            return [w for k, v in (x.items() if isinstance(x, dict) else enumerate(x)) for w in told(v, f"{at}.{k}")]
        return [(at, x)] if leaks(str(x), ("QUILLFEATHER", "MOTHER", "NEW CARD")) else []
    assert not told([g for _, g in results]) and not leaks(blob, ("QUILLFEATHER", "MOTHER", "NEW CARD")), told([g for _, g in results])
    got = {g["id"]: g for _, g in results}
    for i, head in ((0, "Let go by Priya"), (1, "Marked done by Priya"), (2, "Marked Lost by Priya"), (5, "Let go by Priya")):
        assert got[ids[i]]["state_basis"].startswith(head) and got[ids[i]]["state_basis"].endswith("(with a note, kept out here)"), got[ids[i]]
    sent = got[ids[4]]
    assert sent["state_basis"].startswith("Marked Sent by Priya") and sent["state_basis"].endswith("follow up") and "kept out" in sent["state_basis"]


def test_a_quoted_note_goes_whole_or_cut_and_the_rules_own_words_stay(register):
    note = tuple(register._Typed(w) for w in ("Spoke with QUILL: the mother", "follow up", "Mrs Quill"))
    out = " (with a note, kept out here)"
    for said, want in (
            ("Let go by P on Mar 3, 2026: Spoke with QUILL: the mother", "Let go by P on Mar 3, 2026" + out),
            ("Let go by P on Mar 3, 2026: Spoke with QUI", "Let go by P on Mar 3, 2026" + out),                    # cut at its end
            ("Let go by P on Mar 3, 2026: Spoke with QUI (row 1).", "Let go by P on Mar 3, 2026" + out + "(row 1)."),
            ("Let go by P on Mar 3, 2026: Mrs Q.", "Let go by P on Mar 3, 2026" + out + "."),
            ("Marked done by P on Mar 3, 2026: Spoke  with\nQUILL: the mother; then more", "Marked done by P on Mar 3, 2026" + out + "; then more"),
            ("The payer answered, and marked billed by P on Mar 3: Mrs Quill", "The payer answered, and marked billed by P on Mar 3" + out),
            ("Marked Sent by P on Mar 3: follow up; no answer by Jun 4: follow up", "Marked Sent by P on Mar 3" + out + "; no answer by Jun 4: follow up"),
            ("Hidden by the rule for Anthem: Spoke with QUILL: the mother", "Hidden by the rule for Anthem" + out),
            ("No answer by Jun 4: follow up", "No answer by Jun 4: follow up"), ("", ""), (": ", ":")):
        assert register._untyped(said, note + ("CB0000301C017",)) == want, said
    assert register._untyped("Kept  as it: is", ("CB0000301C017",)) == "Kept  as it: is"


def test_an_items_decision_log_out_of_reach_is_logged_and_the_rest_still_answers(site, monkeypatch):
    """CLAUDE.md: never catch an exception without logging it. When the decision log cannot be read just now (the route
    refuses: the store out of reach), the item still answers with the people's history, and the refusal is in the log."""
    from fastapi import HTTPException

    from remitwatch import api_ops, runlog
    caught = []
    real = runlog.caught
    monkeypatch.setattr(runlog, "caught", lambda exc, step, **kw: caught.append(step) or real(exc, step, **kw))

    def refuse(*a, **k):
        raise HTTPException(status_code=503, detail="The site could not reach its storage just now.")
    monkeypatch.setattr(api_ops, "finding_decisions", refuse)
    (err, got), = ask(site, [("item", {"id": fids(site)[0], "part": "history"})])[0]
    assert not err and got["history"]["automatic"] == [] and "people" in got["history"]
    assert "ask_items.history" in caught


def test_an_item_the_archive_took_is_said_so(site, monkeypatch):
    """An item the archive took opens from the archive (api_ops.archived_finding inside finding_page): Ask says so, why
    it left and how long ago, and never names its bill or the archive's file."""
    from remitwatch import api_ops
    base = site.c.get(f"/api/findings/{fids(site)[0]}").json()["finding"]
    gone = "ab" * 12
    record = {"finding": dict(base, finding_id=gone, work_state="expired"), "bill": "CB0000300", "file": "archive-2023-CB0000300.jsonl.gz",
              "archived_at": "2026-11-30T10:00:00+00:00", "archived": True,
              "events": [{"finding_id": gone, "at": "2026-11-30T10:00:00+00:00", "kind": "archived", "actor": "system",
                          "note": "Moved to the archive: every window had closed, and its service is older than the retention horizon."}]}
    monkeypatch.setattr(api_ops, "archived_finding", lambda fid: record if fid == gone else None)
    page = site.c.get(f"/api/findings/{gone}").json()
    assert page["archived"] is True
    results, blob = ask(site, [("item", {"id": gone})])
    (err, got), = results
    assert not err and got["archived"] is True and got["state"] == "expired" and got["state_label"] == "Expired"
    assert got["archived_days_ago"] == -days("2026-11-30") and got["why_it_left"].startswith("Moved to the archive")
    assert got["dollars"] == dollars(page["finding"]["shortfall_cents"])
    assert not leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS + ("ARCHIVE-2023",))


def test_an_item_with_a_new_number_is_told_with_it(site):
    old, new = "cd" * 12, fids(site)[0]
    run_sql(site, "CREATE TABLE IF NOT EXISTS finding_heirs (old_id TEXT PRIMARY KEY, new_id TEXT, at TEXT)")
    run_sql(site, "INSERT INTO finding_heirs (old_id, new_id) VALUES (?, ?)", (old, new))
    assert site.c.get(f"/api/findings/{old}").status_code == 409
    (err, got), = ask(site, [("item", {"id": old})])[0]
    assert err is True and new in got["error"]


def test_what_a_code_means_comes_from_the_apps_own_tables(site):
    codes = site.c.get("/api/codes").json()
    results, _blob = ask(site, [("item", {"code": "CO-197"}), ("item", {"code": "ma130"}), ("item", {"code": "197"}),
                                ("item", {"code": "B12"}), ("item", {"id": fids(site)[0], "code": "M15", "part": "codes"})])
    (e1, co), (e2, ma), (e3, bare), (e4, b12), (e5, both) = results
    assert not any((e1, e2, e3, e4, e5))
    assert co == {"code": "CO-197", "reason": {"code": "197", "group": "CO", "words": codes["carc"]["197"],
                                               "table": "claim adjustment reason codes (CARC)"}}
    assert ma["remark"]["words"] == codes["rarc"]["MA130"] and bare["reason"]["words"] == codes["carc"]["197"]
    assert b12["reason"]["words"] == codes["carc"]["B12"]
    assert both["code_meaning"]["remark"]["words"] == codes["rarc"]["M15"] and both["reason_codes"]["reason"] == "50"


@pytest.mark.parametrize("args", [{}, {"id": "f" * 24}, {"id": "1; DROP TABLE findings"}, {"id": "ab" * 12, "part": "everything"},
                                  {"code": "XYZZY-1"}, {"code": "N9999"}, {"code": "x" * 50}, {"code": "CO\x07197"}])
def test_a_bad_item_question_is_told_to_the_model(site, args):
    (err, got), = ask(site, [("item", args)])[0]
    assert err is True and got["error"]


# --------------------------------------------------------------------------------------------------- a payer's rules
def test_how_to_reach_a_payer_is_the_researched_table_and_the_faxes_pages_numbers(site):
    from remitwatch import routes
    r = site.c.post("/api/faxes/payer", json={"payer_group": "Anthem / BCBS", "purpose": "appeal", "number": "(800) 555-0142"},
                    headers=dict(H, **{"X-RemitWatch-Person": "Priya"}))
    assert r.status_code == 200, r.text
    results, _blob = ask(site, [("payer_rules", {"payer": "Anthem / BCBS"}),
                                ("payer_rules", {"payer": "Anthem / BCBS", "request": "reconsideration_or_first_appeal"}),
                                ("payer_rules", {"payer": "No Such Payer", "request": "corrected_claim"})])
    (e1, kinds), (e2, full), (e3, none) = results
    assert not any((e1, e2, e3))
    group = "Anthem / BCBS"
    want = [req for req in routes.table()["requests"] if routes._rows(group, req)]
    assert [k["request"] for k in kinds["requests"]] == want and kinds["researched_as"] == routes.table()["groups"][group]["label"]
    rows = routes._rows(group, "reconsideration_or_first_appeal")
    assert [v["variant"] for v in full["variants"]] == [r["variant"] for r in rows]
    for v, r in zip(full["variants"], rows):
        assert v["time_limit"] == r["time_limit"]
        assert [(c["name"], c["where"]) for c in v["channels"]] == [(c["name"], c.get("where") or None) for c in r["channels"] if c["channel"] != "not_accepted"]
        assert [c["name"] for c in v["not_accepted"]] == [c["name"] for c in r["channels"] if c["channel"] == "not_accepted"]
    # the item's route card picks one of these variants: its easiest way is that variant's first channel
    card = site.c.get(f"/api/findings/{fids(site)[0]}/explain").json()["route_card"]
    pick = next(v for v in full["variants"] if v["variant"] == card["variant"])
    assert pick["channels"][0]["name"] == card["best"]["name"]
    # the confirmed numbers are the Faxes page's own
    page = next(p for p in site.c.get("/api/faxes/payers").json()["payers"] if p["payer_group"] == group)
    saved = full["confirmed_numbers"]["fax_numbers"]["appeal"]
    assert (saved["number"], saved["saved_by"], saved["saved_days_ago"], saved["confirmed"]) == \
        (page["numbers"]["appeal"]["number"], "Priya", 0, True)
    assert full["confirmed_numbers"]["open_appeals"] == page["n"] and full["confirmed_numbers"]["phone"] == page.get("phone")
    assert none["words"].endswith(routes.FALLBACK)


def test_why_a_payer_does_not_pay_a_code_is_the_drawers_block_without_its_evidence_rows(site):
    from remitwatch import rarely_paid
    ev = {"code": "99214", "groups": ["Anthem / BCBS"], "widened": False, "from": "2025-01-01", "to": None, "answered": 25, "paid": 1,
          "unpaid": 24, "by_year": {"2026": [1, 25]}, "reasons": [["CO-50", 24]], "remarks": [["N386", 4]], "modifiers_unpaid": [["none", 24]],
          "modifiers_paid": [], "pos_unpaid": [["11", 24]], "pos_paid": [], "with_codes": [["11102", 3]], "other_line_paid": 2, "recoded": {}}
    c = sqlite3.connect(site.db)
    try:
        rarely_paid.save(c, {"Anthem / BCBS|99214||payer_policy": ev}, at="2026-12-01T06:00:00+00:00", run_id="t")
        c.commit()
    finally:
        c.close()
    fid = next(f for f in fids(site) if site.c.get(f"/api/findings/{f}").json()["finding"]["shortfall_cents"])
    drawer = site.c.get(f"/api/findings/{fid}/explain").json()["explain"]["why_unpaid"]
    results, blob = ask(site, [("payer_rules", {"view": "why_unpaid", "payer": "Anthem / BCBS", "code": "99214"}),
                                ("item", {"id": fid, "part": "why_unpaid"}), ("payer_rules", {"view": "why_unpaid", "payer": "Humana", "code": "17110"})])
    (e1, view), (e2, item), (e3, other) = results
    assert not any((e1, e2, e3)) and len(drawer) == 1
    b = drawer[0]
    for got in (view["blocks"][0], item["why_unpaid"][0]):
        assert (got["code"], got["payer"], got["title"], got["verdict"]) == (b["code"], b["payer_group"], b["title"], b["verdict"])
        assert (got["answered_lines"], got["paid_lines"]) == (b["evidence"]["answered"], b["evidence"]["paid"]) == (25, 1)
        assert got["counts_days_ago"] == -days("2026-12-01") and got["on_the_owners_table"] == b["in_table"]
    for word in ('"reasons"', '"remarks"', '"modifiers_unpaid"', '"with_codes"', "11102"):
        assert word not in json.dumps(view) and word not in json.dumps(item)
    assert view["read_on_item"] in fids(site)
    assert "No open item" in other["words"]
    assert not leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS)


def _lessons(site):
    from remitwatch import actions
    c = sqlite3.connect(site.db)
    try:
        actions.ensure_fax_tables(c)
        f1, f2 = fids(site)[:2]
        c.executemany("INSERT INTO note_lessons (lesson_key, created_at, finding_id, payer_group, payer_kind, signal, code, npi, provider, "
                      "recommendation, supports, amount_cents, gaps, tips) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      [("L1", "2026-12-05T10:00:00+00:00", f1, "Anthem / BCBS", "commercial", "DENIED_MEDICAL_NECESSITY", "99214", "1888888882",
                        "Test Provider", "do_not_appeal", "no", 11760, json.dumps(["The note for ORCHARD, LEE on 04/01/2026 lacked the exam"]),
                        json.dumps(["Document the exam and the assessment"])),
                       ("L2", "2026-12-06T10:00:00+00:00", f2, "Anthem / BCBS", "commercial", "DENIED_MEDICAL_NECESSITY", "99214", "1888888882",
                        "Test Provider", "appeal", "partial", 11760, json.dumps(["No assessment"]), json.dumps(["Document the exam and the assessment"])),
                       ("L3", "2026-12-06T11:00:00+00:00", None, "Humana", "medicare_advantage", "EM_BUNDLED_MOD25", "99213", None, None,
                        "appeal", "partial", 9000, json.dumps(["No separate problem"]), json.dumps([]))])
        c.commit()
    finally:
        c.close()


def test_what_the_note_reviews_found_missing_is_the_lessons_routes_and_names_the_clinicians_for_everyone(site):
    """The lessons route names the clinicians whose notes fell short only with the owner's password. Ask is everyone's
    (the owner's decision of 7 Dec 2026: "Ask shouldn't be locked to Owners"), as it gives every clinician's figures, so
    it names them for anyone signed in, whatever password comes with the question: the route's own answer with the
    password."""
    _lessons(site)
    site.mp.setattr(site.api, "OWNER_PASSWORD", OWNER_PW)
    page = site.c.get("/api/lessons", headers=OWNER).json()
    assert page["providers_locked"] is False and site.c.get("/api/lessons").json()["providers_locked"] is True
    for headers in (None, {"X-Owner-Password": "not-the-password"}, OWNER):
        results, blob = ask(site, [("payer_rules", {"view": "lessons"}), ("payer_rules", {"view": "lessons", "code": "99214"})], headers)
        (e1, got), (e2, one_code) = results
        assert not e1 and not e2
        assert (got["notes_fell_short"], got["dollars"], got["could_not_be_appealed_at_all"], got["could_not_be_appealed_dollars"]) == \
            (page["n"], dollars(page["cents"]), page["lost_n"], dollars(page["lost_cents"]))
        assert [(g["code"], g["label"], g["notes_fell_short"], g["dollars"], g["not_appealable"]) for g in got["codes"]] == \
            [(g["code"], g["label"], g["n"], dollars(g["cents"]), g["lost_n"]) for g in page["codes"]]
        assert [[p["payer"] for p in g["payers"]] for g in got["codes"]] == [[p["payer_group"] for p in g["payers"]] for g in page["codes"]]
        assert [[(c["name"], c["notes"]) for c in g.get("clinicians", [])] for g in got["codes"]] == \
            [[(p["name"], p["n"]) for p in g.get("providers") or []] for g in page["codes"]]
        assert got["codes"][0]["clinicians"] == [{"name": "Test Provider", "notes": 2}] and "TEST PROVIDER" in blob.upper()
        assert "clinicians" not in got, headers                    # no line saying they open with the owner's password
        assert [g["code"] for g in one_code["codes"]] == ["99214"]
        assert any(w.startswith("The note for [a name], [a name] on [") for w in got["codes"][0]["missing"])
        assert not leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS)


def _faxes(site):
    from remitwatch import actions
    f1, f2 = fids(site)[:2]
    run_sql(site, "UPDATE findings SET status='appealed', status_changed_at='2026-10-01T10:00:00+00:00' WHERE finding_id=?", (f1,))
    now = datetime.datetime.now(datetime.timezone.utc)
    c = sqlite3.connect(site.db)
    try:
        actions.ensure_fax_tables(c)
        c.executemany("INSERT INTO faxes (fax_key, direction, finding_id, payer_group, number, purpose, level, status, pages, error, created_at, doc) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
                          ("o1", "out", f1, "Anthem / BCBS", "8005550142", "appeal", 1, "sent", 5, None, (now - datetime.timedelta(days=40)).isoformat(),
                           json.dumps({"subject": "Appeal for ORCHARD, LEE"})),
                          ("o2", "out", f2, "Anthem / BCBS", "8005550142", "appeal", 1, "failed", 3, "Busy line at 502-555-1234 for ORCHARD",
                           now.isoformat(), None),
                          ("o3", "out", f2, "Anthem / BCBS", "8005550142", "appeal", 1, "failed", 3, "Busy line at 502-555-1234 for ORCHARD",
                           (now - datetime.timedelta(days=1)).isoformat(), None),
                          ("i1", "in", f1, "Anthem / BCBS", "8005550199", "appeal_decision", 1, "received", 2, None, (now - datetime.timedelta(days=5)).isoformat(),
                           json.dumps({"document_type": "appeal_decision", "decision": "upheld", "summary": "Upheld for ORCHARD, LEE, CB0000301C017",
                                       "patient_last": "ORCHARD", "patient_first": "LEE", "claim_numbers": ["CB0000301C017"]})),
                          ("i2", "in", None, None, "8005550199", "denial", None, "received", 1, None, now.isoformat(),
                           json.dumps({"document_type": "denial", "decision": "none", "summary": "Denied for BIRCH, ANN, MEMB999888",
                                       "patient_last": "BIRCH", "member_ids": ["MEMB999888"]}))])
        c.commit()
    finally:
        c.close()


def check_faxes(site, got):
    page = site.c.get("/api/faxes").json()
    payers = site.c.get("/api/faxes/payers").json()["payers"]
    sent, recv, due = page["sent"], page["received"], page["due"]
    assert got["sent"]["n"] == len(sent) == 3 and got["came_in"]["n"] == len(recv) == 2
    assert {s["state"]: s["n"] for s in got["sent"]["by_state"]} == {"sent": 1, "failed": 2}
    assert sum(s["pages"] for s in got["sent"]["by_state"]) == sum(s["pages"] for s in sent)
    assert got["sent"]["by_kind"] == [{"what": "Appeal", "n": 3}] and got["sent"]["today"] == 1 and got["sent"]["last_7_days"] == 2
    assert got["came_in"]["need_a_person_to_match"] == sum(1 for x in recv if not x["finding_id"]) == 1
    assert sorted((k["what"], k["decision"], k["n"]) for k in got["came_in"]["by_kind_and_decision"]) == [("Decision", "Upheld", 1), ("Denial", None, 1)]
    pushes = [d for d in due if d["action"] != "person" and not d.get("hold")]
    people = [d for d in due if d["action"] == "person" or d.get("hold")]
    assert got["follow_ups_due"]["n"] == len(pushes) and got["for_a_person"]["n"] == len(people) and len(due) == 1
    assert got["follow_ups_due"]["dollars"] + got["for_a_person"]["dollars"] == dollars(sum(d["shortfall_cents"] for d in due))
    no_number = [p["payer_group"] for p in payers if p["n"] and not p["by_hand"] and not p["no_fax"] and not p["numbers"].get("appeal")]
    assert [p["payer"] for p in got["payers_with_appeals_and_no_fax_number"]] == no_number
    assert len(got["sent"]["failed_by_error"]) == 1 and got["sent"]["failed_by_error"][0]["n"] == 2


def test_the_faxes_page_as_counts_with_no_number_summary_or_patient(site):
    _faxes(site)
    results, blob = ask(site, [("payer_rules", {"view": "faxes"})])
    (err, got), = results
    assert not err, got
    check_faxes(site, got)
    found = leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS + PLANTED)
    assert not found, found


def test_a_payers_rules_on_the_serverless_dashboard_copy(site):
    _faxes(site)
    _lessons(site)
    served(site)
    results, blob = ask(site, [("payer_rules", {"view": "faxes"}), ("payer_rules", {"view": "lessons"}),
                                ("payer_rules", {"payer": "Anthem / BCBS", "request": "corrected_claim"})])
    (e1, fx), (e2, les), (e3, route) = results
    assert not any((e1, e2, e3))
    check_faxes(site, fx)
    page = site.c.get("/api/lessons").json()
    assert les["notes_fell_short"] == page["n"] == 3 and [g["code"] for g in les["codes"]] == [g["code"] for g in page["codes"]]
    assert route["variants"] and route["request_label"] == "Corrected claim"
    assert not leaks(blob, PATIENT_SECRETS + CLAIM_SECRETS + PLANTED)


@pytest.mark.parametrize("args", [{"view": "everything"}, {"view": "route"}, {"payer": "Anthem / BCBS", "request": "a_letter"},
                                  {"view": "why_unpaid", "payer": "Anthem / BCBS"}, {"view": "why_unpaid", "payer": "Anthem / BCBS", "code": "99214; DROP"},
                                  {"view": "route", "payer": "x" * 500}, {"view": "lessons", "code": "\x00"}])
def test_a_bad_payer_question_is_told_to_the_model(site, args):
    (err, got), = ask(site, [("payer_rules", args)])[0]
    assert err is True and got["error"]


# ------------------------------------------------------------------------------------------------------ the clinicians
ROW_SAME = ("clinic_days", "days_any", "days_per_week", "patients", "patients_per_week", "visits", "new_visits", "est_visits", "proc_only",
            "other_contacts", "new_share", "new_per_day", "path_only", "radiation", "biopsy_patients", "biopsy_lesions", "biopsied_per_100_patients",
            "lesions_per_biopsied_patient", "lesions_per_clinic_day", "path_read_share", "est_high_share", "new_high_share",
            "est_alone_high_share", "allowed_share_of_charge", "medicare_share", "biopsied_per_100_medicare", "biopsied_per_100_other", "panel",
            "panel_month", "kept_share", "kept_est_share", "kept_same_share", "new_back_365", "new_back_90", "return_visits_per_new",
            "cancer_per_100_biopsied", "downcoded_per_100_visits", "name", "role", "tier", "kind", "clinic_days_no_state")
ROW_CENTS = {"charges": "charge_cents", "allowed": "allowed_cents", "insurer_paid": "paid_cents", "clinic_allowed": "clinic_allowed_cents",
             "path_generated": "path_generated_cents", "product_allowed": "product_allowed_cents", "allowed_per_patient": "allowed_per_patient",
             "path_generated_per_patient": "path_generated_per_patient", "allowed_per_clinic_day": "allowed_per_clinic_day"}
CLINIC_SECRETS = ("PATIENT0", "TWICE", "TINA", "M000001", "M000002", "CB0000001", "CB0000101", "2026-03-02", "2026-03-03", "2026-03-04",
                  "2026-03-05", "2026-03-27", "2026-04-10", "2026-04-20", "2026-03-20", "2026-03-22", "2026-03-25", "2026-04-05", "2026-05-01")


def check_overview(clinic, got, query="from=2026-03&to=2026-04"):
    page = clinic.c.get(f"/api/activity/overview?{query}").json()
    assert page["ready"] and [p["id"] for p in got["providers"]] == [p["provider_id"] for p in page["providers"]]
    for g, w in zip(got["providers"], page["providers"]):
        assert {k: g[k] for k in ROW_SAME} == {k: w[k] for k in ROW_SAME}
        assert {k: g[k] for k in ROW_CENTS} == {k: (dollars(w[c]) if w[c] is not None else None) for k, c in ROW_CENTS.items()}
        assert g["per_clinic_day"] == {k: w["per_day"][k] for k in ("median", "p25", "p75", "mean", "max")}
        assert g["visit_levels"] == w["levels"] and g["downcoded"] == {"items": w["downcoded"]["n"], "dollars": dollars(w["downcoded"]["cents"])}
        assert [(x["family"], x["label"], x["items"], x["allowed"]) for x in g["families"]] == \
            [(x["family"], x["label"], x["items"], dollars(x["allowed_cents"])) for x in w["families"]]
        assert {k: (v["encounters"], v["allowed"]) for k, v in g["payers"].items()} == \
            {k: (v["encounters"], dollars(v["allowed_cents"])) for k, v in w["payers"].items()}
        assert [(x["state"], x["clinic_days"], x["per_clinic_day"]) for x in g["by_state"]] == [(x["place"], x["clinic_days"], x["per_day"]) for x in w["places"]]
    assert got["unassigned_share"] == page["unassigned_share"] and got["clinic_day_min"] == page["clinic_day_min"]
    assert [m["month"] for m in got["incomplete_months"]] == [m["month"] for m in page["incomplete_months"]]
    rc = page["recall"]
    assert (got["recall"]["cancer_patients"], got["recall"]["overdue_12"], got["recall"]["overdue_18"]) == (rc["cancer_patients"], rc["overdue_12"], rc["overdue_18"])
    assert [(r["name"], r["overdue_12"]) for r in got["recall"]["by_provider"]] == [(r["name"], r["overdue_12"]) for r in rc["by_provider"]]
    assert "patient payments are not in it" in got["basis"]
    return page


def test_the_clinicians_are_the_providers_tabs_own_figures(clinic):
    from tests.test_activity import ANN, BOB
    results, blob = ask(clinic, [("providers", {"from": "2026-03", "to": "2026-04"}), ("providers", {"who": "bravo", "from": "2026-03", "to": "2026-04"})])
    (e1, got), (e2, bob) = results
    assert not e1 and not e2
    page = check_overview(clinic, got)
    assert [p["id"] for p in got["providers"]] == [ANN, BOB] and [p["id"] for p in bob["providers"]] == [BOB]
    assert bob["providers"][0] == got["providers"][1] and bob["not_a_clinician"] is None
    assert [(r["name"], r["patients"]) for r in got["not_a_clinician"]] == [(r["name"], r["patients"]) for r in page["unassigned"]]
    assert not leaks(blob, CLINIC_SECRETS)


def test_the_trend_the_recent_weeks_and_one_clinicians_detail(clinic):
    from tests.test_activity import ANN
    results, blob = ask(clinic, [("providers", {"view": "trend", "by": "month"}), ("providers", {"view": "trend", "metric": "per_day"}),
                                 ("providers", {"view": "recent"}), ("provider", {"who": "Alpha", "from": "2026-03", "to": "2026-04"})])
    (e1, tr), (e2, per), (e3, rc), (e4, det) = results
    assert not any((e1, e2, e3, e4))
    page = clinic.c.get("/api/activity/trend?by=month").json()
    assert [p["period"] for p in tr["periods"]] == [p["period"] for p in reversed(page["periods"])]
    for g, w in zip(tr["providers"], page["providers"]):
        want = list(reversed(w["series"]))
        assert [(s or {}).get("patients") for s in g["series"]] == [(s or {}).get("patients") for s in want]
        assert [(s or {}).get("allowed") for s in g["series"]] == [dollars(s["allowed_cents"]) if s else None for s in want]
    quarters = clinic.c.get("/api/activity/trend").json()
    assert per["by"] == "quarter" and per["metric_words"]["per_day"]["label"] == "Patients per clinic day"
    assert [list(s) for p in per["providers"] for s in p["series"] if s] == [["clinic_days", "per_day"]] * sum(
        1 for p in quarters["providers"] for s in p["series"] if s)
    recent = clinic.c.get("/api/activity/recent").json()
    assert [(p["name"], p["patients_per_day"], p["clinic_days"], p["days_waiting"]) for p in rc["providers"]] == \
        [(p["provider"], p["patients_per_day"], p["clinic_days"], p["days_waiting"]) for p in recent["providers"]]
    assert rc["providers"][0]["charges_per_day"] == dollars(recent["providers"][0]["charges_per_day_cents"])
    assert rc["providers"][0]["visit_to_bill_days"]["median"] == recent["providers"][0]["lag"]["median"]
    assert rc["counted_to_days_ago"] == -days(recent["counted_to"]) and rc["providers"][0]["offices"] == recent["providers"][0]["offices"]
    one_page = clinic.c.get(f"/api/activity/provider/{ANN}?from=2026-03&to=2026-04").json()
    assert det["provider"]["name"] == one_page["provider"]["name"] == "Alpha, Ann" and det["provider"]["id"] == ANN
    assert [m["month"] for m in det["months"]] == [m["month"] for m in reversed(one_page["months"])]
    assert [(m["patients"], m["allowed"]) for m in det["months"]] == [(m["patients"], dollars(m["allowed_cents"])) for m in reversed(one_page["months"])]
    assert [(c["code"], c["items"], c["allowed"], c["insurer_paid"]) for c in det["codes"]] == \
        [(c["code"], c["items"], dollars(c["allowed_cents"]), dollars(c["paid_cents"])) for c in one_page["codes"]]
    assert [(p["kind"], p["encounters"], p["allowed"]) for p in det["payers"]] == \
        [(p["payer_kind"], p["encounters"], dollars(p["allowed_cents"])) for p in one_page["payers"]]
    assert det["weekdays"] == [{"day": w["day"], "clinic_days": w["clinic_days"], "per_day": w["per_day"]} for w in one_page["weekdays"]]
    assert det["total_allowed"] == dollars(one_page["total_allowed_cents"]) and "Medicare's jurisdiction" in det["places"]
    assert not leaks(blob, CLINIC_SECRETS)


def test_the_clinicians_denial_rates_are_the_results_tabs(clinic):
    from remitwatch import results
    from tests.test_activity import ANN, BOB
    rows = [["2026-03", ANN, "Alpha, Ann", 10, 2, 150000, 30000], ["2026-04", ANN, "Alpha, Ann", 5, 1, 70000, 9000],
            ["2026-03", BOB, "Bravo, Bob", 4, 0, 90000, 0]]
    run_sql(clinic, "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (results.CLINICIAN_KEY, json.dumps(rows)))
    page = clinic.c.get("/api/results/denials/clinicians").json()["clinicians"]
    results_, blob = ask(clinic, [("providers", {"view": "denials"})])
    (err, got), = results_
    assert not err, got
    assert [(c["name"], c["answered_lines"], c["denied_lines"], c["line_rate"], c["billed"], c["denied"], c["dollar_rate"]) for c in got["clinicians"]] == \
        [(c["name"], c["answered"], c["denied"], c["line_rate"], dollars(c["billed_cents"]), dollars(c["denied_cents"]), c["dollar_rate"]) for c in page]
    assert [m["month"] for m in got["clinicians"][0]["months"]] == ["2026-04", "2026-03"]
    assert '"npi"' not in json.dumps(got) and ANN not in json.dumps(got)


def test_the_clinicians_figures_answer_everyone_in_ask_while_the_tab_keeps_its_password(clinic):
    """The Providers tab and the clinicians' denial rates open with the owner's password; Ask answers them for anyone
    signed in, whatever password comes with the question (the owner's decision of 7 Dec 2026: "Ask shouldn't be locked to
    Owners"), with the same figures either way."""
    clinic.mp.setattr(clinic.api, "OWNER_PASSWORD", OWNER_PW)
    calls = [("providers", {"from": "2026-03", "to": "2026-04"}), ("providers", {"view": "trend"}), ("providers", {"view": "recent"}),
             ("providers", {"view": "denials"}), ("provider", {"who": "ann"})]
    for path in ("/api/activity/overview", "/api/activity/trend", "/api/activity/recent", "/api/results/denials/clinicians"):
        assert clinic.c.get(path).status_code == 403 and clinic.c.get(path, headers=OWNER).status_code == 200
    answers = []
    for headers in (None, {"X-Owner-Password": "not-the-password"}, OWNER):
        got, blob = ask(clinic, calls, headers)
        assert [e for e, _ in got] == [False] * 5 and len(got[0][1]["providers"]) == 2, got
        assert "ALPHA" in blob.upper() and "BRAVO" in blob.upper()
        answers.append([g for _, g in got])
    assert answers[0] == answers[1] == answers[2]


def test_the_clinicians_on_the_serverless_dashboard_copy(clinic):
    from tests.test_activity import ANN
    served(clinic)
    results, blob = ask(clinic, [("providers", {"from": "2026-03", "to": "2026-04"}), ("provider", {"who": ANN, "from": "2026-03", "to": "2026-04"})])
    (e1, got), (e2, det) = results
    assert not e1 and not e2
    check_overview(clinic, got)
    one_page = clinic.c.get(f"/api/activity/provider/{ANN}?from=2026-03&to=2026-04").json()
    assert [m["patients"] for m in det["months"]] == [m["patients"] for m in reversed(one_page["months"])]
    assert not leaks(blob, CLINIC_SECRETS)


@pytest.mark.parametrize("call", [("providers", {"view": "everyone"}), ("providers", {"from": "March"}), ("providers", {"to": "2026-13"}),
                                  ("providers", {"who": "nobody here"}), ("providers", {"view": "trend", "by": "week"}),
                                  ("providers", {"view": "trend", "metric": "happiness"}), ("provider", {"who": ""}),
                                  ("provider", {"who": "nobody here"}), ("provider", {"who": "a", "from": "2026-1"})])
def test_a_bad_clinician_question_is_told_to_the_model(clinic, call):
    (err, got), = ask(clinic, [call])[0]
    assert err is True and got["error"]


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_a_clinician_named_before_the_provider_tables_are_built_is_told_the_tabs_words(site, host):
    """Before the provider tables are built (a store before the run that builds them, a dashboard copy before the tidy
    pass), the Providers tab says they are built by the next analysis run. A question that names a clinician says the
    same: the tab's readiness comes before the name is looked up (the review of 7 Dec 2026: the look-up read a table not
    there yet, and the whole question failed with a 502)."""
    if host == "serverless":
        served(site)
    out, err = site.chat.run_tool("providers", {}, {"files": []})
    assert err and "built by the next analysis run" in out["error"], out
    results, _blob = ask(site, [("providers", {"who": "ann"}), ("provider", {"who": "ann"}), ("providers", {"view": "overview", "who": "x"})])
    assert [(e, g.get("error")) for e, g in results] == [(True, out["error"])] * 3


@pytest.mark.parametrize("call,view,extra", [
    (("providers", {"view": "trend", "who": "ann"}), "trend", "who"),
    (("providers", {"view": "trend", "from": "2026-01", "to": "2026-02"}), "trend", "from, to"),
    (("providers", {"view": "recent", "who": "ann"}), "recent", "who"), (("providers", {"view": "denials", "from": "2026-03"}), "denials", "from"),
    (("providers", {"view": "overview", "metric": "per_day"}), "overview", "metric"), (("providers", {"by": "month"}), "overview", "by"),
    (("payer_rules", {"view": "faxes", "payer": "Humana"}), "faxes", "payer"),
    (("payer_rules", {"view": "lessons", "payer": "Anthem / BCBS"}), "lessons", "payer"),
    (("payer_rules", {"view": "why_unpaid", "payer": "Humana", "code": "17110", "request": "corrected_claim"}), "why_unpaid", "request"),
    (("payer_rules", {"payer": "Humana", "code": "17110"}), "route", "code")])
def test_an_input_a_view_does_not_take_is_named_never_dropped(clinic, call, view, extra):
    """A view answers only for the inputs it takes. The trend, the recent weeks and the denial rates are every
    clinician's over every period, and the Faxes page and the lessons are every payer's: a clinician, months or a payer
    given to them would read as that one's figures, so the call is told in words, as ask_rates and ask_money tell theirs
    (the review of 7 Dec 2026: they answered with the figures of the call without them and said nothing)."""
    (err, got), = ask(clinic, [call])[0]
    assert err is True and got["error"].startswith(f"The {view} view does not take {extra}; it takes "), got


def test_item_and_a_payers_rules_before_the_first_analysis_say_so_in_words(tmp_path, monkeypatch, register):
    """Before the first analysis a server's store file holds no table yet (the review of 7 Dec 2026: item and payer_rules
    read the items' table, sqlite3.OperationalError escaped run_tool and the question failed with a 502). Each says in
    words that nothing is analysed yet, as Today does; a reason code's meaning needs no store and still answers; and
    the empty dashboard copy a serverless host starts from answers too."""
    import remitwatch.api as api_mod
    from remitwatch import api_chat, cloud
    from remitwatch.api_chat import NOT_ANALYSED
    db = str(tmp_path / "bare.sqlite")
    sqlite3.connect(db).close()
    monkeypatch.setattr(api_mod, "DB_PATH", db)
    _chat_env(monkeypatch, api_mod)
    site = types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, mod=register, mp=monkeypatch, db=db, tmp=tmp_path)
    calls = [("item", {"id": "ab" * 12}), ("item", {"id": "ab" * 12, "part": "route"}), ("payer_rules", {"payer": "Humana"}),
             ("payer_rules", {"payer": "Humana", "request": "corrected_claim"}),
             ("payer_rules", {"view": "why_unpaid", "payer": "Humana", "code": "17110"}), ("payer_rules", {"view": "lessons"}),
             ("payer_rules", {"view": "faxes"})]
    results, _blob = ask(site, calls + [("item", {"code": "CO-197"})])
    assert [(e, g.get("error")) for e, g in results[:-1]] == [(True, NOT_ANALYSED)] * len(calls)
    assert results[-1][0] is False and results[-1][1]["reason"]["code"] == "197"
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    results, _blob = ask(site, calls)
    assert len(results) == len(calls) and all(not e or g["error"] for e, g in results)


def test_why_a_payer_does_not_pay_a_code_on_items_with_no_code_columns_is_refused_in_words(site):
    """An items' table that names no code column (a store whose analysis has not written them) has nothing to look the
    code up in: the view says so in words, never a query with an empty condition (a syntax error, a failed question)."""
    run_sql(site, "CREATE TABLE findings_kept AS SELECT * FROM findings")
    run_sql(site, "DROP TABLE findings")
    run_sql(site, "CREATE TABLE findings (finding_id TEXT, payer_group TEXT, status TEXT, shortfall_cents INTEGER, stale INTEGER)")
    run_sql(site, "INSERT INTO findings SELECT finding_id, payer_group, status, shortfall_cents, stale FROM findings_kept")
    (err, got), = ask(site, [("payer_rules", {"view": "why_unpaid", "payer": "Anthem / BCBS", "code": "99214"})])[0]
    assert err is True and got["error"] == __import__("remitwatch.api_chat", fromlist=["x"]).NOT_ANALYSED


def test_the_tools_ask_had_still_answer_as_they_did(clinic):
    """What tests/test_chat.py asks of the providers and provider tools holds with these in their place: the same ids,
    names, visits and dollars, and the words that say patient payments are not in the collections."""
    from tests.test_activity import ANN, BOB
    results, _blob = ask(clinic, [("providers", {"from": "2026-03", "to": "2026-04"}), ("provider", {"who": "ann", "from": "2026-03", "to": "2026-04"})])
    (e1, got), (e2, det) = results
    page = clinic.c.get("/api/activity/overview?from=2026-03&to=2026-04").json()
    want = {p["provider_id"]: p for p in page["providers"]}
    assert not e1 and not e2 and [p["id"] for p in got["providers"]] == [ANN, BOB]
    for p in got["providers"]:
        w = want[p["id"]]
        assert p["name"] == w["name"] and p["visits"] == w["visits"]
        assert (p["charges"], p["allowed"], p["insurer_paid"]) == tuple(dollars(w[k]) for k in ("charge_cents", "allowed_cents", "paid_cents"))
    assert "patient payments are not in it" in got["basis"]
    assert det["provider"]["name"] == clinic.c.get(f"/api/activity/provider/{ANN}?from=2026-03&to=2026-04").json()["provider"]["name"]


# ------------------------------------------------------------- the Providers tab as the tab opens it (8 Dec 2026)
def _owner_get(site, path):
    site.mp.setattr(site.api, "OWNER_PASSWORD", "")
    return site.c.get(path, headers=H).json()


@pytest.mark.parametrize("today", [None, "2027-01-10"])
@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_providers_months_when_none_are_named_are_the_tabs(clinic, host, today):
    """The tab opens on "last 12 complete months" (providers.js preset 'year': GET /api/activity/overview with no months,
    activity.coverage's default window), and a clinician's detail with the overview's months. Ask's providers and
    provider took January of this year to this month instead: none of the tab's choices, and in January no complete month
    at all."""
    from tests.test_activity import ANN
    if today:
        import datetime as _dt

        from remitwatch import runtime
        clinic.mp.setattr(runtime, "_utc_now", lambda: _dt.datetime.fromisoformat(today + "T17:00:00+00:00"))
    if host == "serverless":
        served(clinic)
    page = _owner_get(clinic, "/api/activity/overview")
    assert page["ready"] and page["from"] and page["to"]
    got = one(clinic, "providers", {})
    assert (got["from"], got["to"]) == (page["from"], page["to"]), ((got["from"], got["to"]), (page["from"], page["to"]))
    want = {p["provider_id"]: p for p in page["providers"]}
    assert [p["id"] for p in got["providers"]] == list(want)
    for p in got["providers"]:
        w = want[p["id"]]
        assert (p["patients"], p["patients_per_week"], p["days_per_week"], p["clinic_days"]) == \
            (w["patients"], w["patients_per_week"], w["days_per_week"], w["clinic_days"]), p["name"]
    detail = _owner_get(clinic, f"/api/activity/provider/{ANN}?from={page['from']}&to={page['to']}")
    mine = one(clinic, "provider", {"who": "ann"})
    assert (mine["from"], mine["to"]) == (detail["from"], detail["to"]) and mine["total_allowed"] == dollars(detail["total_allowed_cents"])
    assert "last 12 complete months" in json.dumps([t for t in clinic.chat.TOOLS if t["name"] in ("providers", "provider")])


def test_the_providers_overview_says_the_tabs_words_beside_its_figures(clinic):
    """The tab heads other_contacts "Post-op and nurse contacts", with the tip that it holds post-operative checks,
    light-box sessions and staff injections, and its panel "What this cannot show" says the figures miss visits no insurer
    pays for. Ask's overview gave the bare keys, so a question about non-billable visits read a figure that also counts
    billable light-box sessions. Each word is the script's own (static/providers.js)."""
    import pathlib
    js = (pathlib.Path(clinic.api.__file__).with_name("static") / "providers.js").read_text(encoding="utf-8").replace("\\'", "'")
    mod = clinic.mod
    for key, (head, tip) in mod.COLUMN_WORDS.items():
        assert head in js and (tip is None or tip in js), key
    assert all(w in js for w in mod.TABLE_NOTES + mod.CANNOT_SHOW)
    got = one(clinic, "providers", {"from": "2026-03", "to": "2026-04"})
    words = got["words"]
    assert words["columns"]["other_contacts"] == {"column": "Post-op and nurse contacts", "tip": mod.COLUMN_WORDS["other_contacts"][1]}
    assert "light-box session or an injection given by staff" in words["columns"]["other_contacts"]["tip"]
    assert any("Visits no insurer pays for" in w for w in words["what_this_cannot_show"])
    assert "Shares are left blank under 30 visits." in words["notes"]
    assert set(words["columns"]) <= set(got["providers"][0])
    detail = one(clinic, "provider", {"who": "ann", "from": "2026-03", "to": "2026-04"})
    assert any("Visits no insurer pays for" in w for w in detail["what_this_cannot_show"])


FULL_WIDTH_2026 = "２０２６"


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_a_month_or_a_year_in_other_digits_is_refused_never_answered_with_zeros(clinic, host):
    """api_chat.MONTH and ask_rates.YEAR wrote a digit as \\d, which takes any Unicode digit: a month in full-width digits
    (as an East Asian keyboard types it) passed, then matched none of the store's months, and the tools answered with
    zeros for a year the pages hold figures for. The pages' own MONTH_PATTERN is [0-9]."""
    if host == "serverless":
        served(clinic)
    plain = one(clinic, "providers", {"from": "2026-01", "to": "2026-12"})
    assert plain["providers"], plain
    wide = {"from": FULL_WIDTH_2026 + "-01", "to": FULL_WIDTH_2026 + "-12"}
    for name, args in (("providers", wide), ("provider", dict(wide, who=plain["providers"][0]["name"])),
                       ("breakdown", {"view": "breakdown", "by": "month", "month_from": wide["from"]}),
                       ("payments", {"view": "payments_by_month", "from": wide["from"], "to": wide["to"]}),
                       ("rates", {"view": "contracts_table", "year": "20２６"}),
                       ("collections", {"from": wide["from"]})):
        out, err = clinic.chat.run_tool(name, args, {"files": []})
        assert err is True and ("YYYY-MM" in out["error"] or "four digits" in out["error"] or "YYYY" in out["error"]), (host, name, out)
