"""
The surgery center's own claims beside the clinicians' (25 Dec 2026). For one procedure at the surgery center two claims go
out: the clinician's, for the work, and the center's, for the room, both with the same code, day and patient, and often to
the same payer. Each is paid apart, on a remittance of its own. EMA's reports hold both, and the center's claim number has
an F in front of the usual shape.

The never-answered check of EMA's Production report (G8) matched a claim to the remittances by patient, day and code alone,
so the clinician's payment answered the center's claim: the center's claims no payer had answered were on no list, on no
waiting view and in no count of what the app cannot check, silently. Each claim is now read against its own side only: the
center's against remittances and EMA payments of the center's claims, the clinician's against the clinicians'.

Each case runs on the server's file store and on the compact in-memory image. Every patient, claim, EMA claim number, check,
date and amount here is invented.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import ema_checks as ec
from tests import ema_fixtures as F
from tests.test_837_sends import clm837, member_of, send
from tests.test_detect_line_left_out import BC, _reach
from tests.test_detect_unanswered_more import KINDS, _name, _world, activity, chases, run, unseen
from tests.test_ema_wiring import adj, charge, load, pay, remit

D = dt.date
SVC = D(2026, 3, 2)
CODE = "13121"


def _both(s, lg, tmp_path, n: int, *, doctor_paid: bool = True, center: str = "open", center_status: str = "Payment Pending",
          end: dt.date = D(2026, 6, 5), more=(), numbered: bool = True):
    """One 13121 of March 2 at the surgery center: the clinician's claim n ($900, EMA claim n) and the center's own claim
    n ($1,400, EMA claim n + 1, its number with the F). Blue Cross paid the clinician $300 on March 31, on a remittance on
    file and in EMA. `center`: "open" (nothing answers the center's claim), "ema" (EMA posted Blue Cross's payment on it) or
    "835" (the center's own remittance is on file, not posted in EMA). `numbered`: whether the A/R gives the center's claim its number."""
    mine, theirs, who = F.link_no(n), F.link_no(n + 1), _name(n)
    last, first = who.split(", ")
    kw = {"cpt": CODE, "patient": who, "svc": SVC}
    rows = [charge(mine, amount=900, posted=D(2026, 3, 4), status="Resolved/Paid" if doctor_paid else "Payment Pending", **kw),
            charge(theirs, amount=1400, posted=D(2026, 3, 4), status=center_status, **kw)]
    if doctor_paid:
        remit(s, trace=F.check_no(n), paid_on="2026-03-31", claims=[
            {"pcn": F.claim_id(n), "last": last.upper(), "first": first.upper(), "member": f"MEMBER{n:06d}",
             "lines": [("2026-03-02", CODE, 900, 300, [("CO", "45", 600)])]}])
        rows += [pay(mine, F.check_no(n), 300, posted=D(2026, 4, 1), status="Resolved/Paid", **kw),
                 adj(mine, "CO-45", 600, posted=D(2026, 4, 1), contractual=True, status="Resolved/Paid", **kw)]
    if center == "ema":
        rows += [pay(theirs, f"PAPER-{n}", 700, posted=D(2026, 4, 2), status=center_status, **kw),
                 adj(theirs, "CO-45", 650, posted=D(2026, 4, 2), contractual=True, status=center_status, **kw)]
    if center == "835":
        remit(s, trace=F.check_no(n + 500), paid_on="2026-04-02", claims=[
            {"pcn": F.claim_id(n, facility=True), "last": last.upper(), "first": first.upper(), "member": f"MEMBER{n:06d}",
             "lines": [("2026-03-02", CODE, 1400, 700, [("CO", "45", 700)])]}])
    ar = [F.ar_row(claim=F.claim_id(n), link=mine, status="Paid" if doctor_paid else "Payment Pending", current=0 if doctor_paid else 900,
                   aging=D(2026, 5, 1), svc=SVC, patient=who, cpt=CODE),
          F.ar_row(claim=F.claim_id(n, facility=True), link=theirs, status=center_status, current=1400, aging=D(2026, 5, 1),
                   svc=SVC, patient=who, cpt=CODE)][:2 if numbered else 1]
    load(s, lg, tmp_path, rows + list(more) + activity(end, n + 60) + activity(end - dt.timedelta(days=15), n + 70), ar)
    return mine, theirs


def _ids(n: int) -> tuple[str, str]:
    return F.claim_id(n), F.claim_id(n, facility=True)


@pytest.mark.parametrize("kind", KINDS)
def test_a_payment_of_the_clinicians_claim_never_answers_the_surgery_centers(tmp_path, kind, monkeypatch):
    """Blue Cross paid the clinician's 13121 and never answered the surgery center's claim for the same procedure. On June 10
    the center's claim is 98 days old: it has an item of its own, for its $1,400, under Can't check, because the center's
    remittances go to another payee and are not on file (cant_check_facility). Before, it was nowhere."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 700)
    run(s, lg)
    mine, theirs = _ids(700)
    got = chases(s)
    assert theirs in got, f"no list holds the surgery center's claim: {sorted(got)}"
    f = got[theirs]
    assert (f["signal"], f["work_state"], f["state_rule"], f["charge_cents"]) == ("NO_ANSWER", "cant_check", "cant_check_facility", 140000), (
        f["signal"], f["work_state"], f["state_rule"], f["charge_cents"])
    assert f["title"].startswith("ASC facility claim: "), f["title"]
    assert "paid by" not in (f["hint"] or "") and "another of its claims" not in (f["hint"] or ""), f["hint"]
    assert mine not in got, "the clinician's claim was paid"
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_old_report_that_passed_its_day_gives_the_centers_claim_its_item_too(tmp_path, kind, monkeypatch):
    """EMA's newest Production report ends on May 5, 36 days before June 10 and 17 after the answer to the center's claim was due: the
    item stands under Can't check as with a recent report, and the claim is not counted a second time."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 703, end=D(2026, 5, 5))
    run(s, lg)
    f = chases(s)[_ids(703)[1]]
    assert (f["work_state"], f["state_rule"], f["charge_cents"]) == ("cant_check", "cant_check_facility", 140000), f["state_basis"]
    assert not unseen(s).get("cents"), unseen(s)
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_while_the_report_is_old_the_centers_claim_is_counted_as_one_the_app_cannot_check(tmp_path, kind, monkeypatch):
    """The same two claims, and EMA's newest Production report ends on Apr 5, before the answer to the center's claim was due: the check
    lists nothing new. The center's claim is counted with its dollars among those the app cannot check yet; before, it was
    in no count at all."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 702, end=D(2026, 4, 5))
    run(s, lg)
    _mine, theirs = _ids(702)
    assert theirs not in chases(s)
    u = unseen(s)
    assert u.get("cents", 0) >= 140000, u
    listed = json.dumps(u)
    assert "production_stale" in listed, u
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("whose", ["the center's", "the clinician's", "the clinician's, its number unknown"])
def test_each_claims_page_names_the_other_one_by_its_owner(tmp_path, kind, monkeypatch, whose):
    """The two claims have the same patient, day and code, so each page shows the other one apart. The page of the center's claim called
    the clinician's claim "the surgery center's facility claim" too, and its payment the center's (29 Dec 2026)."""
    from remitwatch import story
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 708, doctor_paid=whose == "the center's", center="open" if whose == "the center's" else "ema")
    run(s, lg)
    mine, theirs = _ids(708)
    f = chases(s)[theirs if whose == "the center's" else mine]
    if whose.endswith("unknown"):
        s.conn.execute("UPDATE findings SET patient_control_number=NULL WHERE finding_id=?", (f["finding_id"],))
        s.conn.commit()
    got = story.explain(s.conn, f["finding_id"], ledger=lg if kind == "file" else None, today="2026-06-10")
    got = got.get("explain") or got
    (row,) = [r["text"] for r in got["story"]["rows"] if r["kind"] == "twin"]
    said = " ".join([row, got["story"]["twin"]["note"], got["verdict"]["sentence"]])
    if whose == "the center's":
        assert row.startswith("The clinician's own claim for the same patient, date and code (13121 on Mar 2, 2026): charged $900.00, insurance paid "
                              "$300.00") and "It is the clinician's claim, not this line" in row, row
        assert "The payment on this day belongs to the clinician's own claim ($300.00), not this line" in got["verdict"]["sentence"], got["verdict"]["sentence"]
        assert "facility's claim" not in said and "belongs to the surgery center" not in said, said
    else:
        assert row.startswith("The surgery center's facility claim for the same patient, date and code (13121 on Mar 2, 2026): charged "
                              "$1,400.00, insurance paid $700.00") and "clinician" not in said, said
    lg.close()
    s.close()


def test_a_second_claim_of_the_center_is_the_centers_too():
    """Each claim's number says whose it is: the clinician's name stands only on a claim of theirs beside one of the center's."""
    from remitwatch import story
    mine, theirs = _ids(708)
    other = dict(claim_id=theirs[:-3] + "018", svc="2026-03-02", cpt="13121", charges=140000, facility=None)
    of = lambda pcn: dict(item=dict(patient_control_number=pcn), ema=dict(lines=[]))          # noqa: E731
    assert story._twin_kind(of(theirs), other) == story._twin_kind(of(mine), other) == "facility"
    assert story._twin_kind(of(theirs), dict(other, claim_id=mine)) == "clinician"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", ["ema", "835"])
def test_the_centers_own_answer_still_answers_its_claim(tmp_path, kind, monkeypatch, how):
    """Guard: the center's own claim answered, by a payment EMA posted on it or by the center's own remittance: no item."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 704, center=how)
    run(s, lg)
    assert not set(_ids(704)) & set(chases(s)), sorted(chases(s))
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", ["ema", "835"])
def test_the_centers_payment_never_answers_the_clinicians_claim(tmp_path, kind, monkeypatch, how):
    """The other way round: Blue Cross answered the center's claim and never the clinician's. The clinician's claim is
    listed as never answered, with no word of a payment that was the center's."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 706, doctor_paid=False, center=how)
    run(s, lg)
    mine, theirs = _ids(706)
    got = chases(s)
    assert mine in got and theirs not in got, sorted(got)
    assert (got[mine]["signal"], got[mine]["charge_cents"], got[mine]["work_state"]) == ("NO_ANSWER", 90000, "work_now")
    assert "another of its claims" not in (got[mine]["hint"] or ""), got[mine]["hint"]
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_claims_nobody_answered_are_two_items(tmp_path, kind, monkeypatch):
    """Neither claim was answered: each is listed with its own charge. The one-service rule read them as one service billed
    twice, and the newer charge took the older one off the list."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 708, doctor_paid=False)
    run(s, lg)
    got = {k: r["charge_cents"] for k, r in chases(s).items() if k in _ids(708)}
    assert got == dict(zip(_ids(708), (90000, 140000))), got
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_center_billing_its_claim_again_is_one_service(tmp_path, kind, monkeypatch):
    """Guard: the center billed the procedure again on another of EMA's claims, and Blue Cross paid that one: the older
    claim is no item (the payment is the center's own)."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    again, who = F.link_no(719), _name(710)
    kw = {"cpt": CODE, "patient": who, "svc": SVC, "status": "Resolved/Paid"}
    more = [charge(again, amount=1400, posted=D(2026, 4, 20), **kw), pay(again, "PAPER-719", 700, posted=D(2026, 5, 11), **kw),
            adj(again, "CO-45", 700, posted=D(2026, 5, 11), contractual=True, **kw)]
    _both(s, lg, tmp_path, 710, more=more)
    p = F.ar_row(claim=F.claim_id(719, facility=True), link=again, status="Paid", current=0, aging=D(2026, 6, 1), svc=SVC, patient=who, cpt=CODE)
    load(s, lg, tmp_path, [], [p])
    assert s.conn.execute("SELECT MAX(facility) FROM ema_lines WHERE link = ?", (again,)).fetchone()[0] == 1
    run(s, lg)
    assert not set(_ids(710)) & set(chases(s)), sorted(chases(s))
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_match_by_patient_day_and_code_reads_one_side_at_a_time(tmp_path, kind, monkeypatch):
    """The match itself: the clinicians' remittances by default, the center's own when asked for them."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 712, center="835")
    ec._prepare(s.conn)
    last, first = _name(712).upper().split(", ")
    key = (s.conn.execute("SELECT rw_name_key(?, ?)", (last, first)).fetchone()[0], "2026-03-02", CODE)
    assert ec._name_day_codes_835(s.conn, {key}) == ec._name_day_codes_835(s.conn, {key}, center=True) == {key}
    s.conn.execute("DELETE FROM claims WHERE patient_control_number = ?", (F.claim_id(712),))
    assert ec._name_day_codes_835(s.conn, {key}) == set() and ec._name_day_codes_835(s.conn, {key}, center=True) == {key}
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_centers_answer_on_another_of_its_claims_answers_the_service(tmp_path, kind, monkeypatch):
    """The center's own remittance, on file, answers the procedure on another claim number of the center's that EMA's reports do not have:
    the service is answered, so the claim EMA holds is no item."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 714)
    last, first = _name(714).upper().split(", ")
    remit(s, trace=F.check_no(914), paid_on="2026-04-02", claims=[
        {"pcn": F.claim_id(915, facility=True), "last": last, "first": first, "member": "MEMBER000714",
         "lines": [("2026-03-02", CODE, 1400, 700, [("CO", "45", 700)])]}])
    run(s, lg)
    assert not set(_ids(714)) & set(chases(s)), sorted(chases(s))
    assert _ids(714)[1] not in {x["evidence"].get("claim_id") or x["patient_control_number"] for x in ec.unanswered_claims(s.conn, today="2026-06-10")}
    lg.close()
    s.close()


def _him(n: int) -> dict:
    last, first = _name(n).upper().split(", ")
    return {"last": last, "first": first, "member": f"MEMBER{n:06d}"}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paid", ["the clinician", "the center"])
def test_two_claims_the_claim_files_show_are_paid_apart(tmp_path, kind, monkeypatch, paid):
    """The claim files show both claims for the 13121, and Blue Cross paid one of them. The other is still to be answered, whichever it is."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    him, (doctor, center) = _him(716), _ids(716)
    him["member"] = member_of(answered := doctor if paid == "the clinician" else center)       # (the member number the claim files give, too)
    send(s, tmp_path, [clm837(p, [(CODE, usd, "20260302", "")], payer=BC, who=(him["last"], him["first"]))
                       for p, usd in ((doctor, "900.00"), (center, "1400.00"))], "20260304")
    s.conn.execute("UPDATE claims_837 SET subscriber_id = ?", (him["member"],))
    s.conn.commit()
    open_ = center if answered == doctor else doctor
    remit(s, trace=F.check_no(716), paid_on="2026-03-28", payer=BC[0], claims=[
        {"pcn": answered, "lines": [("2026-03-02", CODE, 900, 300, [("CO", "45", 600)])], **him}])
    _reach(s, "2026-06-05")
    run(s, lg)
    got = [r[0] for r in s.conn.execute("SELECT patient_control_number FROM findings WHERE signal = 'NO_ANSWER' AND COALESCE(stale, 0) = 0")]
    assert got == [open_], got
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("center, listed", [(False, False), (True, True)], ids=["the clinician's", "the center's"])
def test_a_line_left_out_of_a_claim_is_answered_by_another_claim_of_its_own_side(tmp_path, kind, monkeypatch, center, listed):
    """The clinician's claim has a 13121 and an 11402, and its remittance names the 11402 alone. An answer to the 13121 on another claim of the
    same patient settles it where that claim is a clinician's, and never where it is the surgery center's."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    him, mine = _him(718), F.claim_id(718)
    send(s, tmp_path, [clm837(mine, [(CODE, "900.00", "20260302", ""), ("11402", "600.00", "20260302", "")], payer=BC, who=(him["last"], him["first"]))],
         "20260304")
    remit(s, trace=F.check_no(718), paid_on="2026-03-28", payer=BC[0], claims=[
        {"pcn": mine, "lines": [("2026-03-02", "11402", 600, 300, [("CO", "45", 300)])], **him}])
    remit(s, trace=F.check_no(719), paid_on="2026-03-30", payer=BC[0], claims=[
        {"pcn": F.claim_id(719, facility=center), "lines": [("2026-03-02", CODE, 1400, 700, [("CO", "45", 700)])], **him}])
    _reach(s, "2026-06-05")
    run(s, lg)
    got = [tuple(r) for r in s.conn.execute("SELECT procedure_code FROM findings WHERE signal = 'NO_ANSWER' AND COALESCE(stale, 0) = 0")]
    assert got == ([(CODE,)] if listed else []), got
    lg.close()
    s.close()


def _second_code(n: int) -> list:
    """The center's claim n has an 11402 beside its 13121, $600, paid; the clinician's EMA claim has none."""
    kw = {"cpt": "11402", "patient": _name(n), "svc": SVC, "status": "Resolved/Paid"}
    return [charge(F.link_no(n + 1), amount=600, posted=D(2026, 3, 4), **kw), pay(F.link_no(n + 1), f"PAPER-{n}", 250, posted=D(2026, 4, 2), **kw),
            adj(F.link_no(n + 1), "CO-45", 350, posted=D(2026, 4, 2), contractual=True, **kw)]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("usd, numbered, listed", [("600.00", False, False), ("450.00", False, True), ("600.00", True, True)],
                         ids=["the center's charge", "another charge", "a number of the center's"])
def test_the_charge_says_whose_claim_it_is_where_a_number_does_not(tmp_path, kind, monkeypatch, usd, numbered, listed):
    """The claim files show a claim for the 11402 whose number lacks the center's F, and EMA has the 11402 on the center's claim alone, paid. Where
    its reports give that claim no number (it is known for the center's because one payer paid both claims for the 13121), the same charge says
    that it is this very claim: paid. Another charge, or a number of the center's, says it is another claim, still to be answered."""
    s, lg = _world(tmp_path, kind, monkeypatch)
    _both(s, lg, tmp_path, 720, center="ema", center_status="Resolved/Paid", numbered=numbered, more=_second_code(720))
    got = s.conn.execute("SELECT facility, claim_id IS NOT NULL FROM ema_lines WHERE cpt = '11402'").fetchall()
    assert [tuple(r) for r in got] == [(1, int(numbered))], [tuple(r) for r in got]
    him, sent = _him(720), F.claim_id(724)
    send(s, tmp_path, [clm837(sent, [("11402", usd, "20260302", "")], payer=BC, who=(him["last"], him["first"]))], "20260304")
    _reach(s, "2026-06-05")
    run(s, lg)
    got = [r[0] for r in s.conn.execute("SELECT patient_control_number FROM findings WHERE signal = 'NO_ANSWER' AND COALESCE(stale, 0) = 0")]
    assert (sent in got) is listed, got
    lg.close()
    s.close()
