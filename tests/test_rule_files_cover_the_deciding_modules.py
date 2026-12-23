"""
The files whose rules a run applies (detect.RULE_FILES, hashed into DETECT_VERSION): a change to any of them analyses the
archive again once (the release review's critic-5).

A module that decides what detection stores (a state, a size, a rank) and is not among them can change with no new analysis:
neither host analyses again until a feed brings new data, and the stored states and ranks stay as the old code left them.
hindsight.py (the states' last fallback), mistakes.py (a person's report in force), selfcheck.py (the ranking detection's save
writes), x12_837.py (the claims sent, read by the states and by detection), mpfs.py (Medicare's fee, which sizes denials),
fax.py (which payer groups hold many insurers, read by the states), actions.py (the owner's codes and the kinds of a person's
records the states read) and results.py (which actors are the software's own, never a person's) were not.

Every module detect.py or states.py imports is either among the rule files or named below as one that decides nothing
detection stores, so a new import has to be placed on one side or the other.
"""
from __future__ import annotations

import ast
import os

from remitwatch import detect

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch")

# modules detect.py and states.py import that decide nothing detection stores: plumbing and the provider tables
NOT_RULES = {
    "store": "the store itself",
    "runtime": "which host this is and the practice's day",
    "runlog": "the run's logs and the scrubber",
    "repair": "the self-repair registry",
    "activity": "the provider tables, refreshed after the analysis from what it stored",
    "insurer_map": "the insurer map, made after the analysis from what the run holds: it decides nothing the analysis stores",
}


def _imports(name: str) -> set[str]:
    """The remitwatch modules a module imports (relative imports, at the top or inside a function)."""
    mods = {f[:-3] for f in os.listdir(HERE) if f.endswith(".py")}
    tree = ast.parse(open(os.path.join(HERE, name + ".py"), encoding="utf-8").read())
    out: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.level == 1:
            out |= {n.module.split(".")[0]} if n.module else {a.name for a in n.names}
    return out & mods


def test_the_modules_that_decide_what_detection_stores_are_rule_files():
    assert {"hindsight.py", "mistakes.py", "selfcheck.py", "x12_837.py", "mpfs.py", "fax.py", "actions.py", "results.py"} \
        <= set(detect.RULE_FILES), detect.RULE_FILES


def test_every_module_detect_and_states_import_is_a_rule_file_or_named_as_none():
    rules = {os.path.splitext(f)[0] for f in detect.RULE_FILES if f.endswith(".py")}
    for name in ("detect", "states"):
        unplaced = sorted(_imports(name) - rules - set(NOT_RULES))
        assert not unplaced, (name, unplaced)


def test_every_rule_file_is_on_disk_and_moves_the_version():
    for f in detect.RULE_FILES:
        assert os.path.exists(os.path.join(HERE, f)), f
    assert detect.DETECT_VERSION.endswith("-" + detect._rules_hash())
