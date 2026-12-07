"""Ask's open door (remitwatch/ask_query.py, the owner's decision of 7 Dec 2026): read-only SQL over the store, under
SQLite's own authorizer. A query gives the store's own figures; nothing can be written, attached or run but a SELECT;
the tables that hold no analysis (meta, files, uploads, documents) cannot be read; patients' names and ids only where the
site shows them (REMITWATCH_SHOW_PHI); the clinicians' columns and the Providers tables for everyone signed in, with or
without the owner's password (the owner's decision of 7 Dec 2026: Ask is not locked to the owner); a query stops after its time and gives at most its rows; the ledger is read where the server keeps it;
a document's query block writes every row into the file while the model sees the count. Invented data only."""
import base64
import io
import json
import sqlite3
import types

import pytest
from fastapi.testclient import TestClient

from tests.test_chat import FakeClient, text, tool_results, tool_use
from tests.test_features import patient_store

H = {"X-Requested-With": "remitwatch"}
OWNER_PW = "owner-invented-password-for-tests-42"


@pytest.fixture
def site(tmp_path, monkeypatch):
    patient_store(tmp_path)
    import remitwatch.api as api_mod
    from remitwatch import api_chat, ask_query
    monkeypatch.setattr(api_mod, "DB_PATH", str(tmp_path / "s.sqlite"))
    monkeypatch.setattr(api_mod, "PASSWORD", "")
    monkeypatch.setattr(api_mod, "OWNER_PASSWORD", "")
    monkeypatch.setattr(api_mod, "SHOW_PHI", False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    for name in ("REMITWATCH_CHAT", "REMITWATCH_CHAT_MODEL", "REMITWATCH_CHAT_EFFORT", "REMITWATCH_EMA_LEDGER"):
        monkeypatch.delenv(name, raising=False)
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, q=ask_query, monkeypatch=monkeypatch,
                                 db=str(tmp_path / "s.sqlite"), tmp=tmp_path)


def run(site, sql):
    return site.chat.run_tool("query", {"sql": sql}, {"files": []})


def direct(site, sql):
    c = sqlite3.connect(site.db)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def test_a_query_gives_the_stores_own_figures(site):
    out, err = run(site, "SELECT procedure_code, COUNT(*), SUM(paid_cents) FROM lines GROUP BY procedure_code ORDER BY 1")
    assert not err, out
    assert out["columns"] == ["procedure_code", "COUNT(*)", "SUM(paid_cents)"]
    assert [tuple(r) for r in out["rows"]] == direct(site, "SELECT procedure_code, COUNT(*), SUM(paid_cents) FROM lines GROUP BY 1 ORDER BY 1")
    out, err = run(site, "WITH f AS (SELECT work_state, shortfall_cents FROM findings WHERE COALESCE(stale,0)=0) "
                         "SELECT work_state, COUNT(*), SUM(shortfall_cents) FROM f GROUP BY 1 ORDER BY 1")
    assert not err and out["rows"]


@pytest.mark.parametrize("sql", [
    "INSERT INTO meta(key, value) VALUES ('x', 'y')", "UPDATE findings SET status = 'resolved'", "DELETE FROM findings",
    "DROP TABLE findings", "CREATE TABLE t(x)", "ATTACH DATABASE '/tmp/x.sqlite' AS x", "PRAGMA table_info(findings)",
    "SELECT 1; DELETE FROM findings", "VACUUM", "REPLACE INTO meta(key, value) VALUES ('x', 'y')",
    "WITH x AS (SELECT 1) DELETE FROM findings", "SELECT load_extension('x')", "SELECT * FROM meta",
    "SELECT * FROM files", "SELECT * FROM sqlite_master", "SELECT key FROM main.meta",
])
def test_nothing_but_a_select_of_the_analysis_tables_runs_and_nothing_changes(site, sql):
    before = direct(site, "SELECT COUNT(*), COALESCE(SUM(LENGTH(status)), 0) FROM findings")
    out, err = run(site, sql)
    assert err is True and out["error"], (sql, out)
    assert direct(site, "SELECT COUNT(*), COALESCE(SUM(LENGTH(status)), 0) FROM findings") == before
    assert direct(site, "SELECT COUNT(*) FROM sqlite_master WHERE name = 't'") == [(0,)]


def test_patients_names_only_where_the_site_shows_them(site):
    out, err = run(site, "SELECT patient_last FROM claims LIMIT 1")
    assert err is True and "names" in out["error"]
    out, err = run(site, "SELECT COUNT(*) FROM claims WHERE patient_last = 'ORCHARD'")      # a name used in a filter too
    assert err is True
    site.monkeypatch.setattr(site.api, "SHOW_PHI", True)
    out, err = run(site, "SELECT DISTINCT patient_last FROM claims ORDER BY 1")
    assert not err and ["ORCHARD"] in out["rows"]


def test_the_clinicians_are_open_to_everyone_signed_in_with_or_without_an_owners_password(site):
    # the owner's decision of 7 Dec 2026: Ask is not locked to the owner
    sql = "SELECT rendering_provider_npi, SUM(paid_cents) FROM lines GROUP BY 1"
    for pw in ("", OWNER_PW):
        site.monkeypatch.setattr(site.api, "OWNER_PASSWORD", pw)
        out, err = run(site, sql)
        assert not err, out
        # the Providers tab's tables are readable too (this invented store has none of them)
        assert site.q._policy({}).table_ok("main", "provider_days") and site.q._policy({}).column_ok("claims", "rendering_provider_npi")


def test_a_question_about_the_clinicians_needs_no_owners_password_sent(site):
    site.monkeypatch.setattr(site.api, "OWNER_PASSWORD", OWNER_PW)
    sql = "SELECT rendering_provider_npi, COUNT(*) FROM claims GROUP BY 1"
    for headers in ({}, {"X-Owner-Password": "not-the-password"}, {"X-Owner-Password": OWNER_PW}):
        fake = FakeClient([([tool_use("query", {"sql": sql})], "tool_use"), ([text("x")], "end_turn")])
        site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
        r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": "Lines by clinician?"}]}, headers=dict(H, **headers))
        assert r.status_code == 200, r.text
        (err, got), = tool_results(fake.sent)
        assert not err, got


def test_a_long_query_stops_and_says_so(site):
    site.monkeypatch.setattr(site.q, "QUERY_SECONDS", 0.2)
    out, err = run(site, "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT COUNT(*) FROM n")
    assert err is True and "seconds" in out["error"]


def test_at_most_the_rows_come_back_and_the_rest_are_counted_as_more(site):
    out, err = run(site, "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 500) SELECT x FROM n")
    assert not err and out["shown"] == site.q.QUERY_ROWS and out["more"] is True and "GROUP BY" in out["note"]


def test_the_schema_lists_what_may_be_read(site):
    out, err = site.chat.run_tool("schema", {}, {"files": []})
    assert not err
    names = {t["table"] for t in out["tables"]}
    assert {"claims", "lines", "findings", "adjustments"} <= names and not names & {"meta", "files", "uploads"}
    claims = next(t for t in out["tables"] if t["table"] == "claims")
    assert "patient_last" not in claims["columns"] and "procedure_code" not in claims["columns"]
    assert any("Patients' names" in n for n in out["notes"])
    site.monkeypatch.setattr(site.api, "OWNER_PASSWORD", OWNER_PW)          # the clinicians' columns stay listed for everyone
    out, _ = site.chat.run_tool("schema", {"table": "claims"}, {"files": []})
    assert "rendering_provider_npi" in out["tables"][0]["columns"] and not any("owner" in n for n in out["notes"])
    out, err = site.chat.run_tool("schema", {"table": "meta"}, {"files": []})
    assert err is True


def test_the_ledger_is_read_where_the_server_keeps_it(site):
    led = site.tmp / "ema_ledger.sqlite"
    c = sqlite3.connect(led)
    c.execute("CREATE TABLE postings (posted TEXT, svc TEXT, cpt TEXT, ins_paid INTEGER, pat_paid INTEGER)")
    c.executemany("INSERT INTO postings VALUES (?,?,?,?,?)", [("2026-04-10", "2026-04-01", "99213", 9000, 2500),
                                                             ("2026-05-02", "2026-04-20", "11102", 0, 4000)])
    c.execute("CREATE TABLE names (id INTEGER PRIMARY KEY, name TEXT)")
    c.commit()
    c.close()
    out, err = run(site, "SELECT substr(posted, 1, 7) AS m, SUM(ins_paid), SUM(pat_paid) FROM ledger.postings GROUP BY 1 ORDER BY 1")
    assert not err, out
    assert out["rows"] == [["2026-04", 9000, 2500], ["2026-05", 0, 4000]]
    out, err = run(site, "SELECT * FROM ledger.ledger_meta")
    assert err is True
    from remitwatch import runtime
    site.monkeypatch.setattr(runtime, "serverless", lambda: True)
    real = site.api.db
    site.monkeypatch.setattr(site.api, "db", lambda: real())            # the serverless site reads its dashboard copy
    out, err = run(site, "SELECT COUNT(*) FROM ledger.postings")
    assert err is True                                                   # no ledger there
    out, _ = site.chat.run_tool("schema", {}, {"files": []})
    assert any("not read on this site" in n for n in out["notes"])


def test_a_documents_query_block_writes_every_row_and_the_model_sees_the_count(site):
    import openpyxl
    n = direct(site, "SELECT COUNT(*) FROM lines")[0][0]
    fake = FakeClient([([tool_use("make_document", {"format": "xlsx", "title": "Every line",
                                                     "blocks": [{"query": {"sql": "SELECT line_key, procedure_code, paid_cents FROM lines"}}]})], "tool_use"),
                       ([text("Ready.")], "end_turn")])
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": "Every line to Excel"}]}, headers=H)
    assert r.status_code == 200, r.text
    (err, made), = tool_results(fake.sent)
    assert not err and made["rows_written"] == n
    (f,) = r.json()["files"]
    rows = list(openpyxl.load_workbook(io.BytesIO(base64.b64decode(f["b64"]))).active.iter_rows(values_only=True))
    assert len(rows) == n + 1 and rows[0] == ("line_key", "procedure_code", "paid_cents")
    assert "procedure_code" not in json.dumps(fake.sent[-1]["messages"][-1])          # the rows never went to the model


def test_a_typed_name_reaches_ask_where_the_site_shows_names(site):
    site.monkeypatch.setattr(site.chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    for show, kept in ((False, False), (True, True)):
        site.monkeypatch.setattr(site.api, "SHOW_PHI", show)
        fake = FakeClient([([text("x")], "end_turn")])
        site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
        r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": "Claims for ORCHARD, Lee?"}]}, headers=H)
        assert r.status_code == 200
        assert ("ORCHARD" in fake.sent[0]["messages"][-1]["content"]) is kept


def test_a_query_is_never_logged(site):
    from remitwatch import runlog
    logged = []
    real = runlog.event
    site.monkeypatch.setattr(runlog, "event", lambda *a, **k: logged.append((a, k)) or real(*a, **k))
    site.monkeypatch.setattr(site.api, "SHOW_PHI", True)
    fake = FakeClient([([tool_use("query", {"sql": "SELECT patient_last FROM claims WHERE patient_last = 'ORCHARD'"})], "tool_use"),
                       ([text("ORCHARD has one claim.")], "end_turn")])
    site.monkeypatch.setattr(site.chat, "_client", lambda: fake)
    r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": "Claims for ORCHARD?"}]}, headers=H)
    assert r.status_code == 200
    assert logged and all("ORCHARD" not in json.dumps(x, default=str) for x in logged)


def test_the_names_the_837s_and_the_ar_keep_are_read_only_where_the_site_shows_names(site):
    # the owner's decision of 7 Dec 2026 keeps the patient's name from the 837s and EMA's A/R report: Ask reads them
    # exactly as it reads the remittance's names, only with REMITWATCH_SHOW_PHI on
    from remitwatch import ema_reports, x12_837
    c = sqlite3.connect(site.db)
    x12_837.ensure_schema(c)
    ema_reports.ensure_schema(c)
    c.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, patient_last, patient_first, subscriber_id) "
              "VALUES ('k1', 'CB0000901C017', 'SENTNAME', 'ECHO', 'WMEM000901')")
    c.execute("INSERT INTO ema_ar (file_id, row_no, claim_id, patient_name, initials) VALUES ('f1', 1, 'CB0000902C017', 'Arname, Foxtrot', 'FA')")
    c.commit()
    c.close()
    for sql in ("SELECT patient_last FROM claims_837", "SELECT subscriber_id FROM claims_837", "SELECT patient_name FROM ema_ar"):
        out, err = run(site, sql)
        assert err is True and "names" in out["error"], (sql, out)
    out, err = run(site, "SELECT COUNT(*) FROM claims_837")
    assert not err
    site.monkeypatch.setattr(site.api, "SHOW_PHI", True)
    out, err = run(site, "SELECT patient_last FROM claims_837")
    assert not err and ["SENTNAME"] in out["rows"]
    out, err = run(site, "SELECT patient_name FROM ema_ar")
    assert not err and ["Arname, Foxtrot"] in out["rows"]


def test_member_record_and_free_reference_numbers_follow_the_names_switch_and_bank_details_never_go(site):
    """The review of 7 Dec 2026: with names off, the member ID EMA's rows hold (policy_number), the record number and the
    free-form references of a remittance reached the model under other column names. Now a member, record or
    authorization number, and a takeback's reference, read only where the site shows names; a remittance's free-form
    references, and the bank accounts, the tax id and the receiver numbers on a payment (the interchange's receiver can be
    the practice's tax id) never, whatever the site shows."""
    gated = ("SELECT policy_number FROM ema_rows", "SELECT auth_number FROM ema_rows", "SELECT medical_record_number FROM claims",
             "SELECT authorization_number FROM claims", "SELECT reference FROM plb", "SELECT prior_auth FROM claims_837",
             "SELECT note FROM spot_checks", "SELECT note FROM hide_rules", "SELECT batch_name FROM ema_rows",
             "SELECT group_number FROM claims", "SELECT group_number FROM ema_rows")
    never = ("SELECT other_refs FROM claims", "SELECT other_refs FROM lines", "SELECT payee_account FROM transactions",
             "SELECT payer_account FROM transactions", "SELECT payee_tin FROM transactions", "SELECT payee_id FROM transactions",
             "SELECT source_name FROM transactions", "SELECT source_name FROM ema_rows", "SELECT source_name FROM claims_837",
             "SELECT isa_receiver FROM transactions", "SELECT gs_receiver FROM transactions",
             "SELECT receiver_id FROM transactions")
    from remitwatch import actions, results, x12_837
    c = sqlite3.connect(site.db)
    x12_837.ensure_schema(c)
    actions.ensure_hide_rules(c)
    results.ensure_schema(c)
    c.close()
    for sql in gated + never:
        out, err = run(site, sql)
        assert err is True, (sql, out)
    site.monkeypatch.setattr(site.api, "SHOW_PHI", True)
    for sql in gated:
        out, err = run(site, sql)
        assert not err, (sql, out)
    for sql in never:
        out, err = run(site, sql)
        assert err is True, (sql, out)
    out, err = run(site, "SELECT * FROM claims")
    assert err is True                                  # a star reads other_refs too: refused, never half answered
