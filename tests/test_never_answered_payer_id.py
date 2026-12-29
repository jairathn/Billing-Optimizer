"""
A claim the payer never answered, sent under a payer id that does not reach the payer (the judge read of 11 Dec 2026). The
same patient's earlier visit went to the same plan under that id and got no answer; the practice sent it again under the
plan's other payer id and the plan paid it. The item for the newer visit said to look the claim up on the portal and send
it again, and the biller would send it under the same id again. The rules read every 837 send and every remittance on
file, so they can show which id the plan answers.

Now detection reads the patient's other claims to the same plan (one patient as the one-visit rule tells one: the 837's
keyed name and the member id's core): one that went under this claim's payer id with no answer, then under another id of
the same plan, and was paid, is named in the item's evidence ('payer_id_twin'), and the step says to send this claim under
that id, by its first-filing limit, and to fix the payer on the patient's insurance in EMA. Another patient's claims, and a
claim the plan answered under the first id, show nothing.

Every claim, member number, payer id, amount and date here is invented (the builders of tests/test_837_sends.py). Each
test runs detection on the server's store file and on the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import story
from tests.test_837_sends import _chased, _remits, _store, answer, clm837, send
from tests.test_features import claim, svc

KINDS = ["file", "compact"]
NAME = "HUMANA TEST"
BAD, GOOD = (NAME, "HUX01"), (NAME, "HUX02")
TODAY = "2026-05-20"                   # before the newer visit's first-filing limit (May 31, 2026)
ME, OTHER = ("WTEST00001", ("SAMPLE", "PAT")), ("WTEST00002", ("OTHER", "PERSON"))
NEW = "CB0000W12C017"                  # the newer visit, never answered


def _plan_pays(s, tmp_path) -> None:
    """The plan paying 99213 on other patients' claims (its usual rate, and remittances reaching the claims' due days)."""
    _remits(s, tmp_path, [claim(i, svc("99213", "150.00", "82.40", "82.40", "CAS*CO*45*67.60~", dos="20260310"), dos="20260310")
                          for i in range(1, 26)], "20260505", payer=NAME, payer_id="HUXRM")


def _visit(claim_id: str, dos: str, payer: tuple, who: tuple = ME) -> str:
    return clm837(claim_id, [("99213", "150.00", dos)], payer=payer, member=who[0], who=who[1])


def _world(tmp_path, kind: str, *, twin_of: tuple = ME, answered_first: bool = False):
    """The earlier visit of Feb 23 (bill W11) sent under HUX01 on Feb 25, sent again under HUX02 on Apr 10 and paid May 1
    (answered_first: the plan answered it under HUX01 on Mar 20, before the second send); the newer visit of Mar 2 (bill
    W12) sent under HUX01 on Mar 6, never answered."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [_visit("CB0000W11C017", "20260223", BAD, twin_of)], "20260225")
    send(s, tmp_path, [_visit(NEW, "20260302", BAD)], "20260306")
    send(s, tmp_path, [_visit("CB0000W11C024", "20260223", GOOD, twin_of)], "20260410")
    if answered_first:
        _remits(s, tmp_path, [answer("CB0000W11C017", paid="0.00", dos="20260223", code="99213", charge="150.00")], "20260320",
                payer=NAME, payer_id="HUXRM")
    _remits(s, tmp_path, [answer("CB0000W11C024", paid="82.40", dos="20260223", code="99213", charge="150.00")], "20260501",
            payer=NAME, payer_id="HUXRM")
    _plan_pays(s, tmp_path)
    return s


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_under_the_payer_id_that_never_answered_is_sent_under_the_one_that_paid(tmp_path, kind):
    """The judge's case: the step names the other payer id, the earlier claim that proves it, and the first-filing limit;
    and says to fix the payer in EMA so the patient's other claims go there too."""
    s = _world(tmp_path, kind)
    f = _chased(s, "t1", today=TODAY)[NEW]
    twin = json.loads(f["evidence"]).get("payer_id_twin")
    assert twin == {"sent_to": "HUX01", "use": "HUX02", "service_date": "2026-02-23", "resent": "2026-04-10", "paid_on": "2026-05-01"}, twin
    nxt = story.next_step(s.conn, f["finding_id"], today=TODAY)
    assert nxt["action"] == ("Send it again now as a new claim to Humana under payer ID HUX02, not HUX01: this patient's claim of Feb 23, "
                             "2026 went under payer ID HUX01 with no answer, and Humana paid it on May 1, 2026 after it went under HUX02 on "
                             "Apr 10, 2026. It must reach Humana by May 31, 2026, its first-filing limit."
                             " (That limit is not confirmed for Humana: check it with them.)"), nxt["action"]
    assert any("Change the payer on the patient's insurance in EMA to payer ID HUX02" in x for x in nxt["steps"]), nxt["steps"]
    assert nxt["expected_cents"] == f["shortfall_cents"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_another_patients_claim_names_no_payer_id(tmp_path, kind):
    """The same pattern on another patient's claims says nothing about this claim: its step is the usual look-up. With 11 days
    left to its first-filing limit that look-up leads with the limit (the hand read of 24 Dec 2026), and names no payer id."""
    s = _world(tmp_path, kind, twin_of=OTHER)
    f = _chased(s, "t1", today=TODAY)[NEW]
    assert "payer_id_twin" not in json.loads(f["evidence"])
    nxt = story.next_step(s.conn, f["finding_id"], today=TODAY)
    assert nxt["action"].startswith("Look it up today: its first-filing limit is May 31, 2026. Check Humana's portal or call"), nxt["action"]
    assert "HUX0" not in nxt["action"], nxt["action"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_the_payer_answered_under_the_first_id_names_no_payer_id(tmp_path, kind):
    """The plan answered the earlier claim under the first id before it went again: that id reaches the plan, so nothing is
    named."""
    s = _world(tmp_path, kind, answered_first=True)
    f = _chased(s, "t1", today=TODAY)[NEW]
    assert "payer_id_twin" not in json.loads(f["evidence"])
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_paid_by_another_plan_names_no_payer_id(tmp_path, kind):
    """The earlier claim went under HUX01 with no answer, then to the patient's other plan, which paid it: that is the other
    plan's answer, never a payer id of this plan."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [_visit("CB0000W11C017", "20260223", BAD)], "20260225")
    send(s, tmp_path, [_visit(NEW, "20260302", BAD)], "20260306")
    send(s, tmp_path, [_visit("CB0000W11C024", "20260223", ("AETNA TEST", "AET01"))], "20260410")
    _remits(s, tmp_path, [answer("CB0000W11C024", paid="70.00", dos="20260223", code="99213", charge="150.00")], "20260501",
            payer="AETNA TEST", payer_id="AETRM")
    _plan_pays(s, tmp_path)
    f = _chased(s, "t1", today=TODAY)[NEW]
    assert "payer_id_twin" not in json.loads(f["evidence"])
    s.close()


def test_the_dashboards_copy_gives_the_same_step(tmp_path):
    """The serverless dashboard's copy keeps no 837 file, but it keeps the item's evidence: the same step, the same id."""
    from tests.test_story import dashboard_copy
    s = _world(tmp_path, "file")
    f = _chased(s, "t1", today=TODAY)[NEW]
    server = story.next_step(s.conn, f["finding_id"], today=TODAY)
    copy = dashboard_copy(s, tmp_path)
    there = story.next_step(copy.conn, f["finding_id"], today=TODAY)
    assert there["action"] == server["action"] and "under payer ID HUX02" in there["action"], there["action"]
    copy.close()
    s.close()


THIRD = (NAME, "HUX05")


def _three_sends(tmp_path, kind: str, last: tuple, paid_claim: str = "CB0000W11C024"):
    """The earlier visit of Feb 23 sent under HUX01 on Feb 25 (no answer), under HUX05 on Mar 20 (no answer either), then
    under `last` on Apr 10, and paid on May 1 on that last send's claim id (or on `paid_claim`, a claim id no send of the
    bill carries); the newer visit sent under HUX01 on Mar 6, never answered."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [_visit("CB0000W11C017", "20260223", BAD)], "20260225")
    send(s, tmp_path, [_visit(NEW, "20260302", BAD)], "20260306")
    send(s, tmp_path, [_visit("CB0000W11C020", "20260223", THIRD)], "20260320")
    send(s, tmp_path, [_visit("CB0000W11C024", "20260223", last)], "20260410")
    _remits(s, tmp_path, [answer(paid_claim, paid="82.40", dos="20260223", code="99213", charge="150.00")], "20260501",
            payer=NAME, payer_id="HUXRM")
    _plan_pays(s, tmp_path)
    return s


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paid_claim", ["CB0000W11C024", "CB0000W11C099"])
def test_the_id_named_is_the_one_whose_send_the_plan_paid_never_the_first_resend(tmp_path, kind, paid_claim):
    """The earlier claim went under two other ids after HUX01, and the plan paid the second of them: the step names that id
    and that send, by the claim id the payment answers, else as the newest send before the payment. The first resend,
    under an id that never answered either, is never named."""
    s = _three_sends(tmp_path, kind, GOOD, paid_claim)
    f = _chased(s, "t1", today=TODAY)[NEW]
    twin = json.loads(f["evidence"]).get("payer_id_twin")
    assert twin == {"sent_to": "HUX01", "use": "HUX02", "service_date": "2026-02-23", "resent": "2026-04-10", "paid_on": "2026-05-01"}, twin
    nxt = story.next_step(s.conn, f["finding_id"], today=TODAY)
    assert "under payer ID HUX02, not HUX01" in nxt["action"] and "after it went under HUX02 on Apr 10, 2026" in nxt["action"], \
        nxt["action"]
    assert "HUX05" not in " ".join([nxt["action"]] + list(nxt["steps"])), nxt["action"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_the_plan_paid_once_sent_again_under_the_first_id_names_no_payer_id(tmp_path, kind):
    """The plan paid the earlier claim once it went again under HUX01, the newer claim's own id: that id reaches the plan,
    so no other id is named (the resend under HUX05 got no answer)."""
    s = _three_sends(tmp_path, kind, BAD)
    f = _chased(s, "t1", today=TODAY)[NEW]
    assert "payer_id_twin" not in json.loads(f["evidence"]), json.loads(f["evidence"]).get("payer_id_twin")
    s.close()
