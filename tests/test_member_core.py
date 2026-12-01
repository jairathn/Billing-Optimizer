"""
One person, one member id, however the payer writes it (the practice manager's item of 2026-12-01).

An Anthem Mohs 17311 paid at exactly half was listed as short ($330). The patient's higher procedure that day (14021, the
same clinician) sat on another claim, and the two remittances wrote the patient's member id differently: one with Anthem's
three-character plan prefix (twelve characters), one without it (nine). Every rule that asks "is this the same person"
compared the ids exactly, so the 14021 was someone else's and half the rate looked short. codes.member_core is now the one
comparison: letters and digits, and an id of twelve or more whose first three hold a letter without those three. It is
used wherever a member id decides, together with the patient's name, whether two claims, a claim and an 837, two 837s,
or a fax and a claim are one person's; the name still has to agree, so a family on one subscriber id stays two people,
and an id of fewer than six letters and digits is never a key. A rule that has the member id alone, with no name beside
it (an 837 read before the reader kept the patient, a member id's one remitted name, a letter naming no one, the payer
group of a member's other claims), compares the id as written (codes.member_written), as before: there only the core
would tie the two forms, and nothing would tell a family member under the other form from the patient (the checker's
cases of 2026-12-01).

Every claim id, member id, name, amount and date here is invented (the repository's builders: tests/test_837_sends,
tests/test_features, tests/test_fx_837, tests/test_fx_exports, tests/test_resolution). Each test that runs detection runs
on the server's store file and on the compact in-memory store the serverless cycle builds and analyses.
"""
from __future__ import annotations

import hashlib
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import codes  # noqa: E402
from remitwatch.detect import Detector, patient_keys  # noqa: E402
from tests.test_837_sends import KINDS, _chased, _remits, _store, _visits, send  # noqa: E402
from tests.test_features import NPI, svc  # noqa: E402
from tests.test_fx_837 import clm837, paid_as  # noqa: E402

DOS = "20260914"
DAY = "2026-09-14"
V = [("99214", "223.65", DOS)]
LONG, SHORT = "XQZ482913570", "482913570"
# (the form with the plan prefix, the form without it): letters + 9, letter-digit-letter + 9, and short forms that hold
# letters themselves (999A99999, AA9999999, 9999999AA), all invented
FORMS = [(LONG, SHORT), ("X4Q482913570", SHORT), ("XQZ48291A570", "48291A570"), ("XQZAB4829135", "AB4829135"),
         ("XQZ4829135AB", "4829135AB")]


# ======================================================================================================== builders
def clp(claim_id: str, lines: str, *, member: str, last: str = "TESTER", first: str = "MARY", status: str = "1",
        charge: str = "1000.00", paid: str = "100.00", dos: str = DOS, cfi: str = "12") -> str:
    """One answered claim (CLP) naming its patient (NM1*QC, with this member id) and its clinician (NM1*82); `lines` is the
    SVC part (tests/test_features.svc)."""
    return (f"CLP*{claim_id}*{status}*{charge}*{paid}*0.00*{cfi}*P{claim_id[4:9]}*11~NM1*QC*1*{last}*{first}****MI*{member}~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~DTM*232*{dos}~{lines}")


def usual(code: str, allowed: str, tag: str, n: int = 25) -> list[str]:
    """Anthem allowing `code` at `allowed` on other patients' claims: its usual rate for it."""
    return [clp(f"CB000{tag}{i:02d}C017", svc(code, "2500.00", allowed, allowed, f"CAS*CO*45*{2500 - float(allowed):.2f}~", dos=DOS),
                member=f"Q{tag}{i:02d}913745", last=f"USUAL{tag}{i}", first="PAT") for i in range(n)]


def mohs_at_half(member: str, first: str = "MARY", last: str = "TESTER") -> str:
    """The 17311 on claim CB0000A01, allowed $330.00: half of Anthem's usual $660.00."""
    return clp("CB0000A01C017", svc("17311", "1500.00", "330.00", "330.00", "CAS*CO*45*1170.00~", dos=DOS), member=member,
               first=first, last=last)


def repair(claim_id: str, member: str, first: str = "MARY", last: str = "TESTER") -> str:
    """A 14021 the same day, by the same clinician, allowed $900.00 in full."""
    return clp(claim_id, svc("14021", "2500.00", "900.00", "900.00", "CAS*CO*45*1600.00~", dos=DOS), member=member, first=first,
               last=last)


def with_clinician(x837: str) -> str:
    """An 837 claim naming its rendering clinician (2310B NM1*82), the one the remittances name."""
    return x837.replace("~LX*1~", f"~NM1*82*1*PROVIDER*TEST****XX*{NPI}~LX*1~", 1)


def mohs_items(s) -> list[tuple]:
    return [(f["signal"], f["shortfall_cents"]) for f in listed(s, "patient_control_number='CB0000A01C017'")]


def listed(s, where: str, *args) -> list[dict]:
    return [dict(r) for r in s.query(f"SELECT * FROM findings WHERE COALESCE(stale,0)=0 AND {where}", args)]


def salted(s) -> None:
    """The store's key salt, as EMA's readers make it: patients' names are compared by their keyed hash only."""
    from remitwatch import ema_reports as er
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", ("cd" * 32,))
    s.conn.commit()


def answered(claim_id: str, member: str, last: str = "SAMPLE", first: str = "PAT", *, paid: str = "117.60", code: str = "99214",
             charge: str = "223.65", dos: str = DOS, cfi: str = "12") -> str:
    """Anthem's answer as primary to one service (paid, or denied CO-16 when `paid` is 0), naming the patient with this
    member id."""
    cas = f"CAS*CO*45*{float(charge) - float(paid):.2f}~" if float(paid) > 0 else f"CAS*CO*16*{charge}~"
    return (f"CLP*{claim_id}*1*{charge}*{paid}*0.00*{cfi}*P{claim_id[4:9]}*11~NM1*QC*1*{last}*{first}****MI*{member}~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~DTM*232*{dos}~" + svc(code, charge, paid, paid if float(paid) > 0 else None, cas, dos=dos))


# ============================================================================================================= the core
def test_the_core_of_a_member_id_is_the_same_with_and_without_the_plan_prefix():
    for long_, short in FORMS:
        assert codes.member_core(long_) == codes.member_core(short) == short, (long_, short)
    # how a card prints it, or a lower-case entry
    assert codes.member_core("xqz-4829 13570") == SHORT
    # digits only keep their first three (a long numeric id is no prefixed one), and an id under twelve is kept whole
    assert codes.member_core("004482913570") == "004482913570" and codes.member_core("X48291357A") == "X48291357A"
    # another id with the same prefix is another core
    assert codes.member_core("XQZ482913571") != codes.member_core(SHORT)
    # SQL compares cores: rw_member_core, registered beside rw_name_key
    import sqlite3

    from remitwatch import ema_reports as er
    conn = sqlite3.connect(":memory:")
    er.register_functions(conn, salt=b"\x01" * 32)
    assert conn.execute("SELECT rw_member_core(?), rw_member_core(?), rw_member_core('N/A')", (LONG, SHORT)).fetchone() == (
        SHORT, SHORT, None)


def test_the_same_person_key_compares_the_core_and_still_needs_the_name():
    for long_, short in FORMS:
        assert patient_keys(long_, "Tester", "Mary")[0] == patient_keys(short, "TESTER", "MARY")[0] is not None
        # a family on one subscriber id: the core is shared, the first name is not
        assert patient_keys(long_, "TESTER", "MARY")[0] != patient_keys(short, "TESTER", "JOHN")[0]


@pytest.mark.parametrize("kind", KINDS)
def test_a_short_member_id_is_never_a_key(tmp_path, kind):
    """Fewer than six letters and digits ('12345', 'N/A', 'NONE') is written for many people: no key, anywhere. The 837 pass:
    bill CB0000N02 went to Anthem under member id W1234 (its 837 read before the patient loop was read, so it names no
    patient) and was never answered; Anthem paid a 99214 that day on bill CB0000N01 for another person under the same short
    id. Before, the short id made that payment this visit's (T-N10) and N02 was dropped: it is chased."""
    from tests.test_fx_exports import _read_before_v2
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000N02C017", V, member="W1234")], "20260915")
    _read_before_v2(s, "CB0000N02C017")
    _remits(s, tmp_path, [paid_as("CB0000N01C017", "W1234", "OTHERPERSON", "ZED")], "20261001")
    _remits(s, tmp_path, _visits(), "20261110")
    found = _chased(s, "t1")
    assert "CB0000N02C017" in found, "another person's payment under a five-character id paid this visit"
    s.close()
    for v in ("AB123", "12-345", "N/A", "NONE", "", "   ", None):
        assert codes.member_core(v) is None, v
        assert patient_keys(v, "TESTER", "MARY")[0] is None, v
    assert codes.member_core("AB1234") == "AB1234"      # six is enough; the prefix rule never makes a core under nine


# ============================================================================== the manager's item: the day's other claim
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("long_,short", FORMS)
@pytest.mark.parametrize("swap", [False, True])
def test_a_mohs_at_half_beside_a_higher_procedure_on_a_claim_with_the_other_form_of_the_id_is_not_listed(tmp_path, kind, long_,
                                                                                                         short, swap):
    """The manager's item: Anthem paid the 17311 at exactly half ($330 of its $660) because the 14021 the same day, by the
    same clinician, on the patient's other claim was the higher-valued procedure. One remittance writes the member id with
    the plan prefix, the other without it. Half is the payer's correct multiple-procedure share: nothing is listed.
    The control: the same day where the 14021 is another patient's (another first name, the same id): the 17311 stays
    listed, $330 short."""
    a, b = (short, long_) if not swap else (long_, short)
    s = _store(tmp_path / "one", kind)
    _remits(s, tmp_path / "one", usual("17311", "660.00", "U") + [mohs_at_half(a), repair("CB0000A02C017", b)], "20261001")
    det = Detector(s, run_id="t1")
    det.run()
    assert mohs_items(s) == [], mohs_items(s)
    assert det.ema_counts["mppr_other_claim"] == 1, dict(det.ema_counts)
    s.close()
    s = _store(tmp_path / "two", kind)
    _remits(s, tmp_path / "two", usual("17311", "660.00", "U") + [mohs_at_half(a), repair("CB0000A02C017", b, first="JOHN")],
            "20261001")
    Detector(s, run_id="t1").run()
    assert mohs_items(s) == [("UNDERPAID_VS_OWN_RATE", 33000)], mohs_items(s)
    s.close()


@pytest.fixture(autouse=True)
def _dirs(tmp_path):
    for d in ("one", "two", "three"):
        (tmp_path / d).mkdir()


# ============================================================================== the 837 pass: a visit paid under another bill
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("sent,paid", [(LONG, SHORT), (SHORT, LONG)])
def test_a_never_answered_837_whose_visit_was_paid_under_another_bill_with_the_other_form_of_the_id_is_not_chased(tmp_path, kind,
                                                                                                               sent, paid):
    """(T-N10 across the two forms.) The practice sent bill CB0000N02 (September 15) with the member id one way; Anthem never
    answered it, but paid the visit (99214 of September 14) as primary on bill CB0000N01, its remittance writing the member
    id the other way. The visit is paid: N02 is not chased. The family across the two forms: child B's bill CB0000N12 (its
    837 names child B under the subscriber's id) was never answered; child A's visit that day was paid on bill CB0000N11
    under the other form of the id. Another first name: child A's payment does not pay child B's visit."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000N02C017", V, member=sent),
                       clm837("CB0000N12C017", V, member=sent, patient=("SAMPLE", "CHILDB", "20170704"))], "20260915")
    _remits(s, tmp_path, [paid_as("CB0000N01C017", paid, "SAMPLE", "PAT"), paid_as("CB0000N11C017", paid, "SAMPLE", "CHILDA")],
            "20261001")
    _remits(s, tmp_path, _visits(), "20261110")
    found = _chased(s, "t1")
    assert "CB0000N02C017" not in found, found.get("CB0000N02C017", {}).get("title")
    assert "CB0000N12C017" in found
    s.close()


# =========================================================================================================== the family
@pytest.mark.parametrize("kind", KINDS)
def test_a_family_member_on_the_subscribers_id_is_never_the_patients_same_day_procedure(tmp_path, kind):
    """A son (JOHN) and his mother (MARY, the subscriber) under one member id, with and without the plan prefix: the core is
    shared, the first name is not. John's 17311 was paid at half. That day, by the same clinician, Mary had a 14021:
    - on a remittance of its own (the id with the prefix): not John's procedure (patient_keys needs the name);
    - billed on an 837 under her own id (the subscriber is the patient), no answer on file yet, with the id written either
      way: not John's procedure either (the 837 names Mary's first name). Before, the 837 under the very same id counted as
      John's procedure, as if paid in full, and his half rate read as the payer's share.
    John's 17311 is listed, $330 short, each time."""
    s = _store(tmp_path / "one", kind)
    _remits(s, tmp_path / "one", usual("17311", "660.00", "U") + [mohs_at_half(SHORT, first="JOHN"), repair("CB0000A02C017", LONG)],
            "20261001")
    Detector(s, run_id="t1").run()
    assert mohs_items(s) == [("UNDERPAID_VS_OWN_RATE", 33000)], mohs_items(s)
    s.close()
    for d, mary in (("two", SHORT), ("three", LONG)):
        s = _store(tmp_path / d, kind)
        send(s, tmp_path / d, [with_clinician(clm837("CB0000A02C017", [("14021", "2500.00", DOS)], member=mary,
                                                      subscriber=("TESTER", "MARY", None)))], "20260915")
        _remits(s, tmp_path / d, usual("17311", "660.00", "U") + usual("14021", "900.00", "R") + [mohs_at_half(SHORT, first="JOHN")],
                "20261001")
        Detector(s, run_id="t1").run()
        assert mohs_items(s) == [("UNDERPAID_VS_OWN_RATE", 33000)], (mary, mohs_items(s))
        s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_items_story_weighs_the_patients_own_claims_only_whatever_form_the_id_is_written_in(tmp_path, kind):
    """The item's story (states.same_day_lines, story._payer_paid_like) tells the patient's other claims as detection does:
    the member id by its core and the name. Mary's 17311 at half (id without the prefix):
    - her 14021 that day on a claim whose remittance writes the id with the prefix is her other procedure that day (the
      check-first sentence names it), and her 17110 paid on another date is the payer paying the code for her;
    - her son John's 11602 that day and 17110 on another date, under the very same id, are not hers (before, the id
      alone made them hers, and her own 14021 under the other form was missed)."""
    from remitwatch import states, story
    s = _store(tmp_path / "one", kind)
    _remits(s, tmp_path / "one", [mohs_at_half(SHORT), repair("CB0000A02C017", LONG),
                                  clp("CB0000A03C017", svc("17110", "180.00", "90.00", "90.00", "CAS*CO*45*90.00~", dos="20260901"),
                                      member=LONG, dos="20260901"),
                                  clp("CB0000J02C017", svc("11602", "300.00", "150.00", "150.00", "CAS*CO*45*150.00~", dos=DOS),
                                      member=SHORT, first="JOHN"),
                                  clp("CB0000J03C017", svc("17110", "180.00", "90.00", "90.00", "CAS*CO*45*90.00~", dos="20260902"),
                                      member=SHORT, first="JOHN", dos="20260902")], "20261001")
    ck = s.conn.execute("SELECT claim_key FROM claims WHERE patient_control_number='CB0000A01C017'").fetchone()[0]
    f = {"patient_control_number": "CB0000A01C017", "claim_key": ck, "service_date": DAY, "procedure_code": "17311",
         "payer_group": "Anthem / BCBS"}
    assert [(d["code"], d["allowed"]) for d in states.same_day_lines(s.conn, f)] == [("14021", 90000)]
    like = story._payer_paid_like(s.conn, dict(f, procedure_code="17110"))
    assert like and like["dates"] == ["2026-09-01"], like
    s.close()


# =================================================================================================== each other site
@pytest.mark.parametrize("kind", KINDS)
def test_a_denial_closes_on_the_payment_of_its_service_on_a_claim_with_the_other_form_of_the_id(tmp_path, kind):
    """(The denial rules' payment on another claim, patient_keys.) Anthem denied Mary's 99214 of April 1 on bill CB0000300
    (CO-16, id without the prefix) and paid it in May on bill CB0000700, whose remittance writes the id with the prefix.
    The service is paid: the denial is closed by that payment, not left open as 'the same name on another member number'."""
    from tests.test_features import clean_visits
    from tests.test_resolution import visit
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60") + [visit(300, f"TESTER*MARY****MI*{SHORT}", paid="0.00")],
            "20260415")
    _remits(s, tmp_path, [visit(700, f"TESTER*MARY****MI*{LONG}")], "20260520")
    Detector(s, run_id="t1").run()
    got = [(r["signal"], r["status"], r["hint"]) for r in s.query("SELECT signal, status, hint FROM findings WHERE category='denial' "
                                                                 "AND patient_control_number='CB0000300C017'")]
    assert got and all(st == "resolved" for _sig, st, _h in got), got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_whole_charge_co45_is_no_denial_when_the_payer_allowed_the_service_on_a_claim_with_the_other_form_of_the_id(tmp_path,
                                                                                                                   kind):
    """(_patient_of_claims, the CO-45 rule.) Anthem took the whole charge of Mary's 99214 as CO-45 on bill CB0000C01 (id
    without the prefix, nothing paid on the claim) and allowed the same service on bill CB0000C02 (its remittance with the
    prefix): the payer answered it elsewhere, so the CO-45 line is no denial."""
    from tests.test_features import clean_visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60", dos=DOS) + [
        clp("CB0000C01C017", svc("99214", "223.65", "0.00", None, "CAS*CO*45*223.65~", dos=DOS), member=SHORT, charge="223.65",
            paid="0.00"),
        clp("CB0000C02C017", svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos=DOS), member=LONG, charge="223.65",
            paid="117.60")], "20261001")
    det = Detector(s, run_id="t1")
    det.run()
    assert listed(s, "patient_control_number='CB0000C01C017'") == []
    assert det.ema_counts["co45_answered_elsewhere"] == 1, dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_patients_other_answered_procedure_on_an_837_counts_though_its_remittance_writes_the_name_and_id_otherwise(tmp_path, kind):
    """(_same_person.) Mary's 14021 that day went out on bill CB0000A02, its 837 under her id as the 17311's remittance writes
    it. Anthem's answer to it allowed $900 and wrote her id with the plan prefix and her married name (TESTERSON). The same
    first name under the same id (its core) is the same person: the answer is hers, the 14021 the day's higher procedure,
    and the 17311 at half is the payer's share. Nothing is listed."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [with_clinician(clm837("CB0000A02C017", [("14021", "2500.00", DOS)], member=SHORT,
                                             subscriber=("TESTER", "MARY", None)))], "20260915")
    _remits(s, tmp_path, usual("17311", "660.00", "U") + [mohs_at_half(SHORT), repair("CB0000A02C017", LONG, last="TESTERSON")],
            "20261001")
    Detector(s, run_id="t1").run()
    assert mohs_items(s) == [], mohs_items(s)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_patients_unanswered_procedure_on_an_837_with_the_other_form_of_the_id_counts_in_the_day(tmp_path, kind):
    """(_billed_same_day.) Mary's 14021 that day went out on bill CB0000A02, its 837 writing her id with the plan prefix;
    no answer is on file yet. It is worth Anthem's $900 for a 14021, more than the 17311: the 17311 at half is the payer's
    share for a second procedure. Nothing is listed."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [with_clinician(clm837("CB0000A02C017", [("14021", "2500.00", DOS)], member=LONG,
                                             subscriber=("TESTER", "MARY", None)))], "20260915")
    _remits(s, tmp_path, usual("17311", "660.00", "U") + usual("14021", "900.00", "R") + [mohs_at_half(SHORT)], "20261001")
    det = Detector(s, run_id="t1")
    det.run()
    assert mohs_items(s) == [], mohs_items(s)
    assert det.ema_counts["mppr_billed_837"] == 1, dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_code_one_patient_is_paid_twice_a_day_under_both_forms_of_the_id_is_not_taken_for_a_once_a_day_code(tmp_path, kind):
    """(The count of codes paid more than once for a patient on a date.) Twenty patients each had two 11102 biopsies paid the
    same day on two claims, one remittance writing the id with the plan prefix and one without. Counted by the id as
    written, each looked like one biopsy a day, and 11102 a code paid once: a payment of it on another claim closed Zoe's
    denial of an 11102 as paid. Counted by the core, 11102 is paid twice a day for a patient: that payment may be for
    another biopsy, so the denial stays open with that hint."""
    from tests.test_resolution import visit
    s = _store(tmp_path, kind)
    pairs = []
    for i in range(20):
        short = f"48291{i:02d}57"
        pairs += [clp(f"CB000B{i:02d}1C017", svc("11102", "180.00", "90.00", "90.00", "CAS*CO*45*90.00~", dos=DOS), member=short,
                      first=f"P{i}", last="BIOPSY"),
                  clp(f"CB000B{i:02d}2C017", svc("11102", "180.00", "90.00", "90.00", "CAS*CO*45*90.00~", dos=DOS),
                      member="XQZ" + short, first=f"P{i}", last="BIOPSY")]
    _remits(s, tmp_path, pairs + [visit(300, f"TESTER*ZOE****MI*{SHORT}", code="11102", charge="180.00", paid="0.00", dos=DOS)],
            "20260915")
    _remits(s, tmp_path, [visit(700, f"TESTER*ZOE****MI*{SHORT}", code="11102", charge="180.00", paid="90.00", allowed="90.00",
                                dos=DOS)], "20261001")
    Detector(s, run_id="t1").run()
    got = [(r["status"], r["hint"]) for r in s.query("SELECT status, hint FROM findings WHERE category='denial' "
                                                    "AND patient_control_number='CB0000300C017'")]
    assert got and all(st == "open" and (h or "").startswith("Possibly paid on claim CB0000700C017") for st, h in got), got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("on_file,other", [(SHORT, LONG), (LONG, SHORT)])
def test_a_member_ids_one_remitted_name_is_read_under_the_id_as_written_and_no_form_of_it_may_name_another(tmp_path, kind,
                                                                                                           on_file, other):
    """(_patient_keys' one-remitted-name rule: the member id alone.) An 837 claim that names no patient, under a member id;
    the remittances name one person (SAMPLE PAT) under the id written one way:
    - asked under the id as those remittances write it: that one name is the claim's patient's weak name (as before);
    - asked under the id written the other way: no name. Only the core ties the two forms, and nothing on the claim says
      the person remitted under the other form is its patient: a subscriber's id covers the family (the checker's case);
    - once the remittances name another person (SAMPLE KID) under the other form, the id is a family's: no name, even asked
      as written (before, the one name under the id as written was taken)."""
    from remitwatch import ema_reports as er
    s = _store(tmp_path, kind)
    salted(s)
    _remits(s, tmp_path, [answered("CB0000X01C017", on_file, dos="20260801")], "20260815")
    er.register_functions(s.conn, create=False)
    key = er.name_key_parts(bytes.fromhex("cd" * 32), "SAMPLE", "PAT")
    cd = lambda member: {"pcn": "CB0000X09C017", "b": "CB0000X09", "items": [], "k": {"member": member}}     # noqa: E731
    assert Detector(s, run_id="t1")._patient_keys([cd(on_file)], {}) == {"CB0000X09C017": {key}}
    assert Detector(s, run_id="t2")._patient_keys([cd(other)], {}) == {}
    _remits(s, tmp_path, [answered("CB0000X02C017", other, first="KID", dos="20260802")], "20260816")
    assert Detector(s, run_id="t3")._patient_keys([cd(on_file)], {}) == {}
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_one_visit_billed_twice_under_the_two_forms_of_the_id_is_chased_once(tmp_path, kind):
    """(_who, _one_patient, _837_one_visit.) Sample Pat's visit of September 14 went to Anthem on bill CB0000M21 (September
    15, the id with the plan prefix) and again on bill CB0000M22 (September 25, the id without it); neither was answered.
    One visit, one patient: only the newer bill is chased. The family: two children under the subscriber's id written the
    two ways, each 837 naming its own child, are two visits."""
    s = _store(tmp_path / "one", kind)
    send(s, tmp_path / "one", [clm837("CB0000M21C017", V, member=LONG)], "20260915")
    send(s, tmp_path / "one", [clm837("CB0000M22C017", V, member=SHORT)], "20260925")
    _remits(s, tmp_path / "one", _visits(), "20261110")
    assert set(_chased(s, "t1")) == {"CB0000M22C017"}
    s.close()
    s = _store(tmp_path / "two", kind)
    send(s, tmp_path / "two", [clm837("CB0000F01C017", V, member=LONG, patient=("SAMPLE", "CHILDA", "20150301")),
                               clm837("CB0000F02C017", V, member=SHORT, patient=("SAMPLE", "CHILDB", "20170704"))], "20260915")
    _remits(s, tmp_path / "two", _visits(), "20261110")
    assert set(_chased(s, "t1")) == {"CB0000F01C017", "CB0000F02C017"}
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("older,newer", [(LONG, SHORT), (SHORT, LONG)])
def test_an_older_bill_gives_way_to_the_newer_bill_its_payer_answered_under_the_other_form_of_the_id(tmp_path, kind, older, newer):
    """(_837_answered_carriers.) Sample Pat's visit went to Anthem on bill CB0000Q31 (September 15, the id one way; its 837
    names her) and got no answer; the practice made the bill again as CB0000Q32 (September 25, the id the other way; read
    before the reader kept the patient), and Anthem denied Q32 as primary, naming her. The visit's answer is on the newer
    bill: Q31 is not chased as never answered, whichever bill wrote the plan prefix."""
    from tests.test_fx_exports import _read_before_v2
    s = _store(tmp_path, kind)
    who = ("SAMPLE", "PAT", "19600101")
    send(s, tmp_path, [clm837("CB0000Q31C017", V, member=older, subscriber=who)], "20260915")
    send(s, tmp_path, [clm837("CB0000Q32C017", V, member=newer, subscriber=who)], "20260925")
    _read_before_v2(s, "CB0000Q32C017")
    _remits(s, tmp_path, [answered("CB0000Q32C017", newer, paid="0.00")], "20261020")
    _remits(s, tmp_path, _visits(), "20261110")
    found = _chased(s, "t1")
    assert "CB0000Q31C017" not in found, sorted(found)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("before,after,plan", [(SHORT, SHORT, "Anthem / BCBS Medicare Advantage"),
                                               (LONG, LONG, "Anthem / BCBS Medicare Advantage"),
                                               ("XQZ-482913570", "xqz482913570", "Anthem / BCBS Medicare Advantage"),
                                               (SHORT, LONG, "Anthem / BCBS"), (LONG, SHORT, "Anthem / BCBS"),
                                               ("ABC482913570", LONG, "Anthem / BCBS")])
def test_a_never_answered_claims_payer_group_comes_from_its_member_ids_other_claims_as_written(tmp_path, kind, before, after,
                                                                                               plan):
    """(The 837 pass's payer group by the same member's other claims: the member id alone.) Bill CB0000G01 went to Anthem
    (payer id 00660) and was never answered. The member's earlier claim to that payer id was answered as Anthem's Medicare
    Advantage plan (filing indicator 16). Sent under the same id as written (case and dashes aside), the never-answered
    claim is that plan's (its windows and its rates are the plan's). Sent under the id written another way (with or without
    a plan prefix, or under another prefix over the same nine), it is not: the vote is the policy's, and the prefix is part
    of the plan (one person's two plans, or two people's, can end in the same nine), so its group comes from what else is
    known, Anthem's commercial plan here, as before the change. Both plans' remittances reach November 10."""
    from tests.test_features import claim
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000G00C017", [("99214", "223.65", "20260601")], member=before)], "20260602")
    _remits(s, tmp_path, [answered("CB0000G00C017", before, dos="20260601", cfi="16")], "20260620")
    send(s, tmp_path, [clm837("CB0000G01C017", V, member=after)], "20260915")
    _remits(s, tmp_path, _visits() + [claim(i, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~"), cfi="16")
                                      for i in range(200, 225)], "20261110")
    found = _chased(s, "t1")
    assert found["CB0000G01C017"]["payer_group"] == plan, found["CB0000G01C017"]["payer_group"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("kin_form,kept", [(SHORT, True), ("482-913-570", True), (LONG, False)])
def test_a_twin_is_the_claims_patients_by_its_kins_member_id_only_as_written(tmp_path, kind, kin_form, kept):
    """(_twins_by_name, _twin_kin, _who: the member id alone.) Bill CB0000K01's claim (its 837 under the member id without the
    plan prefix, read before the reader kept the patient; a remittance of its bill names SAMPLE PAT) has one send-day twin,
    EMA claim 7001. The twin's patient has another EMA claim, held by bill CB0000K02, whose 837 is under a member id, and
    nothing else is known of them. Under the id as the claim's 837 writes it (dashes aside), the twin is the claim's
    patient's: kept (as before). Under the id written the other way (with the plan prefix), only the core ties them, and a
    subscriber's id covers the family: the twin's patient's bills carry another member id as written, so the twin is set
    aside (as before the change). (_one_patient, which has the name beside the id, still compares the core: the one-visit
    test above.)"""
    from remitwatch import ema_reports as er
    from tests.test_fx_exports import _read_before_v2
    s = _store(tmp_path, kind)
    salted(s)
    send(s, tmp_path, [clm837("CB0000K01C017", V, member=SHORT), clm837("CB0000K02C017", [("99213", "150.00", "20260801")],
                                                                         member=kin_form)], "20260915")
    _read_before_v2(s, "CB0000K01C017", "CB0000K02C017")
    _remits(s, tmp_path, [answered("CB0000K01C024", SHORT, paid="0.00")], "20261001")
    s.conn.executemany("INSERT INTO ema_lines (link, svc, cpt, bill, person) VALUES (?, ?, ?, ?, ?)",
                       [(7001, DAY, "99214", None, 55), (7002, "2026-08-01", "99213", "CB0000K02", 55)])
    s.conn.commit()
    er.register_functions(s.conn, create=False)
    det = Detector(s, run_id="t")
    cd = {"pcn": "CB0000K01C017", "b": "CB0000K01", "items": [], "k": {"member": SHORT}}
    out = {"CB0000K01C017": [7001]}
    det._twins_by_name(out, {"CB0000K01C017": cd}, {})
    assert out == ({"CB0000K01C017": [7001]} if kept else {}), out
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("held,paid", [(LONG, SHORT), (SHORT, LONG)])
def test_a_print_batch_claims_visit_paid_under_another_bill_with_the_other_form_of_the_id_is_paid(tmp_path, kind, held, paid):
    """(_print_batch_paid.) A claim still in EMA's print batch for Mary's 99214 of September 14, its member id written one
    way; Anthem paid that visit on another bill, its remittance naming her with the id written the other way (with or
    without the plan prefix). The visit is paid: the claim is a duplicate of a paid visit."""
    from remitwatch import ema_reports as er
    s = _store(tmp_path, kind)
    salted(s)
    _remits(s, tmp_path, [answered("CB0000P01C017", held, "TESTER", "MARY", paid="0.00"),
                          answered("CB0000P02C017", paid, "TESTER", "MARY")], "20261001")
    er.register_functions(s.conn, create=False)
    det = Detector(s, run_id="t")
    det.load()
    cd = {"pcn": "CB0000P01C024", "b": "CB0000P01", "items": [("99214", DAY, 22365, 1.0, None, None)], "k": {"member": held},
          "grp": "Anthem / BCBS", "ema_payer": "Anthem Blue Cross"}
    assert det._print_batch_paid([cd], {}) == {"CB0000P01C024": {(DAY, "99214", "")}}
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_archive_keeps_one_patients_day_together_under_both_forms_of_the_id(tmp_path, kind):
    """(archive._pday_fn.) Mary's 17311 (bill CB0000A01, the id without the prefix) and 14021 (bill CB0000A02, with it) of one
    day are one patient's day: they leave and come back together. A day archived before (its key made from the whole id)
    is still found by a claim of that day in the store."""
    from remitwatch import archive
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [mohs_at_half(SHORT), repair("CB0000A02C017", LONG)], "20261001")
    archive.ensure_schema(s.conn)
    archive._plan_tables(s.conn)
    groups = archive._day_groups(s.conn)
    assert groups.get("CB0000A01") == groups.get("CB0000A02") == "CB0000A01", groups
    # archived bills of the day: one under the key the archive made before (the whole id), one under today's key
    old = hashlib.sha256(f"P:{LONG}|TESTER|MARY#{DAY}".encode()).hexdigest()[:24]
    new = archive._pday_fn(SHORT, "TESTER", "MARY", DAY)
    s.conn.executemany("INSERT INTO archive_bills (bill, svc_hi) VALUES (?, ?)", [("CB0000Z01", DAY), ("CB0000Z02", DAY)])
    s.conn.executemany("INSERT INTO archive_days (k, bill) VALUES (?, ?)", [(old, "CB0000Z01"), (new, "CB0000Z02")])
    s.conn.commit()
    assert archive._day_touched(s.conn) == {"CB0000Z01", "CB0000Z02"}
    s.close()


@pytest.mark.parametrize("copy", [False, True])
def test_this_patients_items_include_the_claims_written_with_the_other_form_of_the_id(tmp_path, monkeypatch, copy):
    """(The worklist's "this patient's items".) Mary's denials on bill CB0000E01 (id without the prefix) and CB0000E02 (with
    it) are one patient's; her son John's under the same id is not. On the server's store and on the dashboard's copy."""
    import sqlite3

    from fastapi.testclient import TestClient

    import remitwatch.api as api_mod
    from remitwatch import cloud
    from tests.test_features import clean_visits
    s = _store(tmp_path, "file")
    deny = lambda n, member, first: clp(f"CB0000E{n:02d}C017", svc("99214", "223.65", "0.00", None, "CAS*CO*50*223.65~", dos=DOS),  # noqa: E731
                                         member=member, first=first, paid="0.00")
    _remits(s, tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60") + [deny(1, SHORT, "MARY"), deny(2, LONG, "MARY"),
                                                                            deny(3, SHORT, "JOHN")], "20261001")
    Detector(s, run_id="t").run()
    path = str(tmp_path / "s.sqlite")
    if copy:
        path = str(tmp_path / "serving.sqlite")
        cloud.build_serving(s.conn, path)
    s.close()
    monkeypatch.setattr(api_mod, "DB_PATH", path)
    monkeypatch.setattr(api_mod, "PASSWORD", "")
    monkeypatch.setattr(api_mod, "SHOW_PHI", True)
    c = TestClient(api_mod.app)
    url = "/api/findings?signal=DENIED_MEDICAL_NECESSITY"
    by = {i["patient_control_number"]: i["claim_key"] for i in c.get(url).json()["items"]}
    click = lambda pcn: sorted(i["patient_control_number"] for i in c.get(url, params={"patient_of": by[pcn]}).json()["items"])  # noqa: E731
    assert click("CB0000E01C017") == click("CB0000E02C017") == ["CB0000E01C017", "CB0000E02C017"]
    assert click("CB0000E03C017") == ["CB0000E03C017"]
    sqlite3.connect(path).close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("printed,remitted", [(LONG, SHORT), (SHORT, LONG)])
def test_a_payers_letter_with_the_other_form_of_the_member_id_ties_to_the_patients_item(tmp_path, kind, printed, remitted):
    """(fax.match_inbound.) Anthem's letter, from the number saved for Anthem, prints Mary's member id one way (with or
    without the plan prefix), the date of service and her name; the remittance of her denied 99214 wrote the id the other
    way. The member id and the date tie the letter to her item. A letter printing a five-character id ties nothing by it."""
    from remitwatch import fax
    from remitwatch.actions import ensure_fax_tables
    from tests.test_features import clean_visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60") + [
        clp("CB0000L01C017", svc("99214", "223.65", "0.00", None, "CAS*CO*50*223.65~", dos=DOS), member=remitted, charge="223.65",
            paid="0.00")], "20261001")
    Detector(s, run_id="t").run()
    ensure_fax_tables(s.conn)
    s.conn.execute("""INSERT INTO payer_fax (payer_group, purpose, number, confirmed_by, confirmed_at)
                      VALUES ('Anthem / BCBS', 'appeal', '8005550131', 'someone', '2026-11-01T00:00:00+00:00')""")
    s.conn.commit()
    fid = s.conn.execute("SELECT finding_id FROM findings WHERE patient_control_number='CB0000L01C017'").fetchone()[0]
    letter = {"claim_numbers": [], "member_ids": [printed], "service_dates": [DAY], "patient_last": "TESTER", "patient_first": "MARY"}
    got = fax.match_inbound(s.conn, letter, caller="8005550131")
    assert got["tied"] == [fid] and got["how"] == "member_and_date", got
    got = fax.match_inbound(s.conn, dict(letter, member_ids=["W1234"]), caller="8005550131")
    assert got["tied"] == [] and got["how"] is None, got
    s.close()


@pytest.mark.parametrize("copy", [False, True])
def test_a_member_number_typed_with_the_plan_prefix_finds_the_claims_written_without_it(tmp_path, monkeypatch, copy):
    """(The search boxes: the worklist's and the claim search, api._member_search_forms.) Mary's denial's remittance writes
    her member id without the plan prefix; a biller types it as her card prints it, with the prefix (and a space or a
    dash): both searches find her claim. Typed as the remittance writes it, it is found as before; another person's
    number is not found by hers. On the server's store and on the dashboard's copy."""
    from urllib.parse import quote

    from fastapi.testclient import TestClient

    import remitwatch.api as api_mod
    from remitwatch import cloud
    from tests.test_features import clean_visits
    s = _store(tmp_path, "file")
    deny = lambda n, member, first: clp(f"CB0000S{n:02d}C017", svc("99214", "223.65", "0.00", None, "CAS*CO*50*223.65~", dos=DOS),  # noqa: E731
                                         member=member, first=first, paid="0.00")
    _remits(s, tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60") + [deny(1, SHORT, "MARY"), deny(2, "W77777777", "JOHN")],
            "20261001")
    Detector(s, run_id="t").run()
    path = str(tmp_path / "s.sqlite")
    if copy:
        path = str(tmp_path / "serving.sqlite")
        cloud.build_serving(s.conn, path)
    s.close()
    monkeypatch.setattr(api_mod, "DB_PATH", path)
    monkeypatch.setattr(api_mod, "PASSWORD", "")
    monkeypatch.setattr(api_mod, "SHOW_PHI", True)
    c = TestClient(api_mod.app)

    def worklist(text: str) -> list[str]:
        return sorted(i["patient_control_number"] for i in
                      c.get("/api/findings?status=all&limit=200&signal=DENIED_MEDICAL_NECESSITY", headers={"X-Search": quote(text)}).json()["items"])

    def claims(text: str) -> list[str]:
        return [x["bill"] for x in c.get("/api/claims/search", headers={"X-Search": quote(text)}).json()["items"]]
    for typed in ("XQZ 482913570", "xqz-482913570", SHORT):
        assert worklist(typed) == ["CB0000S01C017"], typed
        assert claims(typed) == ["CB0000S01"], typed
    assert worklist("XQZ77777777") == [] and worklist("W77777777") == ["CB0000S02C017"]


# ==================================================================== the member id alone: as written (the checker's cases)
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("john,mary", [(SHORT, LONG), (LONG, SHORT)])
def test_a_relatives_unnamed_837_under_the_other_form_of_the_id_is_not_the_patients_procedure(tmp_path, kind, john, mary):
    """(_billed_same_day, the checker's case.) John's 17311 was paid at exactly half; his remittance writes the member id one
    way. His mother Mary's 14021 that day, by the same clinician, went out on an 837 under the subscriber's id written the
    other way, read before the reader kept the patient's names (no first name: every 837 on the real copy of 2026-11-24),
    and no answer to it is on file. Only the core ties it to John, and nothing tells Mary from John: it is not his
    procedure (as before the change, when the two forms never met). His 17311 is listed, $330 short."""
    from tests.test_fx_exports import _read_before_v2
    s = _store(tmp_path, kind)
    send(s, tmp_path, [with_clinician(clm837("CB0000A02C017", [("14021", "2500.00", DOS)], member=mary,
                                             subscriber=("TESTER", "MARY", None)))], "20260915")
    _read_before_v2(s, "CB0000A02C017")
    _remits(s, tmp_path, usual("17311", "660.00", "U") + usual("14021", "900.00", "R") + [mohs_at_half(john, first="JOHN")],
            "20261001")
    det = Detector(s, run_id="t1")
    det.run()
    assert mohs_items(s) == [("UNDERPAID_VS_OWN_RATE", 33000)], mohs_items(s)
    assert det.ema_counts["mppr_billed_837"] == 0, dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("sent,remitted", [(LONG, SHORT), (SHORT, LONG)])
def test_an_unnamed_837_procedure_under_the_other_form_counts_when_its_answer_names_the_patients_first_name(tmp_path, kind, sent,
                                                                                                            remitted):
    """(_billed_same_day, _billed_lines: a first name confirms the core.) Mary's 14021 that day went out on bill CB0000A02,
    its 837 under her id written the other way from her 17311's remittance and read before the reader kept the patient's
    names. Anthem's answer to it is on file (allowed $900), naming MARY under her married name (TESTERSON), so the day's
    patient key (the whole name) misses it. The answer's first name under the same core is hers: the 14021 is the day's
    higher procedure and the 17311 at half the payer's share. Nothing is listed."""
    from tests.test_fx_exports import _read_before_v2
    s = _store(tmp_path, kind)
    send(s, tmp_path, [with_clinician(clm837("CB0000A02C017", [("14021", "2500.00", DOS)], member=sent,
                                             subscriber=("TESTER", "MARY", None)))], "20260915")
    _read_before_v2(s, "CB0000A02C017")
    _remits(s, tmp_path, usual("17311", "660.00", "U") + [mohs_at_half(remitted), repair("CB0000A02C017", sent, last="TESTERSON")],
            "20261001")
    det = Detector(s, run_id="t1")
    det.run()
    assert mohs_items(s) == [], mohs_items(s)
    assert det.ema_counts["mppr_billed_837"] == 1, dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("sent,paid", [(LONG, SHORT), (SHORT, LONG)])
def test_an_unnamed_837_is_not_paid_by_a_relatives_visit_under_the_other_form_of_the_id(tmp_path, kind, sent, paid):
    """(_837_paid_elsewhere, the checker's case.) Child B's bill CB0000N12 went to Anthem under the subscriber's id written
    one way; its 837 was read before the reader kept the patient (no name: every 837 on the real copy of 2026-11-24), and it
    was never answered. Child A's visit that day (99214) was paid on bill CB0000N11, its remittance writing the id the other
    way. Nothing names B's patient and only the core ties the two bills: A's payment is not B's visit, and B's claim is
    chased (as before the change, when the two forms never met)."""
    from tests.test_fx_exports import _read_before_v2
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000N12C017", V, member=sent, patient=("SAMPLE", "CHILDB", "20170704"))], "20260915")
    _read_before_v2(s, "CB0000N12C017")
    _remits(s, tmp_path, [paid_as("CB0000N11C017", paid, "SAMPLE", "CHILDA")], "20261001")
    _remits(s, tmp_path, _visits(), "20261110")
    det = Detector(s, run_id="t1")
    det.run()
    found = {r["patient_control_number"] for r in s.query(
        "SELECT patient_control_number FROM findings WHERE signal IN ('NO_ANSWER','REJECTED_PRE_PAYER') AND COALESCE(stale,0)=0")}
    assert "CB0000N12C017" in found, sorted(found)
    assert det.ema_counts["837_paid_under_another_bill"] == 0, dict(det.ema_counts)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("printed,remitted", [(LONG, SHORT), (SHORT, LONG)])
def test_a_payers_letter_naming_no_patient_ties_by_the_member_id_only_as_written(tmp_path, kind, printed, remitted):
    """(fax.match_inbound: the member id alone.) Anthem's letter, from the number saved for Anthem, prints a member id and the
    date of service of Mary's denied 99214. Printed as her remittance writes it and naming no one, the member id and the
    date tie it to her item (as before). Printed the other way and naming no one, only the core ties them, and a family on
    one subscriber id shares it: nothing on the letter says it is about Mary, so it is not tied by the member id (as before
    the change). Printed the other way with her first name, the first name confirms the core: tied."""
    from remitwatch import fax
    from remitwatch.actions import ensure_fax_tables
    from tests.test_features import clean_visits
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, clean_visits(1, 25, "99214", "223.65", "117.60") + [
        clp("CB0000L01C017", svc("99214", "223.65", "0.00", None, "CAS*CO*50*223.65~", dos=DOS), member=remitted, charge="223.65",
            paid="0.00")], "20261001")
    Detector(s, run_id="t").run()
    ensure_fax_tables(s.conn)
    s.conn.execute("""INSERT INTO payer_fax (payer_group, purpose, number, confirmed_by, confirmed_at)
                      VALUES ('Anthem / BCBS', 'appeal', '8005550131', 'someone', '2026-11-01T00:00:00+00:00')""")
    s.conn.commit()
    fid = s.conn.execute("SELECT finding_id FROM findings WHERE patient_control_number='CB0000L01C017'").fetchone()[0]
    letter = {"claim_numbers": [], "member_ids": [remitted], "service_dates": [DAY]}
    got = fax.match_inbound(s.conn, letter, caller="8005550131")
    assert got["tied"] == [fid] and got["how"] == "member_and_date", got
    got = fax.match_inbound(s.conn, dict(letter, member_ids=[printed]), caller="8005550131")
    assert got["tied"] == [] and got["how"] is None, got
    got = fax.match_inbound(s.conn, dict(letter, member_ids=[printed], patient_first="MARY"), caller="8005550131")
    assert got["tied"] == [fid] and got["how"] == "member_and_date", got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paid,chased", [(SHORT, False), ("482-913-570", False), (LONG, True)])
def test_an_unnamed_837s_visit_paid_under_another_bill_is_the_members_only_under_the_id_as_written(tmp_path, kind, paid, chased):
    """(_837_paid_elsewhere, T-N10 with an 837 that names no one.) Bill CB0000N02 went to Anthem under member id 482913570,
    its 837 read before the reader kept the patient, and was never answered. Anthem paid that visit (99214 of September 14)
    as primary on bill CB0000N01, its remittance naming SAMPLE PAT under the member id written `paid`. Under the id as
    written (dashes aside), the payment is the member's: N02 is the visit billed again and is not chased (as before).
    Under the id with the plan prefix, only the core ties the two bills and nothing names N02's patient: it is chased (as
    before the core; the one-name and family rules cannot tell a relative from the patient there)."""
    from tests.test_fx_exports import _read_before_v2
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000N02C017", V, member=SHORT)], "20260915")
    _read_before_v2(s, "CB0000N02C017")
    _remits(s, tmp_path, [paid_as("CB0000N01C017", paid, "SAMPLE", "PAT")], "20261001")
    _remits(s, tmp_path, _visits(), "20261110")
    assert ("CB0000N02C017" in _chased(s, "t1")) is chased
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_claims_naming_one_person_under_the_two_forms_of_the_id_are_one_patient(tmp_path, kind):
    """(_who, _one_patient: the exports' rules that join one person's claims.) Bills CB0000W01 and CB0000W02 went out, their
    837s naming SAMPLE PAT, one under the member id with the plan prefix and one without it: the shared keyed name confirms
    the core, so they are one patient. Bill CB0000W03 names SAMPLE KID under the id without the prefix: another person (a
    family on one subscriber id). Bill CB0000W04 names SAMPLE PAT under another id altogether: not one patient either (the
    name alone never joins)."""
    from remitwatch import ema_reports as er
    s = _store(tmp_path, kind)
    salted(s)
    send(s, tmp_path, [clm837("CB0000W01C017", V, member=LONG), clm837("CB0000W02C017", V, member=SHORT),
                       clm837("CB0000W03C017", V, member=SHORT, subscriber=("SAMPLE", "KID", None)),
                       clm837("CB0000W04C017", V, member="W77777777")], "20260915")
    er.register_functions(s.conn, create=False)
    det = Detector(s, run_id="t")
    who = det._who([{"pcn": f"CB0000W0{i}C017", "b": f"CB0000W0{i}", "items": [], "k": {}} for i in (1, 2, 3, 4)], {})
    one = lambda a, b: det._one_patient(who[f"CB0000W0{a}C017"], who[f"CB0000W0{b}C017"])     # noqa: E731
    assert one(1, 2) and one(2, 1), who
    assert not one(1, 3) and not one(2, 3) and not one(1, 4) and not one(2, 4), who
    s.close()
