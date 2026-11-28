"""uiv-p: the chosen name (X-RemitWatch-Person) never raises anyone's rights; /api/people is behind the sign-in on both
hosts. Invented data only. Run from the worktree with PYTHONPATH=<worktree>."""
from __future__ import annotations

from urllib.parse import quote

import pytest

from tests.conftest import _own_scratch_folder  # noqa: F401
from tests.test_ema_pages import CATS, XHR, _items, _site, world  # noqa: F401

PW, OWNER_PW = "uivp-invented-pass-0001", "uivp-invented-owner-0002"
HOSTILE = ["Owner", "owner", "Grace (owner's password)", "<script>alert(1)</script>", "Gr‮ace", "A‏B", "x" * 400]


@pytest.fixture(params=["server", "serverless"])
def site(request, world, tmp_path, monkeypatch):  # noqa: F811
    return _site(world, tmp_path, monkeypatch, request.param)


def _auth(monkeypatch, site, owner=True):
    import remitwatch.api as api
    monkeypatch.delenv("REMITWATCH_ALLOW_OPEN", raising=False)
    monkeypatch.setattr(api, "PASSWORD", PW)
    if owner:
        monkeypatch.setattr(api, "OWNER_PASSWORD", OWNER_PW)
    return (api.USERNAME, PW)


def test_people_needs_the_sign_in_on_both_hosts(site, monkeypatch):
    who = _auth(monkeypatch, site, owner=False)
    c = site.c
    assert c.get("/api/people").status_code == 401
    assert c.get("/api/people", auth=(who[0], "wrong-password-0000")).status_code == 401
    assert c.get("/api/people", headers={"X-RemitWatch-Person": "Grace"}).status_code == 401
    assert c.get("/api/people", auth=who).status_code == 200


@pytest.mark.parametrize("name", HOSTILE)
def test_a_chosen_name_never_opens_an_owner_gate_or_skips_the_xhr_check(site, monkeypatch, name):
    who = _auth(monkeypatch, site)
    c = site.c
    h = {"X-RemitWatch-Person": quote(name)}
    # the owner's Accept and a payer's fax number: the owner's password, never a name
    r = c.post("/api/ops/selfcheck/accept", json={"checks": ["x"], "run_id": "run-20261128T000000Z-abcd"}, headers=dict(XHR, **h), auth=who)
    assert r.status_code == 403, (r.status_code, r.text[:200])
    r = c.post("/api/faxes/payer", json={"payer_group": "Aetna", "purpose": "appeal", "number": "5555550100"}, headers=dict(XHR, **h), auth=who)
    assert r.status_code == 403, (r.status_code, r.text[:200])
    # a change without the XHR header is refused whatever name it carries
    r = c.post("/api/packets/nope/note-checked", json={}, headers=h, auth=who)
    assert r.status_code == 400, (r.status_code, r.text[:200])
