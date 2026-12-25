"""The 837 at READ_VERSION 6 (the insurer map, build unit 2, built as a version 5 of its own beside the release's version 5,
the patient's name): each claim's plan group (2000B SBR03 and SBR04), its office
(the billing provider's state and ZIP, 2010AA N4; the service facility's NPI, name, state and ZIP, 2310C NM1*77 and N4)
and its rendering clinician's taxonomy (2310B PRV*PE). No street line of anyone, and no N4 of the subscriber, the
patient, the payer or another payer's loops, ever reaches the store. Each host reads again every 837 file it holds at
the new version: the server from the copy it read, a file of the same name and bytes in its Dropbox mirror or its kept
uploads, or a zip it holds; Vercel from the Dropbox folder or from the first load's archive. A store read under either
version 5 (the release's names, or the map's columns on a copy the map was measured on) is read again once.

Everything here is invented: names, addresses, member numbers, NPIs, group numbers, claim ids and amounts."""
from __future__ import annotations

import io
import os
import re
import sys
import time
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import cloud, pipeline, x12_837  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.test_cloud import DATA, box, cycle  # noqa: E402,F401  (the Vercel site over an invented state folder)

V5_COLS = ("sbr_group_number", "sbr_group_name", "billing_state", "billing_zip5", "facility_npi", "facility_name",
           "facility_state", "facility_zip5", "rendering_taxonomy")
PA_TAXONOMY, MD_TAXONOMY = "363A00000X", "207N00000X"
FACILITY_NPI = "1999999993"     # an invented office's NPI

# what a person's or a payer's address on the 837 holds, planted to be looked for in the store's bytes
PLANTED = ("PLANTEDSUB STREET", "PLANTEDSUBCITY", "409990001", "PLANTEDKID LANE", "PLANTEDKIDCITY", "409980002",
           "PLANTEDPAYER PLAZA", "PLANTEDPAYERCITY", "462990003", "PLANTEDOTHER AVENUE", "PLANTEDOTHERCITY", "409880004",
           "PLANTEDOTHERPAYER RD", "462880005", "TESTPRACTICE WAY", "TESTBILLTOWN", "FACILITY STREET", "TESTFACTOWN")


def billing(state: str = "KY", zip9: str = "402020001") -> str:
    """The billing provider's loop (2000A/2010AA): the practice, its specialty (PRV*BI) and its address."""
    return (f"HL*1**20*1~PRV*BI*PXC*{MD_TAXONOMY}~NM1*85*2*TEST DERMATOLOGY*****XX*1777777772~N3*100 TESTPRACTICE WAY~"
            f"N4*TESTBILLTOWN*{state}*{zip9}~")


def subscriber(hl: int, *, group: str = "G0000001", group_name: str = "TEST GROUP PLAN", resp: str = "P", dependent: bool = False,
               member: str = "M00012345") -> str:
    """A subscriber loop (2000B/2010BA/2010BB) with the plan group on SBR, the subscriber's and the payer's addresses, and a
    dependent's loop (2000C/2010CA) with the patient's address when `dependent`."""
    out = (f"HL*{hl}*1*22*{1 if dependent else 0}~SBR*{resp}*{'' if dependent else '18'}*{group}*{group_name}*****CI~"
           f"NM1*IL*1*TESTSUB*PAT****MI*{member}~N3*1 PLANTEDSUB STREET~N4*PLANTEDSUBCITY*KY*409990001~DMG*D8*19700101*F~"
           f"NM1*PR*2*ANTHEM*****PI*ANTHM~N3*2 PLANTEDPAYER PLAZA~N4*PLANTEDPAYERCITY*IN*462990003~")
    if dependent:
        out += (f"HL*{hl + 1}*{hl}*23*0~PAT*19~NM1*QC*1*TESTKID*CHILD~N3*3 PLANTEDKID LANE~N4*PLANTEDKIDCITY*KY*409980002~"
                "DMG*D8*20100101*M~")
    return out


def clm(pcn: str, *, facility: tuple | None = None, rendering: tuple | None = ("1555555551", PA_TAXONOMY), pos: str = "11",
        other: bool = False, line_facility: bool = False, line_rendering: bool = False, dos: str = "20260915") -> str:
    """One claim (2300) with its rendering clinician (2310B), its service facility (2310C: (name, npi, state, zip9)), the
    other payer's loops (2320 to 2330B, with their addresses) when `other`, and one line; the line can carry a rendering
    clinician (2420A) and a facility (2420C) of its own."""
    out = f"CLM*{pcn}*156.66***{pos}:B:1*Y*A*Y*Y~"
    if rendering:
        out += f"NM1*82*1*TESTDOC*ONE****XX*{rendering[0]}~" + (f"PRV*PE*PXC*{rendering[1]}~" if rendering[1] else "")
    if facility:
        name, npi, state, zip9 = facility
        out += (f"NM1*77*2*{name}*****XX*{npi}~" if npi else f"NM1*77*2*{name}~") + f"N3*5 FACILITY STREET~N4*TESTFACTOWN*{state}*{zip9}~"
    if other:
        out += ("SBR*P*18*G0000009*OTHER GROUP PLAN*****CI~AMT*D*0.00~NM1*IL*1*TESTSUB*PAT****MI*M00099999~"
                "N3*4 PLANTEDOTHER AVENUE~N4*PLANTEDOTHERCITY*KY*409880004~NM1*PR*2*OTHER TEST PAYER*****PI*OTH01~"
                "N3*6 PLANTEDOTHERPAYER RD~N4*PLANTEDOTHERCITY*IN*462880005~")
    out += f"LX*1~SV1*HC:99213*156.66*UN*1***1~DTP*472*D8*{dos}~"
    if line_rendering:
        out += f"NM1*82*1*TESTDOC*TWO****XX*1555555552~PRV*PE*PXC*{MD_TAXONOMY}~"
    if line_facility:
        out += f"NM1*77*2*TEST LINE OFFICE*****XX*1999999994~N3*7 FACILITY STREET~N4*TESTFACTOWN*OH*430010001~"
    return out


def file837(body: str, n: int = 1, bht: str = "20260916") -> bytes:
    st = f"ST*837*{n:04d}*005010X222A1~BHT*0019*00*{n}*{bht}*1200*CH~" + body + f"SE*99*{n:04d}~"
    return (f"ISA*00*          *00*          *ZZ*999999999      *ZZ*TRIZETTO       *{bht[2:]}*1200*^*00501*{n:09d}*0*P*:~"
            f"GS*HC*999999999*TRIZETTO*{bht}*1200*{n}*X*005010X222A1~" + st + f"GE*1*{n}~IEA*1*{n:09d}~").encode()


IN_OFFICE = ("TEST OFFICE NORTH", FACILITY_NPI, "IN", "462040001")


def one_claim_file(n: int = 1) -> bytes:
    """A dependent's claim seen at an invented Indiana office, billed from Kentucky, sent as secondary after another payer."""
    return file837(billing() + subscriber(2, dependent=True, resp="S") + clm("CB0000T06C017", facility=IN_OFFICE, other=True), n=n)


def _claims(conn) -> dict[str, dict]:
    cols = ["patient_control_number", "read_version"] + list(V5_COLS)
    return {r[0]: dict(zip(cols, r)) for r in conn.execute(f"SELECT {', '.join(cols)} FROM claims_837")}


def _store(tmp_path, kind: str) -> Store:
    return Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)


def _as_version_4(conn) -> None:
    """The claims as the reader of READ_VERSION 4 left them: none of what versions 5 and 6 read."""
    conn.execute(f"UPDATE claims_837 SET read_version=4, {', '.join(c + '=NULL' for c in V5_COLS)}")
    conn.commit()


# =============================================================================================== what the reader keeps
def test_the_reader_is_version_6_and_its_new_columns_are_on_every_store():
    # version 7 (the referral number, tests/test_837_referral.py) keeps every column version 6 added
    assert x12_837.READ_VERSION >= 6
    for col in V5_COLS:
        assert x12_837.EXTRA_CLAIM_COLS.get(col) == "TEXT", col
    conn = Store(":memory:").conn
    conn.executescript(x12_837.DDL)                     # a store made before version 6 gains the columns
    x12_837.ensure_schema(conn)
    assert set(V5_COLS) <= {r[1] for r in conn.execute("PRAGMA table_info(claims_837)")}


def test_a_claim_with_a_service_facility_fills_the_facility_columns():
    got = x12_837.parse_837_bytes(one_claim_file())["claims"]
    assert len(got) == 1
    c = got[0]
    assert (c["facility_npi"], c["facility_name"], c["facility_state"], c["facility_zip5"]) == (FACILITY_NPI, "TEST OFFICE NORTH", "IN", "46204")
    assert (c["billing_state"], c["billing_zip5"]) == ("KY", "40202")
    assert c["read_version"] == x12_837.READ_VERSION


def test_a_claim_with_no_service_facility_leaves_it_empty_and_keeps_the_billing_state():
    """A claim with no 2310C keeps its billing provider's state and ZIP; a second billing provider's loop in the same file
    whose address cannot be read (no N4) never takes the first one's."""
    second = "HL*9**20*1~NM1*85*2*TEST DERMATOLOGY*****XX*1777777772~"
    body = (billing(state="KY", zip9="40202") + subscriber(2) + clm("CB0000T07C017", facility=None)
            + second + subscriber(10).replace("HL*10*1*", "HL*10*9*") + clm("CB0000T07C024", facility=None))
    got = {c["patient_control_number"]: c for c in x12_837.parse_837_bytes(file837(body))["claims"]}
    c = got["CB0000T07C017"]
    assert (c["facility_npi"], c["facility_name"], c["facility_state"], c["facility_zip5"]) == (None, None, None, None)
    assert (c["billing_state"], c["billing_zip5"]) == ("KY", "40202"), "a 5-digit ZIP is kept as it is"
    assert (got["CB0000T07C024"]["billing_state"], got["CB0000T07C024"]["billing_zip5"]) == (None, None)


def test_a_facility_on_a_service_line_is_not_the_claims():
    """2420C (a line's own service facility) and 2420A (a line's own rendering clinician) are not the claim's 2310C and
    2310B: the claim keeps what its own loops say."""
    body = billing() + subscriber(2) + clm("CB0000T08C017", facility=IN_OFFICE, line_facility=True, line_rendering=True)
    c = x12_837.parse_837_bytes(file837(body))["claims"][0]
    assert (c["facility_npi"], c["facility_state"], c["facility_zip5"]) == (FACILITY_NPI, "IN", "46204")
    assert c["rendering_taxonomy"] == PA_TAXONOMY


def test_the_rendering_taxonomy_is_prv_pe_of_2310b_never_prv_bi_of_2000a():
    body = (billing() + subscriber(2) + clm("CB0000T09C017", rendering=("1555555551", PA_TAXONOMY))
            + subscriber(3) + clm("CB0000T10C017", rendering=None)
            + subscriber(4) + clm("CB0000T11C017", rendering=("1555555552", None)))
    got = {c["patient_control_number"]: c["rendering_taxonomy"] for c in x12_837.parse_837_bytes(file837(body))["claims"]}
    assert got == {"CB0000T09C017": PA_TAXONOMY, "CB0000T10C017": None, "CB0000T11C017": None}, got


def test_sbr03_and_sbr04_of_2000b_are_kept_those_of_2320_never_and_none_carries_to_the_next_subscriber():
    """The subscriber loop's group is each of its claims' (a second claim after one with another payer's loop too); the
    other payer's 2320 group is never a claim's, and a subscriber loop with none gives none."""
    body = (billing() + subscriber(2, group="G0000001", group_name="TEST GROUP PLAN") + clm("CB0000T12C017", other=True)
            + clm("CB0000T12C024")
            + subscriber(3, group="", group_name="") + clm("CB0000T13C017", other=True))
    got = {c["patient_control_number"]: (c["sbr_group_number"], c["sbr_group_name"])
           for c in x12_837.parse_837_bytes(file837(body))["claims"]}
    assert got == {"CB0000T12C017": ("G0000001", "TEST GROUP PLAN"), "CB0000T12C024": ("G0000001", "TEST GROUP PLAN"),
                   "CB0000T13C017": (None, None)}, got


@pytest.mark.parametrize("zip9, state, want", [("46204-0001", "in", ("IN", "46204")), ("4620", "IN", ("IN", None)),
                                               ("", "INDIANA", (None, None)), ("ABCDE", "I1", (None, None))])
def test_a_malformed_state_or_zip_is_left_out(zip9, state, want):
    body = billing() + subscriber(2) + clm("CB0000T14C017", facility=("TEST OFFICE", FACILITY_NPI, state, zip9))
    c = x12_837.parse_837_bytes(file837(body))["claims"][0]
    assert (c["facility_state"], c["facility_zip5"]) == want


def test_a_home_visit_keeps_the_facilitys_state_only():
    """Place of service 12 is the patient's home: the service facility's name, NPI and ZIP there can be the patient's, so
    only its state is kept. A facility named as a person (NM102 1, which X12 does not allow there) keeps its state only."""
    body = (billing() + subscriber(2) + clm("CB0000T15C017", pos="12", facility=("TESTKID CHILD", FACILITY_NPI, "KY", "409980002"))
            + subscriber(3) + clm("CB0000T16C017", facility=IN_OFFICE).replace("NM1*77*2*", "NM1*77*1*"))
    got = {c["patient_control_number"]: (c["facility_npi"], c["facility_name"], c["facility_state"], c["facility_zip5"])
           for c in x12_837.parse_837_bytes(file837(body))["claims"]}
    assert got == {"CB0000T15C017": (None, None, "KY", None), "CB0000T16C017": (None, None, "IN", None)}, got


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_no_address_of_a_person_or_a_payer_reaches_the_store(tmp_path, kind):
    """The subscriber's, the patient's, the payer's and the other payer's planted street, city and ZIP, and the practice's
    own street and city, appear nowhere in the store, while the office's state and ZIP do."""
    s = _store(tmp_path, kind)
    p = tmp_path / "c0001.txt"
    p.write_bytes(file837(billing() + subscriber(2, dependent=True) + clm("CB0000T17C017", facility=IN_OFFICE, other=True)
                          + subscriber(4) + clm("CB0000T18C017", pos="12", facility=("TESTKID CHILD", None, "KY", "409980002"))))
    s.ingest_835_paths([str(p)])
    dump = "\n".join(s.conn.iterdump())
    assert "46204" in dump and "TEST OFFICE NORTH" in dump, "the scan reads the store"
    s.close()
    blobs = [dump.encode()]
    if kind == "file":
        blobs += [open(tmp_path / f, "rb").read() for f in os.listdir(tmp_path) if f.startswith("s.sqlite")]
    # the store's own keys (hashes, some with a key of the store's own) and its clock hold any five digits by chance: they are taken out first
    blobs = [re.sub(rb"\d{4}-\d\d-\d\dT[\d:.]+", b"", re.sub(rb"(?<![0-9a-f])[0-9a-f]{16,64}(?![0-9a-f])", b"", b)) for b in blobs]
    assert any(b"46204" in b for b in blobs), "what is left still holds the office's own ZIP"
    for planted in PLANTED + ("40999", "40998", "46299", "40988", "46288"):
        assert not any(planted.encode() in b for b in blobs), planted


# =============================================================================================== reading again on each host
@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_store_read_at_version_4_is_filled_by_reading_its_837_again(tmp_path, kind):
    """The rows a file of version 4 left are filled by the same file read again (reread_837_bytes), by each claim's key."""
    s = _store(tmp_path, kind)
    p = tmp_path / "c0001.txt"
    p.write_bytes(one_claim_file())
    s.ingest_835_paths([str(p)])
    _as_version_4(s.conn)
    assert x12_837.files_to_reread(s.conn)
    r = x12_837.reread_837_bytes(s.conn, p.read_bytes())
    assert r["updated"] == 1
    c = _claims(s.conn)["CB0000T06C017"]
    assert c["read_version"] == x12_837.READ_VERSION and (c["facility_state"], c["billing_state"], c["sbr_group_number"], c["rendering_taxonomy"]) == \
        ("IN", "KY", "G0000001", PA_TAXONOMY), c
    assert not x12_837.files_to_reread(s.conn)
    s.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_server_reads_an_837_again_from_its_data_folder(tmp_path, kind):
    data_dir = tmp_path / "mirror"
    (data_dir / "837s").mkdir(parents=True)
    s = _store(tmp_path, kind)
    p = data_dir / "837s" / "c0001.txt"
    p.write_bytes(one_claim_file())
    s.ingest_835_paths([str(p)])
    _as_version_4(s.conn)
    out = pipeline.reread_837(s, data_dir=str(data_dir), deadline=time.time() + 60, log=lambda *a: None)
    assert out == {"listed": 1, "read": 1, "claims": 1, "missing": 0, "remaining": 0}, out
    assert _claims(s.conn)["CB0000T06C017"]["facility_state"] == "IN"
    s.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_server_reads_an_837_again_from_a_zip_it_holds_and_only_by_its_bytes(tmp_path, kind):
    """The file the server read is gone, and the only copy it holds is inside a zip of its data folder (an archive a person
    made of the folder): it is read from the zip. A zip whose member of the same name holds other bytes is not read."""
    data_dir = tmp_path / "mirror"
    (data_dir / "837s").mkdir(parents=True)
    s = _store(tmp_path, kind)
    p = data_dir / "837s" / "c0001.txt"
    p.write_bytes(one_claim_file())
    s.ingest_835_paths([str(p)])
    _as_version_4(s.conn)
    with zipfile.ZipFile(data_dir / "a-other.zip", "w") as zf:           # same name, other bytes: never read
        zf.writestr("837s/c0001.txt", one_claim_file(n=2).replace(b"CB0000T06C017", b"CB0000T99C017"))
    with zipfile.ZipFile(data_dir / "b-archive.zip", "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("old/837s/c0001.txt", p.read_bytes())
    os.remove(p)
    out = pipeline.reread_837(s, data_dir=str(data_dir), deadline=time.time() + 60, log=lambda *a: None)
    assert out == {"listed": 1, "read": 1, "claims": 1, "missing": 0, "remaining": 0}, out
    got = _claims(s.conn)
    assert set(got) == {"CB0000T06C017"} and got["CB0000T06C017"]["facility_state"] == "IN", got
    # gone from the zip too: counted missing, and the claim keeps how it was read
    _as_version_4(s.conn)
    os.remove(data_dir / "b-archive.zip")
    out = pipeline.reread_837(s, data_dir=str(data_dir), deadline=time.time() + 60, log=lambda *a: None)
    assert out == {"listed": 1, "read": 0, "claims": 0, "missing": 1, "remaining": 0}, out
    assert _claims(s.conn)["CB0000T06C017"]["read_version"] == 4
    s.close()


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_server_stops_looking_in_its_zips_at_the_deadline_and_goes_on_later(tmp_path, monkeypatch, kind):
    """Listing the data folder took the cycle past its deadline before the zips were opened: the file is left for the next
    cycle ('remaining'), never counted missing, and read from the zip then."""
    data_dir = tmp_path / "mirror"
    (data_dir / "837s").mkdir(parents=True)
    s = _store(tmp_path, kind)
    p = data_dir / "837s" / "c0001.txt"
    p.write_bytes(one_claim_file())
    s.ingest_835_paths([str(p)])
    _as_version_4(s.conn)
    with zipfile.ZipFile(data_dir / "archive.zip", "w") as zf:
        zf.writestr("837s/c0001.txt", p.read_bytes())
    os.remove(p)
    real = os.walk

    def slow_walk(*a, **k):
        time.sleep(1.2)
        return real(*a, **k)
    monkeypatch.setattr(os, "walk", slow_walk)
    out = pipeline.reread_837(s, data_dir=str(data_dir), deadline=time.time() + 1, log=lambda *a: None)
    assert out == {"listed": 1, "read": 0, "claims": 0, "missing": 0, "remaining": 1}, out
    monkeypatch.setattr(os, "walk", real)
    out = pipeline.reread_837(s, data_dir=str(data_dir), deadline=time.time() + 60, log=lambda *a: None)
    assert out["read"] == 1 and _claims(s.conn)["CB0000T06C017"]["read_version"] == x12_837.READ_VERSION, out
    s.close()


NAME_COLS = ("patient_last", "patient_first", "patient_middle")


def _as_the_release_5(conn) -> None:
    """The claims as the release's reader of version 5 left them: the patient's name, none of the map's columns."""
    conn.execute(f"UPDATE claims_837 SET read_version=5, {', '.join(c + '=NULL' for c in V5_COLS)}")
    conn.commit()


def _as_the_maps_5(conn) -> None:
    """The claims as the map's own reader of version 5 left them (a copy the map was built and measured on): its columns,
    no patient's name."""
    conn.execute(f"UPDATE claims_837 SET read_version=5, {', '.join(c + '=NULL' for c in NAME_COLS)}")
    conn.commit()


def _both(conn) -> dict:
    cols = ["read_version", "patient_last", "patient_first", "facility_state", "sbr_group_number", "rendering_taxonomy"]
    return dict(zip(cols, conn.execute(f"SELECT {', '.join(cols)} FROM claims_837").fetchone()))


WANT_BOTH = {"read_version": x12_837.READ_VERSION, "patient_last": "TESTKID", "patient_first": "CHILD", "facility_state": "IN",
             "sbr_group_number": "G0000001", "rendering_taxonomy": PA_TAXONOMY}


@pytest.mark.parametrize("as_left", [_as_the_release_5, _as_the_maps_5], ids=["release_5", "maps_5"])
@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_server_reads_a_store_read_under_either_version_5_again_once(tmp_path, kind, as_left):
    """Version 5 is two readers: the release's (the patient's name) and the map's own (its group, office and taxonomy
    columns). A claim either left is read again at version 6, once, and then holds both."""
    data_dir = tmp_path / "mirror"
    (data_dir / "837s").mkdir(parents=True)
    s = _store(tmp_path, kind)
    p = data_dir / "837s" / "c0001.txt"
    p.write_bytes(one_claim_file())
    s.ingest_835_paths([str(p)])
    as_left(s.conn)
    assert x12_837.files_to_reread(s.conn)
    out = pipeline.reread_837(s, data_dir=str(data_dir), deadline=time.time() + 60, log=lambda *a: None)
    assert out == {"listed": 1, "read": 1, "claims": 1, "missing": 0, "remaining": 0}, out
    assert _both(s.conn) == WANT_BOTH
    assert pipeline.reread_837(s, data_dir=str(data_dir), deadline=time.time() + 60, log=lambda *a: None) == {}
    s.close()


@pytest.mark.parametrize("as_left", [_as_the_release_5, _as_the_maps_5], ids=["release_5", "maps_5"])
def test_vercel_reads_a_store_read_under_either_version_5_again_once(box, as_left):
    root, client, state = _vercel_from_archive(box, as_left)
    out = cycle(state, client)
    assert out.get("reread_837", {}).get("read") == 1 and out["reread_837"]["missing"] == 0, out.get("reread_837")
    store, _ = cloud.load_raw(state)
    assert _both(store.conn) == WANT_BOTH
    store.close()
    again = cycle(state, client)
    assert "reread_837" not in again, again.get("reread_837")


def _vercel_from_archive(box, as_left=None):
    """Vercel's first load read one invented 837 from the first load's archive (Trizetto.zip; no loose copy in the folder),
    then the store image is set back to how an earlier reader left its claim (`as_left`, the reader of version 4 by
    default). (root, client, state)."""
    root, client, state = box
    (root / DATA).mkdir(parents=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Trizetto/837s/c0001.txt", one_claim_file())
    (root / DATA / "Trizetto.zip").write_bytes(buf.getvalue())
    out = cycle(state, client)
    assert out["ingest"].get("from_archive") == 1, out["ingest"]
    store, existed = cloud.load_raw(state)
    assert existed and _claims(store.conn)["CB0000T06C017"]["read_version"] == x12_837.READ_VERSION
    (as_left or _as_version_4)(store.conn)
    cloud.save_raw(state, store, lambda *a: None)
    store.close()
    return root, client, state


def test_vercel_reads_again_an_837_that_came_in_the_first_loads_archive(box):
    root, client, state = _vercel_from_archive(box)
    out = cycle(state, client)
    assert out.get("reread_837", {}).get("read") == 1 and out["reread_837"]["missing"] == 0, out.get("reread_837")
    store, _ = cloud.load_raw(state)
    c = _claims(store.conn)["CB0000T06C017"]
    assert c["read_version"] == x12_837.READ_VERSION and (c["facility_state"], c["facility_zip5"], c["sbr_group_number"]) == \
        ("IN", "46204", "G0000001"), c
    assert not x12_837.files_to_reread(store.conn)
    store.close()
    again = cycle(state, client)
    assert "reread_837" not in again, again.get("reread_837")


def test_vercel_counts_an_837_missing_when_the_archive_is_gone_and_keeps_its_claim(box):
    root, client, state = _vercel_from_archive(box)
    os.remove(root / DATA / "Trizetto.zip")
    out = cycle(state, client)
    assert out["reread_837"]["missing"] == 1 and out["reread_837"]["read"] == 0, out["reread_837"]
    store, _ = cloud.load_raw(state)
    assert _claims(store.conn)["CB0000T06C017"]["read_version"] == 4
    store.close()


def test_vercel_waits_for_an_archive_that_could_not_be_fetched_this_time(box):
    """A download of the archive that may work next time (a timeout) counts neither as read nor missing: a later run asks
    again, and reads the file then."""
    root, client, state = _vercel_from_archive(box)
    client.broken["Trizetto.zip"] = RuntimeError("Dropbox files/download failed: timed out")
    out = cycle(state, client)
    assert out["reread_837"]["download_errors"] == 1 and out["reread_837"]["missing"] == 0, out["reread_837"]
    client.broken.clear()
    out = cycle(state, client)
    assert out["reread_837"]["read"] == 1, out["reread_837"]


def test_the_dashboards_copy_carries_none_of_the_new_837_columns(tmp_path):
    """The copy's whitelist of 837 columns does not gain them, and a copy built from a store that holds them, with an item
    on the claim's bill (so its sends are copied), holds none of their values: no group number, office or taxonomy leaves
    the store."""
    import sqlite3

    from remitwatch import detect
    assert not set(cloud.CLAIMS_837_COLUMNS.split(",")) & set(V5_COLS)
    s = Store(str(tmp_path / "s.sqlite"))
    p = tmp_path / "c0001.txt"
    p.write_bytes(one_claim_file())
    s.ingest_835_paths([str(p)])
    detect.ensure_schema(s.conn)
    s.conn.execute("INSERT INTO findings (finding_id, patient_control_number, signal) VALUES (?, 'CB0000T06C017', 'TEST')", ("f" * 24,))
    s.conn.commit()
    out = str(tmp_path / "serving.sqlite")
    cloud.build_serving(s.conn, out)
    s.close()
    c = sqlite3.connect(out)
    copied = c.execute("SELECT patient_control_number FROM claims_837").fetchall()
    c.close()
    assert copied == [("CB0000T06C017",)], "the item's bill's send is in the copy"
    blob = open(out, "rb").read()
    for value in ("G0000001", "TEST GROUP PLAN", "TEST OFFICE NORTH", FACILITY_NPI, "46204", PA_TAXONOMY, "40202"):
        assert value.encode() not in blob, value
