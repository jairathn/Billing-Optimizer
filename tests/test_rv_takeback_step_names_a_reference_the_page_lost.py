"""An insurer takes back $700.00 for a claim that is on no remittance on file (paid before the archive starts). The entry's reference is the
insurer's own claim number: the one thing that says which claim it was. Medicare's and Humana's are thirteen digits or more and stay on the
item. Anthem's (year, day, two letters, four digits) and UnitedHealthcare's (two letters, then digits) are taken for a patient's number and go.

The step still says to "post it in EMA as a takeback on the claim its reference names", and the dispute letter now prints "[reference]" where
the live release prints the number: nothing on the page says which claim, nor that the number stands on the remittance itself.

Every name, number, trace and amount here is invented. The step on both kinds of store, the letter on the server's."""
from __future__ import annotations

import json

import pytest

from remitwatch import api, story
from tests.test_medicare_gives_money_back import C, FULL, SOON, World, kind, others, told, usual, visit  # noqa: F401  (kind is a fixture)

ANTHEM = "".join(["2026", "251", "AB", "0991"])
UHC = "".join(["FX", "0012", "345678"])
PAYERS = pytest.mark.parametrize("payer, payer_id, number", [("ANTHEM", "ANTHM", ANTHEM), ("UNITEDHEALTHCARE", "87726", UHC)], ids=["anthem", "uhc"])


def listed(tmp_path, kind, payer, payer_id, number):  # noqa: F811
    w = World(tmp_path, kind)
    w.remit([others(1)], "20260515", [("WO", number, 700.0)], amount="0.00", payer=payer, payer_id=payer_id)
    w.run("r1", today="2026-06-01")
    f = w.one("signal = 'TAKEBACK'")
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 70000), f
    return w, f


@PAYERS
def test_the_step_names_a_claim_the_page_can_show(tmp_path, kind, payer, payer_id, number):  # noqa: F811
    w, f = listed(tmp_path, kind, payer, payer_id, number)
    page = story.explain(w.store.conn, f["finding_id"], today="2026-06-01")
    shown = number in f["evidence"] or number in json.dumps(page, default=str)
    assert shown or "the claim its reference names" not in page["next_step"]["action"], (f["evidence"], page["next_step"]["action"])


@PAYERS
def test_the_dispute_letter_names_the_entry_it_disputes(tmp_path, monkeypatch, payer, payer_id, number):
    from fastapi.testclient import TestClient
    w, f = listed(tmp_path, "file", payer, payer_id, number)
    w.store.conn.commit()
    monkeypatch.setattr(api, "DB_PATH", str(tmp_path / "s.sqlite"))
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
    api.ensure_server_schema(str(tmp_path / "s.sqlite"))
    r = TestClient(api.app).get(f"/api/appeal/{f['finding_id']}")
    assert r.status_code == 200, r.text[:300]
    assert "[reference]" not in r.json()["letter"], r.json()["subject"]


def test_a_takeback_is_posted_on_the_items_own_claim(tmp_path, kind):  # noqa: F811
    """An item of one claim says "this claim": a payment the payer reversed has no reference at all."""
    assert [story._claim_it_was_for(x) for x in ({"patient_control_number": C}, {"patient_control_number": C, "evidence": json.dumps({"reference": C})},
                                                 {"evidence": json.dumps({"reference": "PC100"})})] == ["this claim", "this claim", "the claim its reference names"]
    w = World(tmp_path, kind)
    usual(w), w.remit([visit("1", FULL, 1)], "20260120", amount=FULL)
    w.remit([others(3)], "20260515", [("WO", C, 120.0)], amount="120.00")
    w.run("r1", today=SOON)
    step = told(w, SOON)["next_step"]
    assert "as a takeback on this claim" in step["action"], step["action"]
