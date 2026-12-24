"""The contracts' pages (remitwatch/static/contracts.js, and "your contract" in insurers.js), drawn in node from ready answers.

tests/contracts_view_check.js draws every view and works every press of the form; here it is run, its example answers are held to the shapes
of remitwatch/contracts.py (so that the page and the engine are built to the same fields), and the page's lists of words to the engine's own.
Everything is invented."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

import pytest

from remitwatch import alerts, contracts
from tests import imap_world as world

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(HERE), "remitwatch", "static")
CHECK = os.path.join(HERE, "contracts_view_check.js")


def _node(*words, timeout=120):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    return subprocess.run([node, CHECK, STATIC, *words], capture_output=True, text=True, timeout=timeout)


def _read(name):
    return open(os.path.join(STATIC, name), encoding="utf-8").read()


def test_every_view_of_the_contracts_and_every_press():
    """The contracts on file in each state, the form step by step and what it sends, a file read again when a column is changed, one contract
    as a draft and in use, each press that changes the pages asked once more, the plan's page with a contract and without, "your contract" as
    what the list and a plan are compared with, a refusal, a slow answer and the lock, and every value escaped. The page takes no more, and
    asks for no less, than the words of contracts.py say."""
    r = _node()
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-3000:]
    out = json.loads(r.stdout)
    assert out["checks"] > 200 and out["wrong"] == {}
    words = out["words"]
    assert words["columns"] == list(contracts.COLUMNS) and words["states"] == list(contracts.STATES)
    assert words["places"] == list(contracts.CHOICES["fee_place"])


def test_every_view_of_the_contracts_in_a_browser():
    """The same views in Chromium, at 1280 and at 390 pixels, light and dark: nothing ends outside the page or its own box, no word is broken in
    the middle, what is chosen can be read, on a phone no table has to be pushed sideways, a name with no space in it widens nothing, and a
    contract is added, read, used and kept with the keyboard alone."""
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("node or playwright is not installed")
    r = _node("layout", timeout=420)
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-3000:]
    out = json.loads(r.stdout)
    assert out["checks"] >= 60 and out["wrong"] == {}


def test_the_example_answers_have_the_shapes_of_the_engine():
    """Every example is what contracts.py says an answer holds: no field missing, none too many. The counts in it add up, as the engine's do.
    PlanAnswer.contracts and what a code's row says of its payments come with the engine: held here to their own shape until they are there."""
    r = _node("answers")
    assert r.returncode == 0, r.stderr[-3000:]
    examples = json.loads(r.stdout)
    assert {shape for shape, _ in examples.values()} == {"ContractsAnswer", "ContractAnswer", "ReadAnswer", "SavedAnswer", "PlanAnswer", "ListAnswer"}
    row = contracts.SHAPES["CodeRow"]
    for name, (shape, body) in examples.items():
        if shape == "PlanAnswer":
            assert world.misfits(body["contracts"], "[PlanContract]", of=contracts) == []
            if "contracts" not in contracts.SHAPES["PlanAnswer"]:
                body.pop("contracts")
            for r_ in body["rows"]:
                for k in [k for k in ("contract_lines", "contract_under_n", "contract_short_cents") if k not in row]:
                    assert r_[k] is None or isinstance(r_.pop(k), int)
                    r_.pop(k, None)
        assert world.misfits(body, shape, of=contracts) == [], name
        for c in [*body.get("contracts", []), *([body["contract"]] if "contract" in body else [])]:
            k = c.get("check")
            assert k is None or k["lines"] == k["at_n"] + k["under_n"] + k["over_n"]
        if shape == "ContractAnswer" and body["rows"]:
            k = body["contract"]["check"]
            for field in ("lines", "at_n", "under_n", "over_n", "short_cents", "over_cents"):
                assert sum(r_[field] for r_ in body["rows"]) == k[field], (name, field)
            assert body["without_n"] == k["without_codes"] and sum(r_["allowed_cents"] for r_ in body["without"]) == k["without_cents"], name
            assert body["nowhere_n"] == sum(r_["elsewhere_n"] < r_["lines"] for r_ in body["without"]), name
        if shape == "ReadAnswer":
            assert body["rows_n"] == body["fees_rows"] + sum(x["n"] for x in body["left"]), name
            assert len(body["fees"]) == min(10, body["fees_n"]), name


def test_the_pages_words_are_plain():
    """No dash that a reader stumbles over, no word that calls a price list a network, and none that says what the data does not show."""
    page = _read("contracts.js")
    assert "\u2014" not in page and "\u2014" not in _read("rw.css").split("The Insurers page's contracts")[1]
    assert "network" not in page.lower()
    assert '<script src="/static/contracts.js"></script>' in _read("index.html")


def test_the_alerts_page_says_which_alerts_are_told_once():
    """A pattern that returns is raised again, but not a price's change or a plan's first payment: the same one comes back as it was left
    (alerts.ONCE). The page's note says so of those three, by the names its own chips give them."""
    page = _read("features.js")
    chips = dict(re.findall(r"(\w+): ?'([^']*)'", page.split("const ALERT_KIND = {", 1)[1].split("};", 1)[0]))
    first, second, third = (chips[k].lower() for k in alerts.ONCE)
    assert (f"If the same pattern returns it is raised again. A {first}, a {second} and a {third} are told once: "
            "the same one comes back as you left it, and is not mailed again.") in page
