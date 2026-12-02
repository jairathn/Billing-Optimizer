"""The insurer map's yardstick (the design's build units 2b and 3 on, tests/test_sizes_and_rates.py's world).

Unit 2b, the office's state from the 837: a visit's office state is its claim's latest 837's (a correction over the claim
first sent, then the newest file, as the setting is read): the service facility's state (2310C), else, where that 837
names no service facility, the billing provider's (2010AA: X12 leaves 2310C out when the service was at the billing
address). Only then today's rule (the Medicare carrier of the clinician's day, then the claim's EMA location). A claim
whose latest 837 was read before x12_837.READ_VERSION 5 keeps today's rule. A payer that pays PAs and NPs by the office's
state learns that rule from every visit whose state the 837 names, not only from days with a Medicare claim.

Everything here is invented: names, member numbers, NPIs, claim ids, offices and amounts. Each test runs on both kinds of
store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_sizes_and_rates import DOC, World, clean, medicare_em  # noqa: E402

PA = "1666666661"           # an invented physician assistant
PA_PROV = "1*ASSISTANT*PHYS"
IN_FACILITY = ("TEST OFFICE NORTH", "1999999993", "IN", "462040001")
KY_FACILITY = ("TEST OFFICE SOUTH", "1999999995", "KY", "402020001")
V5_COLS = ("sbr_group_number", "sbr_group_name", "billing_state", "billing_zip5", "facility_npi", "facility_name",
           "facility_state", "facility_zip5", "rendering_taxonomy")


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def clm837(pcn: str, dos: str, *, facility: tuple | None, npi: str, freq: str = "1", hl: int = 2) -> str:
    """One subscriber loop and its claim of one 99213 visit, by the clinician `npi`, at `facility` (2310C: name, NPI, state,
    ZIP) or with no 2310C (the visit was at the billing address)."""
    out = (f"HL*{hl}*1*22*0~SBR*P*18*G0000001******CI~NM1*IL*1*TESTSUB*PAT****MI*M{pcn[2:9]}~NM1*PR*2*AETNA*****PI*60054~"
           f"CLM*{pcn}*156.66***11:B:{freq}*Y*A*Y*Y~NM1*82*1*TEST*CLINICIAN****XX*{npi}~")
    if facility:
        name, fnpi, state, zip9 = facility
        out += f"NM1*77*2*{name}*****XX*{fnpi}~N3*1 TEST ROAD~N4*TESTTOWN*{state}*{zip9}~"
    return out + f"LX*1~SV1*HC:99213*156.66*UN*1***1~DTP*472*D8*{dos}~"


def file837(claims: list[str], n: int, bht: str = "20260520", billing_state: str = "KY") -> bytes:
    st = (f"ST*837*{n:04d}*005010X222A1~BHT*0019*00*{n}*{bht}*1200*CH~HL*1**20*1~NM1*85*2*TEST DERMATOLOGY*****XX*1777777772~"
          f"N3*100 TEST WAY~N4*TESTTOWN*{billing_state}*402020001~" + "".join(claims) + f"SE*99*{n:04d}~")
    return (f"ISA*00*          *00*          *ZZ*999999999      *ZZ*TRIZETTO       *{bht[2:]}*1200*^*00501*{n:09d}*0*P*:~"
            f"GS*HC*999999999*TRIZETTO*{bht}*1200*{n}*X*005010X222A1~" + st + f"GE*1*{n}~IEA*1*{n:09d}~").encode()


def send(w: World, claims: list[str], n: int, **kw) -> None:
    p = w.tmp / f"c{n:04d}.txt"
    p.write_bytes(file837(claims, n, **kw))
    w.store.ingest_835_paths([str(p)])


def pcns(start: int, n: int) -> list[str]:
    return [f"CB{start + k:07d}C017" for k in range(n)]


DOC_KY, PA_KY, PA_IN = (100, 25, "20260510"), (200, 20, "20260511"), (300, 12, "20260512")


def by_state_world(tmp_path, kind: str) -> World:
    """A payer that pays a PA in full in Kentucky and 85 percent at the Indiana office. The PA is typed by Medicare's
    payments of other days; on these days the PA had no Medicare claim, and no EMA location names the claims. The
    physician's and the PA's Kentucky visits were at the billing address (no 2310C); the PA's Indiana visits name the
    Indiana office."""
    w = World(tmp_path, kind)
    w.remit(medicare_em(1, 25, DOC, "127.80", "1*DOCTOR*ONE") + medicare_em(40, 25, PA, "108.63", PA_PROV),
            "20260301", payer="KY MEDICARE", payer_id="15102")
    w.remit(clean(DOC_KY[0], DOC_KY[1], "99213", "156.66", "100.00", dos=DOC_KY[2])
            + clean(PA_KY[0], PA_KY[1], "99213", "156.66", "100.00", npi=PA, prov=PA_PROV, dos=PA_KY[2])
            + clean(PA_IN[0], PA_IN[1], "99213", "156.66", "85.00", npi=PA, prov=PA_PROV, dos=PA_IN[2]),
            "20260601", payer="AETNA", payer_id="60054")
    claims = ([clm837(p, DOC_KY[2], facility=None, npi=DOC, hl=2 + k) for k, p in enumerate(pcns(DOC_KY[0], DOC_KY[1]))]
              + [clm837(p, PA_KY[2], facility=None, npi=PA, hl=40 + k) for k, p in enumerate(pcns(PA_KY[0], PA_KY[1]))]
              + [clm837(p, PA_IN[2], facility=IN_FACILITY, npi=PA, hl=70 + k) for k, p in enumerate(pcns(PA_IN[0], PA_IN[1]))])
    send(w, claims, 1)
    return w


def states_of(w: World) -> dict[str, str | None]:
    det = Detector(w.store, run_id="look", today="2026-11-24")
    det.load()
    return {l["patient_control_number"]: det._office_state(l) for l in det.lines if l.get("payer_name") == "AETNA"}


def short_items(w: World) -> list[tuple]:
    return sorted((r["signal"], r["patient_control_number"]) for r in
                  w.rows("signal IN ('UNDERPAID_VS_OWN_RATE','SECOND_RATE','PROVIDER_RATE_GAP')"))


def test_a_pas_indiana_visits_are_held_to_the_indiana_pa_rate_on_days_with_no_medicare_claim(tmp_path, kind):
    """The 837 names the Indiana office of the PA's visits paid 85 percent: the payer's rule by state is learned (in full in
    Kentucky, 85 percent in Indiana) and those visits are paid what the rule says, with no item. Without the 837's office
    the PA's own usual amount (in full) held them short."""
    w = by_state_world(tmp_path, kind)
    w.run()
    assert short_items(w) == [], short_items(w)
    w.store.close()


def test_a_claim_with_no_service_facility_is_in_the_billing_providers_state(tmp_path, kind):
    w = by_state_world(tmp_path, kind)
    got = states_of(w)
    assert {got[p] for p in pcns(PA_KY[0], PA_KY[1]) + pcns(DOC_KY[0], DOC_KY[1])} == {"KY"}, "no 2310C: the billing address"
    assert {got[p] for p in pcns(PA_IN[0], PA_IN[1])} == {"IN"}, "the service facility's state over the billing address's"
    w.store.close()


def test_the_latest_send_decides_and_a_correction_comes_first(tmp_path, kind):
    """A claim first sent naming the Indiana office and corrected (frequency 7) naming the Kentucky office is in Kentucky,
    whatever file is newer; with two plain sends the newer file's office decides."""
    w = by_state_world(tmp_path, kind)
    first, second = pcns(PA_IN[0], 2)
    send(w, [clm837(first, PA_IN[2], facility=KY_FACILITY, npi=PA, freq="7")], 2, bht="20260515")      # older, a correction
    send(w, [clm837(second, PA_IN[2], facility=KY_FACILITY, npi=PA)], 3, bht="20260601")                # newer, plain
    got = states_of(w)
    assert (got[first], got[second]) == ("KY", "KY"), (got[first], got[second])
    w.store.close()


def test_a_claim_read_before_version_5_keeps_todays_rule_and_todays_result(tmp_path, kind):
    """The same claims as the reader of version 4 left them (their files not found to read again): no office from the
    837, so the PA's Indiana days (no Medicare claim, no EMA location) have no known state, and the visits are listed
    short as before (the PA's own usual amount)."""
    w = by_state_world(tmp_path, kind)
    w.store.conn.execute(f"UPDATE claims_837 SET read_version=4, {', '.join(c + '=NULL' for c in V5_COLS)}")
    w.store.conn.commit()
    got = states_of(w)
    assert {got[p] for p in pcns(PA_IN[0], PA_IN[1]) + pcns(PA_KY[0], PA_KY[1])} == {None}
    w.run()
    assert short_items(w), "today's result: the Indiana visits listed short against the PA's own usual amount"
    w.store.close()
