"""
The surgery center's payment never hides the surgeon's own unanswered claim (the past-date reruns of 1 Jan 2027: a repair done at the center is
billed twice, by the surgeon and by the center, for the same patient, day and code. EMA gives most of the center's claims no number. The
insurer had paid the center and not answered the surgeon; the app read the center's payment as the surgeon's answer and listed nothing. The
insurer paid seven such claims, $4,568, two months later).

- the center bills each code at its own price: a price several of its known claims carry and no clinician's claim ever did marks a claim
  without a number as the center's;
- one known claim, or a price a clinician's claim carried too, marks nothing; nor is a claim marked that has a clinician's number, a remittance
  that came here, or a line at a price only clinicians use;
- marked or not, a payment on a line of another price answers nothing while EMA holds the claim's own charge unpaid on a line of its own.

Every patient, member number, claim, payer and amount is invented.
"""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_checks as ec, ema_ledger as el, ema_reports as er  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_837_sends import KINDS, _store, clm837, send  # noqa: E402
from tests.test_ema_ledger import S as VISIT, Log, _env, add_claim_link, add_remit, apply, ledger, prod_file, rows, store  # noqa: E402,F401
from tests.test_ema_wiring import charge, denial_world, pay  # noqa: E402

D = dt.date
BC = ("BLUE CROSS TEST", "BCT01")


def _known_center(store, ids: tuple, amount: float, cpt: str = "14041", units: float = 1) -> list[dict]:
    """Claims of the center that carry its number (the F shape of EMA's A/R)."""
    for i in ids:
        add_claim_link(store, F.claim_id(i, facility=True), F.link_no(i))
    return [charge(F.link_no(i), cpt=cpt, amount=amount, patient=i % 4, units=units) for i in ids]


def _marks(store) -> dict[int, int]:
    return {r[0]: r[1] for r in rows(store.conn, "SELECT link, MAX(facility) FROM ema_lines GROUP BY link")}


def test_a_claim_at_the_centers_own_price_is_the_centers(store, ledger, tmp_path):  # noqa: F811
    world = (_known_center(store, (1, 2), 950)
             + [charge(F.link_no(5), cpt="14041", amount=950, patient=2), pay(F.link_no(5), "CENTER5", 700, cpt="14041", patient=2),
                charge(F.link_no(6), cpt="14041", amount=700, patient=2),              # the surgeon's own claim of the same day
                charge(F.link_no(7), cpt="14041", amount=1900, patient=3, units=2)])   # two units at the center's price
    apply(store, ledger, prod_file(tmp_path, world))
    el.refresh(store, ledger, log=Log())
    got = _marks(store)
    assert got == {F.link_no(1): 1, F.link_no(2): 1, F.link_no(5): 1, F.link_no(6): 0, F.link_no(7): 1}, got
    assert el.mark_facility(store.conn) == 4                                          # the same on the store as it stands


def test_a_store_the_last_release_mapped_gets_the_marks_with_no_new_report(store, ledger, tmp_path):  # noqa: F811
    """The marks are made when the summaries are. A site that updates itself has its summaries already, made by the release before, and may
    wait days for the next report: the first refresh of the new release makes the marks, once."""
    world = _known_center(store, (1, 2), 950) + [charge(F.link_no(5), cpt="14041", amount=950, patient=2), pay(F.link_no(5), "CENTER5", 700, cpt="14041", patient=2)]
    apply(store, ledger, prod_file(tmp_path, world))
    el.refresh(store, ledger, log=Log())
    assert _marks(store)[F.link_no(5)] == 1
    for table in ("ema_lines", "ema_link_map"):                                     # as rule 3 left them
        store.conn.execute(f"UPDATE {table} SET facility = 0 WHERE link = ?", (F.link_no(5),))
    store.conn.execute("UPDATE meta SET value = '3' WHERE key = ?", (el.META_MAP_RULE,))
    store.conn.commit()
    got = el.refresh(store, ledger, log=Log())
    assert got["part_a"] is None and got["part_b"] is not None and _marks(store)[F.link_no(5)] == 1, (got, _marks(store))
    assert el.refresh(store, ledger, log=Log())["part_b"] is None                     # once


@pytest.mark.parametrize("why", ["one_known_claim", "a_clinician_sent_it", "a_payer_answered_a_clinicians", "a_clinicians_number",
                                 "a_line_at_a_clinicians_price", "its_own_remittance"])
def test_what_marks_no_claim_as_the_centers(store, ledger, tmp_path, why):  # noqa: F811
    known = (1,) if why == "one_known_claim" else (1, 2)
    world = _known_center(store, known, 950) + [charge(F.link_no(5), cpt="14041", amount=950, patient=2),
                                                pay(F.link_no(5), "OTHER5", 700, cpt="14041", patient=2)]
    if why == "a_clinician_sent_it":
        send(store, tmp_path, [clm837(F.claim_id(40), [("14041", "950.00", "20260302")], payer=BC)], "20260304")
    if why == "a_payer_answered_a_clinicians":
        add_remit(store, trace="ZZ40", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(40), "last": "NOBODY", "first": "ELSE", "lines": [(VISIT, "14041", 950, 700)]}])
    if why == "a_clinicians_number":
        add_claim_link(store, F.claim_id(5), F.link_no(5))
    if why == "a_line_at_a_clinicians_price":
        world.append(charge(F.link_no(5), cpt="99213", amount=150, patient=2))
        add_remit(store, trace="ZZ41", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(41), "last": "NOBODY", "first": "ELSE", "lines": [(VISIT, "99213", 150, 80)]}])
    if why == "its_own_remittance":
        world[-1] = pay(F.link_no(5), "ZZ42", 700, cpt="14041", patient=2)
        add_remit(store, trace="ZZ42", paid_on="2026-03-28", claims=[{"pcn": F.claim_id(5), "last": "EXAMPLE", "first": "CHARLIE", "lines": [(VISIT, "14041", 950, 700)]}])
    apply(store, ledger, prod_file(tmp_path, world))
    el.refresh(store, ledger, log=Log())
    assert _marks(store)[F.link_no(5)] == 0, _marks(store)


@pytest.mark.parametrize("marked", [True, False])
@pytest.mark.parametrize("kind", KINDS)
def test_the_surgeons_unanswered_claim_is_listed_beside_the_centers_payment(tmp_path, kind, marked, monkeypatch):
    """Both claims of March 2 are in EMA with no number: the center's $950 paid on April 10 (no remittance of its comes here), the surgeon's
    $700 unpaid. The surgeon's went out on March 4, and two months later nothing has come back: it is asked after."""
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    ec._LAST_POST.clear()
    s = _store(tmp_path, kind)
    er.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", ("ab" * 32,))
    s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    known = [r for i in (11, 12) for r in (charge(F.link_no(i), cpt="14041", amount=950, patient=3, svc=D(2026, 1, i)),
                                           pay(F.link_no(i), f"CENTER{i}", 700, cpt="14041", patient=3, svc=D(2026, 1, i), posted=D(2026, 2, 10)))]
    world = known + [charge(F.link_no(71), cpt="14041", amount=950, patient=2, posted=D(2026, 3, 3)),
                     pay(F.link_no(71), "CENTER71", 700, cpt="14041", patient=2, posted=D(2026, 4, 10)),
                     charge(F.link_no(61), cpt="14041", amount=700, patient=2, posted=D(2026, 3, 3)),
                     # a second patient's visit made again under another number at the same price, and paid there: answered
                     charge(F.link_no(72), cpt="11102", amount=120, patient=1, posted=D(2026, 3, 3)),
                     pay(F.link_no(72), "PAPER72", 90, cpt="11102", patient=1, posted=D(2026, 4, 10))]
    if marked:
        for i in (11, 12):
            add_claim_link(s, F.claim_id(i, facility=True), F.link_no(i))
    denial_world(s, lg, tmp_path, world, ar_rows=[])
    send(s, tmp_path, [clm837(F.claim_id(61), [("14041", "700.00", "20260302")], payer=BC, who=F.x12_name(2)),
                       clm837(F.claim_id(62), [("11102", "120.00", "20260302")], payer=BC, who=F.x12_name(1))], "20260304")
    add_remit(s, trace="ZZLATE", paid_on="2026-05-01", claims=[{"pcn": F.claim_id(90), "last": "NOBODY", "first": "ELSE", "lines": [(VISIT, "99213", 150, 80)]}])
    det = Detector(s, run_id="r1", today="2026-05-20")
    det.run()
    assert det.ema_errors == [], det.ema_errors
    lg.close()
    assert dict(s.conn.execute("SELECT link, MAX(facility) FROM ema_lines GROUP BY link"))[F.link_no(71)] == int(marked)
    got = [r["patient_control_number"] for r in s.query("SELECT patient_control_number FROM findings WHERE signal = 'NO_ANSWER' AND COALESCE(stale, 0) = 0")]
    unseen = s.conn.execute("SELECT value FROM meta WHERE key = 'ema:unanswered_unseen'").fetchone()
    assert got == [F.claim_id(61)], (got, unseen and unseen[0], dict(det.ema_counts))
    s.close()
