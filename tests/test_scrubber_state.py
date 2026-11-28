"""uiv-p-5: what one test teaches runlog.SCRUB stays for every later test in the process. tests/test_runlog.py's autouse
_env puts SCRUB.names back after each test, but not SCRUB.people_exact or SCRUB._pair_heads (new with e-2), so a later
privacy test can pass only because an earlier one taught the scrubber the name. Invented names only; run the two tests
in this order (pytest keeps file order)."""
from __future__ import annotations

from tests.conftest import _own_scratch_folder  # noqa: F401
from tests.test_runlog import _env  # noqa: F401  (autouse, as every privacy test uses it)
from remitwatch import runlog


def test_first_a_test_teaches_the_scrubber_a_name():
    runlog.SCRUB.add_people(["Grace", "Will Price"])
    assert "Grace" in runlog.SCRUB.people_exact and "will" in runlog.SCRUB._pair_heads


def test_then_the_next_test_starts_with_a_scrubber_that_knows_nothing_it_did_not_learn_itself():
    assert "Grace" not in runlog.SCRUB.people_exact
    assert "will" not in runlog.SCRUB._pair_heads
    assert runlog.SCRUB.text("Grace period ended; Will Price paid") == "Grace period ended; Will Price paid"
