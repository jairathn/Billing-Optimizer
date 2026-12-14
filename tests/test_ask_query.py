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


def _remitted(tmp_path, monkeypatch, kind: str, body: str):
    """One invented remittance read and analysed, served by a server from its store or by a serverless host from the
    dashboard's copy of it."""
    from remitwatch import api_chat
    from remitwatch.detect import Detector
    from remitwatch.store import Store
    p = tmp_path / "r0001.RMT"
    p.write_bytes(body.encode())
    db = str(tmp_path / "s.sqlite")
    store = Store(db)
    store.ingest_835_paths([str(p)])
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
    copies it whole into the TAKEBACK item's evidence, which the query tool read with names off. The evidence is read
    only where the site shows names; the item tool and the Fees tab's takebacks keep the reference out either way."""
    out, err = recouped.chat.run_tool("query", {"sql": "SELECT reference FROM plb"}, {"files": []})
    assert err is True, out
    for sql in ("SELECT signal, evidence FROM findings WHERE signal = 'TAKEBACK'", "SELECT json_extract(evidence, '$.reference') FROM findings"):
        out, err = recouped.chat.run_tool("query", {"sql": sql}, {"files": []})
        assert err is True and MBI not in json.dumps(out) and "QUILLWORTHA" not in json.dumps(out), (recouped.kind, sql, out)
    recouped.monkeypatch.setattr(recouped.api, "SHOW_PHI", True)
    out, err = recouped.chat.run_tool("query", {"sql": "SELECT signal, evidence FROM findings WHERE signal = 'TAKEBACK'"}, {"files": []})
    assert not err and MBI in json.dumps(out), out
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


def test_with_names_off_no_readable_column_holds_a_patients_name_or_number(site):
    """Every column the query tool lets the model read, of every table the invented patient store holds, read whole with
    names off (a query and a document's query block): none holds a patient's name or number."""
    import re

    from tests.test_features import PATIENT_SECRETS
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
        hit = [s for s in PATIENT_SECRETS if (s in up if len(s) >= 5 else re.search(rf"(?<![A-Z0-9]){re.escape(s)}(?![A-Z0-9])", up))]
        if hit:
            found[t] = hit
    assert read > 10 and not found, found
