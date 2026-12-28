"""Second review: the panel of a drug question whose claims all ran out. Its step says "Nothing to correct any more: every claim that carried J7777
at $1.00 to Medicare KY is past its last day."; right under it the table of the same claims is headed "Claims that can still be corrected", with
the column "Would add". The heading is fixed (static/features.js), and an expired question keeps its claims on purpose (token_drug.raise_questions,
the change's own test "a question expires with its last claim").

The panel's own code is read out of features.js and run in node with the item's evidence, as the page runs it."""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from remitwatch import appeals
from tests.test_a_drug_at_a_token_charge_and_at_its_price import KINDS, TODAY, _no_step_fails_quietly, clock, of, run, world  # noqa: F401

JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static", "features.js")
NODE = shutil.which("node")
STUBS = """
const esc = s => String(s ?? ''), money2 = c => '$' + ((c || 0) / 100).toFixed(2), lastOf = (a, b) => b && a && b > a ? b : a;
const f = %s, ev = f.evidence, today = %s, unknown = 0, dl = [], live = [], dated = [];
"""


@pytest.mark.skipif(not NODE, reason="needs node")
@pytest.mark.parametrize("kind", KINDS)
def test_the_panel_does_not_say_that_a_claim_past_its_last_day_can_still_be_corrected(tmp_path, kind, monkeypatch):
    clock(monkeypatch, "2027-09-29")
    s = world(tmp_path, kind)
    fid = of(run(s, today=TODAY))["finding_id"]
    run(s, "r2", today="2027-09-29")                                          # a day after the last of the two claims' last days
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    s.close()
    f["evidence"] = json.loads(f["evidence"])
    said = appeals.next_step(f)
    assert f["work_state"] == "expired" and "Nothing to correct any more" in said, said
    js = open(JS, encoding="utf-8").read()
    code = js[js.index("  const fileBy = "):js.index("  // what bears on the next step stays in view")]
    r = subprocess.run([NODE, "-e", STUBS % (json.dumps(f), json.dumps("2027-09-29")) + code + "\nconsole.log(claims);"], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-800:]
    assert "(passed)" in r.stdout, r.stdout                                   # the table is there, and each claim's day has passed
    assert "can still be corrected" not in r.stdout, r.stdout[:400]
