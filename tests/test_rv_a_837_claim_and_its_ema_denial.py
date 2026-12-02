"""
Catch-up review A-7: a claim only the 837s know, whose denial only EMA shows, is one item.

EMA's A/R can call a claim Denied with a denial amount while no payer reason is posted in Production and no remittance is
on file. C5 (ema_checks.ema_denials) lists that denial (EMA_DENIED). The 837 pass lists the same claim as never answered,
because a status alone never answers a claim. run_ema_denials already lets C5's item stand for the weekly exports' chase
of the claim (its heir keys); the 837 pass's chase is the same claim under its own id signal and must give way the same
way: one item, the denial, which takes the chase's work (heir keys) and names it folded (the self-check's route).

Every name, claim id, EMA claim number, amount and date here is invented (tests/ema_fixtures.py, tests/test_gap_one_claim,
tests/test_837_sends). Each test runs on the server's store file and on the compact in-memory store the serverless cycle
builds.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import OPEN_837_ID, _fid  # noqa: E402
from tests.test_837_sends import KINDS, send  # noqa: E402
from tests.test_fx_837 import clm837  # noqa: E402

D = dt.date
BC = ("BLUE CROSS TEST", "BCT01")


def _ar(status: str = "Denied", denial: float = 86.66) -> list[dict]:
    """EMA's A/R pairs claim 74 with EMA claim 74 (Sample's 11102 of March 5, $86.66) in this status."""
    from tests import ema_fixtures as F
    return [F.ar_row(claim=F.claim_id(74), link=F.link_no(74), status=status, denial=denial, current=86.66, cpt="11102",
                     svc=D(2026, 3, 5), patient=1, aging=D(2026, 4, 25))]


def _charge(status: str = "Denied") -> list:
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import charge
    return [charge(F.link_no(74), cpt="11102", amount=86.66, patient=1, svc=D(2026, 3, 5), posted=D(2026, 3, 5), status=status)]


def _send_74(s, tmp_path) -> None:
    """The 837s show claim 74 (an 11102 of March 5 at $86.66) sent to Blue Cross on March 9."""
    from tests import ema_fixtures as F
    send(s, tmp_path, [clm837(F.claim_id(74), [("11102", "86.66", "20260305")], payer=BC, member="MEMBER000074")], "20260309")


def _open_items(s) -> list[dict]:
    from tests import ema_fixtures as F
    return [dict(r) for r in s.query("SELECT finding_id, signal, patient_control_number, ema_link, source, shortfall_cents, "
                                     "status, notes, evidence FROM findings WHERE COALESCE(stale,0)=0 AND status IN "
                                     "('open','in_progress','appealed') AND (patient_control_number=? OR ema_link=?)",
                                     (F.claim_id(74), F.link_no(74)))]


@pytest.mark.parametrize("kind", KINDS)
def test_an_837_claim_whose_denial_only_ema_shows_is_listed_once(tmp_path, kind, monkeypatch):
    """(The reviewer's test.) Claim 74 (the 837s alone know it): a 11102 at $86.66 for a March 5 visit, sent to Blue Cross
    March 9. EMA's A/R pairs the claim id with EMA claim 74 and calls it Denied with an $86.66 denial amount; no reason is
    posted in Production and no remittance is on file. C5 lists the denial EMA saw (EMA_DENIED), whose heir keys named only
    the weekly exports' chase of the claim; the 837 pass listed the same claim as never answered, so the claim was worked
    twice and its dollars counted twice. Expected: one item for the claim, the denial, naming the chase folded into it."""
    from tests import ema_fixtures as F
    from tests.test_gap_one_claim import _run, _world
    s, lg = _world(tmp_path, kind, monkeypatch, _charge(), ar=_ar())
    _send_74(s, tmp_path)
    det = _run(s, "m1", today="2026-05-03")
    lg.close()
    got = _open_items(s)
    print("items of claim 74:", [{k: v for k, v in g.items() if k != "evidence"} for g in got])
    assert len(got) == 1, f"claim 74 is listed {len(got)} times: {got}"
    assert got[0]["signal"] == "EMA_DENIED" and got[0]["patient_control_number"] == F.claim_id(74), got
    folded = [x.get("finding_id") for x in json.loads(got[0]["evidence"]).get("folded") or [] if isinstance(x, dict)]
    assert _fid(OPEN_837_ID, F.claim_id(74)) in folded, folded
    assert det.ema_counts.get("837_answered_by_ema_denial") == 1, dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_an_837_claim_ema_calls_denied_with_no_denial_amount_stays_listed_as_never_answered(tmp_path, kind, monkeypatch):
    """Control: the A/R calls EMA claim 74 Denied but gives no denial amount, and no reason is posted. C5 lists nothing (a
    status alone is no denial to work), and a status alone never answers a claim: the 837 pass's chase stays, once."""
    from tests import ema_fixtures as F
    from tests.test_gap_one_claim import _run, _world
    s, lg = _world(tmp_path, kind, monkeypatch, _charge(), ar=_ar(denial=0))
    _send_74(s, tmp_path)
    _run(s, "m1", today="2026-05-03")
    lg.close()
    got = _open_items(s)
    assert [(g["signal"], g["patient_control_number"]) for g in got] == [("NO_ANSWER", F.claim_id(74))], got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_work_on_an_837_claims_chase_follows_to_the_denial_ema_shows_later(tmp_path, kind, monkeypatch):
    """Run 1: the A/R calls EMA claim 74 Payment Pending; the 837 pass lists claim 74 as never answered and a biller records
    Sent with a note. Run 2: a newer A/R calls it Denied with an $86.66 denial amount. One item for the claim: the denial,
    which takes the biller's note (heir keys), and the self-check finds the chase's route out (folded into the denial)."""
    from remitwatch import ema_ledger as el, ema_reports as er, selfcheck as sc
    from tests import ema_fixtures as F
    from tests.test_ema_wiring import Log
    from tests.test_gap_one_claim import _run, _work, _world
    s, lg = _world(tmp_path, kind, monkeypatch, _charge("Payment Pending"), ar=_ar("Payment Pending", 0))
    _send_74(s, tmp_path)
    _run(s, "m1", today="2026-05-03")
    first = _open_items(s)
    assert [(g["signal"], g["finding_id"]) for g in first] == [("NO_ANSWER", _fid(OPEN_837_ID, F.claim_id(74)))], first
    _work(s, first[0]["finding_id"], note="Faxed Blue Cross a status request")
    # the newer A/R (pulled May 4): claim 74 Denied, and denial_world's own claim 1 as before
    newer = _ar() + [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=0,
                              aging=D(2026, 4, 25), svc=D(2026, 3, 2))]
    p = F.write(str(tmp_path / "ar_newer.xlsx"), F.ar_xlsx(newer, created=dt.datetime(2026, 5, 4, 8, 0)))
    r = er.ingest_file(s, p, via="test", log=Log())
    assert r["status"] == "current", r
    el.refresh(s, lg, parts="AB", log=Log())
    _run(s, "m2", today="2026-05-04")
    lg.close()
    got = _open_items(s)
    print("run 2 items of claim 74:", [{k: v for k, v in g.items() if k != "evidence"} for g in got])
    assert [g["signal"] for g in got] == ["EMA_DENIED"], got
    assert "Faxed Blue Cross a status request" in (got[0]["notes"] or ""), got[0]
    van = next(r for r in (sc.meta_get(s.conn, sc.K_LAST) or {}).get("checks") or [] if r["id"] == "vanished")
    assert van["status"] != "fail", van
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_837_chase_listed_beside_the_denial_by_an_earlier_run_leaves_the_list_with_a_route(tmp_path, kind, monkeypatch):
    """The release's first run on a store where an earlier run listed both items (the code before this fix): run 1 is made
    with C5's heir keys taken away, as that code had none for the 837 pass's chase, so both items are listed. Run 2 (this
    code) lists the denial alone. The chase leaves the list by its fold into the denial, a route the vanished self-check
    reads: without it the check keeps the chase listed beside the denial, as no new item explains its departure."""
    from remitwatch import ema_checks as ec, selfcheck as sc
    from tests import ema_fixtures as F
    from tests.test_gap_one_claim import _run, _world
    s, lg = _world(tmp_path, kind, monkeypatch, _charge(), ar=_ar())
    _send_74(s, tmp_path)
    real = ec.ema_denials

    def no_heirs(*a, **k):
        out = real(*a, **k)
        for p in out:
            p["heir_keys"] = []
        return out
    monkeypatch.setattr(ec, "ema_denials", no_heirs)
    _run(s, "m1", today="2026-05-03")
    assert sorted(g["signal"] for g in _open_items(s)) == ["EMA_DENIED", "NO_ANSWER"], _open_items(s)
    monkeypatch.setattr(ec, "ema_denials", real)
    _run(s, "m2", today="2026-05-04")
    lg.close()
    got = _open_items(s)
    van = next(r for r in (sc.meta_get(s.conn, sc.K_LAST) or {}).get("checks") or [] if r["id"] == "vanished")
    print("run 2:", [(g["signal"], g["finding_id"]) for g in got], "| vanished:", van.get("status"), van.get("info"))
    assert [g["signal"] for g in got] == ["EMA_DENIED"], got
    assert van["status"] != "fail" and (van.get("info") or {}).get("routes", {}).get("folded") == 1, van
    assert _fid(OPEN_837_ID, F.claim_id(74)) not in {g["finding_id"] for g in got}
    s.close()
