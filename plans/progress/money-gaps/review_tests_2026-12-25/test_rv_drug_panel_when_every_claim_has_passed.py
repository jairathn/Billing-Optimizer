"""The question on a drug billed at a token charge, on the day after its last claim's last day: the panel does not say above the
table of claims that they can still be corrected, when the step beside it says that nothing can.

Every name, claim id, number and amount here is invented."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import token_drug  # noqa: E402
from tests.test_a_drug_at_a_token_charge_and_at_its_price import TODAY, clock, hosts, of, run, world  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_the_panel_offers_no_claim_to_correct_once_every_last_day_has_passed(tmp_path, monkeypatch):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    day = "2027-09-29"                                      # the last claim's last day is 2027-09-28
    s = world(tmp_path)
    fid = of(run(s, today=TODAY))["finding_id"]
    clock(monkeypatch, day)
    run(s, "r2", today=day)
    s.close()
    for host, c in hosts(monkeypatch, str(tmp_path / "s.sqlite"), tmp_path):
        r = c.get(f"/api/findings/{fid}").json()
        f = r.get("finding") or r
        ev = f["evidence"] if isinstance(f["evidence"], dict) else json.loads(f["evidence"])
        assert (f["work_state"], ev["open"], len(ev["claims"])) == ("expired", 0, 2), (host, f["work_state"], ev)
        step = token_drug.step(dict(f, evidence=json.dumps(ev)), day)["do"]
        assert step.startswith("Nothing to correct any more"), step
        items = tmp_path / "items.json"
        items.write_text(json.dumps([dict(f, evidence=ev)]))
        res = subprocess.run([node, os.path.join(ROOT, "tests", "pattern_dates_page_check.js"), os.path.join(ROOT, "remitwatch", "static"), day, str(items)],
                             capture_output=True, text=True, timeout=60)
        assert res.returncode == 0, res.stderr
        drawer = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", json.loads(res.stdout)[0]["drawer"]))
        assert drawer.count("(passed)") == 2, drawer[:600]
        assert "Claims that can still be corrected" not in drawer, (step, drawer[:700])
