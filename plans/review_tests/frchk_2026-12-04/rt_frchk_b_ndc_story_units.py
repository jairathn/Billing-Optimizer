"""Lens B (NDC answers), independent check of 7324fe5. The story of an item shows each 835 answer of its line. Under an
NDC, SVC05 is the drug's own quantity (a vial, a milliliter), not the units of the billed code (the commit's reading):
story._rows_835 still writes 'units paid <SVC05> of <SVC07>', so a $0.00 denial reads 'units paid 1 of 4'. Invented
data only, both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from remitwatch.story import item_story  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_features import claim, clean_visits  # noqa: E402

NDC = "99999000002"         # an invented 11-digit drug code
DOS = "20260901"
TODAY = "2026-10-01"


@pytest.mark.parametrize("kind", KINDS)
def test_story_of_a_drug_denied_under_its_ndc_never_says_a_unit_was_paid(tmp_path, kind):
    """Four units of J3301 ($40.00) denied CO-16 under the NDC: SVC05 1 (one vial), SVC07 4 (the billed units). The payer
    paid nothing; the story's answer row must not say 'units paid 1 of 4'."""
    s = _store(tmp_path, kind)
    paid4 = [claim(1 + k, f"SVC*HC:J3301*40.00*20.00**4~DTM*472*{DOS}~CAS*CO*45*20.00~AMT*B6*20.00~", dos=DOS) for k in range(5)]
    den = claim(100, f"SVC*N4:{NDC}*40.00*0.00**1*HC:J3301*4~DTM*472*{DOS}~CAS*CO*16*40.00~", dos=DOS)
    _remits(s, tmp_path, clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS) + paid4 + [den], "20260915")
    Detector(s, run_id="t", today=TODAY).run()
    fids = [r["finding_id"] for r in s.query("SELECT finding_id FROM findings WHERE patient_control_number='CB0000100C017' "
                                             "AND COALESCE(stale,0)=0")]
    assert len(fids) == 1
    rows = [r["text"] for r in item_story(s.conn, fids[0], today=TODAY)["rows"] if r.get("source") == "835"]
    assert rows and not any("units paid 1 of 4" in t for t in rows), rows
    s.close()
