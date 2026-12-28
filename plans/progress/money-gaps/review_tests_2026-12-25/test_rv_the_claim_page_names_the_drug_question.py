"""The drug's question lists its claims, each with its last day and what it would add, and links to each claim's page. That page says "Nothing
on this claim needed a person": it shows the takebacks and the routine-rate patterns that name a claim, and not this question. Invented data only."""
import json
import pathlib

import pytest

from tests.test_a_drug_at_a_token_charge_and_at_its_price import SIGNAL, _no_step_fails_quietly, _site, practice_day  # noqa: F401
from tests.test_owner_work import hosts

NOTHING = "Nothing on this claim needed a person."


def test_a_claim_the_question_names_does_not_say_that_nothing_needed_a_person(tmp_path, monkeypatch, practice_day):  # noqa: F811
    db, fid = _site(tmp_path)
    page = (pathlib.Path(__file__).parents[1] / "remitwatch" / "static" / "claim.js").read_text(encoding="utf-8")
    assert f"c.findings.length ? " in page and NOTHING in page       # what the page shows where the claim's view names no item
    host, c = next(iter(hosts(monkeypatch, db, tmp_path)))           # the server
    ev = c.get(f"/api/findings/{fid}").json()["finding"]["evidence"]
    ev = json.loads(ev) if isinstance(ev, str) else ev
    said = {}
    for claim, day, adds, by in ev["claims"]:
        view = c.get("/api/claims/view", headers={"X-Claim": claim})
        assert view.status_code == 200
        items = [f["signal"] for f in view.json()["findings"]]
        said[claim] = (f"would add {adds / 100:,.2f}, correct by {by}", items or NOTHING)
    assert all(SIGNAL in got for _what, got in said.values()), said
