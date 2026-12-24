"""Ask's privacy, every tool at once (the review of 8 Dec 2026): the planted world of tests/test_runlog.py (a full server cycle with the planted
835 patient, EMA's A/R and Production reports, a biller's note naming the patient), plus planted rows in the tables that
world leaves empty (a takeback's reference, an 837, an EMA export row, a hidden reason's note, a spot check's note) and a
remittance that names the practice's bank accounts, receiver numbers and tax id. Every tool, every view, with names off,
on the server's store and on the dashboard's copy a serverless host serves: no byte the model is shown may hold a planted
identifier. Invented data only."""
import base64
import io
import json
import re
import sqlite3
import types
import zipfile

import pytest
from fastapi.testclient import TestClient

from tests.test_runlog import (FIRST, LAST, MEMBER, MRN, REPORT_NOTE, REPORTER, _env, _note_reader,  # noqa: F401
                               _plant_report, _report_files, denial_files)

TAX_ID = "998877665"
PLANTED = [LAST, FIRST, "Vexmoorstad", "Thaddeusine", MEMBER, MRN, "1960", "02/29", "PAQX7781", "RFQX6623", "AUQX5531", "GRPQX44",
           "QXACCT7731", "QXACCT7742", "QXRCV5521", "QXRCVR77", "r001.RMT", "AR 2026", "Production(Sheet1)", TAX_ID, "ZELQUORIN"]
# the tax id is planted in the payee loop, REF*TJ and PLB01 (plb.provider_id, which no query reads since the review)


def _held(text: str) -> list[str]:
    """The planted values the text holds. The birth year counts as a number of its own, or in the birth date written in
    digits, year first (with a time after it or not) or month first: the ledger's person and name keys are keyed hashes
    of up to 19 digits, new in every store, and the year's four digits turn up inside one by chance about once in six
    hundred keys."""
    born = re.search(r"(?<!\d)(?:(?:0229)?1960(?!\d)|19600229)", text)
    return [w for w in PLANTED if (born if w == "1960" else w in text)]


def _world(tmp_path, monkeypatch) -> str:
    from remitwatch import actions, pipeline, x12_837
    from remitwatch.store import Store
    _note_reader(monkeypatch)
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    feed = tmp_path / "feed"
    for p in denial_files(feed):
        body = open(p, "rb").read().decode()
        body = (body.replace("*DA*123*", "*DA*QXACCT7731*").replace("*DA*555*", "*DA*QXACCT7742*")
                .replace("REF*EV*FEP", "REF*EV*QXRCV5521").replace("*ZZ*SITE           *", "*ZZ*QXRCVR77       *")
                .replace("*SITE*", "*QXRCVR77*").replace("REF*TJ*999999999", f"REF*TJ*{TAX_ID}")
                .replace("SE*99*", f"PLB*{TAX_ID}*20261231*WO:{MEMBER} {LAST}*25.00~SE*99*"))
        # twelve patients behind the plain visits, so that the insurer map names their plan and its tables have rows to read
        body = re.sub(r"\*SAMPLE\*PAT(\*+MI\*M)(\d{8})~", lambda m: f"*ZELQUORIN{'ABCDEFGHIJKL'[int(m[2]) % 12]}*PAT{m[1]}{m[2]}~", body)
        open(p, "wb").write(body.encode())
    _report_files(feed)
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a, **k: None)
    store = Store(db)
    assert actions.apply(store.conn, _plant_report(store.conn))
    store.conn.commit()
    c = store.conn
    x12_837.ensure_schema(c)
    actions.ensure_hide_rules(c)
    pcn = c.execute("SELECT patient_control_number FROM findings WHERE patient_control_number IS NOT NULL LIMIT 1").fetchone()[0]
    # an 837's authorization number (REF*G1) and its referral number (REF*9F, kept since the reader's version 7)
    c.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, patient_last, patient_first, subscriber_id, prior_auth, "
              "referral, source_name, service_date, payer_name) "
              "VALUES ('k837', ?, ?, ?, ?, 'PAQX7781', 'RFQX6623', ?, '2026-04-01', 'ANTHEM')",
              (pcn, LAST, FIRST, MEMBER, f"837 {LAST}.txt"))
    cols = {r[1] for r in c.execute("PRAGMA table_info(ema_rows)")}
    if cols:
        c.execute("INSERT INTO ema_rows (row_fingerprint, family, source_name, claim_id, patient_id, policy_number, auth_number, "
                  "group_number, batch_name, service_date, cpt) VALUES ('fp1', 'charges', ?, ?, ?, ?, 'AUQX5531', 'GRPQX44', ?, "
                  "'2026-04-01', '99214')", (f"{LAST} charges.xlsx", pcn, MRN, MEMBER, f"Batch {LAST}"))
    c.execute("INSERT OR REPLACE INTO hide_rules (payer_group, signal, code, modifier, reason, actor, at, note) VALUES "
              "('Anthem / BCBS', 'DENIED_NONCOVERED', '*', '*', '*', ?, '2026-12-01T10:00:00+00:00', ?)", (REPORTER, REPORT_NOTE))
    # a contract of the practice's for the plan the map names, with a note and a file's name that name the patient; and a name of its own for the plan
    from remitwatch import contracts, insurer_names
    plan, insurer_id, lob = c.execute("SELECT plan_id, insurer_id, lob FROM imap_plans WHERE fold = '' ORDER BY plan_id LIMIT 1").fetchone()
    about = {"kind": "fees", "name": "Our schedule", "starts": "2026-01-01", "ends": "", "target": {"insurer_id": insurer_id, "lob": lob}, "pct": None,
             "medicare_year": "", "pa_np_pct": 85, "except": [], "note": REPORT_NOTE}
    fees = contracts.read_fees(b"Code,Fee\n99213,80\n99214,120\n", "", f"{LAST} fees.csv", about)
    contracts.confirm(c, contracts.save(c, about, fees, REPORTER)["contract_id"], REPORTER)
    insurer_names.save(c, plan, "The plan we know", REPORTER)
    assert c.execute("SELECT COUNT(*) FROM contract_schedules WHERE note LIKE ? AND source LIKE ?", (f"%{LAST}%", f"%{LAST}%")).fetchone()[0] == 1
    store.conn.commit()
    store.close()
    pipeline.run_cycle(db, sync=False, local=str(feed), email=False, report=False, log=lambda *a, **k: None)
    return db


@pytest.fixture(params=["server", "serverless"])
def site(request, tmp_path, monkeypatch):
    return _serve(_world(tmp_path, monkeypatch), request.param, tmp_path, monkeypatch)


def _serve(db: str, kind: str, tmp_path, monkeypatch):
    """The store, served by a server or, as the dashboard's copy, by a serverless host."""
    import remitwatch.api as api_mod
    from remitwatch import api_chat
    monkeypatch.setattr(api_mod, "DB_PATH", db)
    monkeypatch.setattr(api_mod, "PASSWORD", "")
    monkeypatch.setattr(api_mod, "OWNER_PASSWORD", "")
    monkeypatch.setattr(api_mod, "SHOW_PHI", False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setattr(api_chat, "_MASKER", {})
    if kind == "serverless":
        from remitwatch import cloud
        from remitwatch.state import LocalState
        from remitwatch.store import Store
        store = Store(db)
        try:
            cloud.save_serving(LocalState(str(tmp_path / "state")), store.conn)
        finally:
            store.close()
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    return types.SimpleNamespace(c=TestClient(api_mod.app), api=api_mod, chat=api_chat, mp=monkeypatch, db=db, kind=kind)


def _calls(site) -> list[tuple[str, dict]]:
    from remitwatch import api_chat, ask_query
    c = sqlite3.connect(site.db)
    try:
        fids = [r[0] for r in c.execute("SELECT finding_id FROM findings")]
        payers = sorted({r[0] for r in c.execute("SELECT DISTINCT payer_group FROM findings WHERE payer_group IS NOT NULL")})
        codes = sorted({r[0] for r in c.execute("SELECT DISTINCT procedure_code FROM findings WHERE procedure_code IS NOT NULL")})
        who = [r[0] for r in c.execute("SELECT name FROM provider_roster")] if c.execute(
            "SELECT 1 FROM sqlite_master WHERE name='provider_roster'").fetchone() else []
        plans = [r[0] for r in c.execute("SELECT name FROM imap_plans")] if c.execute(
            "SELECT 1 FROM sqlite_master WHERE name='imap_plans'").fetchone() else []
    finally:
        c.close()
    calls: list = []
    for lst in api_chat.LIST_WORDS:
        calls += [("count", {"list": lst}), ("list_items", {"list": lst, "limit": 25})]
        calls += [("group", {"list": lst, "by": b}) for b in list(api_chat.DIMS) + ["service"]]
    calls += [("results", {}), ("schema", {})]
    for part in ("all", "counts", "plan", "batches", "week", "owner"):
        calls.append(("today", {"part": part}))
    for part in ("all", "feeds", "run", "checks", "audit", "money", "data_health"):
        calls.append(("health", {"part": part}))
    calls += [("alerts", {"status": s}) for s in ("active", "new", "cleared", "all")]
    calls += [("item", {"id": f}) for f in fids] + [("item", {"code": "CO-197"})]
    for p in payers:
        calls.append(("payer_rules", {"view": "route", "payer": p}))
        calls += [("payer_rules", {"view": "why_unpaid", "payer": p, "code": cd}) for cd in codes]
    calls += [("payer_rules", {"view": "lessons"}), ("payer_rules", {"view": "faxes"})]
    calls += [("providers", {"view": "overview"}), ("providers", {"view": "trend", "by": "month"}), ("providers", {"view": "recent"}),
              ("providers", {"view": "denials"})]
    calls += [("provider", {"who": w}) for w in who if w]
    calls += [("rates", {"view": v}) for v in ("code_rates", "contracts_table", "vs_medicare", "your_fees")]
    calls += [("rates", {"view": "code_rates", "accounted": True})]
    import remitwatch.api as api_mod
    calls += [("breakdown", {"view": "breakdown", "by": d, "status": "all"}) for d in api_mod.DIMS]
    calls += [("breakdown", {"view": v}) for v in ("overview", "payers", "trends", "causes")]
    calls += [("payments", {"view": v}) for v in ("fees", "takebacks", "payments_by_month", "held_back", "mips_sequestration")]
    calls += [("payments", {"view": "takebacks", "takebacks": "all"})]
    calls += [("policy", {"view": v}) for v in ("given_up", "patterns", "rarely_paid", "contractual", "skin", "codes", "hidden", "staff")]
    calls += [("collections", {"by": "month", "from": "2024-01"}), ("collections", {"by": "payer", "from": "2024-01"})]
    calls += [("insurers", {"view": "list", "show": "all"}), ("insurers", {"view": "changes"})]
    calls += [("insurers", {"view": "code", "code": cd}) for cd in codes] + [("insurers", {"view": "plan", "insurer": p}) for p in plans]
    calls += [("insurers", {"view": v, "insurer": p, "code": cd}) for v in ("who", "payments") for p in plans for cd in codes]
    calls += [("insurers", {"view": v}) for v in ("contracts", "moves", "signs", "center")] + [("insurers", {"view": "contracts", "code": cd}) for cd in codes]
    calls += [("insurers", {"view": v, "against": "contract"}) for v in ("list", "prices")]
    calls += [("insurers", {"view": "plan", "insurer": p, "against": "contract"}) for p in plans] + [("insurers", {"view": "contracts", "insurer": p}) for p in plans]
    # the query tool: every readable column of every readable table, as the schema tool lists them
    sch, _err = api_chat.run_tool("schema", {}, {"files": []})
    for t in sch.get("tables", []):
        if t["columns"]:
            cols = ", ".join(f'"{x}"' for x in t["columns"])
            calls.append(("query", {"sql": f"SELECT {cols} FROM {t['table']}"}))
    assert ask_query.TABLES
    return calls


def test_no_planted_identifier_reaches_the_model_with_names_off(site):
    seen: list[tuple[str, dict, str]] = []
    for name, args in _calls(site):
        out, err = site.chat.run_tool(name, args, {"files": []})
        seen.append((name, args, json.dumps(out, default=str)))
    hits = [(n, a, w) for n, a, s in seen for w in _held(s)]
    assert len(seen) > 100 and not hits, hits[:20]
    # the insurer map's tables were among them, with rows, on the server that makes them
    of_map = {a["sql"].rsplit(" ", 1)[1]: s for n, a, s in seen if n == "query" and " FROM imap_" in a["sql"]}
    assert len(of_map) == (17 if site.kind == "server" else 0) and all('"shown": 0' not in of_map[t] for t in of_map if t in (
        "imap_plans", "imap_uses", "imap_cells", "imap_lines")), {t: s[-80:] for t, s in of_map.items()}


@pytest.mark.parametrize("kind", ["server", "serverless"])
def test_no_note_a_person_typed_reaches_the_model_with_names_off(tmp_path, monkeypatch, kind):
    """The check of 23 Dec 2026: a biller's note can name somebody no file names (a patient's mother), whom no masker knows. The store says
    a note again in the state's sentence of an item let go, lost, done or sent, in the decision log, in a spot check and in what an Undo
    puts back: every tool and every view, over six invented patients' items with such notes, and no answer holds one."""
    from remitwatch import actions, results, states
    from remitwatch.detect import Detector
    from remitwatch.store import Store
    from tests.test_features import patient_store
    patient_store(tmp_path)
    db = str(tmp_path / "s.sqlite")
    typed = "Spoke with QUILLFEATHER's mother"
    store = Store(db)
    c = store.conn
    ids = [r[0] for r in c.execute("SELECT finding_id FROM findings WHERE status = 'open' ORDER BY finding_id")]
    for i, (n, status, note) in enumerate(((0, "dismissed", typed), (1, "lost", typed), (2, "resolved", f"{states.DONE_NOTE}: {typed}"),
                                           (3, "in_progress", typed), (3, "appealed", f"{typed} again"), (4, "in_progress", typed))):
        assert actions.apply(c, {"kind": "status", "finding_id": ids[n], "status": status, "notes": note, "actor": "Priya",
                                 "at": f"2026-04-20T10:0{i}:00+00:00", "change": f"typed{i}"})
    results.ensure_schema(c)
    c.commit()
    Detector(store, run_id="t2").run()
    said = f"Marked Sent by Priya on Apr 20, 2026: {typed}; waiting for the payer's answer"
    c.execute("UPDATE findings SET state_basis = ? WHERE finding_id = ?", (said, ids[3]))
    c.execute("INSERT INTO spot_checks (day, finding_id, stratum, picked_at, state, signal, payer_group, cents, basis) VALUES ('2026-04-21', ?, "
              "'waiting', '2026-04-21T10:00:00+00:00', 'waiting', 'DENIED_MEDICAL_NECESSITY', 'Anthem / BCBS', 12345, ?)", (ids[3], said))
    c.commit()
    # it is in the store wherever the test says it is
    for t, col in (("findings", "state_basis"), ("item_decisions", "evidence"), ("finding_events", "undo"), ("spot_checks", "basis")):
        assert c.execute(f"SELECT 1 FROM {t} WHERE {col} LIKE '%Quillfeather%'").fetchone(), (t, col)
    store.close()
    site = _serve(db, kind, tmp_path, monkeypatch)
    seen = [(name, args, json.dumps(site.chat.run_tool(name, args, {"files": []})[0], default=str)) for name, args in _calls(site)]
    hits = [(name, args) for name, args, out in seen if "quillfeather" in out.lower()]
    assert len(seen) > 100 and not hits, hits[:20]


def test_the_instructions_and_the_tool_definitions_hold_no_data(site):
    from tests.test_chat import FakeClient, text
    fake = FakeClient([([text("x")], "end_turn")])
    site.mp.setattr(site.chat, "_client", lambda: fake)
    r = site.c.post("/api/chat", json={"messages": [{"role": "user", "text": "How much is in Work now?"}]},
                    headers={"X-Requested-With": "remitwatch"})
    assert r.status_code == 200
    sent = json.dumps({"system": fake.sent[0]["system"], "tools": fake.sent[0]["tools"]})
    assert not [w for w in PLANTED + [REPORTER] if w in sent]       # ("Anthem" is a static example in ask_rates)


def test_a_documents_files_hold_no_name_with_names_off(site):
    from remitwatch import api_chat
    files: list = []
    # (the insurer map is on the server alone: its block, where the other site has none)
    prices = [{"insurers": {"view": v, "show": "all"} if v == "list" else {"view": v}} for v in ("list", "changes", "contracts", "moves", "signs", "center")] \
        if site.kind == "server" else []
    for fmt in ("docx", "xlsx", "csv"):
        out, err = api_chat.run_tool("make_document", {"format": fmt, "title": "Everything", "blocks": [
            {"heading": "Items"}, {"list": {"list": "all_listed"}}, *prices,
            {"query": {"sql": "SELECT patient_control_number, service_date, procedure_code FROM findings"}}]}, {"files": files})
        assert not err, out
    blob = b""
    for f in files:
        data = base64.b64decode(f["b64"])
        if f["name"].endswith((".docx", ".xlsx")):
            z = zipfile.ZipFile(io.BytesIO(data))
            blob += b"".join(z.read(n) for n in z.namelist())
        else:
            blob += data
    text_ = blob.decode("utf-8", "ignore")
    assert not _held(text_)


@pytest.mark.parametrize("text,held", [
    ("born 1960", True), ('"02/29/1960"', True), ("1960-02-29", True), ("DMG*D8*19600229*F", True), ("a1960b", True),
    ("person 7331960418842017763", False), ("-1960418842017763733", False), ("19601131", False)])
def test_the_birth_year_is_read_as_a_number_of_its_own_never_inside_a_keys_digits(text, held):
    assert ("1960" in _held(text)) is held
