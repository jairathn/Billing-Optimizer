"""Second review: a visit refused with "a modifier is missing" (N822) beside a small procedure of the day. The page, its "What to do" box and Ask
say "Add 25 to 99213 if the note shows a problem of its own, beside 17000"; the Worklist's Export says "Add or correct the modifier on 99213" and
never which one. docs/OPERATIONS.md (this change): "the list, its export, the packet, the card on how to send it and Ask say the same".

The modifier is read from the item's evidence ('around', 'same_day_codes', 'global_79'), and the export reads the evidence only of the signals in
appeals.STEP_EVIDENCE_SIGNALS. The change made the words of DENIED_CODING, DENIED_FREQUENCY, DENIED_NONCOVERED, DENIED_MEDICAL_NECESSITY,
DENIED_MISSING_PRIMARY and DENIED_OTHER rest on it too, and left them out of the list."""
from __future__ import annotations

import csv
import io

import pytest

from tests.review3.r3helpers import clm, sv
from tests.test_dispute_after_corrected_limit import _send_site
from tests.test_expected_amounts import World, usual, who
from tests.test_story import _env  # noqa: F401  (the readers' settings)

CLAIM, TODAY = "CB0000931C017", "2026-06-01"
HUM = {"payer": "HUMANA", "payer_id": "61101"}


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("carc", ["4", "151"], ids=["the code does not go with the modifier", "given too often"])
def test_the_export_names_the_modifier_the_page_names(tmp_path, monkeypatch, kind, carc):
    w = World(tmp_path, kind)
    w.remit(usual("99213", "210.00", "90.00", 100, payer_cfi="16", mods="25"), "20260320", **HUM)
    lines = (sv("99213", "210.00", "0.00", 1, f"CAS*CO*{carc}*210.00~LQ*HE*N822~", "20260302")
             + sv("17000", "150.00", "70.00", 1, "CAS*CO*45*80.00~", "20260302", allowed="70.00"))
    w.remit([clm(CLAIM, "1", "360.00", "70.00", lines, who=who(931), payer_ctl="HU931A", dos="20260302").replace("*0.00*12*", "*0.00*16*", 1)], "20260325", **HUM)
    w.run(today=TODAY)
    f, = [f for f in w.rows("patient_control_number=?", CLAIM) if f["procedure_code"] == "99213"]
    c = _send_site(w, "server" if kind == "file" else "serverless", tmp_path, monkeypatch, TODAY)
    box = c.get(f"/api/findings/{f['finding_id']}?story=1").json()["finding"]["next_step"]
    assert "add 25 to 99213" in box.replace("Add", "add"), box
    got, = [r for r in csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)) if r["Claim ID"] == CLAIM and r["Code"] == "99213"]
    assert got["What to do"] == box, got["What to do"]
