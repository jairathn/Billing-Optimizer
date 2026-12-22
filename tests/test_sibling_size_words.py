"""
The words of a denial sized by what the plan allowed the same patient's same visit (Detector._sibling_size; the release
review's amounts-6).

The basis named the figure the sibling visit replaced and always said "its usual rate rests on too few lines", even where
the plan has no usual rate for the code at all and the figure replaced was another one (the middle of the year's lines,
Medicare's fee, the typical amount of the class): a person checking the item was told the payer has a thin rate that does
not exist. The words now follow the case: a usual rate on too few lines says how many; none says there is none.

Every patient, claim, payer, clinician, code and amount is invented (the builders of tests/test_list_amounts.py and
tests/test_expected_amounts.py); each test runs detection on the server's file store and on the compact in-memory image.
"""
from __future__ import annotations

import pytest

from tests.test_expected_amounts import KINDS
from tests.test_list_amounts import _sibling_world, _visit_item


@pytest.mark.parametrize("kind", KINDS)
def test_a_thin_usual_rate_is_named_with_its_lines(tmp_path, kind):
    """The plan's usual rate for the visit ($64.20) rests on six lines (five other patients' and the patient's own later
    visit): the basis says so, with the count."""
    w = _sibling_world(tmp_path, kind)
    w.run()
    got = _visit_item(w)
    assert [g[:2] for g in got] == [("EM_BUNDLED_MOD25", 5835)], got
    b = got[0][2]
    assert "the same patient's" in b and "$58.35" in b and "its usual rate rests on only 6 lines (" in b, b
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_no_usual_rate_is_never_called_a_thin_one(tmp_path, kind):
    """The plan has no line of the visit's code but the patient's own visit: no usual rate. The visit is still sized by what
    the plan allowed the same patient's same visit ($58.35), and the basis says the plan has no usual rate of its own for
    the code, with the figure it replaced, never that its usual rate rests on too few lines."""
    w = _sibling_world(tmp_path, kind, usual_n=0)
    w.run()
    got = _visit_item(w)
    assert [g[:2] for g in got] == [("EM_BUNDLED_MOD25", 5835)], got
    b = got[0][2]
    assert "the same patient's" in b and "$58.35" in b, b
    assert "rests on" not in b and "no usual rate of its own for 99212 (" in b, b
    w.store.close()
