"""
The second payer's items on what each host reads (the release review, patient-3): a server reads EMA's A/R and Production
reports, the serverless site its A/R report only (REMITWATCH_EMA_REPORTS), and keeps its store as an image it saves and
loads between runs. The branch's tests ran the same rows, Production's among them, on the server's store and on a compact
store, so nothing said what the serverless site shows where EMA's charge lines are absent.

  1. A claim to a Medicaid plan as second payer that may owe nothing, whose first payer sent no remittance. What the first
     payer paid on each service is in EMA's postings alone. The server reads them and says to check first: by its own rate
     the plan owes nothing. The serverless site has none, so it lists the claim in the same state, at the same amount, and
     says nothing of the plan's rate: never off its list, never at another figure.
  2. A second payer not billed yet. The item rests on EMA's charge lines, so the serverless site lists none: its words on
     whether EMA has posted the first payment cannot differ from the server's.

Every claim, patient, payer and amount here is invented (tests/test_list_never_answered's Medicaid claim, tests/
test_list_second_payer's Medicare visit).
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

from remitwatch import cloud, detect, ema_ledger as el, ema_reports as er, story
from remitwatch.state import LocalState
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests import test_list_never_answered as m1
from tests import test_list_second_payer as snb
from tests.test_sweep_fix3 import SALT_HEX, Log, _env, items  # noqa: F401  (_env: EMA's own host and settings)

HOSTS = ["server", "serverless"]


def _open(tmp_path, host: str) -> Store:
    s = Store(str(tmp_path / f"{host}.sqlite")) if host == "server" else Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    detect.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    s.conn.commit()
    return s


def _reports(s: Store, tmp_path, host: str, ar: list, production: list) -> None:
    """EMA's reports as each host reads them: the A/R on both, the Production report on the server only."""
    def read(name: str, data, **kw) -> None:
        got = er.ingest_file(s, F.write(str(tmp_path / f"{host}-{name}"), data), via="test", log=Log(), **kw)
        assert got["status"] == "current", got
    read("ar.xlsx", F.ar_xlsx(ar))
    if host == "server":
        lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
        try:
            read("production.csv", F.production_csv(production), ledger=lg)
            el.refresh(s, lg, parts="AB", log=Log())
        finally:
            lg.close()


def _as_the_host_opens_it(s: Store, tmp_path, host: str) -> Store:
    """The server's own file; on the serverless site, the store saved to the state folder as its image and loaded again (the
    compact store itself where Python's SQLite build cannot serialize one, Python 3.11.1's)."""
    if host == "server":
        return s
    if hasattr(sqlite3.Connection, "serialize"):
        state = LocalState(str(tmp_path / "state"))
        cloud.save_raw(state, s, lambda *a: None)
        s.close()
        s, existed = cloud.load_raw(state)
        assert existed
    assert not s.conn.execute("SELECT 1 FROM ema_lines").fetchone(), "the serverless site holds no EMA charge line"
    return s


def _run(s: Store, today: str) -> None:
    det = detect.Detector(s, run_id="both", today=today)
    det.run()
    assert det.ema_errors == [], det.ema_errors


def _medicaid_claim(tmp_path, host: str) -> tuple[dict, dict]:
    """(the never-answered claim's item, its next step) on this host: Medicare paid the 17000 $79.00 and the 99212 $58.00 of
    a visit, posted in EMA with no remittance on file, and left $43.00; the claim went to the Medicaid plan as second payer,
    which never answered. Its own rates are below what Medicare paid on each service."""
    s, link, med = _open(tmp_path, host), F.link_no(77), F.PAYERS["medicare"]
    both = dict(svc=m1.VISIT, patient=1, primary=med, secondary=m1.MCD_EMA)
    rows = []
    for code, amount, paid, co in (("17000", 110, 79.00, 12.00), ("99212", 120, 58.00, 38.00)):
        rows += [m1.charge(link, cpt=code, amount=amount, posted=m1.VISIT, status="Payment Pending", **both),
                 m1.pay(link, "PAPER-77A", paid, cpt=code, posted=dt.date(2026, 3, 8), payer=med, **both),
                 m1.adj(link, "CO-45", co, cpt=code, posted=dt.date(2026, 3, 8), contractual=True, payer=med, **both)]
    # (another visit's charge carries the Production report to May 1)
    rows.append(m1.charge(F.link_no(99), cpt="99212", patient=3, svc=dt.date(2026, 3, 20), posted=dt.date(2026, 5, 1), status="Payment Pending"))
    # (another patient's line carries the A/R to May 1 too: the serverless site reads the A/R alone, and a claim is unanswered only on
    # reports that run to the day its answer was due)
    ar = [F.ar_row(claim=F.claim_id(77, sub=2), link=link, svc=m1.VISIT, cpt="17000", coverage="Secondary", current=43.00,
                   aging=dt.date(2026, 3, 9), primary=med, secondary=m1.MCD_EMA),
          F.ar_row(claim=F.claim_id(99), link=F.link_no(99), svc=dt.date(2026, 3, 20), cpt="99212", aging=dt.date(2026, 5, 1), patient=3)]
    _reports(s, tmp_path, host, ar, rows)
    m1.m1_own(s, tmp_path, m1.MCD)
    m1.m1_later(s, tmp_path, m1.MCD, full=False)
    m1.send(s, tmp_path, [m1.clm837_second(F.claim_id(77, sub=2), [("17000", "110.00", "20260305"), ("99212", "120.00", "20260305")], m1.MCD,
                                           "MEMBER000077", paid="137.00", left="43.00", who=F.x12_name(1))], "20260309")
    s = _as_the_host_opens_it(s, tmp_path, host)
    _run(s, m1.TODAY)
    got = [r for r in items(s, "NO_ANSWER") if r["patient_control_number"] == F.claim_id(77, sub=2)]
    assert len(got) == 1, [dict(r) for r in items(s, "NO_ANSWER")]
    s.conn.row_factory = None
    step = story.explain(s.conn, got[0]["finding_id"], today=m1.TODAY)["next_step"]
    s.close()
    return dict(got[0]), step


def test_a_medicaid_claim_is_listed_at_the_same_amount_where_emas_postings_are_not_read(tmp_path):
    got = {h: _medicaid_claim(tmp_path, h) for h in HOSTS}
    for host, (item, step) in got.items():
        assert (item["shortfall_cents"], step["expected_cents"], item["work_state"], item["state_rule"]) == (4300, 4300, "work_now", "open"), \
            (host, dict(item), step["expected_cents"])
        assert "TESTSTATE MEDICAID owes at most what MEDICARE TEST left to the patient, $43.00" in item["hint"], (host, item["hint"])
    (server, step), (serverless, step2) = got["server"], got["serverless"]
    check = json.loads(server["evidence"])["medicaid_check_first"]
    assert (check["source"], check["owed_cents"]) == ("ema", 0) and step["action"].startswith("Check first: by its own rate"), (check, step["action"])
    # the one difference in words: what the plan's own rate leaves, which only EMA's postings of the first payment can say
    assert "medicaid_check_first" not in json.loads(serverless["evidence"]), serverless["evidence"]
    assert "By its own rate" in server["hint"] and "own rate" not in serverless["hint"] + step2["action"], (serverless["hint"], step2["action"])


def test_a_second_payer_not_billed_yet_is_listed_only_where_emas_charge_lines_are_read(tmp_path):
    today = (snb.SVC_W1 + dt.timedelta(days=18)).isoformat()
    listed = {}
    for host in HOSTS:
        s = _open(tmp_path, host)
        cid, rows, ar = snb.w1_rows(s, n=61, svc=snb.SVC_W1)
        _reports(s, tmp_path, host, ar, rows)
        s = _as_the_host_opens_it(s, tmp_path, host)
        _run(s, today)
        listed[host] = [(r["procedure_code"], r["shortfall_cents"], r["work_state"], r["state_rule"], "EMA has not posted it yet" in r["state_basis"])
                        for r in snb.snb(s, cid)]
        s.close()
    assert listed["server"] == [("11102", 1800, "waiting", "second_bill_wait", True), ("17000", 1200, "waiting", "second_bill_wait", True)], listed
    assert listed["serverless"] == [], listed
