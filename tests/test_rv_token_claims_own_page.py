"""Second review: the question's panel lists its claims, each a link to the claim's own page ("Every remittance for this claim"; "Find a claim" opens
the same page). There the claim says "Nothing on this claim needed a person.", though the owner's question of $11,999.20 stands on this very line.
A routine-rate review, the other item that stands for many claims and names them, is listed there (api._bill_extras, `patterns`): that reads only the
signals of detect.PATTERN_SIGNALS, and the new one is not among them."""
from __future__ import annotations

import json

from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    _no_step_fails_quietly, _site, hosts, pcn, practice_day)


def test_a_claim_in_the_question_names_it_on_its_own_page(tmp_path, monkeypatch, practice_day):
    db, fid = _site(tmp_path)
    for host, c in hosts(monkeypatch, db, tmp_path):
        ev = c.get(f"/api/findings/{fid}").json()["finding"]["evidence"]
        listed = [x[0] for x in (json.loads(ev) if isinstance(ev, str) else ev)["claims"]]
        assert listed == [pcn(4), pcn(5)], (host, listed)
        for claim in listed:
            view = c.get("/api/claims/view", headers={"X-Claim": claim}).json()
            if host == "serverless":                # (that site's copy holds the claims of single items alone, and says that it has no such claim)
                assert "has that claim ID" in view["detail"], view
                continue
            assert view["remits"], (host, view)
            found = [f["finding_id"] for f in view["findings"]]               # (none: the page writes "Nothing on this claim needed a person.")
            assert fid in found, (host, claim, found)
