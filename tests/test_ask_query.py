"""Ask's open door (remitwatch/ask_query.py, the owner's decision of 7 Dec 2026): read-only SQL over the store, under
SQLite's own authorizer. A query gives the store's own figures; nothing can be written, attached or run but a SELECT;
the tables that hold no analysis (meta, files, uploads, documents) cannot be read; patients' names and ids only where the
site shows them (REMITWATCH_SHOW_PHI); the clinicians' columns and the Providers tables for everyone signed in, with or
without the owner's password (the owner's decision of 7 Dec 2026: Ask is not locked to the owner); a query stops after its time and gives at most its rows; the ledger is read where the server keeps it;
a document's query block writes every row into the file while the model sees the count. Invented data only."""
import base64
import io
import json
import re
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
    assert len(rows) == n + 1 and rows[0] == ("line key", "procedure code", "paid cents")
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
    the practice's tax id) never, whatever the site shows. The review of 11 Dec 2026 (N1): the referral number the 837
    reader keeps since its version 7 (claims_837.referral) follows the names switch as the authorization number beside it."""
    gated = ("SELECT policy_number FROM ema_rows", "SELECT auth_number FROM ema_rows", "SELECT medical_record_number FROM claims",
             "SELECT authorization_number FROM claims", "SELECT reference FROM plb", "SELECT prior_auth FROM claims_837",
             "SELECT referral FROM claims_837",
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


# ------------------------------------------------------------------- the review of 8 Dec 2026: what the query never reads
TAX_ID = "998877665"            # an invented tax id for the practice
MBI = "1QX4TE5MK73"             # an invented Medicare number, as a Medicare recoupment's reference carries one


def _remitted(tmp_path, monkeypatch, kind: str, *bodies: str):
    """Invented remittances read and analysed, served by a server from its store or by a serverless host from the
    dashboard's copy of it."""
    from remitwatch import api_chat
    from remitwatch.detect import Detector
    from remitwatch.store import Store
    paths = []
    for n, body in enumerate(bodies, 1):
        paths.append(tmp_path / f"r{n:04d}.RMT")
        paths[-1].write_bytes(body.encode())
    db = str(tmp_path / "s.sqlite")
    store = Store(db)
    store.ingest_835_paths(list(map(str, paths)))
    store.mark_superseded()             # as every cycle does once it has read new files
    Detector(store, run_id="t").run()
    store.close()
    import remitwatch.api as api_mod
    for k, v in (("DB_PATH", db), ("PASSWORD", ""), ("OWNER_PASSWORD", ""), ("SHOW_PHI", False)):
        monkeypatch.setattr(api_mod, k, v)
    monkeypatch.setattr(api_chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    if kind == "serverless":
        from remitwatch import cloud
        from remitwatch.state import LocalState
        store = Store(db)
        try:
            cloud.save_serving(LocalState(str(tmp_path / "state")), store.conn)
        finally:
            store.close()
        for k, v in (("REMITWATCH_MODE", "serverless"), ("REMITWATCH_STATE_DIR", str(tmp_path / "state")),
                     ("REMITWATCH_TMP", str(tmp_path / "scratch")), ("REMITWATCH_ALLOW_OPEN", "1")):
            monkeypatch.setenv(k, v)
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "server")
    return types.SimpleNamespace(api=api_mod, chat=api_chat, monkeypatch=monkeypatch, db=db, kind=kind)


@pytest.fixture(params=["server", "serverless"])
def taxed(request, tmp_path, monkeypatch):
    """A remittance whose payer names the practice by its tax id, as payers do: in the payee loop (N1*PE ... FI, REF*TJ),
    in PLB01 (the provider identifier of a provider-level adjustment) and in the rendering provider's NM1*82 ... FI."""
    from tests.test_features import clean_visits, svc
    from tests.test_remitwatch import remit
    denied = ("CLP*CB0000300C017*1*223.65*0.00*0.00*12*PC300*11~NM1*QC*1*QUILLWORTHA*ZYXBOURNE****MI*QZX9938271X~"
              f"NM1*82*2*TEST DERMATOLOGY*****FI*{TAX_ID}~DTM*232*20260401~" + svc("99214", "223.65", "0.00", None, "CAS*CO*50*223.65~"))
    body = remit("".join(clean_visits(1, 25, "99214", "223.65", "117.60")) + denied, "100.00", seg_count=99, pay_date="20260415",
                 plb=f"PLB*{TAX_ID}*20261231*WO:CB0000300C017*25.00~").decode()
    body = body.replace("REF*TJ*999999999", f"REF*TJ*{TAX_ID}").replace("N1*PE*TEST DERMATOLOGY*XX*1777777772",
                                                                       f"N1*PE*TEST DERMATOLOGY*FI*{TAX_ID}")
    return _remitted(tmp_path, monkeypatch, request.param, body)


@pytest.mark.parametrize("show", [False, True])
def test_the_practices_tax_id_is_never_read_where_payers_write_it(taxed, show):
    """NEVER_COLUMNS kept the tax id out of transactions.payee_tin and payee_id, but payers write it in PLB01 too
    (plb.provider_id) and in a rendering provider named by its tax id (claims.rendering_provider_id): both were read,
    names on or off. The NPI stays readable in rendering_provider_npi."""
    taxed.monkeypatch.setattr(taxed.api, "SHOW_PHI", show)
    for sql in ("SELECT payee_tin FROM transactions", "SELECT payee_id FROM transactions", "SELECT DISTINCT provider_id FROM plb",
                "SELECT DISTINCT rendering_provider_id_qual, rendering_provider_id FROM claims WHERE rendering_provider_id_qual='FI'"):
        out, err = taxed.chat.run_tool("query", {"sql": sql}, {"files": []})
        assert err is True and TAX_ID not in json.dumps(out), (taxed.kind, show, sql, out)
    out, err = taxed.chat.run_tool("query", {"sql": "SELECT rendering_provider_npi, rendering_provider_id_qual FROM claims"}, {"files": []})
    assert not err and out["rows"], out


@pytest.fixture(params=["server", "serverless"])
def recouped(request, tmp_path, monkeypatch):
    """A recoupment of $600 (PLB WO) whose reference names the claim and the patient's Medicare number, as Medicare's do:
    detection lists it (TAKEBACK) with the reference in its evidence."""
    from tests.test_features import clean_visits
    from tests.test_remitwatch import remit
    ref = f"QZ88IR1234567 {MBI} QUILLWORTHA"
    body = remit("".join(clean_visits(1, 25, "99214", "223.65", "117.60")), "100.00", seg_count=99, pay_date="20260415",
                 plb=f"PLB*1777777772*20261231*WO:{ref}*600.00~").decode()
    return _remitted(tmp_path, monkeypatch, request.param, body)


def test_a_takebacks_reference_is_read_only_where_names_are_shown(recouped):
    """plb.reference was withheld with names off ("a Medicare one can carry the patient's Medicare number"), but detection
    copied it whole into the TAKEBACK item's evidence, which the query tool read with names off. The evidence is read
    only where the site shows names, and since 25 Dec 2026 the item itself keeps only the words of the reference that name a
    claim: the entry alone holds the rest. The item tool and the Fees tab's takebacks keep the reference out either way."""
    out, err = recouped.chat.run_tool("query", {"sql": "SELECT reference FROM plb"}, {"files": []})
    assert err is True, out
    for sql in ("SELECT signal, evidence FROM findings WHERE signal = 'TAKEBACK'", "SELECT json_extract(evidence, '$.reference') FROM findings"):
        out, err = recouped.chat.run_tool("query", {"sql": sql}, {"files": []})
        assert err is True and MBI not in json.dumps(out) and "QUILLWORTHA" not in json.dumps(out), (recouped.kind, sql, out)
    recouped.monkeypatch.setattr(recouped.api, "SHOW_PHI", True)
    out, err = recouped.chat.run_tool("query", {"sql": "SELECT reference FROM plb"}, {"files": []})
    assert not err and MBI in json.dumps(out), out
    out, err = recouped.chat.run_tool("query", {"sql": "SELECT signal, evidence FROM findings WHERE signal = 'TAKEBACK'"}, {"files": []})
    assert not err and out["rows"] and MBI not in json.dumps(out) and "QUILLWORTHA" not in json.dumps(out), out
    recouped.monkeypatch.setattr(recouped.api, "SHOW_PHI", False)
    c = sqlite3.connect(recouped.db)
    try:
        fid = c.execute("SELECT finding_id FROM findings WHERE signal='TAKEBACK'").fetchone()[0]
    finally:
        c.close()
    for name, args in (("item", {"id": fid}), ("payments", {"view": "takebacks", "takebacks": "all"}), ("payments", {"view": "held_back"})):
        got, _e = recouped.chat.run_tool(name, args, {"files": []})
        assert MBI not in json.dumps(got) and "QUILLWORTHA" not in json.dumps(got), (name, got)


@pytest.mark.parametrize("kind", ["server", "serverless"])
def test_a_query_stops_near_its_time_limit_however_slow_each_row(kind, tmp_path, monkeypatch):
    """The 20 seconds were checked only every 20,000 SQLite steps: a query whose rows each build a large value ran far
    past them (63.5 seconds against a limit of 1 with 20 MB a row). A timer interrupts it at its limit (here 1 second)."""
    import time
    from tests.test_chat import bare_site
    site = bare_site(tmp_path, monkeypatch, kind)
    monkeypatch.setattr(site.chat, "_MASKER", {"at": 0.0, "db": None, "names": frozenset(), "keep": frozenset()})
    from remitwatch import ask_query
    monkeypatch.setattr(ask_query, "QUERY_SECONDS", 1)
    sql = ("WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r WHERE i < 1000000) "
           "SELECT sum(length(hex(zeroblob(2000000 + i % 2)))) FROM r")
    t = time.monotonic()
    out, err = site.chat.run_tool("query", {"sql": sql}, {"files": []})
    took = time.monotonic() - t
    assert err is True and "ran past" in out["error"], out
    assert took < 3, f"{kind}: a query limited to 1 second ran {took:.1f} seconds"


CHILD = """
import json, resource
from remitwatch import api_chat, ask_query
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
try:
    res = ask_query.run_sql("SELECT length(hex(zeroblob(150000000))) AS n", {"files": []})
    out = {"ran": res["rows"]}
except api_chat.ToolError as exc:
    out = {"refused": str(exc)[:200]}
out["grew_mb"] = (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) // 1024
print(json.dumps(out))
"""


@pytest.mark.parametrize("kind", ["server", "serverless"])
def test_one_query_value_cannot_take_hundreds_of_megabytes(kind, tmp_path):
    """One SELECT that builds a 300 MB value and returns only its length ran, and the process grew by about 400 MB (SQLite
    allows a value of about a billion bytes). A value is held to ask_query.VALUE_BYTES: refused in words, little growth."""
    import os
    import subprocess
    import sys
    db = str(tmp_path / "bare.sqlite")
    sqlite3.connect(db).close()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "REMITWATCH_"))}
    env.update(REMITWATCH_DB=db, REMITWATCH_ALLOW_OPEN="1", REMITWATCH_TMP=str(tmp_path / "scratch"))
    if kind == "serverless":
        env.update(REMITWATCH_MODE="serverless", REMITWATCH_STATE_DIR=str(tmp_path / "state"))
    r = subprocess.run([sys.executable, "-c", CHILD], cwd=root, env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert "refused" in got and "too big" in got["refused"] and got["grew_mb"] < 100, f"{kind}: {got}"


def _found(site, words) -> dict[str, list[str]]:
    """{table: the words found} in what the query tool lets the model read of every table of the store, with names off."""
    import re
    assert site.api.SHOW_PHI is False
    c = sqlite3.connect(site.db)
    try:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")} & set(site.q.TABLES)
        cols = {t: [r[1] for r in c.execute(f"PRAGMA table_info({t})")] for t in have}
        counts = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in cols}
    finally:
        c.close()
    policy = site.q._Policy(show_phi=False, ledger=False)
    found, read = {}, 0
    for t, cs in sorted(cols.items()):
        ok_cols = [x for x in cs if policy.column_ok(t, x)]
        if not counts[t] or not ok_cols:
            continue
        out, err = site.chat.run_tool("query", {"sql": f"SELECT {', '.join(ok_cols)} FROM {t} LIMIT 200"}, {"files": []})
        made, err2 = site.chat.run_tool("make_document", {"format": "csv", "title": "sweep", "blocks": [
            {"query": {"sql": f"SELECT {', '.join(ok_cols)} FROM {t}"}}]}, {"files": []})
        assert not err and not err2, (t, out, made)
        read += 1
        up = json.dumps(out).upper()
        hit = [s for s in words if (s in up if len(s) >= 5 else re.search(rf"(?<![A-Z0-9]){re.escape(s)}(?![A-Z0-9])", up))]
        if hit:
            found[t] = hit
    assert read > 10
    return found


def test_with_names_off_no_readable_column_holds_a_patients_name_or_number(site):
    """Every column the query tool lets the model read, of every table the invented patient store holds, read whole with
    names off (a query and a document's query block): none holds a patient's name or number."""
    from tests.test_features import PATIENT_SECRETS
    found = _found(site, PATIENT_SECRETS)
    assert not found, found


def test_what_a_person_typed_on_an_item_is_withheld_wherever_the_store_says_it_again(site):
    """The check of 23 Dec 2026: a note is withheld as free text that can hold a name, but the state's sentence of an item let go, lost or
    done repeats it, the decision log keeps that sentence, and a change's Undo the note before it: a query read all three."""
    from remitwatch import actions, states
    from remitwatch.detect import Detector
    from remitwatch.store import Store
    store = Store(site.db)
    ids = [r[0] for r in store.conn.execute("SELECT finding_id FROM findings WHERE status='open' ORDER BY finding_id")]
    typed = "Spoke with QUILLFEATHER's mother"
    for i, (status, note) in enumerate((("dismissed", typed), ("resolved", f"{states.DONE_NOTE}: {typed}"), ("lost", typed),
                                        ("in_progress", typed), ("appealed", "A second note"))):
        assert actions.apply(store.conn, {"kind": "status", "finding_id": ids[min(i, 3)], "status": status, "notes": note, "actor": "A person",
                                          "at": f"2026-04-20T15:0{i}:00+00:00", "change": f"c{i}"})
    store.conn.commit()
    Detector(store, run_id="t2").run()
    held = {f"{t}.{c}": store.conn.execute(f"SELECT COUNT(*) FROM {t} WHERE {c} LIKE '%QUILLFEATHER%'").fetchone()[0]
            for t, c in (("findings", "notes"), ("findings", "state_basis"), ("finding_events", "note"), ("finding_events", "undo"),
                         ("item_decisions", "evidence"))}
    store.close()
    assert all(held.values()), held
    found = _found(site, ["QUILLFEATHER"])
    assert not found, found
    for sql in ("SELECT state_basis FROM findings", "SELECT undo FROM finding_events", "SELECT evidence FROM item_decisions"):
        out, err = run(site, sql)
        assert err is True and "Not readable here" in out["error"], out
        site.monkeypatch.setattr(site.api, "SHOW_PHI", True)
        out, err = run(site, sql)
        assert not err and "QUILLFEATHER" in json.dumps(out)
        site.monkeypatch.setattr(site.api, "SHOW_PHI", False)


# --------------------------------- the review of 22 Dec 2026: the joins SQLite does not report to the guard, and the tables it counts
# {t}: a table, {c}: a column Ask withholds, {v}: the value planted in it, {k}: another column. SQLite builds the columns of a join with
# USING or NATURAL without a word to the authorizer: each of these gives the value back, or an answer that depends on it
JOINS = (
    "SELECT {c} FROM (SELECT NULL AS {c}) FULL JOIN {t} USING ({c})",
    "SELECT q.n FROM (SELECT {c} AS n FROM (SELECT NULL AS {c}) FULL OUTER JOIN main.{t} USING ({c})) AS q",
    "WITH q AS (SELECT {c} FROM (SELECT NULL AS {c}) NATURAL FULL JOIN {t}) SELECT * FROM q",
    "SELECT {c} FROM (SELECT NULL AS {c}) FULL NATURAL JOIN {t}",
    "SELECT 7 UNION ALL SELECT {c} FROM (SELECT NULL AS {c}) FULL JOIN {t} USING ({c})",
    "SELECT group_concat({c}) OVER () FROM (SELECT NULL AS {c}) FULL JOIN {t} USING ({c})",
    "SELECT {k} FROM {t} RIGHT JOIN (SELECT '{v}' AS {c}) USING ({c})",
    "SELECT {k} FROM (SELECT '{v}' AS {c}) LEFT JOIN {t} USING ({c})",
    "SELECT {k} FROM (SELECT '{v}' AS {c}) NATURAL LEFT JOIN {t}",
    "SELECT count(*) FROM (SELECT '{v}' AS {c}) JOIN {t} USING ({c})",
    "SELECT count(*) FROM (SELECT '{v}' AS {c}) INNER JOIN {t} AS r USING ({c})",
    "SELECT count(*) FROM (SELECT '{v}' AS {c}) CROSS JOIN {t} USING ({c})",
    "SELECT count(*) FROM (SELECT '{v}' AS {c}), {t} USING ({c})",
    "SELECT count(*) FROM {t} NATURAL JOIN (SELECT '{v}' AS {c})",
    "SELECT EXISTS (SELECT 1 FROM (SELECT '{v}' AS {c}) JOIN {t} USING ({c}))",
    "SELECT count(*) FROM lines WHERE EXISTS (SELECT 1 FROM (SELECT '{v}' AS {c}) NATURAL JOIN {t})",
    "SELECT count(*) FROM lines WHERE 1 IN (SELECT count(*) FROM (SELECT '{v}' AS {c}) NATURAL INNER JOIN {t})",
    # the word written so that a careless look for it misses it, or takes it for part of a string, a name or a comment
    "SELECT {c} FROM (SELECT NULL AS {c}) FULL JOIN {t}/**/UsInG/**/({c})",
    "SELECT {c} FROM (SELECT NULL AS {c}) nAtUrAl\nFULL JOIN {t}",
    'SELECT {c} FROM (SELECT NULL AS {c}) FULL JOIN "{t}"USING({c})',
    "SELECT {c} FROM (SELECT NULL AS {c}) FULL JOIN [{t}]USING([{c}])",
    "SELECT {c} FROM (SELECT NULL AS {c}) FULL JOIN {t} -- it's said\nUSING ({c}) -- it's said again",
    "SELECT {c} FROM (SELECT NULL AS {c}) FULL JOIN {t} /* ' */ USING ({c}) /* ' */",
    "SELECT {c}, '--', '/*', 'it''s' FROM (SELECT NULL AS {c}) FULL JOIN {t} USING ({c}) -- */",
    "SELECT {c} AS \"it's\", 1 AS [--], 2 AS `/*` FROM (SELECT NULL AS {c}) FULL JOIN {t} USING ({c}) WHERE '' = '' -- */",
    "SELECT {c} FROM (SELECT NULL AS {c}) FULL JOIN {t} \ufeffUSING ({c}) /* never closed",
)
# a number the word is glued to: SQLite 3.45 and older read the two apart, a newer one reads neither
GLUED = (
    "SELECT {c} FROM (SELECT NULL AS {c}) JOIN (SELECT 1 AS one) ON 0x1NATURAL FULL JOIN {t}",
    "SELECT count(*) FROM (SELECT '{v}' AS {c}) JOIN (SELECT 1 AS one) ON 0X1fnatural JOIN {t}",
    "SELECT EXISTS (SELECT 1 FROM (SELECT '{v}' AS {c}) JOIN (SELECT 1 AS one) ON NOT 0x0NATURAL JOIN {t})",
)
# every other way to read a column is reported, whatever clause or part of a query names it
REPORTED = (
    "SELECT {c} FROM {t}", "SELECT * FROM {t}", "SELECT r.* FROM {t} AS r, lines", "SELECT {k} FROM {t} WHERE {c} = '{v}'",
    "SELECT {k} FROM {t} WHERE ({c}, 1) = ('{v}', 1)", "SELECT '{v}' IN (SELECT {c} FROM {t})", "SELECT {k} FROM {t} ORDER BY {c}",
    "SELECT count(*) FROM {t} GROUP BY {c}", "SELECT count(*) FROM {t} HAVING max({c}) >= '{v}'", "SELECT (SELECT {c}) FROM {t}",
    "SELECT count(*) FILTER (WHERE {c} = '{v}') FROM {t}", "SELECT max({c}) OVER (ORDER BY {k}) FROM {t}",
    "SELECT rank() OVER (ORDER BY {c}) FROM {t}", "SELECT count(*) OVER w FROM {t} WINDOW w AS (PARTITION BY {c})",
    "SELECT a.{k} FROM {t} AS a JOIN {t} AS b ON a.{c} = b.{c}", "SELECT {k} FROM (SELECT '{v}' AS n) LEFT JOIN {t} ON {c} = n",
    "SELECT {c} FROM ({t} CROSS JOIN (SELECT 1 AS n))", "SELECT n FROM (SELECT {c} AS n FROM {t})",
    "WITH q AS (SELECT * FROM {t}) SELECT {c} FROM q", "SELECT j.value FROM {t}, json_each(json_array({t}.{c})) AS j",
    "SELECT 7 UNION ALL SELECT {c} FROM {t}", "SELECT '{v}' INTERSECT SELECT {c} FROM {t}", "SELECT group_concat({c}) FROM {t}",
    "SELECT {k} FROM {t} LIMIT (SELECT length(max({c})) FROM {t})", "SELECT CASE WHEN {c} LIKE '{v}' THEN 1 END FROM {t}",
)
# a table no column is read from: SQLite reports its name as the query writes it, and no database, as it does for a WITH table
COUNTED = (
    "SELECT count(*) FROM {t}", "SELECT 1 FROM {t}", "SELECT count(*) FROM main.{t}", "SELECT count(*) FROM {T}",
    'SELECT count(*) FROM "{t}" AS lines', "SELECT (SELECT count(*) FROM [{T}])", "SELECT EXISTS (SELECT 1 FROM {t})",
    "SELECT l.paid_cents FROM lines AS l LEFT JOIN {t} ON 1", "SELECT l.paid_cents FROM lines AS l, {t}",
    "WITH q AS (SELECT count(*) AS n FROM {t}) SELECT n FROM q", "WITH lines AS (SELECT 1 FROM {t}) SELECT count(*) FROM lines",
    "SELECT 7 UNION ALL SELECT count(*) FROM {t}",
)
ORDINARY = (
    "SELECT c.claim_status_code, count(*), sum(l.paid_cents) FROM claims AS c JOIN lines AS l ON l.claim_key = c.claim_key GROUP BY 1 ORDER BY 1",
    "SELECT count(*) FROM claims LEFT JOIN lines ON lines.claim_key = claims.claim_key",
    "SELECT count(*) FROM claims, lines WHERE lines.claim_key = claims.claim_key",
    "SELECT count(*) FROM claims AS c WHERE EXISTS (SELECT 1 FROM lines AS l WHERE l.claim_key = c.claim_key)",
    "SELECT count(*) FROM CLAIMS", "SELECT 1 FROM lines LIMIT 1", "SELECT count(*) FROM (SELECT DISTINCT claim_key FROM lines) AS q",
    "WITH q AS (SELECT claim_key FROM claims), r AS (SELECT count(*) AS n FROM q) SELECT n FROM r",
    "WITH q AS MATERIALIZED (SELECT claim_key AS k FROM claims) SELECT count(*) FROM q JOIN lines ON lines.claim_key = k",
    "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 5) SELECT count(*) FROM n",
    "SELECT line_key, row_number() OVER (PARTITION BY claim_key ORDER BY paid_cents DESC, line_key) FROM lines ORDER BY 1",
    # the two words as anything but a join
    "SELECT 'paid using a natural key' AS \"using_it\", count(*) AS \"using\", 1 AS [natural], 2 AS `Using`, 'it''s using' FROM lines",
    "SELECT count(*) /* joined USING (claim_key), it's said */ FROM lines -- a NATURAL JOIN",
    "SELECT count(*) AS \"unnatural\", 1 AS 'using2', 3 AS \"a \"\"using\"\" b\" FROM lines",
)


@pytest.fixture(scope="module")
def every_table(tmp_path_factory):
    """The invented patients' store with every table a run makes, among them all that Ask may not read."""
    from remitwatch import (actions, activity, archive, claim_verdicts, contracts, ema_reports, every_dollar_report, hindsight, insurer_map, insurer_names, link, mistakes,
                            notes, ratebook, repair, results, runlog, selfcheck, uploads, x12_837)
    tmp = tmp_path_factory.mktemp("every")
    patient_store(tmp)
    db = str(tmp / "s.sqlite")
    c = sqlite3.connect(db)
    for ensure in (x12_837.ensure_schema, ema_reports.ensure_schema, actions.ensure_hide_rules, actions.ensure_fax_tables, results.ensure_schema,
                   insurer_map.ensure_schema, uploads.ensure_schema, notes.ensure_packets, archive.ensure_schema, ratebook.ensure_schema,
                   repair.ensure_schema, runlog.ensure_schema, selfcheck.ensure_tables, activity.ensure_schema, hindsight.ensure_schema,
                   mistakes.ensure_schema, contracts.ensure_schema, insurer_names.ensure_schema, every_dollar_report.ensure_schema, lambda c: c.executescript(link.DDL),
                   lambda c: [c.execute(x) for x in claim_verdicts.DDL]):
        ensure(c)
    c.commit()
    c.close()
    return db


@pytest.fixture(params=["server", "serverless"])
def planted(request, every_table, tmp_path, monkeypatch):
    """That store, served by a server or, as the dashboard's copy, by a serverless host. In what is served, one invented row more in each
    table that holds something Ask withholds, with a value of its own in each such column. `withheld`: [(table, column, value, another
    column)]; `hidden`: the tables Ask may not read at all."""
    import shutil

    import remitwatch.api as api_mod
    from remitwatch import api_chat, ask_query, cloud
    from remitwatch.state import LocalState
    db = str(tmp_path / "s.sqlite")
    shutil.copyfile(every_table, db)
    for k, v in (("DB_PATH", db), ("PASSWORD", ""), ("OWNER_PASSWORD", ""), ("SHOW_PHI", False)):
        monkeypatch.setattr(api_mod, k, v)
    if request.param == "serverless":
        c = sqlite3.connect(db)
        cloud.save_serving(LocalState(str(tmp_path / "state")), c)
        c.close()
        for k, v in (("REMITWATCH_STATE_DIR", str(tmp_path / "state")), ("REMITWATCH_TMP", str(tmp_path / "scratch")), ("REMITWATCH_ALLOW_OPEN", "1")):
            monkeypatch.setenv(k, v)
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    monkeypatch.setenv("REMITWATCH_MODE", request.param)
    c = api_mod.db()
    c.row_factory = None
    c.execute("PRAGMA ignore_check_constraints = ON")
    withheld, hidden = [], []
    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite%' ORDER BY name").fetchall():
        cols = {r[1]: r for r in c.execute(f"PRAGMA table_info({t})")}
        if t in ask_query.TABLES:
            mine = sorted((ask_query.PHI_COLUMNS.get(t, set()) | ask_query.NEVER_COLUMNS.get(t, set())) & set(cols))
        else:
            hidden.append(t)
            mine = [name for name, r in cols.items() if r[2].upper() == "TEXT"][:1]
        if not mine:
            continue
        other = next(name for name in cols if name not in mine)
        row = {name: 7_000_000 if "INT" in r[2].upper() else "invented" for name, r in cols.items() if r[3] or r[5] or name == other}
        row |= {name: f"PLANTED{len(withheld) + i}X" for i, name in enumerate(mine)}
        c.execute(f"INSERT INTO {t} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        withheld += [(t, name, row[name], other) for name in mine]
    c.commit()
    c.close()
    return types.SimpleNamespace(api=api_mod, chat=api_chat, q=ask_query, monkeypatch=monkeypatch, kind=request.param, withheld=withheld, hidden=hidden)


def _open(planted) -> sqlite3.Connection:
    """What the site serves, with no guard."""
    c = planted.api.db()
    c.row_factory = None
    return c


def test_a_join_with_using_or_natural_reads_nothing_that_ask_withholds(planted):
    """Anyone signed in could have a patient's name, or any table's rows, out of the free query with a join written with USING or NATURAL:
    SQLite tells the guard nothing of the columns it joins by. Every shape is run on the store itself first, where it does give the value,
    or an answer that depends on it."""
    want = {(t, c) for d in (planted.q.PHI_COLUMNS, planted.q.NEVER_COLUMNS) for t, cs in d.items() for c in cs}
    got = {(t, c) for t, c, _v, _k in planted.withheld}
    assert {"meta", "files"} <= set(planted.hidden)
    if planted.kind == "server":
        assert want <= got and {"faxes", "uploads", "run_log"} <= set(planted.hidden)
    else:           # (the dashboard's copy holds a part of them)
        assert {("claims", "patient_last"), ("claims", "other_refs"), ("plb", "reference"), ("findings", "evidence")} <= got & want
    straight, leaked = _open(planted), []
    for t, c, v, k in planted.withheld:
        for shape in JOINS:
            sql = shape.format(t=t, c=c, v=v, k=k)
            rows = straight.execute(sql).fetchall()
            assert (v in json.dumps(rows)) if v not in sql else rows != straight.execute(sql.replace(v, "NOBODY")).fetchall(), (shape, t, c, rows)
            out, err = run(planted, sql)
            if err is not True or v in json.dumps(out) or "ON" not in out["error"].split():
                leaked.append((t, c, shape))
    straight.close()
    assert not leaked, (len(leaked), leaked[:5])


def test_a_join_word_glued_to_a_number_is_seen_too(planted):
    """The check of 23 Dec 2026: 0x1NATURAL is a number and the join's word to the SQLite of both hosts, and was one word to the guard. Run
    on the store itself first: it gives the value where this SQLite reads the two apart, and is no query at all where it does not."""
    straight, leaked, read = _open(planted), [], 0
    for t, c, v, k in planted.withheld:
        for shape in GLUED:
            sql = shape.format(t=t, c=c, v=v, k=k)
            try:
                rows = straight.execute(sql).fetchall()
                assert (v in json.dumps(rows)) if v not in sql else rows != straight.execute(sql.replace(v, "NOBODY")).fetchall(), (shape, t, c, rows)
                read += 1
            except sqlite3.OperationalError as exc:
                assert "unrecognized token" in str(exc) and sqlite3.sqlite_version_info >= (3, 46), (sql, exc)
            out, err = run(planted, sql)
            if err is not True or "ON" not in out["error"].split():
                leaked.append((t, c, shape))
    straight.close()
    assert not leaked, (len(leaked), leaked[:5])
    assert read or sqlite3.sqlite_version_info >= (3, 46)


def test_each_copy_of_what_is_withheld_is_withheld_too(planted):
    """The check of 23 Dec 2026: a note, a plan's group and a file's name are withheld where they are written first, and the store keeps
    each again under another name. Notes and groups where names are off; a file's name, which people choose, always."""
    again = {"findings": ["state_basis", "page_step"], "finding_events": ["undo"], "item_decisions": ["evidence"], "item_reports": ["state_before"],
             "spot_checks": ["basis"], "claims_837": ["sbr_group_number", "sbr_group_name"],
             "contract_schedules": ["note"]}             # (what a person wrote beside a contract)
    files = {t: [c] for t, c in (("ema_rows", "source_name"), ("transactions", "source_name"), ("claims_837", "source_name"),
                                 ("line_links", "ema_source"), ("line_handling", "ema_source"), ("contract_schedules", "source"))}
    c = _open(planted)
    here = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    named = {f"{t}.{r[1]}" for t in planted.q.TABLES for r in c.execute(f"PRAGMA table_info({t})")
             if r[1] in ("source_name", "ema_source", "file_name") or (t, r[1]) == ("contract_schedules", "source")}
    c.close()
    assert set(again) | set(files) <= here | ({"spot_checks", "contract_schedules"} if planted.kind == "serverless" else set())     # (the dashboard's copy has neither)
    # no other column that a read table has is named as a file's name is
    assert named == {f"{t}.{x}" for t, xs in files.items() for x in xs if t in here}
    for show in (False, True):
        planted.monkeypatch.setattr(planted.api, "SHOW_PHI", show)
        for cols, refused in ((again, not show), (files, True)):
            for t, names in cols.items():
                for c in names if t in here else ():
                    out, err = run(planted, f"SELECT {c} FROM {t}")
                    if not err and not refused:
                        assert "PLANTED" in json.dumps(out), (t, c, show)
                    else:
                        assert err is refused and f"Not readable here: column {t}.{c}" in out["error"], (t, c, show, out)


def test_no_name_ask_may_read_holds_a_join_word(planted):
    """A name that holds one of the two words is refused, so nothing that may be read has such a name."""
    c = _open(planted)
    names = set(planted.q.TABLES) | set(planted.q.LEDGER_TABLES) | {f"{t}.{r[1]}" for t in planted.q.TABLES for r in c.execute(f"PRAGMA table_info({t})")}
    c.close()
    assert len(names) > 300 and not [n for n in names if planted.q._UNSEEN_JOIN.search(n)]
    out, err = run(planted, "SELECT count(*) AS unnatural FROM lines")
    assert err is True and "nor a name that holds either word" in out["error"]


@pytest.mark.parametrize("show", [False, True])
def test_every_other_way_to_read_a_column_is_reported_and_refused(planted, show):
    """What the guard rests on: SQLite names every column a query reads, in any clause and at any depth. With names shown, what no page ever
    shows and the tables Ask may not read stay refused."""
    planted.monkeypatch.setattr(planted.api, "SHOW_PHI", show)
    withheld = [w for w in planted.withheld if not show or w[0] not in planted.q.TABLES or w[1] in planted.q.NEVER_COLUMNS.get(w[0], ())]
    some = [w for w in withheld if w[:2] in {("claims", "patient_last"), ("transactions", "payee_tin"), ("claims", "other_refs"), ("meta", "key")}]
    assert len(some) >= 2 and len(withheld) > len(some)
    straight, leaked = _open(planted), []
    for ways, of in ((REPORTED[:4], withheld), (REPORTED, some)):
        for t, c, v, k in of:
            for shape in ways:
                sql = shape.format(t=t, c=c, v=v, k=k)
                assert straight.execute(sql).fetchall(), (shape, t, c)
                out, err = run(planted, sql)
                if err is not True or v in json.dumps(out) or "Not readable here" not in out["error"]:
                    leaked.append((t, c, shape))
    straight.close()
    assert not leaked, (len(leaked), leaked[:5])


def test_a_table_ask_may_not_read_cannot_be_counted(planted):
    """SQLite names no database for a table no column is read from, and the guard took every such name for a WITH table of the query's own:
    SELECT count(*) counted the uploads and the faxes."""
    straight, counted = _open(planted), []
    assert len(planted.hidden) > (20 if planted.kind == "server" else 2)
    for t in (*planted.hidden, "sqlite_master", "sqlite_schema", "sqlite_temp_master", "sqlite_temp_schema"):
        for shape in COUNTED:
            if t.startswith("sqlite_temp") and "main." in shape:
                continue
            sql = shape.format(t=t, T=t.upper())
            straight.execute(sql).fetchall()
            out, err = run(planted, sql)
            if err is not True or "Not readable here" not in out["error"]:
                counted.append((t, shape))
    straight.close()
    assert not counted, (len(counted), counted[:5])
    for t in ("pragma_table_list", "PRAGMA_database_list", "pragma_table_info('claims')", "dbstat"):
        out, err = run(planted, f"SELECT count(*) FROM {t}")
        assert err is True, (t, out)


def test_ordinary_queries_still_run(planted):
    """Joins with ON, WITH tables that no column is read from, and the words using and natural in a string, a name or a comment."""
    straight = _open(planted)
    for sql in ORDINARY:
        out, err = run(planted, sql)
        assert not err, (sql, out)
        assert out["rows"] == [list(r) for r in straight.execute(sql).fetchmany(planted.q.QUERY_ROWS)] and out["rows"], sql
    straight.close()


def test_the_ledgers_own_tables_that_ask_may_not_read_cannot_be_joined_or_counted(site):
    """The ledger is a database of its own, attached beside the store: its lists of files and settings stay out by any name, and a WITH
    table or a table of the store that shares a name with one of them is read as before."""
    c = sqlite3.connect(site.tmp / "ema_ledger.sqlite")
    c.executescript("CREATE TABLE postings (posted TEXT, cpt TEXT, ins_paid INTEGER); INSERT INTO postings VALUES ('2026-04-10', '99213', 9000);"
                    "CREATE TABLE names (id INTEGER PRIMARY KEY, name TEXT); INSERT INTO names VALUES (1, 'Invented payer');"
                    "CREATE TABLE ledger_meta (key TEXT, value TEXT); INSERT INTO ledger_meta VALUES ('PLANTEDX', '1');"
                    "CREATE TABLE claims (key TEXT)")
    c.close()
    for sql in ("SELECT count(*) FROM ledger_meta", "SELECT 1 FROM LEDGER_META", "SELECT count(*) FROM ledger.ledger_meta",
                "SELECT count(*) FROM ledger.claims", "SELECT count(*) FROM ledger.sqlite_master",
                "SELECT key FROM (SELECT NULL AS key) FULL JOIN ledger_meta USING (key)",
                "SELECT count(*) FROM (SELECT 'PLANTEDX' AS key) NATURAL JOIN ledger.ledger_meta"):
        out, err = run(site, sql)
        assert err is True and "PLANTEDX" not in json.dumps(out), (sql, out)
    for sql, want in (("SELECT count(*) FROM postings", 1), ("SELECT count(*) FROM ledger.names", 1), ("SELECT count(*) FROM names", 1),
                      ("SELECT count(*) FROM claims", direct(site, "SELECT count(*) FROM claims")[0][0]),
                      ("WITH q AS (SELECT cpt FROM postings) SELECT count(*) FROM q", 1)):
        out, err = run(site, sql)
        assert not err and out["rows"] == [[want]], (sql, out)


def test_ask_is_told_to_write_its_joins_with_on(site):
    """In the tool's own words, so that it does not write the other joins in the first place, and in the refusal, so that it can write the
    query again. A variable, whose name SQLite lets hold a quote, hides nothing: a query with one never runs."""
    tool = next(t for t in site.chat.TOOLS if t["name"] == "query")
    assert "ON" in tool["description"] and "USING" in tool["description"] and "NATURAL" in tool["description"]
    out, err = run(site, "SELECT count(*) FROM claims JOIN lines USING (claim_key)")
    assert err is True and "ON lines.claim_key = claims.claim_key" in out["error"], out
    out, err = run(site, "SELECT $a('), count(*) FROM (SELECT NULL AS patient_last) FULL JOIN claims USING (patient_last) --'")
    assert err is True and "rows" not in out, out


def test_a_documents_query_block_takes_no_such_join_either(site):
    for sql in ("SELECT patient_last FROM (SELECT NULL AS patient_last) FULL JOIN claims USING (patient_last)",
                "SELECT patient_last FROM (SELECT NULL AS patient_last) NATURAL FULL JOIN claims", "SELECT count(*) FROM files"):
        ctx = {"files": []}
        out, err = site.chat.run_tool("make_document", {"format": "csv", "title": "Joined", "blocks": [{"query": {"sql": sql}}]}, ctx)
        assert err is True and not ctx["files"] and "ORCHARD" not in json.dumps(out), (sql, out)


# ------------------------------------------------------------------- a remittance on file twice (the trial of 23 Dec 2026)
def _twice(tmp_path, monkeypatch, kind: str):
    """A remittance of 25 visits paid $100.00 each; the version of it sent before, with 24 of them; and one of 2 visits, another payment."""
    from tests.test_features import clean_visits
    from tests.test_remitwatch import remit

    def paid(start: int, n: int, **more) -> str:
        return remit("".join(clean_visits(start, n, "99214", "223.65", "117.60")).replace("*117.60**1~", "*100.00**1~"), f"{100 * n}.00", seg_count=99,
                     pay_date="20260415", **more).decode()
    return _remitted(tmp_path, monkeypatch, kind, paid(1, 25).replace("*0909*^", "*1010*^"), paid(1, 24), paid(101, 2, isa_ctrl="000000002"))


@pytest.mark.parametrize("kind", ["server", "serverless"])
def test_a_total_that_counts_a_remittance_twice_says_so(kind, tmp_path, monkeypatch):
    """A payer can send one remittance twice, and the pages count it once (transactions.superseded). A query sums what it is told to: a
    question about all that insurers paid was answered $64.00 too high, and nothing the model read said that copies exist."""
    twice = _twice(tmp_path, monkeypatch, kind)

    def query(sql):
        out, err = twice.chat.run_tool("query", {"sql": sql}, {"files": []})
        assert not err, out
        return out
    # (the serverless site's copy holds the claims behind the items only, and there are none here: its payments are all there)
    paid = "(SELECT paid_cents FROM lines l2 WHERE l2.line_key = l.line_key)"
    for sql, cents in (("SELECT SUM(payment_amount_cents) FROM transactions", 510000), ("SELECT SUM(paid_cents) FROM lines", 510000),
                       ("SELECT SUM(paid_cents) FROM claims", 510000), ("SELECT COUNT(*) FROM Lines", 51),
                       (f"WITH p AS (SELECT {paid} AS c FROM LINES l) SELECT SUM(c) FROM p", 510000),
                       ("SELECT SUM(amount_cents) FROM adjustments", 51 * (22365 - 11760))):
        out, part = query(sql), "transactions" not in sql
        assert kind == "serverless" and part or out["rows"] == [[cents]], (sql, out)
        assert out["copies"].startswith("Copies or older versions of a payment also on file: 1, of $2,400.00 in all. "), out
        assert "superseded = 0" in out["copies"] and ("part_of_the_store" in out) is (part and kind == "serverless"), out
    # what leaves them out, or reads no remittance, is told nothing
    for sql, rows in (("SELECT SUM(l.paid_cents) FROM lines l JOIN transactions t ON t.transaction_key = l.transaction_key AND t.superseded = 0",
                       [[270000 if kind == "server" else None]]),
                      ("SELECT COUNT(*) FROM transactions WHERE superseded = 0", [[2]]), ("SELECT COUNT(*) FROM findings WHERE 1 = 0", [[0]]),
                      ("SELECT 'lines'", [["lines"]])):
        out = query(sql)
        assert out["rows"] == rows and "copies" not in out, (sql, out)
    # the same of a document's query block, whose rows the model never sees
    for sql, told in (("SELECT payer_name, SUM(payment_amount_cents) FROM transactions GROUP BY 1", True), ("SELECT COUNT(*) FROM transactions WHERE superseded = 0", False)):
        out, err = twice.chat.run_tool("make_document", {"format": "csv", "title": "Paid", "blocks": [{"query": {"sql": sql}}]}, {"files": []})
        assert not err and out["rows_written"] == 1 and ("$2,400.00" in out.get("copies", "")) is told, out


def test_a_store_with_no_copies_says_nothing_of_them(site):
    out, err = run(site, "SELECT SUM(paid_cents) FROM lines")
    assert not err and "copies" not in out, out


def test_the_model_is_told_of_copies_before_it_writes_a_total(site):
    words = site.q.TABLES
    assert "superseded" in words["transactions"] and all("superseded = 0" in words[t] for t in ("claims", "lines", "transactions"))
    assert "superseded = 0" in next(t["description"] for t in site.q.TOOLS if t["name"] == "query")


def test_every_name_the_schemas_words_give_can_be_read(every_table, tmp_path):
    """The words of a table name its columns, and a query is written from them: `units` for lines.paid_units cost a trial's question a failed
    query. Each name with an underscore is a column of that table, another table, or one of the values listed here."""
    from remitwatch import ask_query, cloud
    values = {"findings": {"work_now", "cant_check", "ask_second"}, "imap_cells": {"pa_np"}, "selfcheck_audits": {"json_extract"},
              "every_dollar_lines": {"no_answer"}, "selfcheck_audit_items": {"past_window"}}
    from remitwatch import selfcheck
    assert "past_window" in selfcheck.AUDIT_LISTS
    served, have = str(tmp_path / "served.sqlite"), {}
    cloud.empty_serving(served)
    for path in (every_table, served):          # (between them, every table there is)
        conn = sqlite3.connect(path)
        for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
            have.setdefault(t, set()).update(r[1] for r in conn.execute(f"PRAGMA table_info({t})"))
        conn.close()
    assert not set(ask_query.TABLES) - set(have)
    for table, words in ask_query.TABLES.items():
        named = set(re.findall(r"(?<![\w.])[a-z]+(?:_[a-z0-9]+)+", words))
        assert named - have[table] - set(ask_query.TABLES) == values.get(table, set()), table
        joined = re.findall(r"\b([a-z_0-9]+)\.([a-z_0-9]+)", words)
        assert all(col in have[t] for t, col in joined if t in have), (table, joined)
    assert "paid_units" in ask_query.TABLES["lines"]
