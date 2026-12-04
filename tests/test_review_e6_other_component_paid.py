"""Review E-6: Results matches a payment to an item by bill, date of service and code only, never by the part of the code
it pays (26 professional, TC technical). A denied 88305-26 whose 88305-TC is paid on the corrected claim after the work is
counted as Recovered through RemitWatch, though nobody paid the reading (the fix wave made detection's closures
component-aware: money-7; Results' attribution was not).

Invented data only (tests/test_states.py builders); both store kinds."""
from __future__ import annotations

from tests import ema_fixtures as F
from tests.test_results import FLAG, _env, dash, fax, money_of, run, store  # noqa: F401
from tests.test_states import item, ln, remit


def test_the_technical_part_paid_after_the_work_is_not_money_back_on_a_denied_professional_part(store):
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "received": "2026-03-05",
                        "lines": [ln("88305", 150, 0, [("CO", "16", 150)], mods="26")]}])
    item(store, finding_id="P26", signal="DENIED_MISSING_INFO", line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk,
         patient_control_number=F.claim_id(1), procedure_code="88305", billed_code="88305", modifiers="26", carc="16",
         shortfall_cents=4000, expected_cents=4000, first_seen=f"{FLAG}T08:00:00+00:00", work_state="work_now")
    fax(store, "P26", "2026-04-05")                       # the appeal of the reading goes out through RemitWatch
    # the corrected claim bills the technical part only, and the payer pays it: nothing pays the reading
    remit(store, trace=F.check_no(2), paid_on="2026-04-20",
          claims=[{"pcn": F.claim_id(1, sub=2), "received": "2026-04-06",
                   "lines": [ln("88305", 120, 30, [("CO", "45", 90)], mods="TC")]}])
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"]) == (0, 0), money_of(store, "P26")


def _denied_part(s, n, mods):
    """88305 (with `mods`: '26' the reading, None the whole service) denied on claim n, flagged, and appealed by fax."""
    tk = remit(s, trace=F.check_no(n * 10), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(n), "received": "2026-03-05", "lines": [ln("88305", 150, 0, [("CO", "16", 150)], mods=mods)]}])
    fid = f"P{n}"
    item(s, finding_id=fid, signal="DENIED_MISSING_INFO", line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk,
         patient_control_number=F.claim_id(n), procedure_code="88305", billed_code="88305", modifiers=mods, carc="16",
         shortfall_cents=4000, expected_cents=4000, first_seen=f"{FLAG}T08:00:00+00:00", work_state="work_now")
    fax(s, fid, "2026-04-05")
    return fid


def _corrected(s, n, paid, mods):
    remit(s, trace=F.check_no(n * 10 + 2), paid_on="2026-04-20",
          claims=[{"pcn": F.claim_id(n, sub=2), "received": "2026-04-06", "lines": [ln("88305", 150, paid, [("CO", "45", 150 - paid)], mods=mods)]}])


def test_control_a_payment_toward_the_denied_part_is_still_money_back(store):
    """Controls, by detection's rule (detect.pays_part, review money-7): the reading paid on the corrected claim, or the
    whole service paid there, pays toward a denied reading; a part paid there pays toward a denied whole service."""
    reading = _denied_part(store, 1, "26")
    _corrected(store, 1, 30, "26")
    whole_for_reading = _denied_part(store, 2, "26")
    _corrected(store, 2, 90, None)
    part_for_whole = _denied_part(store, 3, None)
    _corrected(store, 3, 30, "26")
    run(store)
    got = {f: (money_of(store, f) or {}).get("a") for f in (reading, whole_for_reading, part_for_whole)}
    assert got == {reading: 3000, whole_for_reading: 9000, part_for_whole: 3000}, got
