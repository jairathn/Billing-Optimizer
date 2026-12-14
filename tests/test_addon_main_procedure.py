"""
An add-on denied because its main procedure was not paid (CO-B15 or CO-107, DENIED_MISSING_PRIMARY) is worked with its
own main procedure, on its own claim (the judge read of 11 Dec 2026). The step used to take any paid line of the visit as
the main procedure: "its main procedure was paid on the same claim (<another code> was paid ...), so B15 does not apply",
naming another procedure on the claim or a pathology line on another bill, while the add-on's own main procedure was
denied on the claim. A request for the add-on alone is denied again while its main procedure stays denied.

Now the step reads only the add-on's own main procedures (CPT's list for it: 11105 goes with 11104 or 11106, 17003 with
17000; codes.ADD_ON_PRIMARIES), on the add-on's bill and date, from the same payer:
- paid (a payment still standing): ask the payer to reprocess the add-on now, naming that payment;
- denied: work the main procedure's denial first, together with the add-on, as one request; when the main procedure's
  denial is off the list or already being worked, check first (let both go if that denial stands);
- paid and taken back, not on the claim, an add-on with no main procedure on record, or a code that is no add-on: check
  first, never a guess.

Every claim, patient, payer, code combination and amount here is invented (the builders of tests/test_states.py). Each
test runs on the server's file store and on the compact in-memory store the serverless site builds.
"""
from __future__ import annotations

from remitwatch import codes, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import item, line_key, ln, remit

TODAY = "2026-05-03"
PAID_ON = "2026-03-28"


def _claim(s, lines: list[dict], *, n: int = 1, sub: int = 1, trace: str | None = None, paid_on: str = PAID_ON) -> str:
    return remit(s, trace=trace or F.check_no(n * 10 + sub), paid_on=paid_on,
                 claims=[{"pcn": F.claim_id(n, sub=sub), "received": "2026-03-10", "pccn": f"PCN-{n}-{sub}", "lines": lines}])


def _addon_item(s, tk: str, j: int, *, code: str = "11105", units: int = 2, carc: str = "B15", cents: int = 7700, **kw) -> dict:
    """The add-on's item, as detection saves it, on line j of the claim `tk`."""
    return item(s, finding_id="F1", signal="DENIED_MISSING_PRIMARY", category="denial", actionable="review", carc=carc,
                title=f"{code} denied: qualifying/primary service missing or denied ({carc})", procedure_code=code, billed_code=code,
                modifiers="59", charge_cents=units * 6100, expected_cents=cents, shortfall_cents=cents, paid_cents=0,
                line_key=line_key(s, tk, 0, j), claim_key=f"{tk}-0", transaction_key=tk, payment_date=PAID_ON,
                appeal_deadline="2026-09-24", **kw)


def _main_item(s, tk: str, j: int, code: str, carc: str = "97", **kw) -> dict:
    """The main procedure's own denial, as detection saves it, on line j of the claim `tk`."""
    return item(s, finding_id="F2", signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal", carc=carc,
                procedure_code=code, billed_code=code, modifiers="59", charge_cents=13000, expected_cents=10400, shortfall_cents=10400,
                line_key=line_key(s, tk, 0, j), claim_key=f"{tk}-0", transaction_key=tk, payment_date=PAID_ON,
                appeal_deadline="2026-09-24", **kw)


def _step(s) -> dict:
    return story.next_step(s.conn, "F1", today=TODAY)


def _words(nxt: dict) -> str:
    return " ".join([nxt["action"]] + list(nxt["steps"]))


# ------------------------------------------------------------------------------------------------ the judge's shapes
def test_an_add_on_whose_main_procedure_was_denied_is_worked_with_that_denial_not_beside_another_paid_procedure(store):
    """A shave removal (11306) paid, the punch biopsy (11104) denied as bundled (CO-97), and its add-on (11105 x2) denied
    CO-B15, all on one claim. 11306 is not 11105's main procedure: the step names 11104's denial, works the two as one
    request, and never says B15 does not apply."""
    tk = _claim(store, [ln("11306", 170, 92.40, [("CO", "45", 77.60)], lcn="1"),
                        ln("11104", 130, 0, [("CO", "97", 130)], mods="59", lcn="2"),
                        ln("11105", 122, 0, [("CO", "B15", 122)], units=2, mods="59", lcn="3")])
    _addon_item(store, tk, 2)
    _main_item(store, tk, 1, "11104", work_state="work_now")
    nxt = _step(store)
    words = _words(nxt)
    assert nxt["action"].startswith("Work 11104's denial first, together with this add-on: Anthem / BCBS denied 11104, this add-on's "
                                    "main procedure, on the same claim (CO-97), and so denied 11105 (CO-B15)"), nxt["action"]
    assert "11306" not in words and "does not apply" not in words, words
    assert "If 11104's denial stands, so does this one" in words, words
    assert nxt["route"] == "decide" and "build_packet" not in nxt["buttons"], (nxt["route"], nxt["buttons"])
    # the amount shown is the add-on's own money, the same in the list and the drawer
    assert nxt["expected_cents"] == 7700


def test_a_main_procedure_denied_with_no_item_on_the_list_is_checked_first(store):
    """Destruction of premalignant lesions: the first lesion (17000) denied CO-97 with no item of its own on the list, the
    further lesions (17003 x4) denied CO-B15, and a shave removal (11307) paid. Check first, and let both go if that denial
    stands; the shave is never called the main procedure."""
    tk = _claim(store, [ln("11307", 180, 97.10, [("CO", "45", 82.90)], lcn="1"),
                        ln("17000", 110, 0, [("CO", "97", 110)], lcn="2"),
                        ln("17003", 60, 0, [("CO", "B15", 60)], units=4, lcn="3")])
    _addon_item(store, tk, 2, code="17003", units=4, cents=3600)
    nxt = _step(store)
    words = _words(nxt)
    assert "11307" not in words and "does not apply" not in words, words
    assert nxt["action"].startswith("Check first: Anthem / BCBS denied 17000, this add-on's main procedure, on the same claim (CO-97), "
                                    "and so denied 17003 (CO-B15), and 17000 is not on the Work now list"), nxt["action"]
    assert "If that denial stands, let 17003 go with the same reason" in nxt["action"], nxt["action"]


def test_an_add_on_whose_main_procedures_denial_is_already_worked_asks_whether_the_request_named_it(store):
    """The main procedure's own item waits for the payer's answer to work already sent: the add-on's step asks whether that
    request named the add-on too, never a second request from scratch."""
    tk = _claim(store, [ln("11104", 130, 0, [("CO", "97", 130)], mods="59", lcn="1"),
                        ln("11105", 61, 0, [("CO", "B15", 61)], mods="59", lcn="2")])
    _addon_item(store, tk, 1, units=1, cents=3900)
    _main_item(store, tk, 0, "11104", work_state="waiting", status="appealed")
    nxt = _step(store)
    assert "11104's denial is already being worked" in nxt["action"], nxt["action"]
    assert "check that the request asked for 11105 too" in nxt["action"], nxt["action"]


def test_a_pathology_line_paid_on_another_bill_is_not_the_main_procedure(store):
    """A Mohs case: the further stage (17312) denied CO-B15 and the first stage (17311) denied CO-16 on the add-on's claim,
    and the patient's immunostain (88342) paid on another bill that day. The other bill's paid line is never the main
    procedure."""
    tk = _claim(store, [ln("17311", 690, 0, [("CO", "16", 690)], lcn="1"),
                        ln("17312", 380, 0, [("CO", "B15", 380)], lcn="2")])
    _claim(store, [ln("88342", 160, 101.30, [("CO", "45", 58.70)], lcn="1")], n=2)
    _addon_item(store, tk, 1, code="17312", units=1, cents=24500)
    words = _words(_step(store))
    assert "88342" not in words and "does not apply" not in words, words
    assert "17311" in words, words


# ------------------------------------------------------------------------------------- the rule's real cases stay
def test_an_add_on_whose_own_main_procedure_was_paid_on_the_claim_is_still_sent_for_reprocessing(store):
    """The add-on's own main procedure (11104) paid on the same claim while 11105 was denied CO-B15: the B15 is the payer's
    mistake, and the step still asks the payer to reprocess the add-on now, naming that payment."""
    tk = _claim(store, [ln("11104", 130, 71.60, [("CO", "45", 58.40)], mods="59", lcn="1"),
                        ln("11105", 122, 0, [("CO", "B15", 122)], units=2, mods="59", lcn="2")])
    _addon_item(store, tk, 1)
    nxt = _step(store)
    assert nxt["action"].startswith("Ask Anthem / BCBS to reprocess the add-on 11105 now: its main procedure 11104 was paid on the "
                                    "same claim ($71.60 on Mar 28, 2026)"), nxt["action"]
    assert nxt["expected_cents"] == 7700


def test_a_main_procedure_paid_later_on_the_bill_sends_the_add_on_for_reprocessing(store):
    """17000 was denied on the first answer and paid when the bill went again (a later answer of the same bill): the add-on
    is asked for again now, with that payment named."""
    tk = _claim(store, [ln("17000", 110, 0, [("CO", "16", 110)], lcn="1"),
                        ln("17003", 60, 0, [("CO", "B15", 60)], units=4, lcn="2")])
    _claim(store, [ln("17000", 110, 58.20, [("CO", "45", 51.80)], lcn="1")], sub=2, paid_on="2026-04-20")
    _addon_item(store, tk, 1, code="17003", units=4, cents=3600)
    nxt = _step(store)
    assert nxt["action"].startswith("Ask Anthem / BCBS to reprocess the add-on 17003 now: its main procedure 17000 was paid on "
                                    "another claim of this bill ($58.20 on Apr 20, 2026)"), nxt["action"]


def test_a_main_procedure_paid_then_taken_back_is_no_payment(store):
    """The payer paid 11104, then reversed that payment: nothing of the main procedure stands, so the add-on is not sent
    for reprocessing on it."""
    tk = _claim(store, [ln("11104", 130, 71.60, [("CO", "45", 58.40)], mods="59", lcn="1"),
                        ln("11105", 61, 0, [("CO", "B15", 61)], mods="59", lcn="2")])
    remit(store, trace=F.check_no(99), paid_on="2026-04-15",
          claims=[{"pcn": F.claim_id(1), "status": "22", "received": "2026-03-10", "pccn": "PCN-1-1",
                   "lines": [ln("11104", -130, -71.60, [("CO", "45", -58.40)], mods="59", lcn="1")]}])
    _addon_item(store, tk, 1, units=1, cents=3900)
    nxt = _step(store)
    words = _words(nxt)
    assert "does not apply" not in words and "was paid on" not in words, words
    assert nxt["action"].startswith("Check first: Anthem / BCBS paid 11104, this add-on's main procedure, on the same claim on Mar 28, "
                                    "2026, then took that payment back"), nxt["action"]


def test_an_add_on_with_no_main_procedure_on_the_claim_is_checked_first(store):
    """11105 billed beside a visit only: none of its main procedures (11104, 11106) is on the claim. Check first: a corrected
    claim with the main procedure if it was done, else let it go. The paid visit is never called its main procedure."""
    tk = _claim(store, [ln("99214", 210, 118.00, [("CO", "45", 92)], mods="25", lcn="1"),
                        ln("11105", 61, 0, [("CO", "B15", 61)], mods="59", lcn="2")])
    _addon_item(store, tk, 1, units=1, cents=3900)
    nxt = _step(store)
    assert nxt["action"].startswith("Check first: 11105 is an add-on to 11104 or 11106, and none of them is on this claim"), nxt["action"]
    assert "99214" not in _words(nxt) and "does not apply" not in _words(nxt)


def test_a_code_with_no_main_procedure_on_record_is_checked_first_never_guessed(store):
    """A procedure that is no add-on (14060) denied CO-B15 beside a paid Mohs first stage (17313): the rules do not know
    which service it depends on, so the step says what to check, and never names the paid line as its main procedure."""
    tk = _claim(store, [ln("17313", 640, 402.00, [("CO", "45", 238)], lcn="1"),
                        ln("14060", 980, 0, [("CO", "B15", 980)], lcn="2")])
    _addon_item(store, tk, 1, code="14060", units=1, cents=6100)
    nxt = _step(store)
    assert nxt["action"].startswith("Check first: Anthem / BCBS denied 14060 because it found no qualifying service paid with it"), nxt["action"]
    assert "17313 was paid" not in _words(nxt) and "does not apply" not in _words(nxt)


def test_every_add_on_with_main_procedures_on_record_is_an_add_on_code():
    """The table of main procedures covers add-on codes only (CMS's global indicator ZZZ, codes.ADD_ON_CODES), and each
    lists at least one code; the biopsies' add-ons go with a first lesion's biopsy of the same or a more complex kind."""
    assert set(codes.ADD_ON_PRIMARIES) <= codes.ADD_ON_CODES
    assert all(codes.ADD_ON_PRIMARIES[c] for c in codes.ADD_ON_PRIMARIES)
    assert codes.ADD_ON_PRIMARIES["11105"] == frozenset({"11104", "11106"}) and codes.ADD_ON_PRIMARIES["11107"] == frozenset({"11106"})
    assert codes.ADD_ON_PRIMARIES["17003"] == frozenset({"17000"}) and codes.ADD_ON_PRIMARIES["17312"] == frozenset({"17311"})


def test_the_dashboards_copy_gives_the_same_step(tmp_path):
    """The serverless dashboard's copy (cloud.build_serving: every remittance of an item's bill, no ledger) reads the same
    main procedure and gives the same step as the server's store."""
    from tests.test_states import new_store
    from tests.test_story import dashboard_copy
    s = new_store(str(tmp_path / "store.sqlite"))
    tk = _claim(s, [ln("11306", 170, 92.40, [("CO", "45", 77.60)], lcn="1"),
                    ln("11104", 130, 0, [("CO", "97", 130)], mods="59", lcn="2"),
                    ln("11105", 122, 0, [("CO", "B15", 122)], units=2, mods="59", lcn="3")])
    _addon_item(s, tk, 2)
    _main_item(s, tk, 1, "11104", work_state="work_now")
    server = _step(s)
    copy = dashboard_copy(s, tmp_path)
    there = story.next_step(copy.conn, "F1", today=TODAY)
    assert server["action"].startswith("Work 11104's denial first, together with this add-on"), server["action"]
    assert (there["action"], there["expected_cents"]) == (server["action"], server["expected_cents"]), there["action"]
    copy.close()
    s.close()


def test_a_main_procedure_answered_with_nothing_paid_and_no_denial_reason_is_on_the_claim(store):
    """The punch biopsy (11104) on the claim answered $0 with only the contract's write-down of its whole charge (CO-45), no
    denial reason, and its add-on (11105) denied CO-B15. The main procedure is on the claim: the step never says none of
    them is, nor asks for a corrected claim adding it (a second 11104 line); it says to ask why the payer paid nothing for
    it, and to let the add-on go too if that $0 stands."""
    tk = _claim(store, [ln("11104", 130, 0, [("CO", "45", 130)], mods="59", lcn="1"),
                        ln("11105", 61, 0, [("CO", "B15", 61)], mods="59", lcn="2")])
    _addon_item(store, tk, 1, units=1, cents=3900)
    nxt = _step(store)
    words = _words(nxt)
    assert "none of them is on this claim" not in words and "send a corrected claim with it" not in words, words
    assert nxt["action"].startswith("Check first: Anthem / BCBS answered 11104, this add-on's main procedure, on the same claim with "
                                    "nothing paid and no denial reason (CO-45 for the whole charge)"), nxt["action"]
    assert "Do not send a corrected claim adding 11104: it is on the claim" in nxt["action"], nxt["action"]
    assert "if its $0 stands, let 11105 go too" in nxt["action"], nxt["action"]
    assert nxt["expected_cents"] == 3900
