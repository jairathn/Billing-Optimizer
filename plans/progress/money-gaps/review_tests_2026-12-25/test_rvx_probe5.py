"""probe: what the Worklist export (view=worklist) says of the owner's drug question"""
from __future__ import annotations
import csv, io
import pytest
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    CLAIMS, SIGNAL, TODAY, _no_step_fails_quietly, _site, clock, hosts, practice_day)


def test_show(tmp_path, monkeypatch, practice_day):
    db, fid = _site(tmp_path)
    for host, c in hosts(monkeypatch, db, tmp_path):
        for cat in (f"{CLAIMS},owner", "owner"):
            r = c.get("/api/findings.csv", params={"view": "worklist", "category": cat, "live": 1, "state": "todo", "status": "all"})
            table = list(csv.DictReader(io.StringIO(r.text)))
            for t in table:
                if t["Kind of work"] == "For the owner":
                    print("\n", host, cat, {k: v for k, v in t.items() if v})
