"""Where the parts of the second release of 23 Dec 2026 meet on the pages: one store with every new kind of item beside the ordinary
ones, read through the drawer, the export, the letter and Ask, on the server's store and on the dashboard's copy.

Everything here is invented: names, claim ids, traces and amounts."""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
import re
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import ema_fixtures as F  # noqa: E402
from tests.between_world import TODAY, Both, ar, ema_claim, first_payer, late, old_denials, raw_remit  # noqa: E402
from tests.limits import confirm_the_tables_appeal
from tests.test_ask_rates import _host  # noqa: E402
from tests.test_sizes_and_rates import clean, paid  # noqa: E402
from tests.test_detect_second_payer_more import _env  # noqa: E402,F401  (the EMA world's own settings)

D = dt.date
APPEAL = re.compile(r"\bappeal\b", re.I)


def _denials_and_a_refused_share(w) -> None:
    """Aetna's old denial a longer window may still cover, Cigna's old denial nothing covers, and Cigna, asked second, refusing the
    share Anthem left with CO-22 as a whole claim that does not say it answered second."""
    old_denials(w, "50")
    old_denials(w, "50", payer="CIGNA", payer_id="62308", first=250)
    n, svc = 11, D(2026, 10, 16)
    last, first = F.x12_name(3)
    lines = [(svc.isoformat(), "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]
    first_payer(w, n, paid_on="2026-11-02", lines=lines, svc=svc.isoformat(), last=last, first=first)
    raw_remit(w.s, trace=F.check_no(211), paid_on="2026-12-01", payer="CIGNA TEST", status="4", claims=[
        {"pcn": F.claim_id(n), "last": last, "first": first, "lines": [(svc.isoformat(), "99213", 150, 0, [("CO", "22", 30), ("OA", "23", 120)], {})]}])
    w.load(ema_claim(n, svc=svc, posted=D(2026, 11, 4), status="Payment Pending", patient=3) + [late(D(2026, 12, 20))], [ar(n, svc=svc, patient=3)])


@pytest.fixture(params=["server", "serverless"])
def site(request, tmp_path, monkeypatch, _env):  # noqa: F811
    from remitwatch import insights
    w = Both("file", tmp_path, monkeypatch)
    confirm_the_tables_appeal(monkeypatch, "Cigna")          # (its old denial is past a limit of its own)
    _denials_and_a_refused_share(w)
    w.run(TODAY)
    db = w.s.conn.execute("PRAGMA database_list").fetchone()[2]
    w.close()
    shutil.copy(tmp_path / "ema_ledger_file.sqlite", tmp_path / "ema_ledger.sqlite")
    monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
    s = _host(monkeypatch, db, tmp_path, request.param)
    monkeypatch.setattr(s.api, "_day", lambda off=0: (dt.date.fromisoformat(TODAY) + dt.timedelta(days=off)).isoformat())
    monkeypatch.setattr(insights, "utc_today", lambda *a, **k: TODAY)
    return s


def items(s, **params) -> list[dict]:
    r = s.c.get("/api/findings", params=dict({"status": "all", "limit": 500}, **params))
    assert r.status_code == 200, r.text
    return r.json()["items"]


def one(s, payer: str, carc: str) -> dict:
    got = [r for r in items(s) if r["payer_group"] == payer and r["carc"] == carc]
    assert len(got) == 1, [(r["payer_group"], r["carc"], r["work_state"]) for r in items(s)]
    return got[0]


def explain(s, fid: str) -> dict:
    r = s.c.get(f"/api/findings/{fid}/explain")
    assert r.status_code == 200, r.text
    return r.json()["explain"]


def ask(s, fid: str) -> dict:
    got = s.chat.run_tool("item", {"id": fid})
    return next(x for x in (got if isinstance(got, tuple) else (got,)) if isinstance(x, dict))


def test_an_expired_item_is_never_told_to_be_appealed(site):
    """The drawer of an expired item nothing covers says that nothing can be recovered. The export, Ask and the item's own page
    said "Appeal with the visit note": a biller working from the export wrote an appeal the payer throws out."""
    row = one(site, "Cigna", "50")
    fid = row["finding_id"]
    assert row["work_state"] == "expired" and not row["longer"]
    text = site.c.get("/api/findings.csv", params={"status": "all", "state": "expired", "view": "worklist"}).text.lstrip("\ufeff")
    line, = [r for r in csv.DictReader(io.StringIO(text)) if r["Claim ID"] == row["patient_control_number"]]
    said = {"export": line["What to do"], "item": site.c.get(f"/api/findings/{fid}").json()["finding"]["next_step"],
            "Ask": ask(site, fid)["what_to_do"]}
    for where, words in said.items():
        assert words and not APPEAL.search(words), (where, words)
        assert "expired" in words.lower() and "nothing can be recovered" in words.lower(), (where, words)
    # the one a longer window may still cover keeps its own words: the plan is checked first
    longer = one(site, "Aetna", "50")["finding_id"]
    assert site.c.get(f"/api/findings/{longer}").json()["finding"]["next_step"].startswith("Check the plan first.")


def test_the_line_read_first_on_an_expired_item_is_a_whole_sentence(site):
    """The line Ask reads first was cut inside a bracket: "Expired: the last window closed on Sep 6, 2026 (Aetna."."""
    for payer in ("Aetna", "Cigna"):
        v = explain(site, one(site, payer, "50")["finding_id"])["verdict"]
        assert v["headline"].count("(") == v["headline"].count(")"), v["headline"]
        assert v["headline"].startswith("Expired: the last window closed on ") and payer in v["why"], v
        # nothing of the verdict is lost: the two together hold every word of it
        words = lambda t: sorted(re.findall(r"\w+", t.lower()))   # noqa: E731
        assert words(v["headline"] + " " + v["why"]) == words(v["sentence"])


def test_a_letter_for_a_fully_insured_plan_asks_nothing_of_a_self_funded_one(site):
    """The letter under Aetna's longer window says that the plan is fully insured, which a person checked. It went on to ask for
    what a self-funded plan owes: one letter that says both."""
    fid = one(site, "Aetna", "50")["finding_id"]
    r = site.c.post(f"/api/findings/{fid}/status", json={"status": "in_progress", "actor": "Biller Test", "note": "Plan checked: fully insured"},
                    headers={"X-Requested-With": "remitwatch"})
    assert r.status_code == 200, r.text
    text = site.c.get(f"/api/appeal/{fid}").text
    assert "fully insured" in text, text[:1500]
    assert "self-funded" not in text


def test_a_share_refused_with_co_22_after_the_first_payer_paid_is_sent_with_its_remittance(site):
    """Anthem paid first and left $30.00; Cigna, asked second, says another plan pays first. The row says to send the claim as second
    with Anthem's payment; the step said to find the plan that pays first and bill it, though it has paid."""
    row = one(site, "Cigna", "22")
    assert row["shortfall_cents"] == 3000 and row["work_state"] == "work_now"
    e = explain(site, row["finding_id"])
    step = e["next_step"]
    said = " ".join([e["verdict"]["sentence"], step["action"], *step["steps"]])
    assert "find the plan that pays first" not in said and "bill it as primary" not in said, said
    assert "Anthem / BCBS paid first" in step["action"] and "second" in step["action"], step["action"]
    assert any("Anthem / BCBS" in x and "$90.00" in x and "Nov 2, 2026" in x for x in step["steps"]), step["steps"]


@pytest.mark.parametrize("kind", ["server", "serverless"])
def test_an_expired_takeback_names_the_2_years_from_the_day_it_was_taken(kind, tmp_path, monkeypatch, _env):  # noqa: F811
    """Aetna took $40.00 of a payment back in April. Its item expired by the 180 days Aetna gives most plans, and that rule's own words name
    the 2 years of a fully insured plan. So its row and its step name them as a denial's do, counted from the remittance that
    took the money back, not from the payment (docs/OPERATIONS.md says the same)."""
    w = Both("file", tmp_path, monkeypatch)
    aetna = dict(payer="AETNA", payer_id="60054")
    w.remit(clean(400, 25, "99214", "240.00", "120.00"), "20260301", **aetna)
    w.remit([paid(910, "99214", "240.00", "120.00")], "20260302", **aetna)
    w.remit([paid(911, "99214", "240.00", "120.00")], "20260410", plb="PLB*1777777772*20261231*WO:CB0000910C017*40.00~", **aetna)
    w.run(TODAY)
    w.s.conn.commit()
    db = w.s.conn.execute("PRAGMA database_list").fetchone()[2]
    w.close()
    shutil.copy(tmp_path / "ema_ledger_file.sqlite", tmp_path / "ema_ledger.sqlite")
    monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
    s = _host(monkeypatch, db, tmp_path, kind)
    monkeypatch.setattr(s.api, "_day", lambda off=0: (dt.date.fromisoformat(TODAY) + dt.timedelta(days=off)).isoformat())
    row, = [r for r in items(s) if r["signal"] == "TAKEBACK"]
    assert (row["work_state"], row["shortfall_cents"]) == ("expired", 4000)
    step = explain(s, row["finding_id"])["next_step"]
    assert (row["longer"]["until"], row["longer"]["kind"], row["longer"]["process"]) == ("2028-04-10", "aetna_insured", "appeal"), row["longer"]
    assert step["action"].startswith("Check the plan first.") and "2 years: until Apr 10, 2028" in step["action"], step
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "OPERATIONS.md"), encoding="utf-8") as f:
        doc = f.read()
    assert "For a payment Aetna took back, the 2 years run from the remittance that took it back." in " ".join(doc.split())
