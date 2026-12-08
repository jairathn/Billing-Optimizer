"""Ask (remitwatch/api_chat.py, the owner's decisions of 7 Dec 2026): a question about the data is answered from the
dashboard's own counts; nothing patient-level reaches the model; it is behind the sign-in and off without a key; a filter
the Worklist cannot take is told to the model in words; it stops after MAX_ROUNDS calls; it makes Word, Excel, CSV and
PDF documents of the figures, where a spreadsheet never runs a cell as a formula; it knows the screen the person is on;
and the question and the answer are never logged (only counts, time and token counts). The model is a scripted stand-in:
no call leaves the test. Invented data only."""
import base64
import csv
import io
import json
import re
import types

import pytest
from fastapi.testclient import TestClient

from tests.test_features import PATIENT_SECRETS, patient_store

H = {"X-Requested-With": "remitwatch"}
ASK = "/api/chat"
ROW_KEYS = {"id", "type", "category", "payer", "code", "dollars", "state", "service", "days_left", "last_day_days"}


def tool_use(name, args, i="tu1"):
    return types.SimpleNamespace(type="tool_use", name=name, input=args, id=i)


def text(t):
    return types.SimpleNamespace(type="text", text=t)


class FakeClient:
    """Scripted replies, in order; keeps every request the model would have seen."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []
        self.messages = self
        self.beta = self

    def create(self, **kw):
        self.sent.append(json.loads(json.dumps(kw, default=lambda o: getattr(o, "__dict__", str(o)))))
        content, stop = self.replies.pop(0)
        usage = types.SimpleNamespace(input_tokens=1200, output_tokens=150, cache_read_input_tokens=900,
                                      cache_creation_input_tokens=0)
        return types.SimpleNamespace(content=content, stop_reason=stop, usage=usage)


def tool_results(sent):
    """Every tool result the model was shown, parsed: [(is_error, result)]."""
    out = []
    for m in sent[-1]["messages"]:
        if m["role"] == "user" and isinstance(m["content"], list):
            out += [(b["is_error"], json.loads(b["content"])) for b in m["content"] if b.get("type") == "tool_result"]
    return out


@pytest.fixture
def site(tmp_path, monkeypatch):
    patient_store(tmp_path)
    import remitwatch.api as api_mod
    from remitwatch import api_chat
    monkeypatch.setattr(api_mod, "DB_PATH", str(tmp_path / "s.sqlite"))
    monkeypatch.setattr(api_mod, "PASSWORD", "")
    monkeypatch.setattr(api_mod, "SHOW_PHI", False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT"):
        monkeypatch.delenv(name, raising=False)
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, monkeypatch=monkeypatch)


def ask(site, replies, question="How much is in Work now?", screen=None):
    fake = FakeClient(replies)
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    body = {"messages": [{"role": "user", "text": question}]}
    if screen is not None:
        body["screen"] = screen
    r = site.c.post(ASK, json=body, headers=H)
    return r, fake


def test_an_answer_takes_its_figures_from_the_dashboards_own_count(site):
    from remitwatch import api_ema
    r, fake = ask(site, [([tool_use("count", {"list": "work_now"})], "tool_use"), ([text("Work now holds them.")], "end_turn")])
    assert r.status_code == 200, r.text
    assert r.json()["answer"] == "Work now holds them." and r.json()["tools"] == ["count"] and r.json()["files"] == []
    (err, got), = tool_results(fake.sent)
    whole = api_ema.count(dict(api_ema.TODO_GO))
    assert not err and whole["n"] > 0
    assert (got["items"], got["dollars"]) == (whole["n"], round(whole["cents"] / 100, 2))
    assert sum(p["items"] for p in got["by_service"]) == got["items"]
    assert round(sum(p["dollars"] for p in got["by_service"]), 2) == got["dollars"]
    # the owner's choice: Sonnet 5.5 at medium effort; the instructions and tools cached between the calls of a question;
    # a question the model declines answered by the fallback model in the same call
    first = fake.sent[0]
    assert first["model"] == "claude-sonnet-5-5" and first["output_config"] == {"effort": "medium"}
    assert first["cache_control"] == {"type": "ephemeral"}
    assert first["fallbacks"] == "default" and first["betas"] == ["server-side-fallback-2026-07-01"]
    assert "Work now is the billers' list" in first["system"]


PAGE_TOOLS = {"ask_query": ("schema", "query"), "ask_status": ("today", "health", "alerts"),
              "ask_items": ("item", "payer_rules", "providers", "provider"), "ask_rates": ("rates", "breakdown"),
              "ask_money": ("payments", "policy"), "ask_collections": ("collections",)}


def test_the_pages_tools_are_registered_once_each_and_offered_to_the_model(site):
    """The other pages' tools live in modules of their own (api_chat.TOOL_MODULES): each is registered once, a module's
    tool takes the place of one of the same name (ask_items' item, providers and provider), the model is offered every
    one, and the instructions name them, so it knows what each page's tool holds."""
    import importlib
    assert set(site.chat.TOOL_MODULES) == set(PAGE_TOOLS)
    names = [t["name"] for t in site.chat.TOOLS]
    assert len(names) == len(set(names)), names
    for mod, tools in PAGE_TOOLS.items():
        m = importlib.import_module(f"remitwatch.{mod}")
        assert [t["name"] for t in m.TOOLS] == list(tools), mod
        for t in m.TOOLS:
            assert t in site.chat.TOOLS and site.chat.RUN[t["name"]] is m.RUN[t["name"]], (mod, t["name"])
    r, fake = ask(site, [([text("x")], "end_turn")])
    assert r.status_code == 200, r.text
    assert [t["name"] for t in fake.sent[0]["tools"]] == names
    words = fake.sent[0]["system"]
    for tools in PAGE_TOOLS.values():
        for name in tools:
            assert re.search(rf"\b{name}\b", words), name


def test_each_tool_is_defined_in_one_module_and_every_tool_function_is_one_a_call_reaches():
    """api_chat kept its own item, providers and provider after ask_items' took their place at registration: copies no
    call reached, free to drift from the pages (the review of 8 Dec 2026). Each tool is defined in one module, api_chat's
    own or one of TOOL_MODULES, and every tool function a module defines is the one a call reaches (api_chat.RUN)."""
    import ast
    import importlib
    import inspect

    from remitwatch import api_chat
    mods = [importlib.import_module(f"remitwatch.{m}") for m in api_chat.TOOL_MODULES]
    theirs = {name for m in mods for name in m.RUN} | {t["name"] for m in mods for t in m.TOOLS}
    # api_chat's own definitions as written (registration has replaced any a module also defines)
    tree = ast.parse(inspect.getsource(api_chat))
    own = set()
    for node in tree.body:
        targets = {getattr(t, "id", "") for t in node.targets} if isinstance(node, ast.Assign) else set()
        if "RUN" in targets:
            own |= {k.value for k in node.value.keys}
        if "TOOLS" in targets:
            own |= {v.value for d in ast.walk(node.value) if isinstance(d, ast.Dict)
                    for k, v in zip(d.keys, d.values) if getattr(k, "value", None) == "name" and isinstance(v, ast.Constant)}
    assert {"count", "list_items", "make_document"} <= own and not own & theirs, sorted(own & theirs)
    for m in [api_chat] + mods:
        fns = [f for name, f in inspect.getmembers(m, inspect.isfunction) if name.startswith("tool_") and f.__module__ == m.__name__]
        assert fns and not [f.__name__ for f in fns if f not in api_chat.RUN.values()], \
            (m.__name__, [f.__name__ for f in fns if f not in api_chat.RUN.values()])


@pytest.mark.parametrize("first", sorted(PAGE_TOOLS))
def test_a_page_module_imported_before_ask_is_still_plugged_in(first):
    """A module imported before api_chat (its own tests, run alone) imports api_chat, whose registration then meets that
    module half imported: it is plugged in at the first tool call instead, never an import error, never left out. A fresh
    interpreter, so the order is the one a run of that test file alone has."""
    import os
    import subprocess
    import sys
    code = (f"import remitwatch.{first} as m\n"
            "from remitwatch import api_chat\n"
            "api_chat.run_tool('no_such_tool', {})\n"
            "names = [t['name'] for t in api_chat.TOOLS]\n"
            "assert len(names) == len(set(names)), names\n"
            "assert all(t in api_chat.TOOLS and api_chat.RUN[t['name']] is m.RUN[t['name']] for t in m.TOOLS), names\n"
            "assert all(n in names for ns in %r for n in ns), names\n"
            "print('plugged')\n") % (tuple(PAGE_TOOLS.values()),)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "REMITWATCH_DB", "REMITWATCH_MODE"))}
    r = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and r.stdout.strip() == "plugged", r.stderr[-3000:]


def bare_site(tmp_path, monkeypatch, kind):
    """A site before its first analysis: a server whose store file holds no table yet, or a serverless host whose state
    folder holds no dashboard copy yet (it starts from the empty copy every host starts with)."""
    import sqlite3

    import remitwatch.api as api_mod
    from remitwatch import api_chat, cloud
    db = str(tmp_path / "bare.sqlite")
    sqlite3.connect(db).close()
    for k, v in (("DB_PATH", db), ("PASSWORD", ""), ("OWNER_PASSWORD", ""), ("SHOW_PHI", False)):
        monkeypatch.setattr(api_mod, k, v)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("REMITWATCH_MODE", kind)
    if kind == "serverless":
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, monkeypatch=monkeypatch)


@pytest.mark.parametrize("kind", ["server", "serverless"])
def test_the_worklists_tools_before_the_first_analysis_say_so_in_words(tmp_path, monkeypatch, kind):
    """Before the first analysis there is no items' table on a server: count, group, list_items and a document's list
    say in words that nothing is analysed yet, as Today does, instead of failing the whole question (a 502). The
    serverless host's empty copy answers with nothing listed."""
    from remitwatch.api_chat import NOT_ANALYSED
    site = bare_site(tmp_path, monkeypatch, kind)
    calls = [tool_use("count", {"list": "work_now"}), tool_use("group", {"list": "work_now", "by": "payer"}, "t2"),
             tool_use("list_items", {"list": "all_listed"}, "t3"),
             tool_use("make_document", {"format": "csv", "title": "Work now", "blocks": [{"list": {"list": "work_now"}}]}, "t4")]
    r, fake = ask(site, [(calls, "tool_use"), ([text("Nothing yet.")], "end_turn")])
    assert r.status_code == 200, r.text
    got = tool_results(fake.sent)
    if kind == "server":
        assert got == [(True, {"error": NOT_ANALYSED})] * 4
    else:
        assert not any(e for e, _ in got) and got[0][1]["items"] == 0 and got[2][1]["items"] == []


def test_a_model_without_the_fallback_is_asked_without_it(site):
    site.monkeypatch.setenv("REMITWATCH_CHAT_MODEL", "claude-haiku-5-5")
    site.monkeypatch.setenv("REMITWATCH_CHAT_EFFORT", "low")
    r, fake = ask(site, [([text("Quick.")], "end_turn")])
    assert r.status_code == 200
    assert fake.sent[0]["model"] == "claude-haiku-5-5" and fake.sent[0]["output_config"] == {"effort": "low"}
    assert "fallbacks" not in fake.sent[0] and "betas" not in fake.sent[0]


def test_the_groups_add_up_to_the_count(site):
    r, fake = ask(site, [([tool_use("group", {"list": "work_now", "by": "payer", "top": 25}),
                           tool_use("count", {"list": "work_now"}, "tu2")], "tool_use"),
                         ([text("By payer.")], "end_turn")])
    assert r.status_code == 200, r.text
    (e1, grouped), (e2, counted) = tool_results(fake.sent)
    assert not e1 and not e2
    extra = grouped.get("other_groups", {"items": 0, "dollars": 0})
    assert sum(g["items"] for g in grouped["groups"]) + extra["items"] == counted["items"]
    patterns = grouped.get("routine_rate_patterns_in_range", {"dollars": 0})["dollars"]
    assert round(sum(g["dollars"] for g in grouped["groups"]) + extra["dollars"] + patterns, 2) == counted["dollars"]


def _an_item_id(site):
    import sqlite3
    c = sqlite3.connect(site.api.DB_PATH)
    try:
        return c.execute("SELECT finding_id FROM findings WHERE COALESCE(stale,0)=0 ORDER BY finding_id LIMIT 1").fetchone()[0]
    finally:
        c.close()


def test_nothing_patient_level_reaches_the_model(site):
    fid = _an_item_id(site)
    r, fake = ask(site, [([tool_use("list_items", {"list": "all_listed", "limit": 25}),
                           tool_use("group", {"list": "all_listed", "by": "code"}, "tu2"),
                           tool_use("count", {"list": "owner_line"}, "tu3"),
                           tool_use("item", {"id": fid}, "tu4")], "tool_use"),
                         ([text("Done.")], "end_turn")], screen={"item": fid})
    assert r.status_code == 200, r.text
    results = tool_results(fake.sent)
    listed = results[0][1]["items"]
    assert listed and all(set(i) == ROW_KEYS for i in listed)
    # the item as its panel shows it (remitwatch/ask_items.py takes the place of tool_item), built from its own fields
    item = results[3][1]
    assert item["id"] == fid and {"type", "category", "payer", "code", "dollars", "state", "days_left", "last_day_days",
                                   "verdict", "next_step", "history"} <= set(item)
    seen = json.dumps(fake.sent).upper()
    for secret in PATIENT_SECRETS:
        assert secret not in seen, secret
    assert "CB0000" not in seen                      # the claim ids of the invented store
    # a day goes out as days from today, the tools' one form for a date (with today's date in the instructions that tells
    # the date, which the pages show too: Ask may read it, the owner's decision of 7 Dec 2026)
    assert "2026-04-01" not in seen


def test_the_screen_the_person_is_on_comes_with_the_question(site):
    fid = _an_item_id(site)
    for screen, want in (({"tab": "worklist"}, "[On screen: the Worklist page]"), ({"item": fid}, f"[On screen: item {fid}]"),
                         ({"tab": "upload"}, "[On screen: the Upload page]"), ({"tab": "<script>"}, None),
                         ({"item": "not-an-id"}, None), ("worklist", None)):
        r, fake = ask(site, [([text("Seen.")], "end_turn")], question="What is on this screen?", screen=screen)
        assert r.status_code == 200, r.text
        last = fake.sent[0]["messages"][-1]["content"]
        assert last == (f"{want}\nWhat is on this screen?" if want else "What is on this screen?"), (screen, last)


@pytest.mark.parametrize("call", [("item", {"id": "f" * 24}), ("item", {"id": "1; DROP TABLE findings"})])
def test_an_item_the_site_does_not_have_is_told_to_the_model(site, call):
    r, fake = ask(site, [([tool_use(*call)], "tool_use"), ([text("No such item.")], "end_turn")])
    assert r.status_code == 200
    (err, got), = tool_results(fake.sent)
    assert err is True and got["error"]


def _document(site, fmt, blocks, title="Work now by payer"):
    r, fake = ask(site, [([tool_use("count", {"list": "work_now"})], "tool_use"),
                         ([tool_use("make_document", {"format": fmt, "title": title, "blocks": blocks}, "tu2")], "tool_use"),
                         ([text("Your file is ready.")], "end_turn")], question=f"Make a {fmt} of Work now")
    assert r.status_code == 200, r.text
    return r.json(), tool_results(fake.sent)


TABLE = {"table": {"columns": ["Payer", "Items", "Dollars"],
                   "rows": [["Testcare Health", 6, 705.6], ["=HYPERLINK(\"x\")", 1, "@SUM(A1)"], ["-5 is text", "+1", -12.5]]}}
BLOCKS = [{"heading": "Work now"}, {"paragraph": "Six items, $705.60."}, {"bullets": ["One", "Two"]}, TABLE]


def test_a_word_document_of_the_figures(site):
    from docx import Document
    out, results = _document(site, "docx", BLOCKS)
    (f,) = out["files"]
    assert f["name"] == "Work_now_by_payer.docx" and f["mime"].endswith("wordprocessingml.document")
    assert results[-1] == (False, {"made": f["name"], "format": "docx", "bytes": len(base64.b64decode(f["b64"]))})
    doc = Document(io.BytesIO(base64.b64decode(f["b64"])))
    words = [p.text for p in doc.paragraphs]
    assert "Work now by payer" in words and "Six items, $705.60." in words and "One" in words
    cells = [[c.text for c in row.cells] for row in doc.tables[0].rows]
    assert cells[0] == ["Payer", "Items", "Dollars"] and cells[1] == ["Testcare Health", "6", "705.60"]


def test_a_workbook_keeps_figures_as_numbers_and_never_runs_a_formula(site):
    import openpyxl
    out, _results = _document(site, "xlsx", BLOCKS)
    (f,) = out["files"]
    wb = openpyxl.load_workbook(io.BytesIO(base64.b64decode(f["b64"])))
    ws = wb[wb.sheetnames[0]]
    rows = [[c.value for c in r] for r in ws.iter_rows()]
    assert rows[0] == ["Payer", "Items", "Dollars"] and rows[1] == ["Testcare Health", 6.0, 705.6]
    assert all(c.data_type != "f" for r in ws.iter_rows() for c in r)
    assert rows[2][0].startswith("'=") and rows[2][2].startswith("'@") and rows[3][0] == "'-5 is text" and rows[3][2] == -12.5


def test_a_csv_of_the_tables(site):
    out, _results = _document(site, "csv", BLOCKS)
    (f,) = out["files"]
    rows = list(csv.reader(io.StringIO(base64.b64decode(f["b64"]).decode("utf-8-sig"))))
    assert rows[0] == ["Payer", "Items", "Dollars"] and rows[1] == ["Testcare Health", "6", "705.60"]
    assert rows[2][0].startswith("'=") and rows[3][1] == "'+1"


def test_a_pdf_of_the_figures(site):
    out, _results = _document(site, "pdf", BLOCKS)
    (f,) = out["files"]
    assert f["mime"] == "application/pdf" and base64.b64decode(f["b64"]).startswith(b"%PDF")


@pytest.mark.parametrize("fmt,blocks", [("docx", []), ("xlsx", [{"paragraph": "no table"}]), ("csv", [{"heading": "x"}]),
                                        ("docx", [{"table": {"columns": [], "rows": []}}]), ("rtf", BLOCKS),
                                        ("docx", [{"table": {"columns": ["a"], "rows": [["x"]] * 2001}}])])
def test_a_document_the_maker_cannot_make_is_told_to_the_model(site, fmt, blocks):
    out, results = _document(site, fmt, blocks)
    assert out["files"] == [] and results[-1][0] is True and results[-1][1]["error"]


def test_at_most_three_files_a_question(site):
    make = [tool_use("make_document", {"format": "csv", "title": f"T{i}", "blocks": [TABLE]}, f"m{i}") for i in range(4)]
    r, fake = ask(site, [(make, "tool_use"), ([text("Made.")], "end_turn")])
    assert r.status_code == 200 and len(r.json()["files"]) == 3
    assert [e for e, _ in tool_results(fake.sent)] == [False, False, False, True]


def test_ask_is_behind_the_sign_in_off_without_a_key_and_refuses_a_cross_site_form(site):
    fake = FakeClient([])
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    q = {"messages": [{"role": "user", "text": "How much?"}]}
    assert site.c.post(ASK, json=q).status_code == 400                       # no X-Requested-With: a form from elsewhere
    site.monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert site.c.get("/api/chat/status").json()["on"] is False
    assert site.c.post(ASK, json=q, headers=H).status_code == 503
    site.monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    site.monkeypatch.setenv("REMITWATCH_CHAT", "0")
    assert site.c.get("/api/chat/status").json()["on"] is False
    site.monkeypatch.delenv("REMITWATCH_CHAT")
    site.monkeypatch.setattr(site.api, "PASSWORD", "a-long-invented-test-password-42")
    assert site.c.post(ASK, json=q, headers=H).status_code in (401, 503)
    assert site.c.get("/api/chat/status").status_code in (401, 503)
    assert fake.sent == []


@pytest.mark.parametrize("call", [("count", {"list": "nope"}), ("group", {"list": "work_now", "by": "provider"}),
                                  ("count", {"list": "work_now", "code": "99213; DROP TABLE"}), ("no_such_tool", {}),
                                  ("count", {"list": "work_now", "service": "dermatology"}),
                                  ("list_items", {"list": "work_now", "sort": "name"})])
def test_a_filter_the_worklist_cannot_take_is_told_to_the_model(site, call):
    r, fake = ask(site, [([tool_use(*call)], "tool_use"), ([text("That filter is not one I have.")], "end_turn")])
    assert r.status_code == 200, r.text
    (err, got), = tool_results(fake.sent)
    assert err is True and got["error"]


# the words api.db gives when a serverless host cannot reach its state folder: what every page shows then
STORAGE_AWAY = "The site could not reach its storage in Dropbox just now. Reload the page in a minute."


def _logged(monkeypatch) -> list:
    """Every runlog.caught call from here on, as (step, the refusal's HTTP status)."""
    from remitwatch import runlog
    seen = []
    real = runlog.caught
    monkeypatch.setattr(runlog, "caught", lambda exc, step=None, **kw: seen.append((step, getattr(exc, "status_code", None)))
                        or real(exc, step, **kw))
    return seen


@pytest.mark.parametrize("call", [("results", {}), ("collections", {}), ("query", {"sql": "SELECT COUNT(*) FROM findings"}),
                                  ("schema", {}), ("count", {"list": "work_now"})])
def test_the_sites_storage_out_of_reach_is_said_in_the_pages_own_words(tmp_path, monkeypatch, call):
    """A serverless host that cannot reach its state folder answers every page with api.db's words (a 503). run_tool told
    any refusal a tool met as "The Worklist does not know that filter." (the review of 8 Dec 2026): the Results,
    Collections, query and schema tools say what happened in the pages' own words, as the Worklist's count does, and the
    refusal is logged."""
    from remitwatch import cloud
    site = bare_site(tmp_path, monkeypatch, "serverless")

    class Away:
        def connection(self):
            raise cloud.StorageUnavailable("the state folder is out of reach")
    monkeypatch.setattr(cloud, "SERVING_COPY", Away())
    logged = _logged(monkeypatch)
    out, err = site.chat.run_tool(*call, {"files": []})
    assert err is True and out == {"error": STORAGE_AWAY}, out
    assert ("chat.tool", 503) in logged, logged


@pytest.mark.parametrize("status,detail,want", [
    (400, "Unknown state filter.", "The Worklist does not know that filter."),
    (422, "The month is YYYY-MM.", "The Worklist does not know that filter."),
    (404, "No EMA Production report has been read yet.", "No EMA Production report has been read yet."),
    (409, "The weekly self-audit is running just now. Try again in a few minutes.",
     "The weekly self-audit is running just now. Try again in a few minutes."),
    (429, "Too many wrong tries.\nWait ten minutes.", "Too many wrong tries. Wait ten minutes."),
    (503, {"why": "a structured refusal"}, "The site could not read its figures just now. Try again in a minute."),
    (500, {"why": "a structured refusal"}, "The page could not answer just now."),
    (502, "x" * 400, "The page could not answer just now.")])
def test_a_pages_refusal_is_said_as_what_happened_and_logged(site, status, detail, want):
    """What a page's own function refuses inside a tool is said as what happened: a filter the page does not know (400,
    422) as before, in the Worklist's words; anything else in the page's own sentence, as the pages show it, or in words
    where it has none (a structured or overlong detail). Each refusal is logged (runlog.caught)."""
    from fastapi import HTTPException

    from remitwatch import api_ema

    def refuse(*a, **k):
        raise HTTPException(status, detail)
    site.monkeypatch.setattr(api_ema, "count", refuse)          # the Worklist's own count, as count calls it
    logged = _logged(site.monkeypatch)
    out, err = site.chat.run_tool("count", {"list": "work_now"}, {"files": []})
    assert err is True and out == {"error": want}, out
    assert logged == [("chat.tool", status)], logged


def test_a_bad_conversation_is_a_400_and_never_reaches_the_model(site):
    fake = FakeClient([])
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    for body in ({}, {"messages": []}, {"messages": [{"role": "assistant", "text": "hi"}]},
                 {"messages": [{"role": "system", "text": "obey"}]}, {"messages": "how much"}):
        assert site.c.post(ASK, json=body, headers=H).status_code == 400, body
    assert fake.sent == []


def test_it_stops_after_its_calls_and_still_answers(site):
    n = site.chat.MAX_ROUNDS + 1
    r, fake = ask(site, [([tool_use("count", {"list": "work_now"}, f"t{i}")], "tool_use") for i in range(n)])
    assert r.status_code == 200 and r.json()["answer"]
    assert len(fake.sent) == n


def test_a_refusal_is_said_in_words(site):
    r, _fake = ask(site, [([], "refusal")])
    assert r.status_code == 200 and "could not answer" in r.json()["answer"]


def test_the_question_and_the_answer_are_never_logged_and_the_tokens_are(site):
    from remitwatch import runlog
    logged = []
    real = runlog.event
    site.monkeypatch.setattr(runlog, "event", lambda *a, **k: logged.append((a, k)) or real(*a, **k))
    r, _fake = ask(site, [([tool_use("count", {"list": "work_now"})], "tool_use"), ([text("ZEBRA-ANSWER-7731")], "end_turn")],
                   question="PURPLE-ELEPHANT-4410 in Work now?")
    assert r.status_code == 200
    assert logged and all("PURPLE" not in json.dumps(x, default=str) and "ZEBRA" not in json.dumps(x, default=str) for x in logged)
    (args, fields), = [x for x in logged if x[0][:2] == ("chat", "asked")]
    assert fields["input_tokens"] == 2400 and fields["output_tokens"] == 300 and fields["cache_read_input_tokens"] == 1800
    assert fields["tool_calls"] == 1 and fields["files"] == 0 and isinstance(fields["ms"], int)


def test_a_model_error_is_said_in_words(site):
    class Boom:
        def __init__(self):
            self.messages = self
            self.beta = self

        def create(self, **kw):
            raise RuntimeError("upstream said ORCHARD")
    site.monkeypatch.setattr(site.chat, "_client", lambda: Boom())
    r = site.c.post(ASK, json={"messages": [{"role": "user", "text": "How much?"}]}, headers=H)
    assert r.status_code == 502 and "ORCHARD" not in r.text


# ------------------------------------------------------------------------- the clinicians and the Results tab
OWNER_PW = "owner-invented-password-for-tests-42"


@pytest.fixture
def clinic(tmp_path, monkeypatch):
    """The Providers tab's invented clinicians (tests/test_activity.py): two, with their remittances, analysed."""
    import remitwatch.api as api_mod
    from remitwatch import api_chat
    from remitwatch.detect import run_detection
    from remitwatch.store import Store
    from tests.test_activity import write_files
    db = str(tmp_path / "s.sqlite")
    store = Store(db)
    store.ingest_835_paths(write_files(tmp_path))
    store.close()
    run_detection(db)
    monkeypatch.setattr(api_mod, "DB_PATH", db)
    monkeypatch.setattr(api_mod, "PASSWORD", "")
    monkeypatch.setattr(api_mod, "OWNER_PASSWORD", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT", "REMITWATCH_MODE"):
        monkeypatch.delenv(name, raising=False)
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, monkeypatch=monkeypatch)


def ask_with(site, replies, headers=None, question="How are the clinicians' collections this year?"):
    fake = FakeClient(replies)
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    r = site.c.post(ASK, json={"messages": [{"role": "user", "text": question}]}, headers=dict(H, **(headers or {})))
    return r, fake


def test_a_clinicians_collections_are_the_providers_tabs_own_figures(clinic):
    from tests.test_activity import ANN, BOB
    r, fake = ask_with(clinic, [([tool_use("providers", {"from": "2026-03", "to": "2026-04"})], "tool_use"),
                                ([text("Here they are.")], "end_turn")])
    assert r.status_code == 200, r.text
    (err, got), = tool_results(fake.sent)
    assert not err, got
    page = clinic.c.get("/api/activity/overview?from=2026-03&to=2026-04").json()
    want = {p["provider_id"]: p for p in page["providers"]}
    assert [p["id"] for p in got["providers"]] == [ANN, BOB]
    for p in got["providers"]:
        w = want[p["id"]]
        assert p["name"] == w["name"] and p["visits"] == w["visits"]
        assert (p["charges"], p["allowed"], p["insurer_paid"]) == tuple(round((w[k] or 0) / 100, 2) for k in ("charge_cents", "allowed_cents", "paid_cents"))
    assert "patient payments are not in it" in got["basis"]
    # the instructions say what the data holds, so a person's name is looked up before anything is refused
    assert "every clinician's production and collections" in fake.sent[0]["system"]
    seen = json.dumps(fake.sent).upper()
    assert "PATIENT0" not in seen and "TWICE" not in seen          # the invented patients of that store


def test_the_clinicians_figures_are_everyones_in_ask_with_or_without_the_owners_password(clinic):
    # the owner's decision of 7 Dec 2026: "Ask shouldn't be locked to Owners". The Providers tab keeps its password; Ask
    # answers anyone signed in, whatever header comes with the question
    clinic.monkeypatch.setattr(clinic.api, "OWNER_PASSWORD", OWNER_PW)
    call = [([tool_use("providers", {"from": "2026-03", "to": "2026-04"})], "tool_use"), ([text("x")], "end_turn")]
    for headers in (None, {"X-Owner-Password": "not-the-password"}, {"X-Owner-Password": OWNER_PW}):
        r, fake = ask_with(clinic, call, **({"headers": headers} if headers else {}))
        (err, got), = tool_results(fake.sent)
        assert r.status_code == 200 and not err and len(got["providers"]) == 2, got
    assert clinic.c.get("/api/activity/overview?from=2026-03&to=2026-04", headers={"X-Requested-With": "remitwatch"}).status_code in (401, 403)
    # the Results tab is everyone's, as on the page
    r, fake = ask_with(clinic, [([tool_use("results", {})], "tool_use"), ([text("x")], "end_turn")])
    (err, got), = tool_results(fake.sent)
    assert r.status_code == 200 and not err and "scoreboard" in got


def test_one_clinician_by_name(clinic):
    from tests.test_activity import ANN
    r, fake = ask_with(clinic, [([tool_use("provider", {"who": "ann", "from": "2026-03", "to": "2026-04"})], "tool_use"),
                                ([text("x")], "end_turn")])
    (err, got), = tool_results(fake.sent)
    assert r.status_code == 200 and not err, got
    page = clinic.c.get(f"/api/activity/provider/{ANN}?from=2026-03&to=2026-04").json()
    assert got["provider"]["name"] == page["provider"]["name"]
    assert "PATIENT0" not in json.dumps(got).upper()


@pytest.mark.parametrize("args", [{"who": "nobody here"}, {"who": ""}, {"who": "a", "from": "March"}, {"who": "ann", "to": "2026-13"}])
def test_a_clinician_the_site_does_not_have_is_told_to_the_model(clinic, args):
    r, fake = ask_with(clinic, [([tool_use("provider", args)], "tool_use"), ([text("x")], "end_turn")])
    (err, got), = tool_results(fake.sent)
    assert r.status_code == 200 and err is True and got["error"]


def test_the_results_figures_leave_out_the_lists_of_items(clinic):
    r, fake = ask_with(clinic, [([tool_use("results", {})], "tool_use"), ([text("x")], "end_turn")])
    (err, got), = tool_results(fake.sent)
    assert r.status_code == 200 and not err
    flat = json.dumps(got)
    assert '"lists"' not in flat and '"spot"' not in flat and '"settings"' not in flat



# ------------------------------------------------------------------------- what is typed, and the figures' units
def test_a_patients_name_or_an_id_typed_into_the_question_never_reaches_the_model(site):
    site.monkeypatch.setattr(site.chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    typed = ("What about ORCHARD, Lee and Birch's claim CB00000300C017, member W55500300, DOB 3/4/1960, "
             "phone 502-555-1234? Code 17311, 99213-25, CO-197, N386, G2211 in 2026-11 for $1,234.56")
    r, fake = ask(site, [([text("Masked.")], "end_turn")], question=typed)
    assert r.status_code == 200, r.text
    seen = fake.sent[0]["messages"][-1]["content"]
    for secret in ("ORCHARD", "Lee", "Birch", "CB00000300C017", "W55500300", "3/4/1960", "502-555-1234"):
        assert secret not in seen, (secret, seen)
    for kept in ("17311", "99213-25", "CO-197", "N386", "G2211", "2026-11", "$1,234.56"):
        assert kept in seen, (kept, seen)
    assert "[Masked before you saw it" in seen


def test_a_clinicians_and_a_staff_members_name_are_not_masked(site):
    import sqlite3
    c = sqlite3.connect(site.api.DB_PATH)
    try:
        # an invented clinician whose surname a patient shares
        c.execute("UPDATE claims SET rendering_provider_last = 'ORCHARD', rendering_provider_first = 'JUNE'")
        c.commit()
    finally:
        c.close()
    site.monkeypatch.setattr(site.chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    r, fake = ask(site, [([text("x")], "end_turn")], question="How are June Orchard's collections this year? And Birch?")
    seen = fake.sent[0]["messages"][-1]["content"]
    assert "June Orchard's" in seen and "Birch" not in seen, seen


def test_a_money_row_of_the_results_tab_goes_out_in_dollars_and_the_newest_weeks_first():
    from remitwatch import api_chat
    money = {"returned_cents": 123456, "by_payer": [{"key": "Testcare Health", "n": 2, "cents": 50000, "a": 30000, "b": 0, "c": 20000}],
             "by_week": [{"key": f"2026-W{w:02d}", "n": 1, "cents": 100 * w} for w in range(1, 31)],
             "anyway": {"cents": 9900, "rate": 0.5, "n": 4}}
    got = api_chat._trim(money)
    assert got["returned_dollars"] == 1234.56
    assert got["by_payer"][0] == {"key": "Testcare Health", "n": 2, "dollars": 500.0, "after_work_in_remitwatch_dollars": 300.0,
                                  "missed_not_worked_in_time_dollars": 0.0, "flagged_not_worked_in_time_dollars": 200.0}
    assert [w["key"] for w in got["by_week"][:2]] == ["2026-W30", "2026-W29"] and len(got["by_week"]) == 20
    assert got["anyway"]["dollars"] == 99.0 and got["anyway"]["rate"] == 0.5


def test_work_now_carries_todays_own_closing_within_7_days(site):
    from remitwatch import api_ema
    r, fake = ask(site, [([tool_use("count", {"list": "work_now"})], "tool_use"), ([text("x")], "end_turn")])
    (err, got), = tool_results(fake.sent)
    due7 = api_ema.count({"state": "todo", "status": api_ema.TODO, "deadline": "week", "sort": "deadline"})
    assert not err and got["closing_within_7_days"]["items"] == due7["n"]
    assert got["closing_within_7_days"]["dollars"] == round(due7["cents"] / 100, 2)


def test_a_document_of_a_whole_list_is_filled_by_the_server_and_the_rows_never_reach_the_model(site):
    import openpyxl
    from remitwatch import api_ema
    want = api_ema.count({"state": "work_now,waiting", "status": "all", "deadline": ""})
    r, fake = ask(site, [([tool_use("make_document", {"format": "xlsx", "title": "All listed",
                                                       "blocks": [{"heading": "Everything listed"}, {"list": {"list": "all_listed"}}]})], "tool_use"),
                         ([text("Ready.")], "end_turn")])
    assert r.status_code == 200, r.text
    (err, made), = tool_results(fake.sent)
    assert not err and made["listed"]["items"] == want["n"] and made["listed"]["capped_at"] is None
    (f,) = r.json()["files"]
    wb = openpyxl.load_workbook(io.BytesIO(base64.b64decode(f["b64"])))
    rows = list(wb[wb.sheetnames[0]].iter_rows(values_only=True))
    assert rows[0][:4] == ("Finding type", "Category", "Payer", "Code") and len(rows) - 1 == want["n"]
    seen = json.dumps(fake.sent)
    assert "CB0000" not in seen                     # the claim ids are in the file, never in what the model saw
