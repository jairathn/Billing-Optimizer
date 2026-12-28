"""Medicare took a payment back, withheld it, and approved the claim again on a remittance of $0.00. EMA posts every remittance, so the approval's
$120.00 already stands on the claim in EMA, which reads paid. The step for the money that never came says to find the check and "post it in EMA":
done as written, the claim holds the $120.00 twice and shows a credit nobody owes. The page itself lists EMA's posting, three lines under the step.

The check on every dollar has the other half of it: it takes EMA's posting for "paid by an insurer with no remittance on file", though the
remittance is on file and its check was $0.00. The $120.00 the worklist calls missing is money paid on Results, and "Paid, then taken back"
leaves it out. Without EMA's rows the same claim is under "Paid, then taken back" (tests/test_medicare_gives_money_back.py).

Every name, claim id, insurer's number, trace and amount here is invented. The server's own cycle, with EMA's Production report beside the
remittances."""
from __future__ import annotations

import datetime as dt
import re

import pytest

from remitwatch import api, ema_reports as er, every_dollar as ed, pipeline, runtime
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests.test_features import clean_visits
from tests.test_medicare_gives_money_back import C, FULL, names, others, plb, visit, withheld
from tests.test_remitwatch import remit

D, P = dt.date, F.PAYERS
TODAY = dt.datetime(2026, 12, 20, 16, 0, tzinfo=dt.timezone.utc)
LINK = 90_000_400


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_STATE_DIR", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST",
              "REPORT_TO", "ALERT_WEBHOOK_URL", "TRIZETTO_SFTP_USER", "SRFAX_ACCESS_ID", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setattr(runtime, "_utc_now", lambda: TODAY)


def folder(root, approval_posted: bool = True) -> None:
    root.mkdir()
    n = 0

    def put(day: str, claims: list[str], entries=(), amount: str = "0.00") -> str:
        nonlocal n
        n += 1
        (root / f"r{n:04d}.RMT").write_bytes(remit("".join(claims), amount, payer="KY MEDICARE", payer_id="MCRKY", seg_count=99, isa_ctrl=f"{n:09d}",
                                                   pay_date=day.replace("-", ""), plb=plb(*entries) if entries else ""))
        return f"TRACE{n:09d}"
    put("2026-03-01", clean_visits(1, 25, "99214", "240.00", FULL), amount="3000.00")
    paid = put("2026-04-10", [visit("1", FULL, 1)], amount=FULL)
    back = put("2026-05-01", [visit("22", FULL, 1), visit("1", "0.00", 2)], [("FB", names(2), -120.0)])
    put("2026-05-15", [others(1)], [("WO", withheld(2), 120.0)])
    again = put("2026-06-15", [visit("22", "0.00", 2), visit("1", FULL, 3)], [("J1", names(2), 120.0)])
    mine = dict(link=LINK, svc=D(2026, 4, 1), patient="Roe, Jane", dob=D(1950, 1, 2), payer=P["medicare"], primary=P["medicare"], cpt="99214")
    rows = [F.production_row(charges=240, posted=D(2026, 4, 2), **mine)]
    for check, day, sign in ((paid, D(2026, 4, 12), 1), (back, D(2026, 5, 3), -1), (again, D(2026, 6, 17), 1))[:3 if approval_posted else 2]:
        rows += [F.production_row(ins_paid=120 * sign, check=check, posted=day, **mine),
                 F.production_row(contractual=120 * sign, reason="CO-45", posted=day, **mine)]
    rows.append(F.production_row(link=90_009_999, cpt="99212", charges=90, patient=0, svc=D(2026, 12, 14), posted=D(2026, 12, 16), status="Payment Pending"))
    (root / "2026 Production.csv").write_bytes(F.production_csv(rows))


def cycle(tmp_path, **kw) -> str:
    folder(tmp_path / "drop", **kw)
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    out = pipeline.run_cycle(db, sync=False, local=str(tmp_path / "drop"), force_detect=True, email=False, report=False, log=lambda *a: None)
    assert "detect" in out and "error" not in out, out.get("error")
    return db


def test_the_check_on_every_dollar_counts_no_payment_that_never_came(tmp_path):
    s = Store(cycle(tmp_path))
    try:
        item, = s.conn.execute("SELECT state_rule, shortfall_cents FROM findings WHERE signal = 'TAKEBACK' AND COALESCE(stale, 0) = 0").fetchall()
        assert tuple(item) == ("approved_not_paid", 12000)         # the worklist: $120.00 is missing
        a = ed.account(s.conn, "2026-12-20")
        assert a["checks"] == {}, a["checks"]
        got = {k: a["places"][k][1] for k in ("paid_posted", "paid_on_paper", "taken_back") if a["places"][k][1]}
        assert got == {"taken_back": 12000}, got
    finally:
        s.close()


def test_a_payment_ema_already_posted_is_not_posted_twice(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    db = cycle(tmp_path)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", "")
    c = TestClient(api.app)
    items = [x for x in c.get("/api/findings", params={"status": "all", "limit": 500}).json()["items"] if x["patient_control_number"] == C]
    f, = [x for x in items if x["signal"] == "TAKEBACK"]
    page = c.get(f"/api/findings/{f['finding_id']}?story=1").json()["explain"]
    assert (f["work_state"], f["state_rule"]) == ("work_now", "approved_not_paid"), f
    # the claim in EMA: charged $240.00, $120.00 written down, $120.00 paid; the approval's payment was posted on June 17
    posted = [r["text"] for r in page["story"]["rows"] if r.get("kind") == "payment" and "posted Jun 17, 2026" in r["text"]]
    assert posted and "paid $120.00" in posted[0], [r["text"] for r in page["story"]["rows"]]
    said = " ".join(page["next_step"]["steps"])
    assert not re.search(r"\bpost it in EMA\b", said) or re.search(r"already|Jun 17", said), said


def test_the_steps_never_post_the_same_payment_twice(tmp_path, monkeypatch):
    """EMA has not posted the approval yet: the first step posts it ("paid $120.00", from a check of $0.00), and the third posts the check that
    brought the same $120.00 as well."""
    from fastapi.testclient import TestClient
    db = cycle(tmp_path, approval_posted=False)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", "")
    c = TestClient(api.app)
    f, = [x for x in c.get("/api/findings", params={"status": "all", "limit": 500}).json()["items"]
          if x["patient_control_number"] == C and x["signal"] == "TAKEBACK"]
    assert (f["work_state"], f["state_rule"]) == ("work_now", "approved_not_paid"), f
    steps = c.get(f"/api/findings/{f['finding_id']}?story=1").json()["explain"]["next_step"]["steps"]
    posts = [s for s in steps if re.search(r"First post .* in EMA .*paid \$120\.00|\bpost it in EMA\b", s)]
    assert len(posts) < 2, posts
