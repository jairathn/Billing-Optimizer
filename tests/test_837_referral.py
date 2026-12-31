"""The 837 since READ_VERSION 7: each claim's referral number (REF*9F, of the claim or of a line) is kept, as its authorization
number (REF*G1) always was (prior_auth).

The review of 11 Dec 2026 (M2): the rule for a claim sent again unchanged after a referral denial
(states.resend_unchanged) read "no authorization number" from REF*G1 alone, and the reader dropped REF*9F, where a referral
number goes. A resend that carried the referral the denial asked for read as carrying nothing, and its item said not to
call and to send a corrected claim. Now the reader keeps the referral number, every 837 file read before version 7 is
read again once on each host (as every version change is: pipeline.reread_837, cloud.reread_837), and until then a claim's
referral number is unknown, not absent (tests/test_resend_unchanged.py reads it so).

Everything here is invented: names, member numbers, NPIs, claim ids, referral numbers and amounts."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import x12_837  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.test_837_v5 import billing, clm, file837, subscriber  # noqa: E402

REFERRAL = "RFTEST00099"
AUTH = "AUTEST00042"


def _claim(pcn: str, *, claim_ref: str | None = None, line_ref: str | None = None, auth: str | None = None) -> str:
    """One claim: REF*9F (and REF*G1) on the claim right after CLM, or REF*9F on its line after the line's date."""
    c = clm(pcn)
    refs = (f"REF*9F*{claim_ref}~" if claim_ref else "") + (f"REF*G1*{auth}~" if auth else "")
    if refs:
        c = c.replace("~", "~" + refs, 1)
    return c + (f"REF*9F*{line_ref}~" if line_ref else "")


def _file(*claims: str, n: int = 1) -> bytes:
    return file837(billing() + subscriber(2) + "".join(claims), n=n)


def test_the_reader_keeps_the_referral_column_on_every_store_since_version_7():
    assert x12_837.READ_VERSION >= x12_837.REFERRAL_SINCE == 7
    assert x12_837.EXTRA_CLAIM_COLS.get("referral") == "TEXT" and "referral" in x12_837.CLAIM_COLS
    conn = Store(":memory:").conn
    conn.executescript(x12_837.DDL)                     # a store made before version 7 gains the column
    x12_837.ensure_schema(conn)
    assert "referral" in {r[1] for r in conn.execute("PRAGMA table_info(claims_837)")}


def test_a_referral_number_on_the_claim_or_on_a_line_is_kept_beside_the_authorization_number():
    got = {c["patient_control_number"]: c for c in x12_837.parse_837_bytes(_file(
        _claim("CB0000R01C017", claim_ref=REFERRAL, auth=AUTH), _claim("CB0000R02C017", line_ref=REFERRAL), _claim("CB0000R03C017")))["claims"]}
    assert (got["CB0000R01C017"]["referral"], got["CB0000R01C017"]["prior_auth"]) == (REFERRAL, AUTH)
    assert (got["CB0000R02C017"]["referral"], got["CB0000R02C017"]["prior_auth"]) == (REFERRAL, None)
    assert (got["CB0000R03C017"]["referral"], got["CB0000R03C017"]["prior_auth"]) == (None, None)
    assert {c["read_version"] for c in got.values()} == {x12_837.READ_VERSION}


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_store_keeps_it_and_a_claim_read_before_version_7_gets_it_when_read_again(tmp_path, kind):
    """Ingested on the server's file store and the compact image the serverless cycle works on; a claim as the reader of
    version 6 left it (no referral read) gets its referral number and the new version when its file is read again."""
    now = x12_837.READ_VERSION
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    try:
        data = _file(_claim("CB0000R01C017", claim_ref=REFERRAL), _claim("CB0000R03C017"))
        path = tmp_path / "claims.837"
        path.write_bytes(data)
        assert x12_837.ingest_837_file(s, str(path))["claims"] == 2
        rows = {r[0]: (r[1], r[2]) for r in s.conn.execute("SELECT patient_control_number, referral, read_version FROM claims_837")}
        assert rows == {"CB0000R01C017": (REFERRAL, now), "CB0000R03C017": (None, now)}, rows
        s.conn.execute("UPDATE claims_837 SET referral=NULL, read_version=6")
        s.conn.commit()
        assert x12_837.files_to_reread(s.conn), "a claim read before version 7 is listed to be read again"
        x12_837.reread_837_bytes(s.conn, data)
        rows = {r[0]: (r[1], r[2]) for r in s.conn.execute("SELECT patient_control_number, referral, read_version FROM claims_837")}
        assert rows == {"CB0000R01C017": (REFERRAL, now), "CB0000R03C017": (None, now)}, rows
        assert not x12_837.files_to_reread(s.conn)
    finally:
        s.close()


def test_another_payers_referral_number_is_never_the_claims():
    """A REF*9F in another payer's loops (2330B: the other payer's referral number) is not the claim's own."""
    c = clm("CB0000R04C017", other=True).replace("NM1*PR*2*OTHER TEST PAYER*****PI*OTH01~",
                                                 "NM1*PR*2*OTHER TEST PAYER*****PI*OTH01~REF*9F*RFOTHER0001~")
    got = x12_837.parse_837_bytes(_file(c))["claims"]
    assert got[0]["referral"] is None, got[0]["referral"]
