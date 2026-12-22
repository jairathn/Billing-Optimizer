"""No module defines one name twice: Python keeps the last one without a word, and every caller of the first gets the wrong
function. Two fixes made side by side both named theirs _own_answers in selfcheck.py (22 Dec 2026): the weekly check's second
payer rule would have failed on every run, counted as a rule that could not run."""
import ast
from pathlib import Path

import pytest

CODE = sorted((Path(__file__).resolve().parent.parent / "remitwatch").glob("**/*.py"))


def _twice(body: list, inside: str = "") -> list[str]:
    seen, out = {}, []
    for node in body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        # a property's setter and an overload keep the name on purpose
        if not any("setter" in ast.unparse(d) or "overload" in ast.unparse(d) or "deleter" in ast.unparse(d) for d in node.decorator_list):
            if node.name in seen:
                out.append(f"{inside}{node.name} (lines {seen[node.name]} and {node.lineno})")
            seen[node.name] = node.lineno
        if isinstance(node, ast.ClassDef):
            out += _twice(node.body, f"{inside}{node.name}.")
    return out


@pytest.mark.parametrize("path", CODE, ids=lambda p: p.stem)
def test_no_name_is_defined_twice(path):
    assert not _twice(ast.parse(path.read_text(encoding="utf-8")).body)


def test_the_check_sees_one():
    assert _twice(ast.parse("def a(): pass\ndef b(): pass\ndef a(x): pass\nclass C:\n    def d(self): pass\n    def d(self, x): pass\n").body) == \
        ["a (lines 1 and 3)", "C.d (lines 5 and 6)"]
