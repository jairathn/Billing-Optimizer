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
import os
import re
import shutil
import sqlite3
import subprocess
import time
import types

import pytest
from fastapi.testclient import TestClient

from tests.test_archive import frozen_hook  # noqa: F401  (a fixture: the archive's year baselines, as detection keeps them)
from tests.test_features import PATIENT_SECRETS, patient_store

H = {"X-Requested-With": "remitwatch"}
ASK = "/api/chat"
ROW_KEYS = {"id", "type", "type_words", "category", "payer", "code", "clinician", "dollars", "state", "service", "days_left",
            "last_day_days", "due_days", "late_window_days", "late_window_kind", "follow_up_in_days", "due", "flags", "likelihood"}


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

    def seen(self) -> str:
        """All the model was sent, as one text to look for a patient's data in: but for the API's own switches ("betas"), whose names end in
        a day that is an invented payment's day too on some days of the year."""
        return json.dumps([{k: v for k, v in sent.items() if k != "betas"} for sent in self.sent])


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
              "ask_money": ("payments", "policy"), "ask_collections": ("collections",), "ask_insurers": ("insurers",),
              "ask_pages": ("pages",)}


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


@pytest.mark.parametrize("name", ["claude-sonnet-5-6", "claude-opus-5-6"])
def test_a_newer_model_named_in_the_settings_is_asked_as_the_default_is(site, name):
    site.monkeypatch.setenv("REMITWATCH_CHAT_MODEL", name)
    r, fake = ask(site, [([text("Here.")], "end_turn")])
    assert r.status_code == 200, r.text
    assert fake.sent[0]["model"] == name and fake.sent[0]["output_config"] == {"effort": "medium"}
    assert fake.sent[0]["fallbacks"] == "default" and fake.sent[0]["betas"] == ["server-side-fallback-2026-07-01"]


def test_every_call_of_one_question_carries_the_same_instructions_and_tools(site):
    """The instructions name today, and a question asked just before midnight ran its later calls with another day in them, which the newest
    models refuse. The earlier messages are sent again as they were, too: later calls only add to them."""
    from remitwatch import runtime
    days = iter(["2026-12-22", "2026-12-23", "2026-12-24", "2026-12-25"])
    site.monkeypatch.setattr(runtime, "practice_today", lambda: next(days))
    look = ([tool_use("count", {"list": "work_now"})], "tool_use")
    r, fake = ask(site, [look, look, ([text("Done.")], "end_turn")])
    assert r.json()["answer"] == "Done." and len(fake.sent) == 3
    sent = fake.sent
    assert "Today is 2026-12-22." in sent[0]["system"]
    for before, after in zip(sent, sent[1:]):
        assert (after["system"], after["tools"]) == (before["system"], before["tools"])
        assert after["messages"][:len(before["messages"])] == before["messages"] and len(after["messages"]) > len(before["messages"])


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
    seen = fake.seen().upper()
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


def test_this_screen_is_named_on_every_page_the_panel_sits_on(site):
    """chat.js sends the page's address (#policy, #explorer...) as the screen and the instructions say "this screen" means
    it; Ask was not told the Write-off policy, Overview, Who and what, or Payers and rates page (the review of 8 Dec 2026).
    Every place shell.js routes to (NAMES) but Setup, which loads no Ask panel, is named."""
    from remitwatch import ask_items
    names = ask_items.page_words("shell.js", "NAMES")
    assert names and {"policy", "explorer", "overview", "payers"} <= set(names), names
    for tab in sorted(k for k in names if k != "setup"):
        r, fake = ask(site, [([text("Seen.")], "end_turn")], question="What does this screen show?", screen={"tab": tab})
        assert r.status_code == 200, r.text
        first = fake.sent[0]["messages"][-1]["content"]
        assert first.startswith(f"[On screen: the {site.chat.SCREENS[tab]} page]"), (tab, first)


# chat.js in node, on a stand-in for the page that keeps what was drawn, asked and stored. Prints what each step showed.
BOX_JS = r"""
const on = {}, asked = [];
class El {
  constructor(tag){ this.tag = tag; this.kids = []; this.className = ''; this.own = ''; this.on = {}; this.value = '';
    this.classList = {add: c => { this.className += ' ' + c; }, remove: c => { this.className = this.className.replace(c, ''); }}; }
  set textContent(t){ this.own = t; this.kids = []; }
  get textContent(){ return this.own + this.kids.map(k => k.textContent).join(''); }
  appendChild(k){ this.kids.push(k); return k; }
  setAttribute(){} focus(){} addEventListener(n, f){ this.on[n] = f; }
  all(cls){ return this.kids.flatMap(k => [...(k.className.split(' ').includes(cls) ? [k] : []), ...k.all(cls)]); }
}
global.document = {body: new El('body'), createElement: t => new El(t)};
global.window = {addEventListener: (n, f) => { on[n] = f; }};
global.location = {hash: '#insurers', pathname: '/'};
global.sessionStorage = {kept: '{}', getItem(){ return this.kept; }, setItem(k, v){ this.kept = v; }};
global.fetch = async (path, o) => { if(o.body) asked.push(JSON.parse(o.body)); return {ok: true, json: async () => ({on: true, answer: 'Here it is.', files: [{name: 'ten.csv', mime: 'text/csv', b64: 'YQ=='}]})}; };
(0, eval)(require('fs').readFileSync(process.argv[1], 'utf8'));
(async () => {
  await on.load();
  const body = global.document.body, out = {}, first = () => body.all('rw-ask-first').map(b => b.textContent);
  const box = body.all('rw-ask-form')[0].kids[0];
  out.insurers = first();
  global.location.hash = '#today'; on.hashchange(); out.today = first();
  box.value = 'half a ques'; await body.all('rw-ask-first')[1].onclick();
  out.asked = asked.slice(); out.typed = box.value; out.left = first();
  global.location.hash = '#insurers'; on.hashchange(); out.kept = ['q', 'a'].map(x => body.all('rw-ask-' + x).map(b => b.textContent));
  box.value = ' What does Testcare pay? '; body.all('rw-ask-form')[0].on.submit({preventDefault(){}});
  await new Promise(done => setTimeout(done, 20));
  out.then = asked[1].messages.map(m => m.text); out.empty = box.value;
  body.all('rw-ask-clear')[0].onclick(); out.again = first();
  console.log(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_box_offers_first_questions_that_a_press_asks():
    """An empty box shows a few questions to press, on the Insurers page about insurers. A press asks that one and leaves what was
    being typed; a conversation, with its file, stays when the person opens another screen; New shows the questions of the screen they are on."""
    page = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static", "chat.js")
    res = subprocess.run(["node", "-e", BOX_JS, page], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    assert len(out["insurers"]) == len(out["today"]) == 4 and all("nsurer" in q or "clinician" in q for q in out["insurers"])
    assert out["insurers"] != out["today"] and out["again"] == out["insurers"]
    assert out["asked"] == [{"messages": [{"role": "user", "text": out["today"][1]}], "screen": {"tab": "today"}}]
    assert (out["typed"], out["left"], out["kept"]) == ("half a ques", [], [[out["today"][1]], ["Here it is.Download ten.csv"]])
    assert (out["then"], out["empty"]) == ([out["today"][1], "Here it is.", "What does Testcare pay?"], "")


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
    assert results[-1] == (False, {"made": f["name"], "format": "docx", "bytes": len(base64.b64decode(f["b64"])), "rows_written": 3})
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


def test_dollars_in_a_workbook_look_like_dollars_and_stay_numbers(site):
    """$1,234.50 in a report's own table stood in its workbook as 1234.5, and nobody could say of what."""
    import openpyxl
    rows = [["$1,234.50", "-$12.00", "$3", "45.00", "12"], ["$0.05", "about $40", "'$5", "$1,2x", ""]]
    out, _results = _document(site, "xlsx", [{"heading": "What is open"}, {"table": {"columns": list("abcde"), "rows": rows}}])
    ws = openpyxl.load_workbook(io.BytesIO(base64.b64decode(out["files"][0]["b64"])))["What is open"]
    cells = [[(c.value, c.number_format) for c in r] for r in ws.iter_rows(min_row=2)]
    cents, whole = '"$"#,##0.00', '"$"#,##0'
    assert cells[0] == [(1234.5, cents), (-12.0, cents), (3.0, whole), (45.0, "General"), (12.0, "General")]
    assert cells[1] == [(0.05, cents), ("about $40", "General"), ("'$5", "General"), ("$1,2x", "General"), (None, "General")]


def test_a_workbooks_words_are_on_a_sheet_of_notes_after_its_tables(site):
    """A workbook was its tables alone: the months they are of, what was left out and the caution beside a figure were lost with
    the paragraphs, and it is the file that gets passed around."""
    import openpyxl
    out, _results = _document(site, "xlsx", [*BLOCKS, {"heading": "=1+1"}, {"paragraph": "=cmd|' /C calc'!A0"}, {"paragraph": "x" * 4000}])
    wb = openpyxl.load_workbook(io.BytesIO(base64.b64decode(out["files"][0]["b64"])))
    assert wb.sheetnames == ["Work now", "Notes"]
    notes = [[c.value for c in r] for r in wb["Notes"].iter_rows()]
    assert notes == [["About", "Note"], ["Work now", "Six items, $705.60."], ["Work now", "One"], ["Work now", "Two"],
                     ["'=1+1", "'=cmd|' /C calc'!A0"], ["'=1+1", "x" * 4000]]
    assert all(c.data_type != "f" and c.alignment.wrap_text for r in wb["Notes"].iter_rows() for c in r)
    # a workbook of tables alone has no such sheet, and a table headed Notes keeps its own
    out, _results = _document(site, "xlsx", [{"heading": "Notes"}, TABLE])
    assert openpyxl.load_workbook(io.BytesIO(base64.b64decode(out["files"][0]["b64"]))).sheetnames == ["Notes"]
    out, _results = _document(site, "xlsx", [{"heading": "Notes"}, TABLE, {"paragraph": "Of November."}])
    wb = openpyxl.load_workbook(io.BytesIO(base64.b64decode(out["files"][0]["b64"])))
    assert len(wb.sheetnames) == 2 and [c.value for c in wb[wb.sheetnames[1]][2]] == ["Notes", "Of November."]


def test_a_csv_of_the_tables(site):
    out, _results = _document(site, "csv", BLOCKS)
    (f,) = out["files"]
    rows = list(csv.reader(io.StringIO(base64.b64decode(f["b64"]).decode("utf-8-sig"))))
    assert rows[0] == ["Payer", "Items", "Dollars"] and rows[1] == ["Testcare Health", "6", "705.60"]
    assert rows[2][0].startswith("'=") and rows[3][1] == "'+1"


def test_a_pdf_of_the_figures(site):
    out, results = _document(site, "pdf", BLOCKS)
    (f,) = out["files"]
    assert f["mime"] == "application/pdf" and base64.b64decode(f["b64"]).startswith(b"%PDF")
    # a person who asked for one page is told when it came out longer: the tool counts them, for a PDF alone
    assert results[-1][1]["pages"] == 1
    long = {"table": {"columns": ["Payer", "Dollars"], "rows": [["Testcare Health", 12.5]] * 100}}
    _out, results = _document(site, "pdf", [*BLOCKS, long])
    assert results[-1][1]["pages"] == 3
    _out, results = _document(site, "docx", BLOCKS)
    assert "pages" not in results[-1][1]
    said = site.chat.system_prompt()
    assert "for one page make a PDF, whose pages the tool counts" in said and "make it again under the same title if it came out longer" in said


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


HOSTS = ("server", "serverless")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """One analysed invented store (tests/test_features.patient_store) and the dashboard's copy a run publishes of it."""
    from remitwatch import cloud
    from remitwatch.state import LocalState
    root = tmp_path_factory.mktemp("chat_world")
    patient_store(root)
    db = str(root / "s.sqlite")
    conn = sqlite3.connect(db)
    try:
        cloud.save_serving(LocalState(str(root / "state")), conn)
    finally:
        conn.close()
    return types.SimpleNamespace(root=root, db=db, state=str(root / "state"))


def serve(monkeypatch, tmp_path, kind: str, db: str, state):
    """The API and Ask on a store: a server reading a copy of the store itself (each test its own, so a test's logs and
    changes stay its own), or a serverless host reading the dashboard's copy from the state folder."""
    import shutil

    import remitwatch.api as api_mod
    from remitwatch import api_chat, cloud, runtime
    if kind == "server":
        mine = str(tmp_path / "store" / "s.sqlite")
        os_dir = tmp_path / "store"
        os_dir.mkdir(exist_ok=True)
        shutil.copy(db, mine)
        db = mine
    for k, v in (("DB_PATH", db), ("PASSWORD", ""), ("OWNER_PASSWORD", ""), ("SHOW_PHI", False)):
        monkeypatch.setattr(api_mod, k, v)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT", "REMITWATCH_MODE", "REMITWATCH_STATE_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(api_chat, "_MASKER", fresh_masker())
    if kind == "serverless":
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", state)
        monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    assert runtime.serverless() == (kind == "serverless")
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, monkeypatch=monkeypatch, kind=kind, db=db)


@pytest.fixture(params=HOSTS)
def host(request, world, monkeypatch, tmp_path):
    return serve(monkeypatch, tmp_path, request.param, world.db, world.state)


def _written(host, capsys) -> list[dict]:
    """What a question's log lines wrote: the server's event log beside the store, a serverless host's function log."""
    import glob
    import os
    if host.kind == "server":
        lines = [ln for p in glob.glob(os.path.join(os.path.dirname(host.db), "logs", "events-*.jsonl")) for ln in open(p, encoding="utf-8")]
    else:
        lines = [ln[len("RemitWatch Ask "):] for ln in capsys.readouterr().out.splitlines() if ln.startswith("RemitWatch Ask ")]
    return [json.loads(ln) for ln in lines if ln.strip()]


def test_a_questions_counts_and_a_refusal_are_written_and_the_text_never_is(host, capsys):
    """runlog.event('chat', 'asked', tool_calls=...) passed keywords RunLog.event does not take, and a web request runs in
    no run: the line, and every refusal runlog.caught met, were kept nowhere (and with a run current the question failed).
    A question's lines now go to the server's event log beside the store, or a serverless host's function log: the counts,
    the time and the token counts, and what a tool met, never the question or the answer."""
    from fastapi import HTTPException

    from remitwatch import api_ema

    def refuse(*_a, **_k):
        raise HTTPException(409, "The store is being written just now. Try again in a minute.")
    host.monkeypatch.setattr(api_ema, "count", refuse)
    capsys.readouterr()
    r, _fake = ask(host, [([tool_use("count", {"list": "work_now"})], "tool_use"), ([text("ZEBRA-ANSWER-7731")], "end_turn")],
                   question="PURPLE-ELEPHANT-4410 in Work now?")
    assert r.status_code == 200, r.text
    lines = _written(host, capsys)
    asked = [e for e in lines if e.get("event") == "asked" and e.get("step") == "chat"]
    refused = [e for e in lines if e.get("event") == "error" and e.get("step") == "chat.tool"]
    assert len(asked) == 1 and len(refused) == 1, (host.kind, lines)
    counts = asked[0]["counts"]
    assert (counts["input_tokens"], counts["output_tokens"], counts["cache_read_input_tokens"]) == (2400, 300, 1800), counts
    assert counts["tool_calls"] == 1 and counts["files"] == 0 and counts["rounds"] == 2 and isinstance(asked[0]["ms"], int)
    assert refused[0]["level"] == "warning" and refused[0]["error"]["type"] == "HTTPException"
    blob = json.dumps(lines)
    assert "PURPLE" not in blob and "ZEBRA" not in blob


def test_with_a_run_in_progress_a_question_writes_its_line_to_that_run(site, tmp_path):
    """Called where a run is current, answer() raised TypeError after the answer was made (RunLog.event takes no
    tool_calls): the question failed. Its line goes to that run's events."""
    from remitwatch import runlog
    rl = runlog.start_run("cycle", trigger="test", logs_dir=str(tmp_path / "runlogs"), host="server")
    try:
        out = site.chat.answer([{"role": "user", "text": "How much is in Work now?"}], client=FakeClient([([text("x")], "end_turn")]))
    finally:
        runlog._CURRENT.set(None)
    assert out["answer"] == "x"
    (line,) = [e for e in rl.events if e.get("event") == "asked"]
    assert line["counts"]["rounds"] == 1 and line["counts"]["input_tokens"] == 1200 and "How much" not in json.dumps(rl.events)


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
    seen = fake.seen().upper()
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
    # asked with the filing-date filter at any date, its word for no filter, the figure is there too; under a range it is not
    any_date, err = site.chat.run_tool("count", {"list": "work_now", "deadline": "any"}, {"files": []})
    assert not err and any_date == got
    assert "closing_within_7_days" not in site.chat.run_tool("count", {"list": "work_now", "deadline": "month"}, {"files": []})[0]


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
    seen = fake.seen()
    assert "CB0000" not in seen                     # the claim ids are in the file, never in what the model saw


# ------------------------------------------------------- what is typed, masked however it is typed (the review of 8 Dec 2026)
def _denied(i: int, who: str) -> str:
    from tests.test_features import NPI, svc
    return (f"CLP*CB{i:07d}C017*1*223.65*0.00*0.00*12*PC{i}*11~NM1*QC*1*{who}~NM1*82*2*TEST PROVIDER*****XX*{NPI}~"
            "DTM*232*20260401~" + svc("99214", "223.65", "0.00", None, "CAS*CO*50*223.65~"))


def _paid(i: int, who: str) -> str:
    """Paid at the usual rate: no item, so the dashboard's copy never holds this claim."""
    from tests.test_features import NPI, svc
    return (f"CLP*CB{i:07d}C017*1*223.65*117.60*0.00*12*PC{i}*11~NM1*QC*1*{who}~NM1*82*2*TEST PROVIDER*****XX*{NPI}~"
            "DTM*232*20260401~" + svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~"))


def fresh_masker() -> dict:
    """The masker as it stands before it learns anything (the names belong to each test's own store)."""
    return {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()}


@pytest.fixture
def named(tmp_path, monkeypatch):
    """Invented patients whose names are typed in ways the store does not write them: a name made only of words the code
    uses too (YOUNG, MARK), an apostrophe in the surname, a double surname, a name the 835 writes without its accents, and
    a patient paid at the usual rate (no item: in the store, not in the dashboard's copy). Names off, on a server."""
    from remitwatch.detect import Detector
    from tests.test_features import build_store, clean_visits
    store = build_store(tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60") + [
        _denied(400, "YOUNG*MARK"), _denied(401, "O'ZORBAN*QUELLA"), _denied(402, "VORTANZA-QUILLBY*ODESSA"),
        _denied(403, "QUINTERRO*ZOEVANNA"), _paid(404, "PELLANDRIX*MORWENNA")])
    Detector(store, run_id="t").run()
    store.close()
    import remitwatch.api as api_mod
    from remitwatch import api_chat
    for k, v in (("DB_PATH", str(tmp_path / "s.sqlite")), ("PASSWORD", ""), ("SHOW_PHI", False)):
        monkeypatch.setattr(api_mod, k, v)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT", "REMITWATCH_MODE", "REMITWATCH_STATE_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(api_chat, "_MASKER", fresh_masker())
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, monkeypatch=monkeypatch, tmp=tmp_path,
                                 db=str(tmp_path / "s.sqlite"))


def seen(site, question: str) -> str:
    """What the model is sent of a typed question."""
    r, fake = ask(site, [([text("x")], "end_turn")], question=question)
    assert r.status_code == 200, r.text
    return fake.sent[0]["messages"][-1]["content"]


def _serve_named(site):
    """The same store as a serverless host serves it: the dashboard's copy a run publishes (cloud.save_serving)."""
    from remitwatch import cloud, runtime
    from remitwatch.state import LocalState
    from remitwatch.store import Store
    store = Store(site.db)
    try:
        cloud.save_serving(LocalState(str(site.tmp / "state")), store.conn)
    finally:
        store.close()
    for k, v in (("REMITWATCH_MODE", "serverless"), ("REMITWATCH_STATE_DIR", str(site.tmp / "state")),
                 ("REMITWATCH_TMP", str(site.tmp / "scratch")), ("REMITWATCH_ALLOW_OPEN", "1")):
        site.monkeypatch.setenv(k, v)
    site.monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    site.monkeypatch.setattr(site.chat, "_MASKER", fresh_masker())
    assert runtime.serverless()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_a_name_made_only_of_the_codes_own_words_is_masked(named, host):
    """YOUNG, MARK: both words are words of the code, so the scrubber holds the name only as its pairs ("mark young");
    the masker kept only single words and let the whole name through. Two words side by side whose pair is held are
    masked, in either order and in any case, with a comma or a middle initial between; the same words in a sentence stay."""
    from remitwatch import runlog
    sc = runlog.Scrubber()
    conn = sqlite3.connect(named.db)
    try:
        sc._learn_patients(conn)
    finally:
        conn.close()
    assert {"mark young", "young mark"} <= sc.names and "mark" not in sc.names and "young" not in sc.names
    if host == "serverless":
        _serve_named(named)
    for typed in ("What do we have open for Mark Young?", "Claims for Young, Mark?", "And mark young's denial?",
                  "Is Mark J. Young paid?"):
        got = seen(named, typed)
        assert "Mark" not in got and "Young" not in got and "mark young" not in got, (typed, got)
    for typed in ("Can you mark it paid?", "Is a young patient's claim open?"):
        got = seen(named, typed)
        assert got == typed, got


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_a_name_typed_as_people_type_it_is_masked(named, host):
    """A phone's apostrophe (O’Zorban for O'ZORBAN), part of a double surname or its parts with a space (Quillby, Vortanza
    Quillby for VORTANZA-QUILLBY), a name typed with its accents (Zoëvanna Quiñterro for QUINTERRO, ZOEVANNA, in either
    of Unicode's forms), and an apostrophe left out (OZorban, O Zorban): each reached the model."""
    import unicodedata
    if host == "serverless":
        _serve_named(named)
    for typed in ("Claims for Quella O'Zorban, Odessa Vortanza-Quillby and Zoevanna Quinterro?",     # the plain spellings
                  "Claims for Quella O’Zorban?", "And Odessa Quillby? Or Odessa Vortanza Quillby?", "What about Zoëvanna Quiñterro?",
                  unicodedata.normalize("NFD", "What about Zoëvanna Quiñterro?"), "Claims for OZorban? For O Zorban?"):
        got = seen(named, typed)
        for w in ("Quella", "Zorban", "Odessa", "Vortanza", "Quillby", "Zoevanna", "Quinterro", "Zoëvanna", "Quiñterro", "vanna", "terro"):
            assert w not in got, (typed, w, got)
        assert "O’" not in got and "O'" not in got, (typed, got)        # the surname goes whole, its initial with it


def test_on_a_serverless_host_a_name_only_the_store_holds_is_masked(named):
    """A patient whose claims have no item is in the store, not in the dashboard's copy: the masker learned from the copy
    on a serverless host, so a name the server masks reached the model there. The run writes the whole store's names into
    the copy, hashed (name_mask: ask_mask), and the query tool cannot read that table."""
    q = "Was Morwenna Pellandrix's claim paid?"
    on_server = seen(named, q)
    assert "Pellandrix" not in on_server and "Morwenna" not in on_server, on_server
    _serve_named(named)
    on_vercel = seen(named, q)
    assert "Pellandrix" not in on_vercel and "Morwenna" not in on_vercel, on_vercel
    from remitwatch import cloud
    conn = cloud.SERVING_COPY.connection()
    try:
        held = [r[0] for r in conn.execute("SELECT h FROM ask_mask")]
        assert held and not any("pellandrix" in str(h).lower() or "morwenna" in str(h).lower() for h in held)   # hashes, not names
    finally:
        conn.close()
    out, err = named.chat.run_tool("query", {"sql": "SELECT h FROM ask_mask"}, {"files": []})
    assert err is True, out
    sch, _e = named.chat.run_tool("schema", {}, {"files": []})
    assert "ask_mask" not in json.dumps(sch)


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_when_the_store_cannot_be_read_the_question_waits(named, host):
    """The masker read no store (api.db's 503 on a serverless host whose state folder is out of reach; a server's store
    that cannot be opened): it caught the error and masked with nothing, so the typed name went out. Now, with nothing
    learned before, the question is refused in words before any model call; with a set learned before, it stands."""
    from remitwatch import cloud
    q = "What do we have for Odessa Vortanza-Quillby?"
    if host == "serverless":
        _serve_named(named)

        class Away:
            def connection(self):
                raise cloud.StorageUnavailable("the state folder is out of reach")
        away = Away()
        named.monkeypatch.setattr(cloud, "SERVING_COPY", away)
    else:
        named.monkeypatch.setattr(named.api, "DB_PATH", str(named.tmp / "gone" / "missing.sqlite"))
        named.monkeypatch.setattr(named.api, "db", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("unable to open database file")))
    r, fake = ask(named, [([text("x")], "end_turn")], question=q)
    assert r.status_code == 503 and fake.sent == [], (r.status_code, r.text, fake.sent)
    assert r.json()["detail"] == "Ask cannot check your question for patients' names just now. Try again in a minute."
    # with the names learned a minute earlier on this site, the question goes out masked by them
    from remitwatch import name_mask
    learned = name_mask.Masks.of({"vortanza-quillby", "vortanza", "quillby", "odessa"}, ())
    named.monkeypatch.setattr(named.chat, "_MASKER", {"site": named.chat._site(), "rev": None, "at": time.monotonic(), "masks": learned})
    got = seen(named, q)
    assert "Vortanza" not in got and "Odessa" not in got and "Quillby" not in got, got


def test_a_name_read_since_the_masker_learned_is_masked_at_once(named, monkeypatch):
    """The masker kept what it learned for 15 minutes whatever the store did: a patient whose remittance was read after
    that was not masked until the time ran out. It learns again whenever the store has changed, and only then (a plain
    read leaves the store's revision as it was)."""
    from remitwatch import name_mask
    learned = []
    real = name_mask.learn
    monkeypatch.setattr(name_mask, "learn", lambda conn: learned.append(1) or real(conn))
    assert "Morwenna" not in seen(named, "Was Morwenna Pellandrix's claim paid?")       # the masker learns now
    assert "Morwenna" not in seen(named, "And Morwenna Pellandrix's other claim?")
    assert len(learned) == 1, learned                                                   # nothing changed: learned once
    c = sqlite3.connect(named.db)
    try:
        c.execute("UPDATE claims SET patient_last='GRIMSTAVEN', patient_first='OLWENNA' WHERE patient_control_number='CB0000404C017'")
        c.commit()
    finally:
        c.close()
    got = seen(named, "And Olwenna Grimstaven?")
    assert "Grimstaven" not in got and "Olwenna" not in got, got
    assert len(learned) == 2, learned


def test_a_stores_revision_is_the_same_after_a_plain_read_and_changes_with_a_write(tmp_path):
    """SQLite makes a store's write-ahead log afresh when a connection opens a store no other holds, so the log's time
    changes with every plain read: the masker keys on the store file and the log's size, which only a write changes."""
    from remitwatch import api_chat
    db = str(tmp_path / "w.sqlite")
    c = sqlite3.connect(db)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE t (x)")
    c.commit()
    c.close()

    def rev():
        conn = sqlite3.connect(db)
        try:
            conn.execute("SELECT COUNT(*) FROM t").fetchone()
            time.sleep(0.02)
            return api_chat._revision(conn)
        finally:
            conn.close()
    first, second = rev(), rev()
    assert first == second, (first, second)
    c = sqlite3.connect(db)
    c.execute("INSERT INTO t VALUES (1)")
    c.commit()
    c.close()
    assert rev() != second


@pytest.mark.parametrize("typed", ["born on 2/29/1960", "DOB is 2/29/1960", "date of birth was 02/29/1960", "DOB February 29th, 1960",
                                   "born 29 Feb 1960", "birthday 2/29/1960", "on 1960-02-29", "on 2/29/60", "on Feb 29, 1960"])
def test_a_birth_date_said_another_way_is_masked(named, typed):
    """A birth date reached the model when no label stood right before it in one of two forms: a label may now take up to
    three words before the date, in any of the forms people write, and any full date long ago is masked (no date of
    service or payment is ten years old)."""
    got = seen(named, f"The patient was {typed}: what do we have open?")
    assert "1960" not in got and "/60" not in got, got


@pytest.mark.parametrize("typed,gone", [("1EG4 TE5 MK73", ("1EG4", "TE5", "MK73")), ("W555 003 00", ("W555 003", "003 00"))])
def test_an_id_typed_in_groups_is_masked_and_codes_stay(named, typed, gone):
    got = seen(named, f"Is member {typed} still open? Codes 99213 25, G2211 25, CO-197 N386, Q4 2026, paid 4/1/2026 and 2026-11-03.")
    assert not any(g in got for g in gone), got
    for kept in ("99213 25", "G2211 25", "CO-197 N386", "Q4 2026", "4/1/2026", "2026-11-03"):
        assert kept in got, (kept, got)


# ------------------------------------------------- names next to the cases the mend covered (the re-check of 8 Dec 2026)
@pytest.fixture
def rare(tmp_path, monkeypatch):
    """Invented patients: a surname the code uses too beside a given name it does not (HENDERSON*QUELLINA, GRANT*ORVETTE),
    a given name the code uses beside a surname it does not (QUILLBANE*MARK), a given name of two letters the scrubber keeps
    out of the names (ZORVATHIQ*AN), and names whose letters NFKD does not fold, as the 835 writes them (DUVRANH,
    LUKOVRANSKA, SORVANDEL: typed Đuvranh, Łukovranska, Sørvandel). Names off, on a server."""
    from remitwatch.detect import Detector
    from tests.test_features import build_store, clean_visits
    store = build_store(tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60") + [
        _denied(500, "HENDERSON*QUELLINA"), _denied(501, "GRANT*ORVETTE"), _denied(502, "QUILLBANE*MARK"),
        _denied(503, "ZORVATHIQ*AN"), _denied(504, "DUVRANH*TRELLA"), _denied(505, "LUKOVRANSKA*ZOFIRA"),
        _paid(506, "SORVANDEL*BRIXEN")])
    Detector(store, run_id="t").run()
    store.close()
    import remitwatch.api as api_mod
    from remitwatch import api_chat
    for k, v in (("DB_PATH", str(tmp_path / "s.sqlite")), ("PASSWORD", ""), ("SHOW_PHI", False)):
        monkeypatch.setattr(api_mod, k, v)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT", "REMITWATCH_MODE", "REMITWATCH_STATE_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(api_chat, "_MASKER", fresh_masker())
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, monkeypatch=monkeypatch, tmp=tmp_path,
                                 db=str(tmp_path / "s.sqlite"))


@pytest.mark.parametrize("host", HOSTS)
def test_a_word_of_the_codes_own_beside_a_held_name_goes_with_the_name(rare, host):
    """CLAUDE.md: a word of the code's own beside a name the store holds is masked (the log scrubber does it). The masker
    masked the held word and left its neighbour: HENDERSON, GRANT and MARK are words of the code, held only as a pair
    with a word that is no name, and AN not at all, so the patient's surname or given name reached the model."""
    from remitwatch import runlog
    assert {"henderson", "grant", "mark"} <= runlog.SCRUB.code_words() and "an" in runlog._TWO_LETTER_KEEP
    if host == "serverless":
        _serve_named(rare)
    for typed, gone in (("What do we have open for Quellina Henderson?", ("Henderson", "Quellina")),
                        ("And Orvette Grant's denial?", ("Grant", "Orvette")), ("Is Mark Quillbane paid?", ("Mark", "Quillbane")),
                        ("Claims for An Zorvathiq?", ("An ", "Zorvathiq")), ("Is Mark J. Quillbane paid?", ("Mark", "Quillbane")),
                        ("Zorvathiq, An: open?", ("An", "Zorvathiq"))):
        got = seen(rare, typed).split("\n")[0]
        assert not [w for w in gone if w in got], (typed, got)
    # a sentence's own words beside the name stay, and the same words with no held name beside them stay
    got = seen(rare, "What about Quillbane?").split("\n")[0]
    assert got.startswith("What about [a name]"), got
    for typed in ("Did Mark Henderson's claim get paid?", "Can you grant an extension?"):
        assert seen(rare, typed) == typed


@pytest.mark.parametrize("host", HOSTS)
def test_a_name_typed_with_letters_nfkd_leaves_whole_is_masked(rare, host):
    """The mend folded accents by NFKD: Đ, Ł and Ø have no decomposition, so a Vietnamese, Polish or Danish name typed with
    its own letters was not the 835's plain spelling and reached the model."""
    if host == "serverless":
        _serve_named(rare)
    for typed, part in (("What about Trella Đuvranh?", "uvranh"), ("And Zofira Łukovranska?", "ukovranska"),
                        ("Was Brixen Sørvandel paid?", "rvandel"), ("WAS BRIXEN SØRVANDEL PAID?", "RVANDEL")):
        got = seen(rare, typed).split("\n")[0]
        assert part not in got, (typed, got)


def test_a_write_that_reuses_the_log_changes_the_revision(rare):
    """_revision keyed on the store file's time and size and the log's size. A write after a checkpoint reuses the log from
    its start without growing it or touching the store file (while another connection keeps the log: the server's cycle
    runs in a child process on one connection), so the masker kept the old names for up to MASK_TTL."""
    def rev():
        c = rare.api.db()
        try:
            return rare.chat._revision(c)
        finally:
            c.close()
    holder = sqlite3.connect(rare.db)              # the cycle, or any other connection that keeps the log in place
    holder.execute("PRAGMA journal_mode=WAL")
    holder.execute("CREATE TABLE IF NOT EXISTS pad (x)")
    holder.executemany("INSERT INTO pad VALUES (?)", [("x" * 2000,) for _ in range(200)])
    holder.commit()
    holder.execute("PRAGMA wal_checkpoint(PASSIVE)")
    try:
        assert "Brixen" not in seen(rare, "Was Brixen Sorvandel paid?")      # the masker learns now
        before = rev()
        assert rev() == before                                                # a plain read changes nothing
        size = os.path.getsize(rare.db + "-wal")
        holder.execute("UPDATE claims SET patient_last='GRIMVALDE', patient_first='OSTRELLA' "
                       "WHERE patient_control_number='CB0000506C017'")
        holder.commit()
        assert os.path.getsize(rare.db + "-wal") == size                      # the log was reused, not grown
        after = rev()
        got = seen(rare, "And Ostrella Grimvalde?").split("\n")[0]
        holder.execute("UPDATE claims SET patient_last='TROMBELLIQ', patient_first='ASKEVA' "
                       "WHERE patient_control_number='CB0000505C017'")      # a second write in the same log
        holder.commit()
        third = rev()
        again = seen(rare, "And Askeva Trombelliq?").split("\n")[0]
    finally:
        holder.close()
    assert before != after != third, (before == after, after == third)
    assert "Grimvalde" not in got and "Ostrella" not in got, got
    assert "Trombelliq" not in again and "Askeva" not in again, again


def test_a_name_the_question_limit_cuts_is_left_out_whole(rare):
    """The question was cut to MAX_CHARS before it was masked: a name the cut fell inside went out as its first letters.
    A word the cut falls inside is left out whole."""
    n = rare.chat.MAX_CHARS
    q = ("x " * ((n - len("Mark Quill")) // 2)) + "Mark Quillbane"
    assert q.strip()[:n].endswith("Quill")
    got = seen(rare, q).split("\n")[0]
    assert "Quill" not in got and len(got) <= n, got[-40:]
    q = ("x " * ((n - len("member 12345")) // 2)) + "member 1234567890"
    got = seen(rare, q).split("\n")[0]
    assert "12345" not in got, got[-40:]


def _old_copy(site, change):
    """The dashboard's copy as a run of an earlier build left it: `change` run on it, put back in the state folder."""
    import gzip

    from remitwatch import cloud
    from remitwatch.state import LocalState
    st = LocalState(str(site.tmp / "state"))
    p = site.tmp / "old-copy.sqlite"
    p.write_bytes(gzip.decompress(st.get(cloud.SERVING)))
    c = sqlite3.connect(str(p))
    change(c)
    c.commit()
    c.close()
    st.put(cloud.SERVING, gzip.compress(p.read_bytes()))
    site.monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    site.monkeypatch.setattr(site.chat, "_MASKER", fresh_masker())


@pytest.mark.parametrize("change", [lambda c: c.execute("DROP TABLE ask_mask"),
                                    lambda c: c.execute("UPDATE ask_mask SET h='1' WHERE kind='v'")], ids=["no-table", "another-fold"])
def test_a_copy_built_before_the_names_table_waits_for_a_run(rare, change):
    """A serverless site keeps serving the copy it had until a run makes it again, and that copy has no ask_mask: the
    masker learned from the copy alone, which holds only the items' claims, so a patient paid with no item reached the
    model. Now the question waits, in words that say what to do, and a run makes the copy again (SERVING_BUILD 19)."""
    from remitwatch import cloud
    _serve_named(rare)
    _old_copy(rare, change)
    r, fake = ask(rare, [([text("x")], "end_turn")], question="Was Brixen Sorvandel paid?")
    assert r.status_code == 503 and fake.sent == [], (r.status_code, r.text, fake.sent and fake.sent[0]["messages"][-1])
    assert r.json()["detail"] == rare.chat.MASK_NEEDS_RUN
    assert int(cloud.SERVING_BUILD) >= 19          # the first run after the release makes the copy again, with the names


def test_a_copy_whose_names_could_not_be_read_is_made_without_them(rare, monkeypatch):
    """The run learns the names for the copy with the masker's strict reading: a read that fails there no longer stops
    the dashboard's copy, which is made all the same and carries no names, so Ask waits for a run that reads them."""
    from remitwatch import name_mask

    def unreadable(conn):
        raise sqlite3.DatabaseError("database disk image is malformed")
    monkeypatch.setattr(name_mask, "learn", unreadable)
    _serve_named(rare)
    assert rare.c.get("/api/meta").status_code == 200
    r, fake = ask(rare, [([text("x")], "end_turn")], question="Was Brixen Sorvandel paid?")
    assert r.status_code == 503 and fake.sent == [] and r.json()["detail"] == rare.chat.MASK_NEEDS_RUN, (r.status_code, r.text)


@pytest.mark.parametrize("typed,secret", [("Is member 123456789, still open?", "123456789"),
                                          ("Patient SSN 123-45-6789, can you check?", "123-45-6789"),
                                          ("Was check 880000001, from the payer applied?", "880000001"),
                                          ("Claims 4401234567,4401234568 and the rest?", "4401234567"),
                                          ("Claims 4401234567,4401234568 and the rest?", "4401234568")])
def test_a_long_number_before_or_after_a_comma_is_masked(rare, typed, secret):
    """_DIGIT_RUN ended with (?![\\w,]): a member number, an SSN or a check number followed by a comma, as prose writes one,
    was never masked; amounts with commas never make a run of six digits, so they stay."""
    got = seen(rare, typed).split("\n")[0]
    assert secret not in got, got
    kept = "Paid $1,234,567.89 and 1,234,567 lines, 0.1234567 of it."
    assert seen(rare, kept) == kept


@pytest.mark.parametrize("host", HOSTS)
def test_a_read_that_fails_inside_learning_is_never_taken_for_no_names(rare, host):
    """runlog.Scrubber._learn_patients catches every sqlite3.Error itself and returns what it had: one failed read of the
    claims (an I/O error, a damaged page) left no names at all, which the masker kept as learned, and the question went
    out unmasked. The masker's learning raises it: the question waits (a server), and a serverless host masks from its
    copy's table, which it reads without the claims."""
    if host == "serverless":
        _serve_named(rare)
    real = rare.api.db

    def failing():
        conn = real()

        def deny(action, a1, a2, db, src):
            if action == sqlite3.SQLITE_READ and a1 == "claims":
                return sqlite3.SQLITE_DENY       # stands for a read that fails: disk I/O error, a damaged page
            return sqlite3.SQLITE_OK
        conn.set_authorizer(deny)
        return conn
    rare.monkeypatch.setattr(rare.api, "db", failing)
    rare.monkeypatch.setattr(rare.chat, "_MASKER", fresh_masker())
    r, fake = ask(rare, [([text("x")], "end_turn")], question="What do we have for Trella Duvranh?")
    if host == "server":
        assert r.status_code == 503 and fake.sent == [], (r.status_code, r.text)
        assert r.json()["detail"] == rare.chat.MASK_AWAY
    else:
        got = fake.sent[0]["messages"][-1]["content"].split("\n")[0]
        assert r.status_code == 200 and "Duvranh" not in got and "Trella" not in got, (r.status_code, got)


@pytest.mark.parametrize("host", HOSTS)
def test_a_patient_whose_bills_the_archive_took_is_masked(tmp_path, monkeypatch, frozen_hook, host):  # noqa: F811
    """The cold archive moves an old settled bill's 835 claims, 837 rows and items out of the store (archive.MOVED). The
    masker learned only from the store, so a patient whose every bill was archived was no name it held: typed into a
    question, the name reached the model, though Find a claim still opens the bill. The archive keeps the names it takes
    (archive_names), and reads them once out of the files it wrote before (fill_names)."""
    from remitwatch import archive
    from remitwatch.store import Store
    from tests.test_archive import NEW, OLD, TODAY, denial, detect, ingest, visits

    def renamed(claim: str, last: str, first: str) -> str:
        return claim.replace("NM1*QC*1*SAMPLE*PAT", f"NM1*QC*1*{last}*{first}")
    store = Store(str(tmp_path / "s.sqlite"))
    ingest(store, tmp_path, [(visits(1, 8, OLD) + [renamed(denial(50, OLD), "VELLORANDE", "QUISTA")], "20220415"),
                             (visits(100, 8, NEW) + [renamed(denial(150, NEW), "TRAMBOLIQ", "ESKA")], "20260415")])
    detect(store)
    conn = store.conn
    res = archive.run(conn, sink=archive.DirSink(str(tmp_path / "archive")), today=TODAY, run_id="a1", mode="file")
    assert not res["errors"] and res["bills"] >= 1, res
    assert conn.execute("SELECT COUNT(*) FROM claims WHERE patient_last='VELLORANDE'").fetchone()[0] == 0
    store.close()
    import remitwatch.api as api_mod
    from remitwatch import api_chat
    for k, v in (("DB_PATH", str(tmp_path / "s.sqlite")), ("PASSWORD", ""), ("SHOW_PHI", False)):
        monkeypatch.setattr(api_mod, k, v)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT", "REMITWATCH_MODE", "REMITWATCH_STATE_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(api_chat, "_MASKER", fresh_masker())
    site = types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, monkeypatch=monkeypatch, tmp=tmp_path,
                                 db=str(tmp_path / "s.sqlite"))
    if host == "serverless":
        _serve_named(site)
    got = seen(site, "Did Eska Tramboliq's claim get paid? And Quista Vellorande's 2022 one?").split("\n")[0]
    assert "Tramboliq" not in got and "Eska" not in got, got                  # the patient the store holds
    assert "Vellorande" not in got and "Quista" not in got, got               # the patient only the archive holds
    # a file archived before archive_names: its names are read once out of the archive, then never again
    conn = sqlite3.connect(str(tmp_path / "s.sqlite"))
    try:
        assert conn.execute("SELECT COUNT(*) FROM archive_names WHERE last='VELLORANDE' AND first='QUISTA'").fetchone()[0] == 1
        conn.execute("DELETE FROM archive_names")
        conn.execute("UPDATE archive_files SET names_read = NULL")
        conn.commit()
        assert archive.fill_names(conn, archive.DirSink(str(tmp_path / "archive"))) >= 1
        assert archive.fill_names(conn, archive.DirSink(str(tmp_path / "archive"))) == 0
        assert conn.execute("SELECT COUNT(*) FROM archive_names WHERE last='VELLORANDE'").fetchone()[0] == 1
    finally:
        conn.close()


# ------------------------------------------------------------------ documents a maker cannot hold (the review of 8 Dec 2026)
def _with_a_vertical_tab(world, tmp_path) -> tuple[str, str]:
    """A copy of the invented store where one Work now item's payer group carries a vertical tab, as a name read from a
    spreadsheet export can (openpyxl turns _x000B_ into one), and the dashboard's copy of it."""
    import shutil

    from remitwatch import cloud
    from remitwatch.state import LocalState
    db = str(tmp_path / "vt.sqlite")
    shutil.copy(world.db, db)
    c = sqlite3.connect(db)
    try:
        fid = c.execute("SELECT finding_id FROM findings WHERE COALESCE(stale, 0) = 0 AND work_state = 'work_now' ORDER BY finding_id LIMIT 1").fetchone()[0]
        c.execute("UPDATE findings SET payer_group = ? WHERE finding_id = ?", ("INVENTED\x0bHEALTH PLAN", fid))
        c.commit()
        cloud.save_serving(LocalState(str(tmp_path / "vt_state")), c)
    finally:
        c.close()
    return db, str(tmp_path / "vt_state")


TALL_TEXT = "replace(printf('%.60c', 'x'), 'x', 'word ')"      # 300 characters of words, as a query of a text column gives
DOC_CASES = {
    "docx-list-block-store-value": ("docx", [{"list": {"list": "work_now"}}]),
    "xlsx-list-block-store-value": ("xlsx", [{"list": {"list": "work_now"}}]),
    "docx-paragraph-form-feed": ("docx", [{"paragraph": "Work now by payer\x0cas of today"}]),
    "xlsx-heading-vertical-tab": ("xlsx", [{"heading": "Work now\x0bby payer"}, {"table": {"columns": ["Payer"], "rows": [["A\x0bB"]]}}]),
    "pdf-query-rows-of-long-text": ("pdf", [{"query": {"sql": "SELECT " + ", ".join(f"{TALL_TEXT} AS c{i}" for i in range(11))}}]),
    # a list of codes as group_concat(code, ',') gives it: no space to break at
    "pdf-unbroken-value-in-a-narrow-column": ("pdf", [{"query": {"sql": (
        "SELECT 'Alpha' AS clinician, group_concat(c, ',') AS codes, 12 AS lines, 345.5 AS dollars FROM (SELECT '99213' AS c "
        "FROM (WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r WHERE i < 60) SELECT i FROM r))")}}]),
}


@pytest.mark.parametrize("kind", HOSTS)
@pytest.mark.parametrize("case", sorted(DOC_CASES))
def test_a_document_of_text_a_maker_cannot_hold_is_made(case, kind, world, monkeypatch, tmp_path):
    """_cell stripped NUL only: python-docx and openpyxl refused a control character (in a store value, a paragraph, a
    heading that names a sheet), and reportlab a PDF table whose long word squeezed its other columns, and the whole
    question failed with a 502. The text is cleaned and the PDF's columns take the page's width: the file is made."""
    import zipfile
    db, state = _with_a_vertical_tab(world, tmp_path)
    site = serve(monkeypatch, tmp_path, kind, db, state)
    fmt, blocks = DOC_CASES[case]
    r, fake = ask(site, [([tool_use("make_document", {"format": fmt, "title": "Work now", "blocks": blocks})], "tool_use"),
                         ([text("Ready.")], "end_turn")], question="Make me a file of Work now")
    assert r.status_code == 200, (kind, case, r.status_code, r.text[:200])
    (err, got), = tool_results(fake.sent)
    assert not err and got["made"], got
    (f,) = r.json()["files"]
    data = base64.b64decode(f["b64"])
    if fmt in ("docx", "xlsx"):
        z = zipfile.ZipFile(io.BytesIO(data))
        xml = b"".join(z.read(n) for n in z.namelist() if n.endswith(".xml")).decode("utf-8")
        assert "\x0b" not in xml and "\x0c" not in xml
        if case.endswith("store-value"):
            assert "INVENTED HEALTH PLAN" in xml
    else:
        assert data.startswith(b"%PDF")


def test_a_maker_that_fails_is_told_in_words_and_logged_without_its_words(site, monkeypatch):
    """openpyxl's refusal is the cell's own text, and chat() handed it to runlog.caught: with names shown, a patient's
    note. A maker that fails now tells the model in words, the question is answered, and the log keeps the failure's kind,
    never its words."""
    from remitwatch import runlog
    caught = []
    real = runlog.caught
    monkeypatch.setattr(runlog, "caught", lambda exc, step=None, **kw: caught.append((step, str(exc))) or real(exc, step, **kw))

    def refuse(title, blocks):
        raise ValueError("Spoke with ZYXBOURNE QUILLWORTHA\x0cpaid in EMA cannot be used in worksheets.")
    monkeypatch.setitem(site.chat.MAKERS, "xlsx", refuse)
    r, fake = ask(site, [([tool_use("make_document", {"format": "xlsx", "title": "Notes", "blocks": [
        {"table": {"columns": ["a"], "rows": [["1"]]}}]})], "tool_use"), ([text("Ready.")], "end_turn")])
    assert r.status_code == 200, r.text
    (err, got), = tool_results(fake.sent)
    assert err is True and "could not be made" in got["error"], got
    assert caught and not [m for _s, m in caught if "QUILLWORTHA" in m], caught


@pytest.mark.parametrize("fmt", ["xlsx", "docx"])
def test_a_note_with_a_form_feed_makes_a_file_with_names_shown(site, fmt):
    """Names shown: a document of the items' history notes, one of them pasted with a form feed. Made, with the note."""
    import zipfile
    site.monkeypatch.setattr(site.api, "SHOW_PHI", True)
    c = sqlite3.connect(site.api.DB_PATH)
    try:
        fid = c.execute("SELECT finding_id FROM findings LIMIT 1").fetchone()[0]
        c.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, actor, note) VALUES "
                  "(?, '2026-12-01T10:00:00+00:00', 'manual', 'open', 'in_progress', 'Biller', ?)", (fid, "Spoke with ZYXBOURNE\x0cpaid in EMA"))
        c.commit()
    finally:
        c.close()
    r, fake = ask(site, [([tool_use("make_document", {"format": fmt, "title": "Notes", "blocks": [
        {"query": {"sql": "SELECT finding_id, note FROM finding_events WHERE note IS NOT NULL"}}]})], "tool_use"), ([text("Ready.")], "end_turn")])
    assert r.status_code == 200, r.text
    (f,) = r.json()["files"]
    z = zipfile.ZipFile(io.BytesIO(base64.b64decode(f["b64"])))
    xml = b"".join(z.read(n) for n in z.namelist() if n.endswith(".xml")).decode("utf-8")
    assert "Spoke with ZYXBOURNE paid in EMA" in xml


@pytest.fixture
def three_states(tmp_path, monkeypatch, world):
    """The invented items with one expired and one a question of the owner's: three lists, on the server's own store."""
    db = str(tmp_path / "three.sqlite")
    shutil.copy(world.db, db)
    conn = sqlite3.connect(db)
    ids = [r[0] for r in conn.execute("SELECT finding_id FROM findings ORDER BY finding_id")]
    with conn:
        conn.execute("UPDATE findings SET work_state='expired', state_rule='expired', location='EAST CLINIC' WHERE finding_id=?", (ids[0],))
        conn.execute("UPDATE findings SET signal='CONTRACT_RATE_GAP', category='contract', service_family=NULL WHERE finding_id=?", (ids[1],))
    conn.close()
    site = serve(monkeypatch, tmp_path, "server", db, None)
    return types.SimpleNamespace(**vars(site), ids=ids)


def save(site, sql: str, *values) -> None:
    """A change to the store a site reads, as another program would save it."""
    conn = sqlite3.connect(site.db)
    with conn:
        conn.execute(sql, values)
    conn.close()


def test_a_file_made_again_takes_the_first_ones_place(site):
    """One page asked for, three made, so it was made again: both files stood under the answer, by one name."""
    ctx: dict = {"files": []}

    def make(title, words, fmt="pdf"):
        return site.chat.run_tool("make_document", {"format": fmt, "title": title, "blocks": [{"paragraph": words}, TABLE]}, ctx)
    first, again = make("Five things", "Long. " * 900)[0], make("Five things", "Short.")[0]
    assert first["pages"] > 1 and again["pages"] == 1 and "takes_the_place_of" not in first
    assert again["takes_the_place_of"] == again["made"] and [f["name"] for f in ctx["files"]] == ["Five_things.pdf"]
    assert len(base64.b64decode(ctx["files"][0]["b64"])) == again["bytes"]
    # another title or another format is another file, up to the most a question makes; one more is refused, one made again is not
    assert not make("Five things", "Short.", "docx")[1] and not make("Another", "Short.")[1]
    out, err = make("A fourth", "Short.")
    assert err and "At most 3 files" in out["error"] and len(ctx["files"]) == site.chat.MAX_FILES
    assert not make("Another", "Shorter.")[1] and [f["name"] for f in ctx["files"]] == ["Five_things.pdf", "Five_things.docx", "Another.pdf"]


def _words_and_tables(data: bytes) -> tuple[list[str], list[list[list[str]]]]:
    from docx import Document
    doc = Document(io.BytesIO(data))
    return [p.text for p in doc.paragraphs if p.text], [[[c.text for c in row.cells] for row in t.rows] for t in doc.tables]


def test_a_list_in_a_file_is_named_and_reads_in_plain_words(three_states):
    """Its table printed the program's words (CONTRACT_RATE_GAP, work_now) under no title, and the owner's own question as Work now."""
    ctx: dict = {"files": []}
    out, err = three_states.chat.run_tool("make_document", {"format": "docx", "title": "Open work", "blocks": [
        {"list": {"list": "work_now", "category": "denial", "service": "other", "code": "99214"}}, {"heading": "For you"},
        {"list": {"list": "owner_line"}}, {"list": {"list": "expired", "deadline": "any", "payer": "Anthem / BCBS"}}]}, ctx)
    assert not err, out
    said, (work, owner, expired) = _words_and_tables(base64.b64decode(ctx["files"][0]["b64"]))
    # each table has a name, the model's own heading or the list's, with what it was narrowed to and what it comes to
    assert said[1:] == ["Work now: 99214, Denials, Other", "4 items, $470.40.", "For you", "For the owner. 1 item, $117.60.",
                        "Expired: Anthem / BCBS", "1 item, $117.60."]
    assert work[0] == list(three_states.chat.LIST_COLUMNS)
    assert {tuple(r[:5]) + (r[7],) for r in work[1:]} == {("Medical necessity", "Denials", "Anthem / BCBS", "99214", "Other", "Work now")}
    (one,), (gone,) = owner[1:], expired[1:]
    assert (one[0], one[1], one[4], one[7]) == ("Far below Medicare", "Contract rates", "Not labeled yet", "For the owner")
    assert gone[7] == "Expired"
    program = re.compile(r"[A-Z]{3,}_[A-Z]|work_now|cant_check|skin_substitute")
    assert not [c for t in (work, owner, expired) for r in t for c in r if program.search(c)]


def test_lists_of_two_states_are_never_one_figure(three_states):
    """A report of what is open and what has expired was told to the model as "6 items", so six were announced as open."""
    def made(*lists):
        out, err = three_states.chat.run_tool("make_document", {"format": "xlsx", "title": "x", "blocks": [{"list": x} for x in lists]}, {"files": []})
        assert not err, out
        return out["listed"]
    got = made({"list": "work_now"}, {"list": "expired"})
    assert got == {"each_list": [{"list": "Work now", "items": 4, "dollars": 470.4, "the_list_holds": 4, "capped_at": None},
                                 {"list": "Expired", "items": 1, "dollars": 117.6, "the_list_holds": 1, "capped_at": None}],
                   "words": three_states.chat.EACH_LIST}
    assert made({"list": "work_now", "code": "99214"}) == {"list": "Work now: 99214", "items": 4, "dollars": 470.4, "the_list_holds": 4, "capped_at": None}


def test_the_rows_of_a_file_are_all_of_them(three_states):
    """A report of 60 table rows was announced as one of 53: its list and the table the model wrote were left out of the count."""
    def rows_of(fmt, *blocks):
        ctx: dict = {"files": []}
        out, err = three_states.chat.run_tool("make_document", {"format": fmt, "title": "x", "blocks": list(blocks)}, ctx)
        assert not err, out
        return out.get("rows_written"), base64.b64decode(ctx["files"][0]["b64"])
    own = {"table": {"columns": ["A", "B"], "rows": [["a", 1], ["b", 2], ["c", 3]]}}
    asked = {"query": {"sql": "SELECT 1 AS a UNION ALL SELECT 2"}}
    n, data = rows_of("docx", {"paragraph": "Words."}, {"list": {"list": "work_now"}}, own, asked)
    _said, tables = _words_and_tables(data)
    assert n == 4 + 3 + 2 == sum(len(t) - 1 for t in tables)
    assert rows_of("docx", own)[0] == 3 and rows_of("docx", {"paragraph": "Words."})[0] is None
    assert rows_of("csv", {"query": {"sql": "SELECT 1 AS a WHERE 0"}})[0] == 0


def test_a_querys_heads_read_as_words_in_a_file(three_states):
    """A report's table stood under Of_Medicare and total_dollars, the names its query gave them."""
    ctx: dict = {"files": []}
    out, err = three_states.chat.run_tool("make_document", {"format": "docx", "title": "x", "blocks": [
        {"query": {"sql": "SELECT 'x' AS Of_Medicare, 2 AS total_dollars, 3 AS Plain"}}]}, ctx)
    assert not err, out
    _said, (table,) = _words_and_tables(base64.b64decode(ctx["files"][0]["b64"]))
    assert table[0] == ["Of Medicare", "total dollars", "Plain"]


def test_what_expired_is_said_beside_what_is_left_to_work(three_states):
    """Asked what matters about its insurers, Ask said how little was left to chase, and not that the rest had expired unworked."""
    run = lambda name, **args: three_states.chat.run_tool(name, args, {"files": []})      # noqa: E731
    gone = {"items": 1, "dollars": 117.6, "words": three_states.chat.EXPIRED_WORDS}
    alone, err = run("count", list="expired")
    assert not err and (alone["items"], alone["dollars"]) == (1, 117.6) and "expired" not in alone
    for call in (("count", {}), ("group", {"by": "payer"}), ("group", {"by": "service"})):
        for held in ({"list": "work_now"}, {"list": "all_listed"}, {"list": "work_now", "payer": "Anthem / BCBS", "code": "99214"},
                     {"list": "work_now", "deadline": "any"}):       # (any date is the filter's own word for none)
            got, err = run(call[0], **call[1], **held)
            assert not err and got["items"] == 4 and got["expired"] == gone, (call, held, got)
    # under the same filters: nothing of another code's, and none where the question is of days or of a list that is not worked
    for held in ({"list": "work_now", "category": "bundling"}, {"list": "work_now", "deadline": "missed"}, {"list": "waiting"}, {"list": "owner_line"}):
        got, err = run("count", **held)
        assert not err and "expired" not in got, held
    assert "nothing can be recovered" in three_states.chat.EXPIRED_WORDS
    # (it passed its day long ago: a question of what is past its day finds it, and the figure beside another list is still not said)
    save(three_states, "UPDATE findings SET appeal_deadline='2026-01-05', legal_deadline=NULL, closes_on=NULL WHERE finding_id=?", three_states.ids[0])
    assert run("count", list="expired", deadline="expired")[0]["items"] == 1
    got, err = run("count", list="work_now", deadline="expired")
    assert not err and "expired" not in got


def test_an_owners_question_is_never_called_work_now(three_states):
    got, err = three_states.chat.run_tool("list_items", {"list": "owner_line"}, {"files": []})
    assert not err and [r["state"] for r in got["items"]] == ["owner_line"]
    got, err = three_states.chat.run_tool("list_items", {"list": "work_now"}, {"files": []})
    assert not err and {r["state"] for r in got["items"]} == {"work_now"}
    # one that waits on an answer says so: it is in the same list, and nothing is to be done with it today
    save(three_states, "UPDATE findings SET work_state='waiting', state_rule='waiting' WHERE finding_id=?", three_states.ids[1])
    got, err = three_states.chat.run_tool("list_items", {"list": "owner_line"}, {"files": []})
    assert not err and [r["state"] for r in got["items"]] == ["waiting"]


def test_the_instructions_answer_what_the_trials_got_wrong(site):
    said = " ".join(site.chat.system_prompt().split())
    # an allowed amount was told as what the insurer paid, though the patient owed a fifth of it
    assert "never that it paid it" in said and "the patient's part is in it" in said and "what was paid instead" not in said
    # "its worst prices are 75% to 80%", beside a price at 73% in the same report
    assert "Before you write lowest, worst, most, all or every, check it against each row the tool gave" in said
    # ten months of payments called "at most $900 in all" of a year
    assert "say beside the total how many months it covers, and never call it a year's figure" in said
    # a report's prices from a query over the map counted a whole price list's payments as one plan's
    assert "prices always as insurers blocks" in said and "never as a query over imap_cells" in said
    assert "where you say how much is left to chase, say beside it what expired" in said
    # (the sentences first are a report's; a workbook opened with a sheet of words nobody asked for)
    assert "A Word document or a PDF starts with 3 to 5 sentences" in said and "a workbook is its tables" in said


def test_a_list_longer_than_a_file_says_so(three_states, monkeypatch):
    monkeypatch.setattr(three_states.chat, "MAX_ROWS", 3)
    ctx: dict = {"files": []}
    out, err = three_states.chat.run_tool("make_document", {"format": "docx", "title": "x", "blocks": [{"list": {"list": "work_now"}}]}, ctx)
    assert not err and out["listed"] == {"list": "Work now", "items": 3, "dollars": 352.8, "the_list_holds": 4, "capped_at": 3}
    said, (rows,) = _words_and_tables(base64.b64decode(ctx["files"][0]["b64"]))
    assert "The first 3 of 4 items, $352.80." in said and len(rows) == 4


def test_the_items_of_a_list_can_be_told_apart(three_states):
    """Asked which claims to work, Ask gave five rows of one payer, code and amount: nothing told one from another."""
    got, err = three_states.chat.run_tool("list_items", {"list": "expired"}, {"files": []})
    (row,) = got["items"]
    assert not err and (row["clinician"], row["office"], row["type_words"]) == ("TEST PROVIDER", "EAST CLINIC", "Medical necessity")
    got, err = three_states.chat.run_tool("list_items", {"list": "work_now"}, {"files": []})
    assert not err and got["items"] and all("office" not in r and r["clinician"] == "TEST PROVIDER" for r in got["items"])
    tool = next(t for t in three_states.chat.TOOLS if t["name"] == "list_items")["description"]
    assert "clinician, office and visit day" in tool and "service_date" in tool
    # the day is one query away, by the ids the rows give
    got, err = three_states.chat.run_tool("query", {"sql": f"SELECT service_date FROM findings WHERE finding_id = '{row['id']}'"}, {"files": []})
    assert not err and got["rows"] == [["2026-04-01"]]


@pytest.mark.parametrize("kind", HOSTS)
def test_the_documents_listed_items_are_the_worklists_own_count(kind, world, monkeypatch, tmp_path):
    """The model was told a list block's items with a query block's rows added (6 + 2 = 8 against the Worklist's 6), and
    "capped_at 2000" once the two together reached 2,000 though no list was cut. The list's own count, apart from the
    query's rows."""
    site = serve(monkeypatch, tmp_path, kind, world.db, world.state)
    counted, err = site.chat.run_tool("count", {"list": "work_now"}, {"files": []})
    assert not err and counted["items"] > 0
    out, err = site.chat.run_tool("make_document", {"format": "csv", "title": "Work now", "blocks": [
        {"list": {"list": "work_now"}}, {"query": {"sql": "SELECT 1 AS a UNION ALL SELECT 2"}}]}, {"files": []})
    assert not err, out
    assert (out["listed"]["items"], out["listed"]["dollars"], out["listed"]["capped_at"]) == (counted["items"], counted["dollars"], None)
    assert out["rows_written"] == counted["items"] + 2          # (the file's own rows, whoever wrote them)
    many = (f"WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r WHERE i < {site.chat.MAX_ROWS - counted['items']}) "
            "SELECT i FROM r")
    out2, err2 = site.chat.run_tool("make_document", {"format": "csv", "title": "Work now", "blocks": [
        {"list": {"list": "work_now"}}, {"query": {"sql": many}}]}, {"files": []})
    assert not err2 and out2["listed"]["capped_at"] is None and out2["listed"]["items"] == counted["items"], out2


@pytest.mark.parametrize("kind", HOSTS)
def test_a_document_too_large_to_build_is_refused_before_it_is_built(kind, world, monkeypatch, tmp_path):
    """30 query blocks of 2,000 rows (300 are allowed): every row was handed to the Word maker, and the file's size was
    checked only after it was built (a 2,000-row Word table takes seconds and tens of megabytes). Refused in words before
    any maker runs."""
    site = serve(monkeypatch, tmp_path, kind, world.db, world.state)
    rows_sql = ("WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r WHERE i < 2000) SELECT "
                + ", ".join(f"printf('%.20c', 'x') AS c{i}" for i in range(11)) + " FROM r")
    handed = []
    monkeypatch.setitem(site.chat.MAKERS, "docx", lambda title, blocks: handed.append(1) or b"x")
    out, err = site.chat.run_tool("make_document", {"format": "docx", "title": "Big", "blocks": [{"query": {"sql": rows_sql}}] * 30},
                                  {"files": []})
    assert err is True and not handed and "at most" in out["error"], out


# ------------------------------------------------------------- inputs off the schema, and words that say what (8 Dec 2026)
WRONG_TYPED = [
    ("count", {"list": ["work_now"]}),                                         # list: a list, not a word
    ("count", {"list": "work_now", "deadline": ["week"]}),                     # deadline: a list
    ("count", {"list": "work_now", "deadline": {"within": "week"}}),           # deadline: an object
    ("group", {"list": "work_now", "by": ["payer"]}),                          # by: a list
    ("group", {"list": "work_now", "by": "payer", "top": "ten"}),              # top: a word, not a number
    ("list_items", {"list": "work_now", "sort": ["value"]}),                   # sort: a list
    ("list_items", {"list": "work_now", "limit": "five"}),                     # limit: a word
    ("list_items", {"list": "work_now", "limit": {"n": 5}}),                   # limit: an object
    ("make_document", {"format": ["docx"], "title": "Work now", "blocks": [{"paragraph": "x"}]}),
    ("make_document", {"format": "csv", "title": "Work now", "blocks": 5}),   # blocks: a number
    ("make_document", {"format": "csv", "title": "Work now", "blocks": [{"list": {"list": ["work_now"]}}]}),
    ("make_document", {"format": "csv", "title": "Work now", "blocks": [{"list": {"list": "work_now", "sort": ["value"]}}]}),
    ("query", {"sql": "SELECT 'a\ud800b' AS broken_text"}),                   # a lone surrogate: SQLite cannot be handed it
]


@pytest.mark.parametrize("call", WRONG_TYPED, ids=lambda c: f"{c[0]}-{json.dumps(c[1], ensure_ascii=True)[:40]}")
def test_a_wrong_typed_tool_input_is_told_to_the_model_in_words(host, call):
    """The API does not hold a tool call to its schema: a list where a word is expected, or a word where a number is,
    raised TypeError or ValueError out of run_tool, and the whole question failed with a 502 (asking again failed again).
    Told to the model in words, as every other tool tells it."""
    r, fake = ask(host, [([tool_use(*call)], "tool_use"), ([text("That input was not one I can use.")], "end_turn")])
    assert r.status_code == 200, (host.kind, call[0], r.status_code, r.text[:200])
    (err, got), = tool_results(fake.sent)
    assert err is True and isinstance(got.get("error"), str) and got["error"], got
    assert got["error"] != host.chat.TOOL_FAILED, got          # the words say what was wrong, never only that it failed


UNTAKEN = [("count", {"list": "work_now", "payer_group": "Anthem / BCBS"}), ("count", {"list": "work_now", "year": "2025"}),
           ("list_items", {"list": "work_now", "month": "2026-03"}), ("group", {"list": "work_now", "by": "payer", "state": "waiting"}),
           ("make_document", {"format": "csv", "title": "t", "blocks": [{"list": {"list": "work_now", "year": "2025"}}]}),
           ("today", {"part": "counts", "payer": "Anthem / BCBS"})]


@pytest.mark.parametrize("call", UNTAKEN, ids=lambda c: f"{c[0]}-{sorted(c[1])[-1]}")
def test_an_input_a_tool_does_not_take_is_told_never_dropped(host, call):
    """api_chat._given's own rule, which only the views kept: an input a tool does not take (a payer group for payer, a
    year or a month to a count, a state) was dropped and the whole list's figure given, read as the one asked for. Every
    tool, and a document's list block, tells it."""
    got, err = host.chat.run_tool(*call, {"files": []})
    assert err is True and "does not take" in got["error"], (call, got)
    bad = sorted(call[1])[-1] if call[0] != "make_document" else "year"
    assert bad in got["error"], got
    # the same call without it is answered
    ok = dict(call[1])
    if call[0] == "make_document":
        ok["blocks"] = [{"list": {"list": "work_now"}}]
    else:
        ok.pop(bad)
    out, err2 = host.chat.run_tool(call[0], ok, {"files": []})
    assert not err2, out


def test_a_tools_own_failure_is_told_in_words_and_logged_by_its_kind(site, monkeypatch):
    """The last resort: any other failure of one tool is told to the model in fixed words and logged by its kind (never
    its words), and the question is answered."""
    from remitwatch import runlog
    caught = []
    real = runlog.caught
    monkeypatch.setattr(runlog, "caught", lambda exc, step=None, **kw: caught.append((step, str(exc))) or real(exc, step, **kw))

    def boom(args, ctx):
        raise KeyError("ORCHARD-QX-7")
    monkeypatch.setitem(site.chat.RUN, "count", boom)
    out, err = site.chat.run_tool("count", {"list": "work_now"}, {"files": []})
    assert err is True and "could not put in words" in out["error"], out
    assert caught and caught[-1][0] == "chat.tool" and "ORCHARD" not in caught[-1][1] and "KeyError" in caught[-1][1], caught


def test_a_known_tool_given_no_object_is_told_what_it_takes(host):
    """run_tool answered "No such tool." for count when its input was not an object: the model was told the tool is
    missing instead of what was wrong with its call."""
    out, err = host.chat.run_tool("count", ["work_now"], {"files": []})
    assert err is True and out["error"] != "No such tool." and "count" in out["error"], out
    assert host.chat.run_tool("no_such_tool", {}, {"files": []}) == ({"error": "No such tool."}, True)


@pytest.mark.parametrize("call,said", [
    (("make_document", {"format": "csv", "title": "Work now by payer, " * 7, "blocks": [{"table": {"columns": ["a"], "rows": [["1"]]}}]}),
     "title"),
    (("make_document", {"format": "csv", "title": "Work now\nby payer", "blocks": [{"table": {"columns": ["a"], "rows": [["1"]]}}]}),
     "title"),
    (("item", {"code": "CO-197 and N386 and MA130"}), "code"),
    (("collections", {"from": "2026-001"}), "YYYY-MM"),
])
def test_a_value_that_is_not_a_filter_is_named_in_the_words(host, call, said):
    """_text refused every value it checked as "A filter value is too long or not plain text.": a document's title, a
    reason code, a month. The words name what was sent."""
    out, err = host.chat.run_tool(*call, {"files": []})
    assert err is True and out["error"] != "A filter value is too long or not plain text." and said in out["error"], out


@pytest.mark.parametrize("typed", ["anthem / bcbs", "Anthem", "Anthem BCBS", "ANTHEM/BCBS"])
def test_a_payer_written_as_people_write_it_is_found(host, typed):
    """count, group, list_items and a document's list matched a payer group exactly, so a payer written in another case,
    or by part of its name, was counted as 0 items and $0.00, which the model reports as the payer's figure. Found among
    the Worklist's payer groups as the breakdown tool finds one."""
    real, err = host.chat.run_tool("count", {"list": "work_now", "payer": "Anthem / BCBS"}, {"files": []})
    assert not err and real["items"] == 6, real
    for name in ("count", "group", "list_items"):
        args = dict({"list": "work_now", "payer": typed}, **({"by": "payer"} if name == "group" else {}))
        out, err = host.chat.run_tool(name, args, {"files": []})
        assert not err, (name, out)
        assert (out["items"] if name != "list_items" else out["in_list"]["items"]) == real["items"], (name, typed, out)


@pytest.mark.parametrize("call", [("count", {"list": "work_now", "payer": "Nobody Mutual"}),
                                  ("count", {"list": "work_now", "signal": "DENIED_MEDICAL_NECESITY"})])
def test_a_payer_or_a_finding_type_no_list_holds_is_refused_in_words(host, call):
    out, err = host.chat.run_tool(*call, {"files": []})
    assert err is True and ("Anthem / BCBS" in out["error"] or "group by signal" in out["error"]), out


# ----------------------------------------------------------------------------- how a question ends (8 Dec 2026)
class Asked(FakeClient):
    """A model that answers in words when it may not look anything up (tool_choice none), as the real one does."""

    def create(self, **kw):
        if kw.get("tool_choice") == {"type": "none"}:
            self.sent.append(json.loads(json.dumps(kw, default=lambda o: getattr(o, "__dict__", str(o)))))
            usage = types.SimpleNamespace(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0)
            return types.SimpleNamespace(content=[text("Work now holds 6 items, from the lookups so far.")], stop_reason="end_turn", usage=usage)
        return super().create(**kw)


def test_the_last_call_is_asked_to_answer_with_what_it_has(host):
    """The eleventh call offered every tool with nothing asking for an answer; when it asked for one more lookup the person
    got "I could not answer that one from the data" and the ten rounds of figures were dropped. The last call may not look
    anything up (tool_choice none, the tools still defined), and the model is asked to answer with what it has."""
    n = host.chat.MAX_ROUNDS + 1
    fake = Asked([([tool_use("count", {"list": "work_now"}, f"t{i}")], "tool_use") for i in range(n)])
    host.monkeypatch.setattr(host.chat, "_client", lambda: fake)
    r = host.c.post(ASK, json={"messages": [{"role": "user", "text": "How much is in Work now?"}]}, headers=H)
    assert r.status_code == 200, r.text
    last = fake.sent[-1]
    assert len(fake.sent) == n and last["tool_choice"] == {"type": "none"} and last["tools"]
    assert last["messages"][-1]["content"][-1] == {"type": "text", "text": "That was the last lookup: answer now with the figures you have, and say what is left."}
    assert all("tool_choice" not in s for s in fake.sent[:-1])
    assert r.json()["answer"] == "Work now holds 6 items, from the lookups so far."


def test_an_answer_cut_off_at_max_tokens_says_so(host):
    """A reply cut off at MAX_TOKENS was shown as whole: its text could say a file was ready that was never made, and with
    no text the person got "could not answer". It says it was cut off, and how to ask for a long file."""
    said_ready = [([text("Here is the Word document with a table for each clinician."),
                    tool_use("make_document", {"format": "docx", "title": "By clinician", "blocks": [{"heading": "A"}]})], "max_tokens")]
    only_call = [([tool_use("make_document", {"format": "docx", "title": "By clinician", "blocks": [{"heading": "A"}]})], "max_tokens")]
    for replies in (said_ready, only_call):
        r, _fake = ask(host, replies, "Make a Word document with a table for each clinician")
        assert r.status_code == 200 and r.json()["files"] == []
        assert r.json()["answer"].startswith("The answer was cut off") and "list or query block" in r.json()["answer"], r.json()


def test_a_question_stops_calling_the_model_before_its_time_runs_out(host):
    """A question had no time of its own: up to 11 calls of up to 120 seconds each (and the tools' time), so on Vercel the
    function (300 seconds) was stopped mid-question and the person saw Vercel's error page. Each call is given what the
    question has left (QUESTION_SECONDS: 240 on a serverless host), the last kept time to answer, with no lookups."""
    import types as _t
    clock = [0.0]
    host.monkeypatch.setattr(host.chat, "time", _t.SimpleNamespace(monotonic=lambda: clock[0]))
    timeouts = []

    class Slow(Asked):
        def with_options(self, **kw):
            timeouts.append(kw)
            return self

        def create(self, **kw):
            took = min(40.0, (timeouts[-1] if timeouts else {}).get("timeout", 40.0))    # a call ends at its timeout at the latest
            clock[0] += took
            return super().create(**kw)
    n = host.chat.MAX_ROUNDS + 1
    fake = Slow([([tool_use("count", {"list": "work_now"}, f"t{i}")], "tool_use") for i in range(n)])
    host.monkeypatch.setattr(host.chat, "_client", lambda: fake)
    r = host.c.post(ASK, json={"messages": [{"role": "user", "text": "How much is in Work now?"}]}, headers=H)
    assert r.status_code == 200, r.text
    limit = {"server": 420, "serverless": 240}[host.kind]
    assert clock[0] <= limit and (host.kind == "server" or clock[0] < 300), (host.kind, clock[0], len(fake.sent))
    assert fake.sent[-1].get("tool_choice") == {"type": "none"} and r.json()["answer"].startswith("Work now holds")
    assert all(t["timeout"] <= limit for t in timeouts)


def test_a_waiting_module_is_plugged_into_the_registry_not_a_tests_copy():
    """A module imported before api_chat waits to be plugged in at the first tool call; when that call ran while a test
    had put a copy of TOOLS in place (every ask module's fixture does), the tools went into the copy, and the registry
    never had them for the rest of the process. A fresh interpreter, as pytest meets the modules."""
    import os
    import subprocess
    import sys
    script = ("import os\nos.environ.setdefault('REMITWATCH_ALLOW_OPEN', '1')\n"
              "from remitwatch import ask_rates\nfrom remitwatch import api_chat\n"
              "assert 'ask_rates' in api_chat._PENDING, api_chat._PENDING\n"
              "real, real_run = api_chat.TOOLS, api_chat.RUN\n"
              "api_chat.TOOLS, api_chat.RUN = list(real), dict(real_run)\n"
              "api_chat.run_tool('no_such_tool', {})\n"
              "api_chat.TOOLS, api_chat.RUN = real, real_run\n"
              "print(sorted(t['name'] for t in api_chat.TOOLS if t['name'] in ('rates', 'breakdown')), sorted(n for n in api_chat.RUN if n in ('rates', 'breakdown')), sorted(api_chat._PENDING))\n")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "REMITWATCH_DB", "REMITWATCH_MODE"))}
    out = subprocess.run([sys.executable, "-c", script], cwd=root, env=env, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip() == "['breakdown', 'rates'] ['breakdown', 'rates'] []", out.stdout


def test_a_question_that_comes_first_is_offered_a_waiting_modules_tools():
    """The same where the first thing to run is a question: its tools are worked out once, before the first call to the model."""
    import os
    import subprocess
    import sys
    script = ("import types\nfrom remitwatch import ask_rates\nfrom remitwatch import api_chat\n"
              "assert 'ask_rates' in api_chat._PENDING, api_chat._PENDING\n"
              "sent, said = [], types.SimpleNamespace(type='text', text='Here.')\n"
              "client = types.SimpleNamespace(create=lambda **kw: sent.append(kw) or types.SimpleNamespace(content=[said], stop_reason='end_turn'))\n"
              "client.messages = client.beta = client\n"
              "assert api_chat.answer([{'role': 'user', 'text': 'What do our insurers pay?'}], client=client)['answer'] == 'Here.'\n"
              "print(sorted(t['name'] for t in sent[0]['tools'] if t['name'] in ('rates', 'breakdown')))\n")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "REMITWATCH_"))}
    out = subprocess.run([sys.executable, "-c", script], cwd=root, env=dict(env, REMITWATCH_ALLOW_OPEN="1", REMITWATCH_SHOW_PHI="1"),
                         capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip().endswith("['breakdown', 'rates']"), out.stdout


# -------------------------------------------------------------- the Worklist's own rows and count line (8 Dec 2026)
@pytest.fixture(params=HOSTS)
def owner_world(request, tmp_path, monkeypatch):
    """Invented Federal Employee Program claims grouped as a routine-rate review (tests/test_rv_check_pattern_dates.py's
    world): five due 8 June 2025, five due 9 July 2025, analysed on 15 January 2025; the clock then stands at 5 June 2025,
    so "closes this week" holds the first five claims only."""
    import remitwatch.api as api_mod
    from remitwatch import api_chat, cloud
    from remitwatch.state import LocalState
    from remitwatch.store import Store
    from tests.test_rv_check_pattern_dates import _clock, _feed
    from tests.test_sizes_and_rates import World
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_LEDGER", "REMITWATCH_TODAY", "REMITWATCH_STALE_DAYS"):
        monkeypatch.delenv(k, raising=False)
    w = World(tmp_path, "file")
    _feed(w, second=True)
    _clock(monkeypatch, "2025-01-15")
    w.run(today="2025-01-15")
    w.store.close()
    db = str(tmp_path / "s.sqlite")
    api_mod.ensure_server_schema(db)
    for k, v in (("DB_PATH", db), ("PASSWORD", ""), ("OWNER_PASSWORD", ""), ("SHOW_PHI", False)):
        monkeypatch.setattr(api_mod, k, v)
    monkeypatch.setattr(api_chat, "_MASKER", fresh_masker())
    if request.param == "serverless":
        store = Store(db)
        try:
            cloud.save_serving(LocalState(str(tmp_path / "state")), store.conn)
        finally:
            store.close()
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    _clock(monkeypatch, "2025-06-05")
    return types.SimpleNamespace(api=api_mod, chat=api_chat, host=request.param)


def test_a_routine_rate_review_is_its_claims_in_range_in_every_tool(owner_world):
    """Under a deadline filter the Worklist counts a routine-rate review by its claims in range: its count line, and each
    row's window_cents and next_deadline (desk.js). list_items' row, a document's list and group's rows gave the whole
    amount and the last claim's date, and group's groups no longer added up to its own total."""
    from remitwatch import api_ema, runtime
    from tests.test_rv_check_pattern_dates import SHORT
    api_mod, api_chat = owner_world.api, owner_world.chat
    assert runtime.serverless() == (owner_world.host == "serverless")
    page_count = api_ema.count(dict(api_mod.OWNER_GO, deadline="week"))
    assert page_count["n"] == 1 and page_count["cents"] == 5 * SHORT, page_count
    res = api_chat._findings(dict(api_mod.OWNER_GO, deadline="week", owner="only"), "value", 25)
    (row,) = res["items"]
    assert row["window_cents"] == 5 * SHORT and row["shortfall_cents"] == 10 * SHORT
    counted, err = api_chat.run_tool("count", {"list": "owner_line", "deadline": "week"})
    assert not err and counted["dollars"] == 5 * SHORT / 100, counted
    listed, err = api_chat.run_tool("list_items", {"list": "owner_line", "deadline": "week"})
    assert not err
    grouped, err = api_chat.run_tool("group", {"list": "owner_line", "deadline": "week", "by": "payer"})
    assert not err
    made, err = api_chat.run_tool("make_document", {"format": "csv", "title": "Owner week", "blocks": [{"list": {"list": "owner_line", "deadline": "week"}}]})
    assert not err
    (got,) = listed["items"]
    assert (got["dollars"], got["days_left"]) == (5 * SHORT / 100, api_chat._days_left(row["next_deadline"])), got
    assert got["in_range"].startswith("5 lines in range"), got
    assert (grouped["groups"][0]["dollars"], grouped["dollars"]) == (5 * SHORT / 100, 5 * SHORT / 100), grouped
    assert round(sum(g["dollars"] for g in grouped["groups"]) + grouped.get("other_groups", {}).get("dollars", 0), 2) == grouped["dollars"]
    assert "routine_rate_patterns_in_range" not in grouped
    assert made["listed"]["dollars"] == 5 * SHORT / 100, made


@pytest.mark.parametrize("kind", HOSTS)
def test_an_item_open_under_a_later_window_is_dated_by_it(kind, world, monkeypatch, tmp_path):
    """An item past its own date and the payer's limit that states keeps in Work now under a later window (open_late): the
    Worklist row says "Reopen by <day>, late, in N days" (desk.js dueOf); Ask's row gave only days_left and last_day_days,
    both below zero, and read as closed. The row and the item tool give the same days (one helper)."""
    import datetime
    import shutil

    from remitwatch import cloud, runtime
    from remitwatch.state import LocalState
    db = str(tmp_path / "late.sqlite")
    shutil.copy(world.db, db)
    today = datetime.date.fromisoformat(runtime.practice_today())
    day = lambda n: (today + datetime.timedelta(days=n)).isoformat()  # noqa: E731
    c = sqlite3.connect(db)
    try:
        fid = c.execute("SELECT finding_id FROM findings WHERE signal='DENIED_MEDICAL_NECESSITY' ORDER BY finding_id LIMIT 1").fetchone()[0]
        c.execute("""UPDATE findings SET work_state='work_now', state_rule='open_late', appeal_deadline=?, legal_deadline=?, closes_on=?,
                     late_until=?, late_kind='reopening', status='open' WHERE finding_id=?""", (day(-10), day(-5), day(12), day(12), fid))
        c.commit()
        cloud.save_serving(LocalState(str(tmp_path / "late_state")), c)
    finally:
        c.close()
    site = serve(monkeypatch, tmp_path, kind, db, str(tmp_path / "late_state"))
    got, err = site.chat.run_tool("list_items", {"list": "work_now", "limit": 25}, {"files": []})
    assert not err
    row = next(r for r in got["items"] if r["id"] == fid)
    assert (row["days_left"], row["last_day_days"], row["due_days"], row["late_window_days"], row["late_window_kind"]) == (-10, -5, 12, 12, "reopening"), row
    assert row["due"] == "Reopen by: late, in 12 days", row
    item, err = site.chat.run_tool("item", {"id": fid, "part": "why_ranked"}, {"files": []})
    assert not err and {k: item[k] for k in ("days_left", "last_day_days", "due_days", "late_window_days", "late_window_kind", "due")} == \
        {k: row[k] for k in ("days_left", "last_day_days", "due_days", "late_window_days", "late_window_kind", "due")}, item


def test_a_short_list_says_how_many_the_list_holds(host):
    """The Worklist heads its rows with its count line; list_items gave the rows asked for and shown=len(rows), never the
    list's own count, so two rows of six read as the whole list."""
    from remitwatch import api_ema
    whole = api_ema.count(dict(api_ema.TODO_GO))
    got, err = host.chat.run_tool("list_items", {"list": "work_now", "limit": 2}, {"files": []})
    assert not err and whole["n"] > 2 and got["shown"] == 2
    assert got["in_list"]["items"] == whole["n"] and got["in_list"]["dollars"] == round(whole["cents"] / 100, 2), got


BLIND_CALLS = [("count", {"list": "work_now"}), ("group", {"list": "work_now", "by": "payer"}), ("list_items", {"list": "work_now"}),
               ("breakdown", {}), ("breakdown", {"view": "overview"}),
               # every page shows the banner: a document's list (the Worklist's own count and dollars), the Collections
               # panel, the Rates tab and the pages tool's (the review of 8 Dec 2026)
               ("make_document", {"format": "csv", "title": "Work now", "blocks": [{"list": {"list": "work_now"}}]}),
               ("collections", {}), ("rates", {}), ("insurers", {}), ("pages", {"view": "progress"})]


@pytest.mark.parametrize("call", BLIND_CALLS, ids=[f"{n}-{a.get('view', '')}" for n, a in BLIND_CALLS])
def test_a_stale_feed_is_said_beside_work_nows_figures(host, call):
    """The owner's rule 3, "Blindness is loud": while a feed is stale every page says in dollars what the app cannot check
    (api_ema.blind_spot). The invented store's remittances stop on 15 Apr 2026. Ask's Worklist and analysis tools gave
    Work now's figures with no word of it; each now carries the blind spot as the banner says it, and the instructions say
    to tell it beside the figure."""
    bl = host.c.get("/api/ema/blind").json()
    assert bl["blind"] is True and bl["cents"] > 0, bl
    got, err = host.chat.run_tool(*call, {"files": []})
    assert not err, got
    spot = got.get("blind_spot") or {}
    assert spot.get("blind") is True and spot.get("dollars_the_site_cannot_check") == round(bl["cents"] / 100, 2), (call, sorted(got))
    assert any("No remittance after" in ln for ln in spot.get("lines") or []), spot
    assert "blind_spot" in host.chat.system_prompt()


# ------------------------------------------------------------------------------------ the Results tab (8 Dec 2026)
def test_the_results_tool_carries_the_panels_the_tab_draws(site):
    """The Results tab draws "Denials, month by month", the return on cost, the hours saved and the lift, and GET
    /api/results serves them; the results tool sent none of them, so "what is our denial rate?" had no page tool."""
    page = site.c.get("/api/results").json()
    assert page["denials"]["months"] and page["roi"] and page["hours"]
    got, err = site.chat.run_tool("results", {}, {"files": []})
    assert not err and got["ready"]
    months = got["denials"]["months_newest_first"]
    want = page["denials"]["months"][::-1]
    assert [(m["month"], m["answered_lines"], m["denied_lines"], m["line_rate"], m["dollar_rate"]) for m in months] == \
        [(m["month"], m["answered"], m["denied"], m["line_rate"], m["dollar_rate"]) for m in want]
    assert got["denials"]["definition"] == page["denials"]["definition"]
    # a payer's own counts are of the months it answered in, and each row says which: a report of the last 12 months printed them as its own
    payers = got["denials"]["by_payer_group"]
    assert payers and [(p["payer"], p["months_of_payments"]) for p in payers] == \
        [(g["key"], {"from": g["months"][0]["month"], "to": g["months"][-1]["month"]}) for g in page["denials"]["by_group"]]
    assert "give the months with them" in got["denials"]["by_payer_group_words"] and "smaller_payers_left_out" not in got["denials"]
    assert got["roi"].get("basis") == page["roi"].get("basis") and "rows" in got["hours"]
    assert [r["key"] for r in got["hours"]["rows"]] == [r["key"] for r in page["hours"]["rows"]]


def _page_of(first: int, months: int, newest: str) -> dict:
    """The Results tab's denials for one invented payer: 10 lines answered every month and as many refused as the month's number, from the
    month `first` of 2024 (12 is December 2024, 13 January 2025) on."""
    every = [(f"{2024 + (first + i - 1) // 12}-{(first + i - 1) % 12 + 1:02d}", (first + i - 1) % 12 + 1) for i in range(months)]
    rows = [{"month": m, "answered": 100, "denied": d} for m, d in every]
    return {"months": rows[-24:], "newest_835": newest, "by_group": [
        {"key": "Testcare Health", "answered": 100 * months, "denied": sum(d for _m, d in every), "months": rows[-24:]}]}


def test_the_months_a_payers_denials_cover_are_all_that_were_read(site):
    """results.denials reads two years back to the first of that month, 25 months, and lists the newest 24 of them; a payer's
    counts are of all 25."""
    def covers(*page) -> tuple:
        (row,) = site.chat._denials(_page_of(*page))["by_payer_group"]
        return row["months_of_payments"]["from"], row["months_of_payments"]["to"]
    assert covers(12, 25, "2026-12-20") == ("2024-12", "2026-12")
    assert covers(5, 8, "2024-12-20") == ("2024-05", "2024-12") and covers(12, 1, "2024-12-20") == ("2024-12", "2024-12")
    assert covers(3, 25, "2026-03-01") == ("2024-03", "2026-03")          # (two years back over a leap day)
    none = site.chat._denials({"months": [], "newest_835": None})
    assert "by_payer_group" not in none and "by_payer_group_words" not in none and site.chat._denials(None)


def test_each_payers_months_are_its_own_and_every_payer_of_the_table_is_given(site):
    """One payer's year stood as the file's two years, and the payers after the tenth were left out without a word: a supplement plan that
    pays second, asked about by name, was one of them."""
    page = _page_of(12, 25, "2026-12-20")
    late = _page_of(27, 7, "2026-12-20")["by_group"][0]                                   # March to September 2026 alone
    page["by_group"] += [dict(late, key=f"Sampleline {i:02d}") for i in range(11)]
    page["by_group_rest"] = {"n": 3, "answered": 40, "denied": 4, "line_rate": 0.1, "dollar_rate": 0.2, "billed_cents": 100000, "denied_cents": 20000}
    got = site.chat._denials(page)
    rows = got["by_payer_group"]
    assert [r["payer"] for r in rows] == ["Testcare Health"] + [f"Sampleline {i:02d}" for i in range(11)]
    assert rows[0]["months_of_payments"] == {"from": "2024-12", "to": "2026-12"}
    assert all(r["months_of_payments"] == {"from": "2026-03", "to": "2026-09"} for r in rows[1:])
    assert ["last_six_months" in r for r in rows] == [True] * site.chat.SIX_MONTHS_OF + [False] * 2       # (as many as the page shows)
    assert got["smaller_payers_left_out"] == {"payers": 3, "answered_lines": 40, "denied_lines": 4, "line_rate": 0.1}
    assert "as first or as second insurer" in got["by_payer_group_words"] and "with query" in got["by_payer_group_words"]
    # a payer with a row but no month (a record of another version) has no months to name; a table with nothing left out says nothing
    (bare,) = site.chat._denials(dict(page, by_group=[{"key": "Testcare Health", "answered": 5, "denied": 1}],
                                      by_group_rest={"n": 0, "answered": 0}))["by_payer_group"]
    assert bare["months_of_payments"] is None and bare["answered_lines"] == 5
    assert "smaller_payers_left_out" not in site.chat._denials(dict(page, by_group_rest={"n": 0, "answered": 0}))


def test_a_payers_refusals_of_the_last_12_full_months_stand_beside_those_of_all_months(site):
    """A report of the last 12 months printed the refusals of all 23 months on file under its heading."""
    def year(*page) -> dict | None:
        (row,) = site.chat._denials(_page_of(*page))["by_payer_group"]
        return row.get("last_12_full_months")
    # December 2026 is still being paid: December 2025 to November 2026, 12 refused and then 1 to 11
    assert year(12, 25, "2026-12-20") == {"from": "2025-12", "to": "2026-11", "answered_lines": 1200, "denied_lines": 78, "line_rate": 0.065}
    # five months on file and the last of them not full: four are counted, and the months say what was asked for
    assert year(8, 5, "2024-12-05") == {"from": "2023-12", "to": "2024-11", "answered_lines": 400, "denied_lines": 38, "line_rate": 0.095}
    assert year(12, 1, "2024-12-20") is None                                                    # no full month yet
    assert year(12, 3, "") is None and year(12, 3, "2026-13-01") is None                         # (a day no calendar holds,
    assert year(12, 3, "20261220") is None and year(12, 3, "not a day") is None                  # nor one that is no day at all)
    from remitwatch.insights import fee_months
    assert fee_months("2026-12-20") == ("2025-12", "2026-11")                                    # the Insurers page's own months


def test_what_was_lost_says_what_it_counts(site):
    """$39.10 was given as all that was lost to a deadline: the tab counts only what expired while it was in Work now."""
    got, err = site.chat.run_tool("results", {"part": "lost"}, {"files": []})
    assert not err and "while they were in Work now" in got["lost"]["words"] and "part='scoreboard' (lost_dollars)" in got["lost"]["words"]
    board, err = site.chat.run_tool("results", {"part": "scoreboard"}, {"files": []})
    assert not err and "lost_dollars" in board["scoreboard"]                                    # (the field the words send to)


def test_the_lists_say_what_their_dollars_are(site):
    """An item's dollars are the payer's usual allowed amount, the patient's part in it: a count, a list and the lists' groups gave them with no word of it."""
    from remitwatch.api_ema import BASIS
    assert "the patient's part included" in BASIS["shortfall"]
    for tool, args in (("count", {"list": "work_now"}), ("list_items", {"list": "work_now", "limit": 2}), ("count", {"list": "expired"}),
                       ("group", {"list": "work_now", "by": "payer"}), ("group", {"list": "work_now", "by": "service"})):
        got, err = site.chat.run_tool(tool, args, {"files": []})
        assert not err and got["dollars_basis"] == BASIS["shortfall"], (tool, args)


def test_the_instructions_name_both_parts_of_a_gain_and_what_is_still_open(site):
    words = site.chat.system_prompt()
    assert "how much of it the insurer would pay and how much patients would" in words and "use insurers with view prices" in words
    # an expired item a longer window may still cover is named by the item's own mark, the one its row and its panel show, no longer by
    # the words of its deadline's rule: those name the longer window of items it never covers and of items it has closed for too
    assert "unless it carries longer_window" in words and "say beside it what still can" in words
    tool = next(t for t in site.chat.TOOLS if t["name"] == "make_document")
    assert "it writes its own heading and its own notes on how to read it, so put none before it" in tool["description"]


def test_one_part_of_the_results_tab_is_given_alone(site):
    """The whole is tens of thousands of characters, and a question on one payer's refusals read it three times."""
    whole, err = site.chat.run_tool("results", {}, {"files": []})
    assert not err
    tool = next(t for t in site.chat.TOOLS if t["name"] == "results")
    assert tool["input_schema"]["properties"]["part"]["enum"] == list(site.chat.RESULT_PARTS) and "part='denials'" in tool["description"]
    own = {"ready", "message", "as_of", "updating", "part", "blind_spot"}
    assert set(site.chat.RESULT_PARTS.values()) >= set(whole) - own                             # every part of the tab can be asked for
    for part, key in site.chat.RESULT_PARTS.items():
        got, err = site.chat.run_tool("results", {"part": part}, {"files": []})
        assert not err and got["part"] == part and set(got) - own == {key} and got[key] == whole.get(key, "Nothing there yet."), part
    got, err = site.chat.run_tool("results", {"part": "refusals"}, {"files": []})
    assert err and "Name one part: money" in got["error"]
    # a store with none of it says so: an empty answer reads as "nothing was refused"
    three = {k: v for k, v in site.chat._results().items() if k != "denials"}
    site.monkeypatch.setattr(site.chat, "_results", lambda: three)
    got, err = site.chat.run_tool("results", {"part": "denials"}, {"files": []})
    assert not err and got["denials"] == "Nothing there yet."


def test_the_results_tool_says_what_it_leaves_out_and_what_no_page_draws(site, monkeypatch):
    """The results tool cut the scoreboard to its newest 20 weeks (it holds every week since the week of 1 Jan 2026) with
    no word of the rest, sent money's lists by payer, type, action and person as the tab's figures though no page draws
    them, and dropped the tab's "Updating after the analysis..." flag."""
    import pathlib
    import re as _re

    from remitwatch import api_results, results
    c = sqlite3.connect(site.api.DB_PATH)
    try:
        board = results.scoreboard(c, results._today())
    finally:
        c.close()
    got, err = site.chat.run_tool("results", {}, {"files": []})
    assert not err
    weeks, shown = board.get("weeks") or [], got["scoreboard"].get("weeks") or []
    assert len(weeks) > 20 and (len(shown) == len(weeks) or got["scoreboard"].get("weeks_left_out") == len(weeks) - len(shown))
    static = pathlib.Path(site.api.__file__).with_name("static")
    pages = "".join(p.read_text(encoding="utf-8") for p in static.glob("*.js")) + (static / "index.html").read_text(encoding="utf-8")
    assert not {k for k in site.chat.MONEY_LISTS if _re.search(r"(m|money|d\.money)\.%s\b" % k, pages)}      # no page draws them
    money = {"returned_cents": 50000, "a_cents": 30000, "b_cents": 0, "c_cents": 20000, "items": 2,
             "by_payer": [{"key": "Testcare Health", "n": 1, "cents": 30000, "a": 30000, "b": 0, "c": 0}],
             "by_person": [{"key": "Biller Invented", "n": 1, "cents": 30000, "a": 30000, "b": 0, "c": 0}]}
    monkeypatch.setattr(api_results, "_ensure", lambda conn: ({"at": "2026-12-07T10:00:00+00:00", "money": money}, True))
    got, err = site.chat.run_tool("results", {}, {"files": []})
    assert not err
    assert "no page draws these lists" in got["money_brought_back"]["lists_words"], got["money_brought_back"]
    assert got["updating"].startswith("Updating after the newest analysis"), got


# ----------------------------------------------- a page's refusal inside a module's tool: its words, and logged (8 Dec 2026)
AWAY_CALLS = [("providers", {}), ("providers", {"view": "trend"}), ("providers", {"view": "recent"}), ("providers", {"view": "denials"}),
              ("rates", {}), ("rates", {"view": "vs_medicare"}), ("rates", {"view": "your_fees"}), ("today", {}), ("health", {}),
              ("alerts", {}), ("policy", {"view": "given_up"}), ("policy", {"view": "patterns"}), ("payments", {"view": "fees"})]


@pytest.mark.parametrize("call", AWAY_CALLS, ids=[f"{n}-{a.get('view', '')}" for n, a in AWAY_CALLS])
def test_the_sites_storage_out_of_reach_is_said_in_the_pages_words_in_every_tool(tmp_path, monkeypatch, call):
    """The mend made run_tool and _need_analysis say api.db's sentence when a serverless host cannot reach its storage, and
    log it; the modules' own catches said other words ('The provider figures could not be read just now.', 'The site could
    not read its figures just now...') and logged nothing. Every tool says the page's sentence, and it is logged."""
    from remitwatch import cloud
    site = bare_site(tmp_path, monkeypatch, "serverless")

    class Away:
        def connection(self):
            raise cloud.StorageUnavailable("the state folder is out of reach")
    monkeypatch.setattr(cloud, "SERVING_COPY", Away())
    logged = _logged(monkeypatch)
    out, err = site.chat.run_tool(*call, {"files": []})
    assert err is True and out == {"error": STORAGE_AWAY}, out
    assert any(status == 503 for _step, status in logged), logged


BUSY = "The store is being written just now. Try again in a minute."
BUSY_CALLS = {"today": ("api", "brief", ("today", {})), "health": ("api", "sync_status", ("health", {"part": "run"})),
              "alerts": ("api", "alerts_list", ("alerts", {})), "payments-fees": ("api", "fee_payers", ("payments", {"view": "fees"})),
              "policy-patterns": ("api_ema", "policy_table", ("policy", {"view": "patterns"})),
              "providers": ("api", "_activity", ("providers", {"view": "overview"})),
              "provider": ("api", "_activity", ("provider", {"who": "Testcare"})),
              "item": ("api", "finding_page", ("item", {"id": "0" * 24})),
              "control-count": ("api_ema", "count", ("count", {"list": "work_now"}))}


@pytest.mark.parametrize("case", sorted(BUSY_CALLS))
def test_a_pages_refusal_inside_a_tool_is_said_and_logged(case, host):
    """ask_status._page, ask_money._call and _policy_table, and ask_items' providers, provider and item tools turned a
    page's refusal into words and logged nothing (CLAUDE.md: never catch an exception without runlog.caught)."""
    import importlib

    from fastapi import HTTPException
    mod, fn, (name, args) = BUSY_CALLS[case]

    def refuse(*_a, **_k):
        raise HTTPException(409, BUSY)
    host.monkeypatch.setattr(importlib.import_module(f"remitwatch.{mod}"), fn, refuse)
    if name == "provider":          # the clinician found, so the refusal is the detail's own (ask_items calls its _who)
        from remitwatch import ask_items
        host.monkeypatch.setattr(ask_items, "_who", lambda who: "1888888882")
    logged = _logged(host.monkeypatch)
    out, err = host.chat.run_tool(name, args, {"files": []})
    assert err is True and out == {"error": BUSY}, (host.kind, case, out)
    assert any(status == 409 for _step, status in logged), (host.kind, case, logged)


def test_an_alerts_unreadable_detail_is_logged(host):
    from remitwatch import ask_status
    logged = _logged(host.monkeypatch)
    row = ask_status._alert({"kind": "RAMP", "severity": "high", "status": "new", "detail": "{not json"})
    assert "detail" not in row and logged and logged[-1][0] == "ask_status.alert_detail", logged
