"""
A step that sends a biller to an answer of the "Log what happened" panel names it as the panel does (29 Dec 2026): the steps said
"Log what happened > The payer is working on it", and the panel has no such answer. Its own is "In process".
"""
from __future__ import annotations

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _text(*path: str) -> str:
    with open(os.path.join(ROOT, *path), encoding="utf-8") as fh:
        return fh.read()


def _answers() -> list[str]:
    line = re.search(r"const CALL_ANSWERS = \[(.*?)\];", _text("remitwatch", "static", "features.js"), re.S)
    return re.findall(r"\['[a-z_]+', '([^']+)'\]", line.group(1))


def test_every_answer_a_step_names_is_one_the_panel_has():
    answers = _answers()
    assert "In process" in answers and "Paid" in answers, answers
    files = [os.path.join("remitwatch", n) for n in sorted(os.listdir(os.path.join(ROOT, "remitwatch"))) if n.endswith(".py")]
    files += [os.path.join("docs", n) for n in sorted(os.listdir(os.path.join(ROOT, "docs"))) if n.endswith(".md")] + ["README.md"]
    named, wrong = 0, []
    for name in files:
        # (a sentence broken over two lines of code reads as one)
        text = re.sub(r"\s+", " ", re.sub(r"[\"')]?\s*\n\s*(?:f?[\"'])?", " ", _text(name)) if name.endswith(".py") else _text(name))
        for got in re.findall(r"Log what happened > *(.{0,40})", text):
            named += 1
            if not any(got.lstrip().startswith(a) for a in answers):
                wrong.append((name, got))
    assert named >= 6 and not wrong, (named, wrong)
