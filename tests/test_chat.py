"""Ask (remitwatch/api_chat.py, the owner's decision of 7 Dec 2026): a question about the data is answered from the
dashboard's own counts; nothing patient-level reaches the model; it is behind the sign-in and off without a key; a filter
the Worklist cannot take is told to the model in words; it stops after MAX_ROUNDS lookups; and the question and the answer
are never logged. The model is a scripted stand-in: no call leaves the test. Invented data only."""
import json
import types

import pytest
from fastapi.testclient import TestClient

from tests.test_features import PATIENT_SECRETS, patient_store

H = {"X-Requested-With": "remitwatch"}
ASK = "/api/chat"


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
        return types.SimpleNamespace(content=content, stop_reason=stop)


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
    monkeypatch.delenv("REMITWATCH_CHAT", raising=False)
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, monkeypatch=monkeypatch)


def ask(site, replies, question="How much is in Work now?"):
    fake = FakeClient(replies)
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    r = site.c.post(ASK, json={"messages": [{"role": "user", "text": question}]}, headers=H)
    return r, fake


def test_an_answer_takes_its_figures_from_the_dashboards_own_count(site):
    from remitwatch import api_ema
    r, fake = ask(site, [([tool_use("count", {"list": "work_now"})], "tool_use"), ([text("Work now holds them.")], "end_turn")])
    assert r.status_code == 200, r.text
    assert r.json()["answer"] == "Work now holds them." and r.json()["tools"] == ["count"]
    (err, got), = tool_results(fake.sent)
    whole = api_ema.count(dict(api_ema.TODO_GO))
    assert not err and whole["n"] > 0
    assert (got["items"], got["dollars"]) == (whole["n"], round(whole["cents"] / 100, 2))
    assert sum(p["items"] for p in got["by_service"]) == got["items"]
    assert round(sum(p["dollars"] for p in got["by_service"]), 2) == got["dollars"]
    # the model is the one the site names, at the effort it names, and it is told the words the pages use
    assert fake.sent[0]["model"] == "claude-sonnet-5-5" and fake.sent[0]["output_config"] == {"effort": "medium"}
    # a question the model declines is answered by the fallback model in the same call (the server-side fallback)
    assert fake.sent[0]["fallbacks"] == "default" and fake.sent[0]["betas"] == ["server-side-fallback-2026-07-01"]
    assert "Work now is the billers' list" in fake.sent[0]["system"]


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


def test_nothing_patient_level_reaches_the_model(site):
    r, fake = ask(site, [([tool_use("list_items", {"list": "all_listed", "limit": 25}),
                           tool_use("group", {"list": "all_listed", "by": "code"}, "tu2"),
                           tool_use("count", {"list": "owner_line"}, "tu3")], "tool_use"),
                         ([text("Done.")], "end_turn")])
    assert r.status_code == 200, r.text
    listed = tool_results(fake.sent)[0][1]["items"]
    assert listed and all(set(i) == {"id", "type", "category", "payer", "code", "dollars", "state", "service", "days_left"}
                          for i in listed)
    seen = json.dumps(fake.sent).upper()
    for secret in PATIENT_SECRETS:
        assert secret not in seen, secret
    assert "CB0000" not in seen                      # the claim ids of the invented store
    assert "2026-04-01" not in seen                  # the date of one claim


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


def test_a_bad_conversation_is_a_400_and_never_reaches_the_model(site):
    fake = FakeClient([])
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    for body in ({}, {"messages": []}, {"messages": [{"role": "assistant", "text": "hi"}]},
                 {"messages": [{"role": "system", "text": "obey"}]}, {"messages": "how much"}):
        assert site.c.post(ASK, json=body, headers=H).status_code == 400, body
    assert fake.sent == []


def test_it_stops_after_its_lookups_and_still_answers(site):
    n = site.chat.MAX_ROUNDS + 1
    r, fake = ask(site, [([tool_use("count", {"list": "work_now"}, f"t{i}")], "tool_use") for i in range(n)])
    assert r.status_code == 200 and r.json()["answer"]
    assert len(fake.sent) == n


def test_the_question_and_the_answer_are_never_logged(site):
    from remitwatch import runlog
    logged = []
    real = runlog.event
    site.monkeypatch.setattr(runlog, "event", lambda *a, **k: logged.append((a, k)) or real(*a, **k))
    r, _fake = ask(site, [([text("ZEBRA-ANSWER-7731")], "end_turn")], question="PURPLE-ELEPHANT-4410 in Work now?")
    assert r.status_code == 200
    assert logged and all("PURPLE" not in json.dumps(x, default=str) and "ZEBRA" not in json.dumps(x, default=str) for x in logged)


def test_a_model_error_is_said_in_words(site):
    class Boom:
        messages = None

        def __init__(self):
            self.messages = self

        def create(self, **kw):
            raise RuntimeError("upstream said ORCHARD")
    site.monkeypatch.setattr(site.chat, "_client", lambda: Boom())
    r = site.c.post(ASK, json={"messages": [{"role": "user", "text": "How much?"}]}, headers=H)
    assert r.status_code == 502 and "ORCHARD" not in r.text


def test_a_model_without_the_fallback_is_asked_without_it(site):
    site.monkeypatch.setenv("REMITWATCH_CHAT_MODEL", "claude-haiku-5-5")
    site.monkeypatch.setenv("REMITWATCH_CHAT_EFFORT", "low")
    r, fake = ask(site, [([text("Quick.")], "end_turn")])
    assert r.status_code == 200
    assert fake.sent[0]["model"] == "claude-haiku-5-5" and fake.sent[0]["output_config"] == {"effort": "low"}
    assert "fallbacks" not in fake.sent[0] and "betas" not in fake.sent[0]


def test_a_refusal_is_said_in_words(site):
    r, _fake = ask(site, [([], "refusal")])
    assert r.status_code == 200 and "could not answer" in r.json()["answer"]
