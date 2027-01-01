"""A pathology service billed whole, cancelled and billed again in its two parts, the reading (26) and the lab's work (TC), 1 Jan 2027.

The insurer paid the whole service, took the payment back once the practice had billed the parts on two new claims, and answered those on paper:
only ModMed shows that it priced the reading and refused the lab's part. RemitWatch still asked for the whole service at its whole price and said
nothing of the refused part: it read the whole service's old answer as the answer to the part's own claim, and knew the reading as answered only
from a remittance. Now an answer to the whole service answers a claim for one part only while it holds money, or where the whole service was sent
after that part; and a part ModMed shows paid or priced is followed.

Every name, claim, amount and date is invented. Both store kinds: the server's file and the compact in-memory image."""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_ledger as el, ema_reports as er, story  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import ema_fixtures as F, test_ema_wiring as W  # noqa: E402
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_a_refusal_posted_under_another_plans_name import born  # noqa: E402
from tests.test_payer_windows_review import ema_env  # noqa: E402,F401

KINDS = [pytest.param(False, id="store_file"), pytest.param(True, id="compact_image")]
VISIT, CODE = dt.date(2026, 3, 2), "88305"
WHOLE, READING, LAB = F.claim_id(41), F.claim_id(42), F.claim_id(43)
LINK = {WHOLE: F.link_no(41), READING: F.link_no(42), LAB: F.link_no(43)}
CHARGE = {WHOLE: 190.00, READING: 59.00, LAB: 54.00}
PLAN, PLAN835 = F.PAYERS["bcbs"], "BLUE CROSS TEST"
WHO = 1


def on(n: int) -> dt.date:
    return VISIT + dt.timedelta(days=n)


def bht(n: int) -> str:
    return f"{on(n):%Y%m%d}"


def claim(cid: str, part: str = "", freq: str = "1") -> str:
    return born(clm837(cid, [(CODE, CHARGE[cid], f"{VISIT:%Y%m%d}", part)], payer=(PLAN835, "00227"), who=F.x12_name(WHO), member="M-TEST-41", freq=freq), WHO)


def answer(st, n: int, cid: str, paid: float, adj: list, *, allowed: float = 0, status: str = "1", part: str = "", sign: int = 1, trace: int = 0) -> None:
    """One insurer's answer on a remittance."""
    last, first = F.x12_name(WHO)
    W.remit(st, trace=F.check_no(trace or n), paid_on=on(n), payer=PLAN835, status=status, claims=[{
        "pcn": cid, "last": last, "first": first, "patient_id": "M-TEST-41",
        "lines": [(VISIT, CODE, sign * CHARGE[cid], paid, adj, {"allowed_cents": round(allowed * 100), **({"modifiers": json.dumps([part])} if part else {})})]}])


def the_whole(st, *, back: bool = True, paid: float = 48.00) -> None:
    """The whole service paid (the patient's copay of $50.00 beside it), taken back later and its copy refused as a duplicate."""
    answer(st, 14, WHOLE, paid, [("CO", "45", 92.00), ("PR", "3", 50.00)], allowed=98.00)
    if back:
        answer(st, 63, WHOLE, -paid, [("CO", "45", -92.00), ("PR", "3", -50.00)], allowed=-98.00, status="22", sign=-1)
        answer(st, 63, WHOLE, 0, [("OA", "18", 190.00)], status="4", trace=64)


def charge(cid: str, entered: int, status: str) -> dict:
    return W.charge(LINK[cid], cpt=CODE, amount=CHARGE[cid], patient=WHO, svc=VISIT, posted=on(entered), payer=PLAN, primary=PLAN, secondary="None", status=status)


def post(cid: str, n: int, check: int, cents: float, status: str, **more) -> dict:
    return W.pay(LINK[cid], F.check_no(check), cents, cpt=CODE, posted=on(n), payer=PLAN, primary=PLAN, secondary="None", patient=WHO, svc=VISIT, status=status, **more)


def off(cid: str, n: int, reason: str, amount: float, status: str, contractual: bool = True) -> dict:
    return W.adj(LINK[cid], reason, amount, cpt=CODE, posted=on(n), contractual=contractual, payer=PLAN, primary=PLAN, secondary="None", patient=WHO, svc=VISIT,
                 status=status)


def in_modmed(*, back: bool = True, reading: str = "priced", lab: str = "denied") -> list[dict]:
    rows = [charge(WHOLE, 4, "Resolved/Paid"), post(WHOLE, 15, 14, 48.00, "Resolved/Paid", allowed=98.00), off(WHOLE, 15, "CO-45", 92.00, "Resolved/Paid")]
    if back:
        rows += [post(WHOLE, 65, 63, -48.00, "Resolved/Paid", allowed=0), off(WHOLE, 65, "CO-45", 98.00, "Resolved/Paid")]
    rows += [charge(READING, 33, "Resolved/Paid" if reading != "silent" else "Payment Pending"), charge(LAB, 33, {"denied": "Denied", "silent": "Payment Pending"}[lab])]
    if reading == "priced":
        rows += [post(READING, 56, 156, 0, "Resolved/Paid", allowed=42.00), off(READING, 56, "CO-45", 17.00, "Resolved/Paid")]
    elif reading == "paid":
        rows += [post(READING, 56, 156, 42.00, "Resolved/Paid", allowed=42.00), off(READING, 56, "CO-45", 17.00, "Resolved/Paid")]
    if lab == "denied":
        rows += [post(LAB, 55, 155, 0, "Denied")]
    # (a visit of another patient entered late: the reports hold every posting of the month's services)
    return [*rows, W.charge(F.link_no(98), cpt="99212", patient=3, svc=on(150), posted=on(151), payer=PLAN, status="Payment Pending")]


@pytest.fixture(params=KINDS)
def books(request, tmp_path, ema_env):       # noqa: F811
    """Builds a practice's books and runs the analysis: books(remittances, claims, ModMed's rows) -> {claim: [its items]}."""
    st = Store(":memory:", compact=True) if request.param else Store(str(tmp_path / "store.sqlite"))
    er.ensure_schema(st.conn)
    st.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (W.SALT_HEX,))
    st.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))

    def go(remits=the_whole, sends=None, rows=None, today: int = 154) -> dict[str, list[dict]]:
        for n, claims in sorted((sends or {4: [claim(WHOLE)], 34: [claim(READING, "26"), claim(LAB, "TC")]}).items()):
            send(st, tmp_path, claims, bht(n))
        remits(st)
        # (a remittance and a claim of other patients: the files run to the day before)
        last, first = F.x12_name(3)
        W.remit(st, trace=F.check_no(990), paid_on=on(today - 2), payer=PLAN835, claims=[{"pcn": F.claim_id(90), "last": last, "first": first, "lines": [
            (on(today - 20), "99212", 100.0, 60.0, [("CO", "45", 40.0)], {"allowed_cents": 6000})]}])
        send(st, tmp_path, [born(clm837(F.claim_id(91), [("99212", 100.0, f"{on(today - 3):%Y%m%d}")], payer=(PLAN835, "00227"), who=F.x12_name(3)), 3)], bht(today - 2))
        W.load(st, lg, tmp_path, rows if rows is not None else in_modmed())
        return analyse(today)

    def analyse(today: int = 154) -> dict[str, list[dict]]:
        det = Detector(st, run_id="parts", today=on(today).isoformat())
        det.run()
        assert det.ema_errors == [], det.ema_errors
        got: dict[str, list[dict]] = {WHOLE: [], READING: [], LAB: []}
        for r in st.query("SELECT * FROM findings WHERE COALESCE(stale, 0) = 0"):
            f = dict(r)
            cid = next((c for c in got if (f["patient_control_number"] or "")[:9] == c[:9] or f["ema_link"] == LINK[c]), None)
            if cid:
                got[cid].append(f)
        return got
    go.again, go.store = analyse, st
    yield go
    lg.close()
    st.close()


def states(got: dict) -> dict:
    return {k: [(f["signal"], f["work_state"], f["state_rule"]) for f in v] for k, v in got.items()}


CLOSED = ("done", "billed_in_parts")
ASKED = [("NO_ANSWER", "work_now", "open")]


@pytest.mark.parametrize("reading", ["priced", "paid"])
def test_the_refused_part_gets_its_own_row_and_the_whole_service_asks_for_nothing(books, reading):
    got = books(rows=in_modmed(reading=reading))
    assert states(got)[LAB] == ASKED and not got[READING], states(got)
    assert got[WHOLE] and {(f["work_state"], f["state_rule"]) for f in got[WHOLE]} == {CLOSED}, states(got)
    assert got[LAB][0]["charge_cents"] == 5400, "the lab's part alone, never the whole service's price"
    whole = next(f for f in got[WHOLE] if f["signal"] != "TAKEBACK")
    assert "Each part is followed on its own claim" in whole["state_basis"]


def test_while_the_whole_services_payment_stands_its_parts_ask_for_nothing(books):
    got = books(remits=lambda st: the_whole(st, back=False), rows=in_modmed(back=False))
    assert not got[LAB] and not got[READING] and not got[WHOLE], states(got)


def test_two_parts_nobody_answered(books):
    got = books(rows=in_modmed(reading="silent", lab="silent"))
    assert states(got)[LAB] == ASKED and states(got)[READING] == ASKED, states(got)
    assert {(f["work_state"], f["state_rule"]) for f in got[WHOLE]} == {CLOSED}, states(got)


def refused_whole(n: int = 14, reason: str = "4"):
    """The whole service refused, never paid."""
    return lambda st: answer(st, n, WHOLE, 0, [("CO", reason, 190.00)], status="4")


def whole_refused_in_modmed(**kw) -> list[dict]:
    """ModMed's side of it: the whole service's refusal written off, the two parts as they were answered."""
    return [charge(WHOLE, 4, "Denied"), post(WHOLE, 15, 14, 0, "Denied"), off(WHOLE, 15, "CO-4", 190.00, "Denied", contractual=False),
            *in_modmed(back=False, **kw)[3:]]


def test_a_whole_service_refused_and_then_billed_in_its_parts(books):
    """Never paid at all: the refusal of the whole service is no answer to the parts billed after it."""
    got = books(remits=refused_whole(), rows=whole_refused_in_modmed(reading="priced"))
    assert states(got)[LAB] == ASKED and not got[READING], states(got)
    assert {(f["work_state"], f["state_rule"]) for f in got[WHOLE]} == {CLOSED}, states(got)


def test_the_whole_service_billed_after_its_parts_is_the_newer_claim(books):
    """The parts first, then the whole service, refused: that refusal is the one to work, and the older parts ask for nothing of their own."""
    got = books(remits=refused_whole(63), sends={4: [claim(READING, "26"), claim(LAB, "TC")], 34: [claim(WHOLE)]}, rows=whole_refused_in_modmed(reading="silent", lab="silent"))
    assert not got[LAB] and not got[READING], states(got)
    assert got[WHOLE] and CLOSED not in {(f["work_state"], f["state_rule"]) for f in got[WHOLE]}, states(got)


@pytest.mark.parametrize("answered, asks", [(20, True), (63, False)], ids=["answered_before_the_parts_went", "answered_after"])
def test_with_no_claim_file_of_the_whole_service_its_newest_answer_tells(books, answered, asks):
    """No claim file holds the whole service's claim (it came before the files): refused before the parts went out, it is older than they are;
    answered after, nobody can tell, and nothing is raised beside its own row."""
    got = books(remits=refused_whole(answered), sends={34: [claim(READING, "26"), claim(LAB, "TC")]}, rows=whole_refused_in_modmed())
    assert bool(got[LAB]) is asks, states(got)


def test_the_pages_of_the_part_and_of_the_whole_service(books):
    got = books()
    c = books.store.conn
    was, c.row_factory = c.row_factory, sqlite3.Row
    try:
        part, *whole = [story.explain(c, f["finding_id"], today=on(154).isoformat()) for f in [*got[LAB], *got[WHOLE]]]
    finally:
        c.row_factory = was
    assert part["next_step"]["action"].startswith("Open EMA's posting on this claim: it is answered in EMA, and the remittance is not on file here.")
    for told in whole:
        assert told["next_step"]["action"].startswith("Nothing to do: Billed again in two parts on other claims")
        assert told["next_step"]["steps"][0].startswith("Work each part on its own claim") and not any("as Paid" in x for x in told["next_step"]["steps"])


def test_a_second_run_says_the_same(books):
    """The part's row is raised and the whole service let go in one run: the next one, with nothing new to read, moves neither."""
    first = states(books())
    assert first == states(books.again())
