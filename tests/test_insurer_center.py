"""The surgery center's own fees (remitwatch/insurer_center.py): its prices by insurer and code against Medicare's surgery center fees, and
what EMA shows open on its bills. Everything is from EMA's books, planted here: every patient, amount and day is invented."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from remitwatch import api, ascfs, ascrates, detect, insurer_center as center, insurer_map as im, insurer_map_read as read, runtime  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402

OWNER = "owner-password-for-tests"
AS_OF = "2026-12-10"            # the day EMA's newest Production report was made, two days before world.TODAY
FLAP, REPAIR, EXCISION = "14040", "12032", "11642"      # paid at half beside a larger procedure
PLAIN = "20680"                 # Medicare pays it in full beside another, and it is no skin surgery
KINDS = {"Aetna": "commercial", "Cigna": "commercial", "Humana": "commercial", "UnitedHealthcare": "commercial", "Tricare": "tricare",
         "Aetna Medicare Advantage": "medicare_advantage", "Medicare IN (WPS J8)": "medicare", "WellCare / Ambetter (Centene) Medicaid": "medicaid"}


def fee(code: str, year: str = "2026") -> int:
    return ascfs.asc_amount(year, "newburgh", code)


class Books:
    """EMA's books of an invented practice, a bill at a time."""

    def __init__(self, conn):
        self.conn, self.links, self.lines = conn, 0, []
        detect.ensure_schema(conn)
        self.report(AS_OF)

    def report(self, as_of: str | None) -> None:
        self.conn.execute("DELETE FROM ema_report_files")
        if as_of:
            self.conn.execute("""INSERT INTO ema_report_files (file_id, report, status, scope, svc_lo, svc_hi, posted_lo, posted_hi, as_of)
                                 VALUES ('p1', 'production', 'current', 'service', '2025-01-01', ?, '2025-01-01', ?, ?)""", (as_of,) * 3)

    def bill(self, insurer: str | None, patient: int | None, day: str, *lines: tuple, status: str = "paid", facility: int = 1, posted: str = "", **more) -> int:
        """One bill: each line is (code, amount the first insurer allowed and paid 80 percent of, and what differs from the usual)."""
        self.links += 1
        link = self.links
        for code, allowed, *rest in lines:
            says = {"units": 1, "charge": 3000_00, "pays": None, "second": 0, "flags": 0, "balance": 0, "join": "one", "side": 0, **more, **(rest[0] if rest else {})}
            pays = says["pays"] if says["pays"] is not None else [(allowed, allowed * 8 // 10)] if allowed else []
            contractual = says.get("contractual", says["charge"] - allowed if allowed else 0)
            kind = KINDS.get(insurer, "other") if insurer else "other"
            self.conn.execute("""INSERT INTO ema_lines (link, svc, cpt, person, name_key, payer_group, payer_kind, units, charges, ins_paid, contractual,
                balance, status_class, last_posted, pat_join, flags, facility, allowed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                              (link, day, code, patient, says.get("name"), insurer or "Unknown", kind, says["units"], says["charge"],
                               sum(p[1] for p in pays) + says["second"] // 5, contractual, says["balance"], status, posted or day, says["join"], says["flags"],
                               facility, 9 * allowed))        # (nine times too much: the page reads each payer's postings, never this column)
            for n, (amount, paid, *postings) in enumerate(pays):
                self._pay(link, day, code, n, insurer, "primary", paid, amount, *postings)
            if says["second"]:
                self._pay(link, day, code, 90, "Cigna", "secondary", says["second"] // 5, says["second"])
            if says["side"]:
                self.conn.execute("INSERT OR REPLACE INTO ema_patient_side (person, svc, cpt, claim_lines, pat_paid, pat_adj) VALUES (?, ?, ?, 2, ?, 0)",
                                  (patient, day, code, says["side"]))
        return link

    def _pay(self, link, day, code, n, insurer, role, paid, allowed, postings=1):
        posted = (dt.date.fromisoformat(day) + dt.timedelta(days=30 + n)).isoformat()
        self.conn.execute("""INSERT INTO ema_line_payments (link, svc, cpt, check_no, posted, payer, payer_group, role, ins_paid, rows, allowed, in_835)
                             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""", (link, day, code, f"chk{n}", posted, insurer or "", insurer, role, paid, postings, allowed))

    def bills(self, insurer: str, patients, *lines: tuple, year: str = "2026", **more) -> None:
        """The same bill for each patient, on a day of their own."""
        for p in patients:
            self.bill(insurer, p, f"{year}-{1 + p % 9:02d}-{1 + p % 28:02d}", *lines, **more)

    def made(self) -> None:
        """The part's tables as a build leaves them, and the note that there is a map."""
        im.ensure_schema(self.conn)
        for table, rows in center.work(SimpleNamespace(conn=self.conn, key=world.KEY, det=SimpleNamespace(today=world.TODAY))).items():
            self.conn.execute(f"DELETE FROM {table}")
            for r in rows:
                self.conn.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(r))})", r)
        world._meta(self.conn, im.INFO_KEY, {"version": im.VERSION, "run_id": "r1", "built_at": world.TODAY + "T05:00:00+00:00", "months": None,
                                             "price_year": "2026", "parts": {"insurer_center": ""}})

    def answer(self, year: str | None = None) -> dict:
        self.made()
        got = center.center_answer(self.conn, year)
        assert world.misfits(got, "CenterAnswer", of=center) == []
        return got


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)


@pytest.fixture(params=["file", "compact"])
def books(request, tmp_path):
    st = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    yield Books(st.conn)
    st.close()


def _of(got: dict, name: str) -> dict:
    return next(i for i in got["insurers"] if i["name"] == name)


def _code(insurer: dict, code: str) -> dict:
    return next(c for c in insurer["codes"] if c["code"] == code)


def _uses(got: dict) -> dict[str, int]:
    return {u["use"]: u["lines"] for u in got["uses"]}


# ============================================================================================================================ prices
def test_a_price_is_held_against_medicares_fee_for_a_surgery_center(books):
    books.bills("Aetna", range(12), (FLAP, 900_00))
    books.bills("UnitedHealthcare", range(20, 32), (FLAP, 1500_00))
    got = books.answer()
    aetna, united = _of(got, "Aetna"), _of(got, "UnitedHealthcare")
    row = _code(aetna, FLAP)
    assert (row["price_cents"], row["price_from"], row["price_lines"], row["price_share"]) == (900_00, "own", 12, 1.0)
    assert (row["fee_cents"], row["next_cents"]) == (fee(FLAP), fee(FLAP, "2027")) and row["no_fee"] is None
    assert row["next_change"] == round(fee(FLAP, "2027") / fee(FLAP) - 1, 4) == aetna["next_change"]
    assert row["pct"] == round(900_00 / fee(FLAP), 4) and row["gain_cents"] == 12 * (fee(FLAP) - 900_00) == aetna["below_cents"]
    assert (aetna["pct"], aetna["above_cents"], aetna["compared_share"], aetna["operations"], aetna["compared_operations"]) == (row["pct"], 0, 1.0, 12, 12)
    assert united["below_cents"] == 0 and united["above_cents"] == 12 * (fee(FLAP) - 1500_00) and united["pct"] > 1
    assert got["lead"] == {"compared": 2, "under": {k: aetna[k] for k in center.SHAPES["CenterSide"]}, "over": {k: united[k] for k in center.SHAPES["CenterSide"]}}
    assert (got["year"], got["years"], got["place"], got["as_of"], got["old"], got["days_old"]) == ("2026", ["2026"], "Newburgh, IN", AS_OF, False, 2)


def test_the_fee_is_the_one_the_asc_page_shows():
    """The ASC page has two readings of Medicare's list: asc_amount in its tables of cases and codes, and the lookup of any code. They differ by
    a cent on some codes, so a code of the first is never read from the second."""
    for year in ("2026", "2027"):
        for code in ascfs.ASC[year]:
            assert center.asc_fee(year, code)[0] == ascfs.asc_amount(year, "newburgh", code), code
    assert PLAIN not in ascfs.ASC["2027"]
    shown = ascrates.lookup(PLAIN, "IN", ascrates.office_place("newburgh")["county"])["rows"][0]
    assert center.asc_fee("2027", PLAIN) == (shown["local"]["total"], "") and center.asc_fee("2026", PLAIN) == (shown["prior"]["local_total"], "")
    assert [center.asc_fee(*of) for of in (("2026", "13133"), ("2026", "J3301"), ("2026", "99213"), ("2025", FLAP), ("2028", PLAIN))] == [
        (None, "packaged"), (None, "packaged"), (None, "unlisted"), (None, "year"), (None, "year")]


def test_several_units_are_one_price(books):
    books.bills("Aetna", range(12), (PLAIN, 2400_00, {"units": 3, "charge": 9000_00}))
    row = _code(_of(books.answer(), "Aetna"), PLAIN)
    assert not center.halved(PLAIN) and (row["price_cents"], row["units"], row["lines"]) == (800_00, 36, 12)
    assert row["gain_cents"] == 36 * (center.asc_fee("2026", PLAIN)[0] - 800_00)


def test_a_number_of_units_that_cannot_be_is_one(books):
    """EMA's units can be nothing, or a number typed into the wrong box: neither divides an amount."""
    for n, units in ((0, 0), (20, detect.MAX_UNITS + 1), (40, detect.MAX_UNITS)):
        books.bills("Aetna", range(n, n + 12), (PLAIN, 2000_00, {"units": units}), year=("2026" if n < 40 else "2025"))
    assert [(_code(_of(books.answer(y), "Aetna"), PLAIN)[k]) for y in ("2026", "2025") for k in ("price_cents", "units")] == [
        2000_00, 24, 2000_00 // detect.MAX_UNITS, 12 * detect.MAX_UNITS]


def test_a_drugs_units_are_doses(books):
    """100 units of a drug on one line are 100 doses. Read as a number typed into the wrong box, the whole line's $600.00 stood as the price of one
    unit, in the store, on the page and in Ask, and was compared with nothing."""
    books.bills("Aetna", range(12), (FLAP, 900_00), ("J0585", 600_00, {"units": 100, "charge": 2000_00}), ("Q4101", 1100_00, {"units": 44}))
    aetna = _of(books.answer(), "Aetna")
    drug, skin = _code(aetna, "J0585"), _code(aetna, "Q4101")
    assert (drug["units"], drug["price_cents"], drug["fee_cents"], drug["pct"]) == (1200, 6_00, 6_51, round(600 / 651, 4))
    assert drug["gain_cents"] == 1200 * 51 and (skin["units"], skin["price_cents"]) == (12 * 44, 25_00)


def test_units_are_counted_as_the_rest_of_the_map_counts_them():
    """The rule is written down twice, for a line of a remittance and for one of EMA's books: the two are held to each other here."""
    det = SimpleNamespace(det=SimpleNamespace(paid_units_of=lambda l: l.units))
    for code in (FLAP, PLAIN, "J0585", "Q4101", "A2001", "C9399", "15271", "99213"):
        for units in (-3, 0, 0.4, 1, 1.5, 3, detect.MAX_UNITS, detect.MAX_UNITS + 1, 100, 99.6):
            assert center.units_of(code, units) == im._Build._units(det, SimpleNamespace(procedure_code=code, units=units)), (code, units)
        assert center.units_of(code, None) == 1


def test_a_cent_of_rounding_is_no_other_amount(books):
    """A charge split over units, or a write-off, can be a cent off: the amount is still known, and two equal procedures are both the largest."""
    assert center.allowed_once([("d", 720_00, 2700_00, 3)], 1, 3000_00, 2100_02) == 900_00
    assert center.allowed_once([("d", 720_00, 2700_00, 3)], 1, 3000_00, 2100_03) is None
    books.bills("Aetna", range(12), (EXCISION, 100_00), (REPAIR, 100_01))
    assert _code(_of(books.answer(), "Aetna"), EXCISION)["price_cents"] == 100_00


def test_which_codes_are_paid_at_half_beside_another():
    """Those that detection reads so at the office, and those that Medicare's surgery center list marks so: an insurer can follow either."""
    assert [(detect.is_surgical(c), center.halved(c)) for c in (FLAP, "11900", "0415T", PLAIN, "J0585", "")] == [
        (True, True), (True, True), (False, True), (False, False), (False, False), (False, False)]


def test_the_second_procedure_of_an_operation_is_paid_at_half(books):
    """Beside a flap the repair is paid half its price; alone it is paid in full. Its price is the full one, and what Medicare's fee would
    bring counts a half where a half was paid."""
    books.bills("Aetna", range(6), (FLAP, 900_00), (REPAIR, 50_00))
    books.bills("Aetna", range(6, 12), (REPAIR, 100_00))
    row = _code(_of(books.answer(), "Aetna"), REPAIR)
    assert (row["price_cents"], row["price_lines"], row["lines"], row["allowed_cents"]) == (100_00, 6, 12, 900_00)
    assert row["gain_cents"] == 9 * (fee(REPAIR) - 100_00)


def test_a_code_done_beside_a_larger_one_never_shows_its_half_as_its_price(books):
    """Detection's own reading drops the halves only where the full amount holds a fifth of the lines."""
    books.bills("Aetna", range(12), (FLAP, 900_00), (REPAIR, 50_00))
    books.bill("Aetna", 12, "2026-03-03", (REPAIR, 100_00))
    got = _of(books.answer(), "Aetna")
    row = _code(got, REPAIR)
    assert detect.full_rate(Counter({50_00: 12, 100_00: 1}))["mode"] == 50_00
    assert (row["price_cents"], row["price_from"], row["pct"], row["gain_cents"], row["amounts"]) == (None, "mostly", None, None, None)
    assert got["compared_share"] == round(12 * 900_00 / (12 * 950_00 + 100_00), 4) and got["compared_operations"] == 12


def test_a_price_nobody_saw_in_full_is_no_reduced_one(books):
    """The repair was allowed exactly Medicare's full fee each time, beside a flap: the page said "at a reduced amount", which nothing here shows."""
    books.bills("Aetna", range(12), (FLAP, 900_00), (REPAIR, fee(REPAIR)))
    aetna = _of(books.answer(), "Aetna")
    row = _code(aetna, REPAIR)
    assert (row["price_cents"], row["price_from"], row["price_lines"], row["pct"]) == (None, "beside", 12, None)
    assert center.PRICE_FROM["beside"] == "Paid only beside a larger procedure of the day, so its full price is not known."
    assert not any(re.search("reduc|half|smaller", words) for words in center.PRICE_FROM.values())


@pytest.mark.parametrize("more", [
    ((REPAIR, 100_00),),                            # once alone, at another amount
    ((REPAIR, 200_00, {"units": 2}),),              # alone, of two units: no price of one is read there, but it stood beside nothing
    ((FLAP, 0, {"charge": 3000_00}), (REPAIR, 50_00)),              # beside a flap that was not paid: not known as the smaller one
    ((REPAIR, 100_00), (EXCISION, 80_00))])                         # once as the larger one
def test_paid_only_beside_a_larger_procedure_is_true_of_every_line(books, more):
    """Where some of its lines stood beside no larger one, the sentence is of the amount most of them have, not of them all."""
    books.bills("Aetna", range(12), (FLAP, 900_00), (REPAIR, 50_00))
    assert _code(_of(books.answer(), "Aetna"), REPAIR)["price_from"] == "beside"
    books.bill("Aetna", 12, "2026-03-03", *more)
    row = _code(_of(books.answer(), "Aetna"), REPAIR)
    assert (row["price_cents"], row["price_from"], row["lines"]) == (None, "mostly", 13)


def test_five_largest_procedures_tell_a_price_whatever_the_others_were_paid(books):
    """Thirty were done beside a flap at $50.00, five alone at $100.00: under a fifth of them all, where detection's own reading takes the $50.00."""
    books.bills("Aetna", range(30), (FLAP, 900_00), (REPAIR, 50_00))
    books.bills("Aetna", range(40, 45), (REPAIR, 100_00))
    row = _code(_of(books.answer(), "Aetna"), REPAIR)
    assert (row["price_cents"], row["price_from"], row["price_lines"], row["price_share"], row["lines"]) == (100_00, "own", 5, 1.0, 35)


def test_a_code_never_cut_beside_a_larger_one_has_its_price(books):
    books.bills("Aetna", range(12), (FLAP, 900_00), (REPAIR, 100_00))
    books.bill("Aetna", 12, "2026-03-03", (REPAIR, 100_00))
    row = _code(_of(books.answer(), "Aetna"), REPAIR)
    assert (row["price_cents"], row["price_from"], row["price_lines"]) == (100_00, "own", 13)


def test_a_half_beside_a_denied_procedure_is_no_full_price(books):
    """The flap was denied, so nothing says that the repair, the largest that was paid, was paid in full."""
    books.bills("Aetna", range(12), (FLAP, 0, {"charge": 3000_00}), (REPAIR, 50_00))
    row = _code(_of(books.answer(), "Aetna"), REPAIR)
    assert (row["price_cents"], row["price_from"]) == (None, "mostly"), "nor that a larger one was paid beside it"


def test_several_units_of_one_code_rank_by_their_first(books):
    """Three units at 100, 50 and 50 percent are twice the first one's amount: the line is not the operation's largest for its sum."""
    books.bills("Aetna", range(12), (EXCISION, 160_00, {"units": 3}), (REPAIR, 100_00))
    row = _code(_of(books.answer(), "Aetna"), REPAIR)
    assert (row["price_cents"], row["price_lines"]) == (100_00, 12)
    books.bills("Cigna", range(20, 32), (EXCISION, 200_00, {"units": 3}), (REPAIR, 90_00))
    row = _code(_of(books.answer(), "Cigna"), REPAIR)
    assert (row["price_cents"], row["price_from"]) == (None, "beside"), "its first unit brought 100, so the repair was the smaller one"
    many = _code(_of(books.answer(), "Aetna"), EXCISION)
    assert (many["price_cents"], many["price_from"], many["units"], many["allowed_cents"]) == (None, "few", 36, 12 * 160_00)


def test_a_second_insurers_amount_is_never_a_price(books):
    books.bills("Aetna", range(12), (FLAP, 900_00, {"second": 180_00}))
    books.bills("Aetna", range(12, 24), (FLAP, 0, {"second": 200_00}))
    got = books.answer()
    row = _code(_of(got, "Aetna"), FLAP)
    assert (row["price_cents"], row["price_lines"], row["allowed_cents"]) == (900_00, 12, 12 * 900_00)
    assert _uses(got) == {"counted": 12, "nothing": 12} and [i["name"] for i in got["insurers"]] == ["Aetna"]
    assert (_of(got, "Aetna")["patients"], _of(got, "Aetna")["operations"]) == (24, 12), "an operation counts once the first insurer paid for it"


@pytest.mark.parametrize("pays, use, price", [
    ([(900_00, 720_00), (-900_00, -720_00), (1000_00, 800_00)], "counted", 1000_00),         # taken back, and paid again at another amount
    ([(900_00, 720_00), (0, -720_00)], "back", None),
    ([(900_00, 500_00), (900_00, 220_00), (0, -720_00)], "back", None),                      # paid in two parts, taken back at once
    ([(900_00, 720_00), (0, -100_00)], "unclear", None),                                     # a part taken back: what is allowed now is not known
    ([(900_00, 500_00), (900_00, 220_00)], "counted", 900_00),                               # paid in two parts: one allowed amount
    ([(900_00, 500_00), (900_00, 220_00), (0, -220_00)], "counted", 900_00),                 # one of the two parts taken back whole
    ([(900_00, 720_00), (1000_00, 720_00), (0, -720_00)], "counted", 900_00),                # two of one amount: the last of them is taken back
    ([(0, 0, 2)], "nothing", None),                                                          # reversed under one check on one day: nothing moved
    ([(3500_00, 720_00)], "unclear", None),                                                  # above the charge
    ([(0, 720_00)], "unclear", None),
])
def test_what_stands_after_a_reversal(books, pays, use, price):
    books.bills("Aetna", range(12), (FLAP, 900_00, {"pays": pays, "contractual": 3000_00 - (price or 900_00)}))
    got = books.answer()
    assert _uses(got) == {use: 12}
    assert [c["price_cents"] for c in _of(got, "Aetna")["codes"]] == ([price] if price else [])


def test_a_payment_posted_in_several_rows_tells_its_amount_once(books):
    """EMA repeats what was allowed on each posting of a payment (paid, written off, the patient's share); units posted apart have one each.
    The charge less the write-off tells which."""
    once = center.allowed_once
    assert once([("d", 720_00, 2700_00, 3)], 1, 3000_00, 2100_00) == 900_00, "three postings of one payment"
    assert once([("d", 720_00, 900_00, 2)], 2, 3000_00, 2100_00) == 900_00, "two units, a posting each"
    assert once([("d", 720_00, 1800_00, 2)], 2, 3000_00, 2100_00) == 900_00, "two units in one payment of two postings"
    assert once([("d", 720_00, 2700_00, 3)], 1, 3000_00, 0) is None, "nothing tells which: not known"
    assert once([("d", 400_00, 450_00, 1), ("e", 400_00, 450_00, 1)], 2, 3000_00, 0) == 900_00, "two units paid on two days"
    assert once([("d", 400_00, 450_00, 1), ("e", 400_00, 450_00, 1)], 1, 3000_00, 0) == 450_00
    assert once([("d", 400_00, 1600_00, 1), ("e", 400_00, 1600_00, 1)], 2, 3000_00, 0) == 1600_00, "added up, they are over the charge"
    assert once([("d", 100_00, 120_00, 1), ("e", 20_00, 120_00, 1)], 100, 400_00, 0) == 120_00, "100 units of a drug in two payments"
    assert once([("d", 720_00, 900_00, 1)], 1, 3000_00, 0) == 900_00 and once([("d", 720_00, 900_00, 1)], 1, 0, 0) is None
    books.bills("Aetna", range(12), (FLAP, 900_00, {"pays": [(2700_00, 720_00, 3)]}))
    assert _code(_of(books.answer(), "Aetna"), FLAP)["price_cents"] == 900_00


def test_a_service_billed_again_is_one_operation(books):
    for p in range(12):
        day = f"2026-02-{1 + p:02d}"
        books.bill("Aetna", p, day, (FLAP, 0, {"balance": 3000_00}), status="denied", posted="2026-03-01")
        books.bill("Aetna", p, day, (FLAP, 900_00, {"balance": 180_00}), posted="2026-05-01")
        books.bill("Aetna", p, day, (FLAP, 0, {"balance": 3000_00}), status="void", posted="2026-06-01")
    got = books.answer()
    aetna = _of(got, "Aetna")
    assert (aetna["operations"], _code(aetna, FLAP)["lines"], aetna["patients"]) == (12, 12, 12) and _uses(got) == {"void": 12, "again": 12, "counted": 12}
    assert (got["open"]["cents"], got["open"]["lines"], got["open"]["left_cents"], got["open"]["left_lines"]) == (12 * 180_00, 12, 24 * 3000_00, 24)
    # not paid yet on either bill: the newest one with a charge is the one that is open
    books.bill("Aetna", 40, "2026-02-03", (REPAIR, 0, {"balance": 500_00}), status="denied", posted="2026-03-01")
    books.bill("Aetna", 40, "2026-02-03", (REPAIR, 0, {"balance": 400_00}), status="pending", posted="2026-04-01")
    books.bill("Aetna", 40, "2026-02-03", (REPAIR, 0, {"charge": 0}), status="none", posted="2026-05-01")
    assert books.answer()["open"]["cents"] == 12 * 180_00 + 400_00


def test_a_bill_that_was_paid_stands_before_a_newer_copy(books):
    """Even where EMA does not show clearly what was allowed on it: the newer copy was refused, and what is open on it is nobody's debt."""
    books.bills("Aetna", range(12), (FLAP, 900_00))
    books.bill("Aetna", 40, "2026-02-03", (REPAIR, 0, {"pays": [(5000_00, 80_00)], "balance": 20_00}), posted="2026-03-01")
    books.bill("Aetna", 40, "2026-02-03", (REPAIR, 0, {"balance": 3000_00}), status="denied", posted="2026-04-01")
    got = books.answer()
    assert _uses(got) == {"counted": 12, "unclear": 1, "again": 1} and (got["open"]["cents"], got["open"]["left_cents"]) == (20_00, 3000_00)
    assert "Another bill of a service that is counted once" in {u["words"] for u in got["uses"]}, "never an older one: it is the newer"


def test_bills_with_nobody_named_are_not_copies_of_each_other(books):
    books.bills("Aetna", range(12), (FLAP, 900_00))
    for allowed, more in ((900_00, {}), (900_00, {}), (0, {"balance": 100_00}), (0, {"balance": 100_00})):
        books.bill("Aetna", None, "2026-02-03", (FLAP, allowed, more))
    got = books.answer()
    assert _uses(got) == {"counted": 14, "nothing": 2} and got["open"]["cents"] == 200_00
    assert (_of(got, "Aetna")["operations"], _of(got, "Aetna")["patients"]) == (14, 13), "nobody named is one more patient at most"


def test_a_service_the_insurer_paid_on_two_bills_counts_twice(books):
    books.bills("Aetna", range(12), (FLAP, 900_00))
    books.bills("Aetna", range(12), (FLAP, 900_00))
    got = books.answer()
    assert _uses(got) == {"counted": 24} and (_of(got, "Aetna")["operations"], _of(got, "Aetna")["allowed_cents"]) == (12, 24 * 900_00)


def test_a_year_with_no_medicare_fee_on_file_has_prices_and_no_comparison(books):
    books.bills("Aetna", range(12), (FLAP, 900_00), year="2025")
    got = books.answer()
    aetna = _of(got, "Aetna")
    row = _code(aetna, FLAP)
    assert got["year"] == "2025" and got["fee_years"] == ["2026", "2027"] and got["lead"] is None
    assert (row["price_cents"], row["fee_cents"], row["no_fee"], row["pct"], row["gain_cents"]) == (900_00, None, center.NO_FEE["year"], None, None)
    assert row["next_cents"] == fee(FLAP) and row["next_change"] is None, "the next year's fee is on file, but there is none to compare it with"
    assert (aetna["pct"], aetna["below_cents"], aetna["next_change"], aetna["note"]) == (None, None, None, center.NO_FEE["year"])
    # a newer year with nothing paid yet is not the one the page opens at; one that can be compared is
    books.bill("Aetna", 1, "2027-01-04", (FLAP, 0))
    assert books.answer()["year"] == "2025"
    books.bills("Aetna", range(12), (FLAP, 950_00))
    assert books.answer()["year"] == "2026" and books.answer()["years"] == ["2027", "2026", "2025"] and books.answer("2025")["year"] == "2025"


def test_a_code_medicare_pays_no_center_for_has_no_comparison(books):
    books.bills("Aetna", range(12), (FLAP, 900_00), ("13133", 100_00), ("99213", 60_00))
    got = _of(books.answer(), "Aetna")
    assert {c["code"]: (c["fee_cents"], c["no_fee"], c["pct"]) for c in got["codes"] if c["code"] != FLAP} == {
        "13133": (None, center.NO_FEE["packaged"], None), "99213": (None, center.NO_FEE["unlisted"], None)}
    assert _code(got, "13133")["price_cents"] == 100_00 and got["compared_share"] == round(900 / 1060, 4)
    assert got["pct"] == round(900_00 / fee(FLAP), 4), "the percent is of what could be compared"


def test_fewer_than_five_lines_tell_no_price(books):
    books.bills("Aetna", range(12), (FLAP, 900_00))
    for n, code in ((4, REPAIR), (5, EXCISION)):
        books.bills("Aetna", range(20, 20 + n), (code, 100_00))
    got = _of(books.answer(), "Aetna")
    assert [tuple(_code(got, c)[k] for k in ("price_cents", "price_from", "price_lines", "price_share")) for c in (REPAIR, EXCISION)] == [
        (None, "few", 4, None), (100_00, "own", 5, 1.0)]
    assert [_code(got, c)["few_patients"] for c in (REPAIR, EXCISION, FLAP)] == [True, True, False]
    books.bills("Aetna", range(40, 43), (FLAP, 900_00), ("11900", 50_00))
    row = _code(_of(books.answer(), "Aetna"), "11900")
    assert (row["price_from"], row["price_lines"]) == ("few", 3), "three lines say nothing yet, not even that it is only done beside another"


def test_five_lines_that_are_mostly_halves_tell_no_price(books):
    """Read on lines of an insurer that has seven, four of them halves: what is left is under five."""
    books.bills("Aetna", range(4), (FLAP, 900_00), (REPAIR, 50_00))
    books.bills("Aetna", range(4, 7), (REPAIR, 100_00))
    row = _code(_of_only(books), REPAIR)
    assert (row["price_cents"], row["price_from"], row["price_lines"], row["price_share"], row["lines"]) == (None, "few", 3, None, 7)


def test_no_one_price_says_what_was_seen(books):
    books.bills("Aetna", range(5), (FLAP, 900_00))
    books.bills("Aetna", range(5, 9), (FLAP, 1000_00))
    books.bill("Aetna", 20, "2026-10-10", (FLAP, 450_00), ("0415T", 2000_00))        # (beside a larger procedure: no part of what was seen)
    row = _code(_of_only(books), FLAP)
    assert (row["price_cents"], row["price_from"], row["price_share"], row["gain_cents"]) == (None, "differ", round(5 / 9, 4), None)
    assert row["amounts"] == {"n": 2, "middle_from_cents": 900_00, "middle_to_cents": 1000_00, "rows": [
        {"per_cents": 900_00, "lines": 5, "from": "2026-01", "to": "2026-05"}, {"per_cents": 1000_00, "lines": 4, "from": "2026-06", "to": "2026-09"}]}
    books.bills("Aetna", range(30, 33), (FLAP, 900_00))
    assert _code(_of_only(books), FLAP)["price_cents"] == 900_00, "eight of twelve"


def _of_only(books) -> dict:
    """The one insurer of the answer, with enough patients to be named."""
    books.bills("Aetna", range(60, 72), ("99213", 60_00))
    return _of(books.answer(), "Aetna")


def test_the_centers_own_charge_caps_what_a_fee_can_bring(books):
    books.bills("Aetna", range(12), (FLAP, 900_00, {"charge": 1000_00}), (REPAIR, 80_00, {"charge": 80_00}))
    got = _of(books.answer(), "Aetna")
    row = _code(got, FLAP)
    assert (row["against_cents"], row["at_charge"], row["pct"], row["gain_cents"], row["note"]) == (1000_00, True, 0.9, 12 * 100_00, im.NOTES["charge"])
    assert _code(got, REPAIR)["price_cents"] is None and got["below_cents"] == 12 * 100_00


def test_a_price_is_never_held_to_less_than_itself(books):
    """Half of the year's bills had a lower charge than the price of the rest: the average charge is under it, and nobody pays above a charge."""
    books.bills("Aetna", range(8), (FLAP, 900_00, {"charge": 900_00}))
    books.bills("Aetna", range(8, 12), (FLAP, 500_00, {"charge": 500_00}))
    row = _code(_of(books.answer(), "Aetna"), FLAP)
    assert (row["price_cents"], row["against_cents"], row["at_charge"], row["gain_cents"], row["pct"]) == (900_00, 900_00, True, 0, 1.0)


def test_what_medicares_fee_does_next_year_weighs_each_code_by_its_services(books):
    """A code that Medicare stops paying a center for has no fee next year: it is on neither side."""
    ends = "0415T"
    assert center.asc_fee("2026", ends)[0] and center.asc_fee("2027", ends) == (None, "unlisted")
    for patients, code, price in ((range(12), FLAP, 900_00), (range(12, 48), PLAIN, 800_00), (range(50, 62), ends, 300_00)):
        books.bills("Aetna", patients, (code, price))
    got = _of(books.answer(), "Aetna")
    one, two = (12 * fee(FLAP, y) + 36 * center.asc_fee(y, PLAIN)[0] for y in ("2026", "2027"))
    assert got["next_change"] == round(two / one - 1, 4) not in {c["next_change"] for c in got["codes"]}
    assert (_code(got, ends)["next_cents"], _code(got, ends)["next_change"]) == (None, None) and _code(got, ends)["pct"]


def test_a_price_far_from_the_fee_is_another_thing(books):
    books.bills("Aetna", range(12), (FLAP, 200_00))
    row = _code(_of(books.answer(), "Aetna"), FLAP)
    assert (row["price_cents"], row["pct"], row["against_cents"], row["note"]) == (200_00, None, None, im.NOTES["band"])


@pytest.mark.parametrize("off", [0, -3_00, 3_00])
def test_at_medicares_fee_nobody_is_under_or_over_it(books, off):
    """Nor $3 away from $1,113.17, which the page shows as 100%: such an insurer was named as the furthest under it."""
    books.bills("Aetna", range(12), (FLAP, fee(FLAP) + off))
    assert books.answer()["lead"] == {"compared": 1, "under": None, "over": None}


def test_the_leads_dollars_are_of_the_services_its_percent_is_of(books):
    """Aetna pays under the fee for one code and over it for another. Its percent is of both, and the dollars beside it were of the first code alone."""
    pin = center.asc_fee("2026", PLAIN)[0]
    books.bills("Aetna", range(20), (FLAP, 700_00))
    books.bills("Aetna", range(20, 28), (PLAIN, 1700_00))
    under = books.answer()["lead"]["under"]
    less, over = 20 * (fee(FLAP) - 700_00), 8 * (pin - 1700_00)
    assert (less, over) == (8263_40, -3749_44) and (under["below_cents"], under["above_cents"], under["compared_operations"]) == (less, over, 28)
    paid = 20 * 700_00 + 8 * 1700_00
    assert under["pct"] == round(paid / (paid + less + over), 4) == 0.8594


@pytest.mark.parametrize("pins, side", [(8, "under"), (10, None), (30, "over")])
def test_only_an_insurer_under_the_fee_over_all_its_codes_is_named_as_under_it(books, pins, side):
    """Its flaps are $213.17 under the fee each, and the other code brings more than the fee: from the tenth on it is not under it (then at 100%)."""
    pin = center.asc_fee("2026", PLAIN)[0]
    books.bills("Aetna", range(12), (FLAP, 900_00))
    books.bills("Aetna", range(12, 12 + pins), (PLAIN, pin + 260_00))
    lead = books.answer()["lead"]
    if side is None:
        assert lead == {"compared": 1, "under": None, "over": None}
        return
    assert lead[side]["below_cents"] == 12 * 213_17 and lead[side]["above_cents"] == -pins * 260_00
    assert lead["over" if side == "under" else "under"] is None and (lead[side]["pct"] < 1) is (side == "under")


def test_dollars_only_where_the_practice_can_negotiate(books):
    for n, name in enumerate(("Medicare IN (WPS J8)", "WellCare / Ambetter (Centene) Medicaid", "Riverbend Mutual")):
        books.bills(name, range(20 * n, 20 * n + 12), (FLAP, 900_00))
    got = books.answer()
    for name, note in (("Medicare IN (WPS J8)", im.NOTES["government"]), ("WellCare / Ambetter (Centene) Medicaid", im.NOTES["rarely"]),
                       ("Riverbend Mutual", center.NO_CONTRACT)):
        i = _of(got, name)
        assert (i["pct"], i["below_cents"], i["above_cents"], i["note"]) == (round(900_00 / fee(FLAP), 4), None, None, note), name
        assert _code(i, FLAP)["gain_cents"] is None and _code(i, FLAP)["pct"] == i["pct"]
    assert got["lead"] is None


def test_drugs_and_skin_products_are_in_no_percent(books):
    drug_fee = center.asc_fee("2026", "J0585")[0]
    books.bills("Aetna", range(12), (FLAP, 900_00), ("J0585", 5 * (drug_fee - 1_00), {"units": 5}))
    books.bills("Aetna", range(12, 15), ("J0585", 5 * (drug_fee - 1_00), {"units": 5}))
    got = _of(books.answer(), "Aetna")
    drug = _code(got, "J0585")
    assert drug["apart"] and (drug["fee_cents"], drug["pct"]) == (drug_fee, round((drug_fee - 1_00) / drug_fee, 4)) and not _code(got, FLAP)["apart"]
    assert (got["allowed_cents"], got["compared_share"], got["pct"]) == (12 * 900_00 + 75 * (drug_fee - 1_00), 1.0, round(900_00 / fee(FLAP), 4))
    assert (got["operations"], got["compared_operations"], got["below_cents"]) == (15, 12, _code(got, FLAP)["gain_cents"])


@pytest.mark.parametrize("more, pct", [(0, round(900_00 / fee(FLAP), 4)), (1, None)])
def test_exactly_half_of_its_money_compared_is_enough(books, more, pct):
    books.bills("Aetna", range(12), (FLAP, 900_00), ("99213", 900_00 + more))
    got = _of(books.answer(), "Aetna")
    assert (got["compared_share"], got["pct"]) == (0.5, pct), "a cent less than half is not"


def test_under_half_of_its_money_compared_has_no_percent(books):
    books.bills("Aetna", range(12), (FLAP, 900_00), ("99213", 1000_00))
    got = _of(books.answer(), "Aetna")
    assert (got["pct"], got["below_cents"], got["compared_operations"], got["note"]) == (None, None, 0, im.NOTES["half"]) and _code(got, FLAP)["pct"] is not None
    books.bills("Cigna", range(30, 34), (FLAP, 900_00))
    books.bills("Cigna", range(34, 45), (FLAP, 0))
    assert _of(books.answer(), "Cigna")["note"] == im.NOTES["few"]
    # most of it was paid beside a larger procedure, first each time and then but once: too few payments tell those prices either
    books.bills("Humana", range(60, 66), (FLAP, 300_00), (REPAIR, 299_00), (EXCISION, 298_00))
    books.bills("Humana", range(66, 72), (FLAP, 310_00), (REPAIR, 299_00), (EXCISION, 298_00))
    for alone, said in ((0, "beside"), (1, "mostly")):
        for n in range(alone):
            books.bill("Humana", 72, "2026-03-03", (REPAIR, 200_00))
            books.bill("Humana", 73, "2026-03-03", (EXCISION, 190_00))
        got = _of(books.answer(), "Humana")
        assert ([_code(got, c)["price_from"] for c in (FLAP, REPAIR, EXCISION)], got["pct"], got["note"]) == (["differ", said, said], None, im.NOTES["few"])


# ======================================================================================================================= who is named
def test_an_insurer_of_few_patients_is_not_named(books):
    books.bills("Aetna", range(11), (FLAP, 900_00))
    books.bills("Cigna", range(20, 30), (FLAP, 950_00))        # ten
    books.bills("Humana", range(40, 43), (FLAP, 700_00))
    got = books.answer()
    small = _of(got, "Small commercial insurers")
    assert [i["name"] for i in got["insurers"]] == ["Aetna", "Small commercial insurers"]
    assert (small["fold"], small["folded"], small["patients"], small["kind"], small["negotiable"]) == ("kind", 2, 13, "commercial", "yes")
    assert _code(small, FLAP)["price_cents"] == 950_00 and got["lead"]["compared"] == 1, "the lead names an insurer"
    assert not re.search("Cigna|Humana", json.dumps(got)) and got["open"]["insurers"] == []


@pytest.mark.parametrize("other, name", [(None, "Cigna"), ("Humana", "Small commercial insurers"), ("Tricare", "Small insurers")])
def test_eleven_patients_have_a_row_and_ten_have_none(books, other, name):
    """An insurer's own row, small ones of one kind together, and small ones of several kinds: a row of ten people is shown nowhere."""
    for patients, year in ((11, "2026"), (10, "2025")):
        books.bills("Cigna", range(6 if other else patients), (FLAP, 900_00), year=year)
        if other:
            books.bills(other, range(20, 20 + patients - 6), (FLAP, 900_00), year=year)
    got = books.answer("2026")
    assert [(i["name"], i["patients"]) for i in got["insurers"]] == [(name, 11)] and _uses(got) == {"counted": 11}
    got = books.answer("2025")
    assert got["insurers"] == [] and _uses(got) == {"small": 10}


def test_kinds_that_are_too_small_are_added_up_and_what_is_left_is_only_counted(books):
    books.bills("Aetna", range(11), (FLAP, 900_00))
    books.bills("Cigna", range(20, 27), (FLAP, 950_00, {"balance": 100_00}))
    books.bills("Tricare", range(40, 43), (FLAP, 700_00, {"balance": 10_00}))
    got = books.answer()
    assert [i["name"] for i in got["insurers"]] == ["Aetna"] and _uses(got) == {"small": 10, "counted": 11}
    assert got["open"]["cents"] == 730_00 and [(i["payer_id"], i["name"], i["cents"], i["statuses"], i["few_patients"]) for i in got["open"]["insurers"]] == [
        (None, "Insurers too small to show", 730_00, [], True)]
    assert [tuple(r) for r in books.conn.execute("SELECT status, lines FROM imap_center_open WHERE payer_id = ''")] == [("", 10)], "nor in the table"
    books.bills("Aetna Medicare Advantage", range(50, 51), (FLAP, 800_00))
    small = _of(books.answer(), "Small insurers")
    assert (small["fold"], small["folded"], small["patients"], small["kind"], small["negotiable"]) == ("all", 3, 11, None, "no")
    assert not re.search("Cigna|Tricare|Advantage", json.dumps(books.answer()))


@pytest.mark.parametrize("small, name, note", [
    ({"Cigna": 8, "Tricare": 3}, "Small insurers", "Several kinds of insurer together"),        # one of them can be negotiated with
    ({"Medicare IN (WPS J8)": 8, "Tricare": 3}, "Small insurers", "Several kinds of insurer together"),
    ({"Cigna": 8, "Aetna Medicare Advantage": 3}, "Small insurers", None),                      # both can: it has dollars
    ({"Medicaid IN": 8, "WellCare / Ambetter (Centene) Medicaid": 3}, "Small Medicaid plans", "Several kinds of insurer together"),         # the state's own beside a plan
    ({"Medicaid IN": 8, "Medicaid KY": 3}, "Small Medicaid plans", im.NOTES["government"]),
    ({"Molina Medicaid": 8, "WellCare / Ambetter (Centene) Medicaid": 3}, "Small Medicaid plans", im.NOTES["rarely"]),
    ({"Riverbend Mutual": 8, "Lakeside Mutual": 3}, "Small insurers of other kinds", center.NO_CONTRACT)])
def test_a_row_of_several_kinds_says_so(books, monkeypatch, small, name, note):
    """It said "Not known as an insurer you have a contract with", though it held one the practice has a contract with."""
    monkeypatch.setattr(sys.modules[__name__], "KINDS", {**KINDS, "Medicaid IN": "medicaid", "Medicaid KY": "medicaid", "Molina Medicaid": "medicaid"})
    first = 100
    for insurer, patients in small.items():
        books.bills(insurer, range(first, first + patients), (FLAP, 700_00))
        first += 20
    row = _of(books.answer(), name)
    assert (row["folded"], row["patients"], row["note"], row["below_cents"]) == (2, 11, note, None if note else 11 * (fee(FLAP) - 700_00))
    assert row["pct"] == round(700_00 / fee(FLAP), 4)


def test_patients_are_people_not_bills(books):
    """Eleven bills of one patient, and bills with nobody named on them, are not eleven patients."""
    for n in range(11):
        books.bill("Aetna", 1, f"2026-02-{1 + n:02d}", (FLAP, 900_00))
        books.bill("Aetna", None, f"2026-03-{1 + n:02d}", (FLAP, 900_00))
        books.bill("Cigna", None, f"2026-03-{1 + n:02d}", (FLAP, 900_00, {"name": 7000 + n}))
    assert [i["name"] for i in books.answer()["insurers"]] == ["Cigna"], "EMA's keyed name tells people apart where it has no number"
    books.bills("Humana", range(1, 7), (FLAP, 900_00))
    for n in range(1, 6):
        books.bill("Humana", None, f"2026-04-{n:02d}", (FLAP, 900_00, {"name": n}))
    assert _of(books.answer(), "Humana")["patients"] == 11, "a person's number and a name's key can be the same number: they are two people"


# ============================================================================================================================ open
def test_what_ema_shows_open_by_year_insurer_status_and_age(books):
    books.bills("Aetna", range(11), (FLAP, 900_00))
    for p, (day, cents, status) in enumerate((("2026-12-01", 100_00, "pending"), ("2026-09-11", 200_00, "pending"), ("2026-09-10", 400_00, "denied"),
                                              ("2025-12-10", 800_00, "gave_up"), ("2025-12-09", 1600_00, "gave_up"))):
        books.bill("Aetna", 100 + p, day, (REPAIR, 0, {"balance": cents}), status=status)
    books.bill("Aetna", 110, "2026-06-01", (REPAIR, 100_00, {"balance": -30_00}))
    books.bill("Aetna", 111, "2026-06-01", (REPAIR, 0, {"balance": 5000_00}), status="void")
    got = books.answer()["open"]
    ages = ("cents", "lines", "new_cents", "year_cents", "old_cents")
    assert [got[k] for k in ages] == [3100_00, 5, 300_00, 1200_00, 1600_00]
    assert [(y["year"], *(y[k] for k in ages)) for y in got["years"]] == [("2026", 700_00, 3, 300_00, 400_00, 0), ("2025", 2400_00, 2, 0, 800_00, 1600_00)]
    aetna, = got["insurers"]
    assert (aetna["name"], aetna["cents"], aetna["few_patients"]) == ("Aetna", 700_00, True)
    assert [(s["status"], s["words"], s["cents"], s["lines"]) for s in aetna["statuses"]] == [("denied", "Denied", 400_00, 1), ("pending", "Waiting for the insurer", 300_00, 2)]
    assert (got["credit_lines"], got["credit_cents"], got["left_lines"], got["left_cents"]) == (1, -30_00, 1, 5000_00)


def _billed_twice(b) -> None:
    """Paid on the first bill, and sent once more months later: the bill that is left out is the newer one."""
    b.bill("Aetna", 40, "2026-06-03", (REPAIR, 200_00), posted="2026-07-01")
    b.bill("Aetna", 40, "2026-06-03", (REPAIR, 0, {"balance": 3000_00}), status="pending", posted="2026-11-10")


# What EMA can show on the center's bills where nothing that is counted is open: beside twelve bills paid in full
OPEN = {
    "billed_twice": _billed_twice,
    "a_credit": lambda b: b.bill("Aetna", 40, "2026-06-03", (REPAIR, 200_00, {"balance": -45_00})),
    "a_credit_on_a_void_claim": lambda b: b.bill("Aetna", 40, "2026-06-03", (REPAIR, 0, {"balance": -45_00}), status="void"),
    "nothing_at_all": lambda b: None,
    "open_in_another_year": lambda b: (_billed_twice(b), b.bill("Aetna", 41, "2025-06-03", (REPAIR, 0, {"balance": 500_00}), status="denied"))}


def open_books(more):
    """Fills the books with one of OPEN."""
    return lambda books: (books.bills("Aetna", range(12), (FLAP, 900_00)), more(books))


@pytest.mark.parametrize("name, lines, left, credit", [
    ("billed_twice", 0, (1, 3000_00), (0, 0)), ("a_credit", 0, (0, 0), (1, -45_00)), ("a_credit_on_a_void_claim", 0, (0, 0), (1, -45_00)),
    ("nothing_at_all", 0, (0, 0), (0, 0)), ("open_in_another_year", 1, (1, 3000_00), (0, 0))])
def test_a_balance_that_is_not_counted_is_told_apart(books, name, lines, left, credit):
    open_books(OPEN[name])(books)
    got = books.answer()["open"]
    assert (got["lines"], (got["left_lines"], got["left_cents"]), (got["credit_lines"], got["credit_cents"])) == (lines, left, credit)


def test_a_patients_payment_that_ema_ties_to_no_bill_is_said(books):
    """The surgeon's bill of the day has the same code, so EMA's report does not say which bill a patient paid: the balance still holds it."""
    books.bills("Aetna", range(11), (FLAP, 900_00))
    books.bill("Aetna", 50, "2026-05-05", (REPAIR, 100_00, {"balance": 20_00, "join": "several", "side": 15_00}))
    books.bill("Aetna", 51, "2026-05-05", (REPAIR, 100_00, {"balance": 20_00, "join": "several", "side": 90_00}))
    books.bill("Aetna", 52, "2026-05-05", (REPAIR, 100_00, {"balance": 20_00, "join": "one", "side": 90_00}))
    got = books.answer()["open"]
    assert (got["cents"], got["patient_cents"]) == (60_00, 35_00), "never more than what is open on the line"


@pytest.mark.parametrize("paid, balances, said", [
    (15_00, (20_00, 20_00), 15_00),             # said on each bill, it came to twice what the patient paid
    (30_00, (20_00, 20_00), 30_00), (90_00, (20_00, 20_00), 40_00),         # over what one bill has open the rest may be for the other
    (30_00, (0, 20_00), 20_00), (15_00, (-5_00, 20_00), 15_00)])            # a bill with nothing open takes none of it, and adds none
def test_what_a_patient_paid_is_taken_once_for_all_the_bills_of_the_day(books, paid, balances, said):
    """The same code of one day stands on two of the center's own bills, and both were paid by the insurer."""
    books.bills("Aetna", range(11), (FLAP, 900_00))
    for n, balance in enumerate(balances):
        books.bill("Aetna", 50, "2026-05-05", (REPAIR, 100_00, {"balance": balance, "join": "several", "side": paid}), posted=f"2026-06-0{1 + n}")
    got = books.answer()
    assert _uses(got) == {"counted": 13} and got["open"]["patient_cents"] == said


def test_what_a_patient_paid_goes_to_the_bills_that_are_counted_first(books):
    """A void claim of the same day holds a balance too. What was paid is said of the money counted as open, whichever of the bills it is read on first."""
    books.bills("Aetna", range(11), (FLAP, 900_00))
    side = {"balance": 20_00, "join": "several", "side": 25_00}
    books.bill("Aetna", 50, "2026-05-05", (REPAIR, 0, side), status="void")
    books.bill("Aetna", 50, "2026-05-05", (REPAIR, 100_00, side))
    books.bill("Aetna", 50, "2026-05-05", (REPAIR, 0, {**side, "pays": [(5000_00, 80_00)]}))
    got = books.answer()
    assert _uses(got) == {"void": 1, "counted": 12, "unclear": 1} and got["open"]["patient_cents"] == 25_00, "20 on the first bill counted, 5 on the other"
    assert [r[0] for r in books.conn.execute("SELECT patient_cents FROM imap_center_uses WHERE use = 'void'")] == [0]


def test_a_status_ema_does_not_use_today_is_another_status(books):
    books.bills("Aetna", range(11), (FLAP, 900_00, {"balance": 10_00}), status="a new word")
    books.bill("Aetna", 1, "2026-03-03", (REPAIR, 0, {"balance": 10_00}), status="denied")
    aetna, = books.answer()["open"]["insurers"]
    assert [(s["words"], s["few_patients"]) for s in aetna["statuses"]] == [("Another status", False), ("Denied", True)] and not aetna["few_patients"]


# ============================================================================================================== nothing to show, and old
def test_no_report_no_center_and_a_part_that_failed(books):
    books.report(None)
    got = books.answer()
    assert (got["center"], got["why"], got["as_of"], got["old"], got["insurers"], got["years"], got["open"]) == (False, center.NO_REPORT, None, True, [], [], None)
    books.report(AS_OF)
    books.bills("Aetna", range(12), (FLAP, 900_00), facility=0)
    books.bills("Aetna", range(12), (FLAP, 900_00, {"flags": 1}))           # a product
    books.bills("Aetna", range(12), (FLAP, 900_00, {"flags": 16}))          # the patient's side of a visit
    assert (books.answer()["center"], books.answer()["why"]) == (False, center.NO_CENTER)
    books.bills("Aetna", range(12), (FLAP, 900_00))
    assert books.answer()["center"] and books.answer()["why"] is None
    world._meta(books.conn, im.INFO_KEY, {**im.info(books.conn), "parts": {"insurer_center": "ZeroDivisionError"}})
    got = center.center_answer(books.conn)
    assert not got["center"] and got["failed"] and got["why"] == center.NOT_MADE.format(type="ZeroDivisionError")


def test_an_old_report_is_said(books):
    books.bills("Aetna", range(12), (FLAP, 900_00))
    for as_of, old, days in (("2026-11-28", False, 14), ("2026-11-27", True, 15)):
        books.report(as_of)
        assert [books.answer()[k] for k in ("as_of", "old", "days_old")] == [as_of, old, days]


def test_a_year_the_center_has_no_bill_of_is_refused(books):
    books.bills("Aetna", range(12), (FLAP, 900_00))
    with pytest.raises(read.NoChoice):
        books.answer("2024")


def test_a_store_with_no_table_of_emas(tmp_path):
    st = Store(str(tmp_path / "s.sqlite"))
    st.conn.execute("DROP TABLE ema_lines")
    assert center.work(SimpleNamespace(conn=st.conn, key=world.KEY, det=SimpleNamespace(today=world.TODAY))) == {}
    st.close()


def test_a_line_that_is_lost_stops_the_part(books, monkeypatch):
    books.bills("Aetna", range(12), (FLAP, 900_00, {"balance": 10_00}))
    books.bill("Aetna", 1, "2026-03-03", (REPAIR, 0, {"pays": [(5000_00, 80_00)]}))          # (nothing is open on it)
    for name, stand_in in (("_open_rows", lambda *_a: []), ("USES", {k: v for k, v in center.USES.items() if k != "unclear"})):
        with monkeypatch.context() as m, pytest.raises(im.WrongTotal):
            m.setattr(center, name, stand_in)
            books.made()
    books.made()


# ================================================================================================= a whole practice, worked out a second way
def _practice(books) -> list[dict]:
    """Twenty months of one invented center: every line as this file means it, in plain words beside the rows of EMA's books."""
    meant = []
    price = {"Aetna": 0.8, "UnitedHealthcare": 1.3, "Medicare IN (WPS J8)": 1.0, "Cigna": 0.9, "Humana": 0.7, "Aetna Medicare Advantage": 0.95}
    base = {FLAP: 1000_00, REPAIR: 200_00, EXCISION: 160_00, PLAIN: 1200_00}
    for n in range(400):
        insurer = ("Aetna", "UnitedHealthcare", "Medicare IN (WPS J8)", "Aetna Medicare Advantage", "Aetna", "Cigna" if n % 60 == 5 else "UnitedHealthcare",
                   "Humana" if n % 70 == 6 else "Aetna")[n % 7]
        day = (dt.date(2025, 4, 1) + dt.timedelta(days=(n * 37) % 600)).isoformat()
        codes = ((FLAP, REPAIR), (REPAIR,), (FLAP,), (EXCISION, REPAIR), (PLAIN, FLAP))[n % 5]
        rows, largest = [], max((c for c in codes if c != PLAIN), key=base.get)
        for code in codes:
            full = int(base[code] * price[insurer])
            allowed = full if code in (largest, PLAIN) else full // 2
            use = "nothing" if n % 11 == 3 else "counted"
            balance = (0, 50_00, 0, -5_00)[n % 4] if use == "counted" else 3000_00
            rows.append((code, allowed if use == "counted" else 0, {"balance": balance}))
            meant.append({"insurer": insurer, "patient": 1000 + n % 170, "day": day, "year": day[:4], "code": code, "full": full, "allowed": allowed,
                          "use": use, "balance": balance})
        books.bill(insurer, 1000 + n % 170, day, *rows, status="paid" if n % 11 != 3 else "denied")
    return meant


def test_the_figures_are_those_of_a_plain_second_calculation(books):
    meant = _practice(books)
    for year in ("2025", "2026"):
        got, of = books.answer(year), [m for m in meant if m["year"] == year]
        people = defaultdict(set)
        for m in of:
            people[m["insurer"]].add(m["patient"])
        for insurer in {m["insurer"] for m in of}:
            mine = [m for m in of if m["insurer"] == insurer]
            if len(people[insurer]) < 11:
                assert insurer not in json.dumps(got)
                continue
            i, allowed, at_fee, compared = _of(got, insurer), 0, 0, 0
            for code in {m["code"] for m in mine if m["use"] == "counted"}:
                lines = [m for m in mine if m["code"] == code and m["use"] == "counted"]
                row, sums = _code(i, code), sum(m["allowed"] for m in lines)
                allowed += sums
                assert (row["allowed_cents"], row["lines"], row["operations"]) == (sums, len(lines), len({(m["patient"], m["day"]) for m in lines}))
                if row["price_cents"]:
                    assert row["price_cents"] == lines[0]["full"], (insurer, code)
                    if year == "2026":
                        halves = sum(2 if m["allowed"] == m["full"] else 1 for m in lines)      # how many halves of a full price were paid
                        worth = halves * center.asc_fee(year, code)[0] / 2
                        compared, at_fee = compared + sums, at_fee + worth
            assert i["allowed_cents"] == allowed and i["patients"] == len(people[insurer])
            if year == "2026":
                assert i["pct"] == pytest.approx(compared / at_fee, abs=0.0002) and i["compared_share"] == pytest.approx(compared / allowed, abs=0.0001)
        assert [y["cents"] for y in got["open"]["years"] if y["year"] == year] == [sum(m["balance"] for m in of if m["balance"] > 0)]
        assert sum(i["cents"] for i in got["open"]["insurers"]) == sum(m["balance"] for m in of if m["balance"] > 0)
        assert sum(u["lines"] for u in got["uses"]) == len(of)
    assert books.answer()["open"]["credit_cents"] == sum(m["balance"] for m in meant if m["balance"] < 0)


def test_the_map_makes_it_with_every_analysis(tmp_path):
    """The whole way: an analysis, the map after it, and the answer, on both kinds of store."""
    answers = []
    for st in (Store(str(tmp_path / "s.sqlite")), Store(":memory:", compact=True)):
        books = Books(st.conn)
        world.plant_key(st.conn)
        _practice(books)
        st.conn.commit()
        det = detect.Detector(st, "r1", today=world.TODAY)
        det.run()
        im.refresh(det)
        assert im.info(st.conn)["parts"]["insurer_center"] == "" and im.last_error(st.conn) == {}
        got = center.center_answer(st.conn)
        assert world.misfits(got, "CenterAnswer", of=center) == []
        answers.append({k: v for k, v in got.items() if k not in im.SHAPES["Answer"]})
        assert answers[-1] == {k: v for k, v in books.answer().items() if k not in im.SHAPES["Answer"]}
        st.close()
    assert answers[0] == answers[1] and answers[0]["center"] and len(answers[0]["insurers"]) >= 4


# ======================================================================================================================== the route
@pytest.fixture
def site(tmp_path, monkeypatch):
    db = str(tmp_path / "site.sqlite")
    st = Store(db)
    books = Books(st.conn)
    books.bills("Aetna", range(12), (FLAP, 900_00))
    books.made()
    st.conn.commit()
    st.close()
    for name, value in (("DB_PATH", db), ("USERNAME", "oda"), ("PASSWORD", "a-long-password-for-tests"), ("OWNER_PASSWORD", OWNER), ("_FAILED", {}),
                        ("_OWNER_FAILED", {})):
        monkeypatch.setattr(api, name, value)
    client = TestClient(api.app)
    client.auth = ("oda", "a-long-password-for-tests")
    return client


def test_the_route_asks_for_the_owners_password_and_checks_the_year(site):
    key = {"X-Owner-Password": OWNER}
    assert site.get("/api/insurers/center").status_code == 403
    got = site.get("/api/insurers/center", headers=key)
    assert got.status_code == 200 and got.json()["year"] == "2026" and [i["name"] for i in got.json()["insurers"]] == ["Aetna"]
    assert site.get("/api/insurers/center?year=2026", headers=key).json() == got.json()
    for bad in ("2024", "26", "2026%27", ""):
        refused = site.get(f"/api/insurers/center?year={bad}", headers=key)
        assert (refused.status_code, refused.json()["detail"]) == (400, im.NO_CHOICE), bad


def test_nothing_of_a_person_or_a_bill_is_in_its_tables(books):
    books.bills("Aetna", range(12), (FLAP, 900_00, {"balance": 5_00}))
    books.made()
    columns = {c[1] for t in center.TABLES for c in books.conn.execute(f"PRAGMA table_info({t})")}
    assert not columns & {"link", "person", "name_key", "svc", "day", "check_no", "bill", "claim_id", "plan", "payer"}


# ========================================================================================================================= the page
def _money(cents: int) -> str:
    return f"${round(cents / 100):,}"


# What the page's first box says, by what each insurer allowed: [insurer, its patients, (code, amount) ...]
LEADS = {
    "of_all_codes": [("Aetna", 20, (FLAP, 700_00)), ("Aetna", 8, (PLAIN, 1700_00))],
    "small_ones_under": [("Aetna", 12, (FLAP, 1500_00)), ("Cigna", 8, (FLAP, 700_00)), ("Humana", 8, (FLAP, 700_00))],
    "small_ones_over": [("Aetna", 12, (FLAP, 1500_00)), ("Cigna", 8, (FLAP, 1400_00)), ("Humana", 8, (FLAP, 1400_00))],
    "at_the_fee": [("Aetna", 12, (FLAP, 1113_17))],
    "at_the_fee_but_for_a_rounding": [("Aetna", 12, (FLAP, 1110_00))],
    "over_it_with_a_code_under_it": [("Aetna", 20, (FLAP, 700_00)), ("Aetna", 20, (PLAIN, 2600_00))],
    "nobody_to_negotiate_with": [("Medicare IN (WPS J8)", 12, (FLAP, 1100_00))],
    "only_small_ones": [("Medicare IN (WPS J8)", 12, (FLAP, 1100_00)), ("Cigna", 8, (FLAP, 700_00)), ("Humana", 8, (FLAP, 700_00))],
    "a_mixed_row": [("Medicare IN (WPS J8)", 12, (FLAP, 1100_00)), ("Cigna", 8, (FLAP, 700_00)), ("Tricare", 3, (FLAP, 700_00))],
    "nobody_compared": [("Aetna", 12, ("99213", 60_00))]}


def lead_books(rows: list[tuple]):
    """Fills the books with one of LEADS."""
    def fill(books) -> None:
        first = 0
        for insurer, patients, *lines in rows:
            books.bills(insurer, range(first, first + patients), *lines)
            first += patients
    return fill


def page_cases(folder) -> dict:
    """The answers the page is drawn from (tests/center_view_check.js): a center with every case in it, a year with no fee, none, an old report."""
    def kept(build) -> dict:
        st = Store(":memory:", compact=True)
        books = Books(st.conn)
        build(books)
        got = [books.answer(y) for y in (None, "2025")] if build is full else books.answer()
        st.close()
        return got

    def full(b) -> None:
        for year, more in (("2026", 0), ("2025", 50)):
            b.bills("Aetna", range(12 + more, 30 + more), (FLAP, 900_00), (REPAIR, 80_00), year=year)
            b.bills("Aetna", range(30 + more, 42 + more), (EXCISION, 100_00, {"balance": 20_00, "join": "several", "side": 15_00}), ("13133", 90_00), year=year)
            b.bills("UnitedHealthcare", range(100, 112), (FLAP, 1450_00), ("J0585", 3000_00, {"units": 5, "charge": 9000_00}), year=year)
            b.bills("UnitedHealthcare", range(112, 119), (EXCISION, 200_00), year=year)
            b.bills("UnitedHealthcare", range(119, 124), (EXCISION, 240_00), year=year)
            b.bills("Aetna Medicare Advantage", range(200, 212), (FLAP, 1000_00, {"charge": 1050_00, "balance": 200_00}), year=year)
            b.bills("Medicare IN (WPS J8)", range(300, 330), (FLAP, 1100_00), (REPAIR, 100_00), year=year)
            b.bills("WellCare / Ambetter (Centene) Medicaid", range(400, 411), (FLAP, 700_00), year=year)
            b.bills("Cigna", range(500, 507), (FLAP, 980_00), year=year)
            b.bills("Humana", range(520, 526), (FLAP, 980_00), year=year)
            b.bills("Tricare", range(540, 543), (FLAP, 950_00, {"balance": 40_00}), year=year)
        b.bills("Aetna", range(42, 47), (REPAIR, 0, {"balance": 3000_00}), status="denied")
        b.bills("Aetna", range(47, 50), (FLAP, 0, {"balance": 3000_00}), status="pending")
        b.bill("Aetna", 12, "2026-11-20", (FLAP, 900_00, {"balance": -60_00}))
        b.bill("Aetna", 47, "2026-03-20", (FLAP, 0, {"balance": 3000_00}), status="void")
        b.bills("UnitedHealthcare", range(124, 128), (FLAP, 0, {"balance": 2500_00}), status="gave_up", year="2025")
    (now, last), none = kept(full), kept(lambda b: b.bills("Aetna", range(12), (FLAP, 900_00), facility=0))
    old = kept(lambda b: (b.bills("Aetna", range(12), (FLAP, 900_00)), b.report("2026-11-19")))
    side = now["lead"]["under"]
    words = {"open": _money(now["open"]["cents"]), "payer": side["payer_id"],
             "lead": f"Of the insurers named here that you can negotiate with, {side['name']} is furthest under Medicare's fee It allowed the center "
                     f"{round(100 * side['pct'])}% of Medicare's surgery center fee in 2026, on {side['compared_operations']} operations.",
             "every_line": f"Every line of 2026 {sum(u['lines'] for u in now['uses'])} ${sum(u['paid_cents'] for u in now['uses']) / 100:,.2f}",
             "codes": ["Aetna: 4 codes in 2026", center.PRICE_FROM["beside"], "Medicare pays it inside the main procedure's fee",
                       f"${fee(FLAP) / 100:,.2f}", "on 19 lines"]}
    failed = none | {"failed": True, "why": center.NOT_MADE.format(type="WrongTotal")}
    cases = {"full": now, "last": last, "none": none, "old": old, "failed": failed, "words": words, "leads": {k: kept(lead_books(rows)) for k, rows in LEADS.items()},
             "open": {k: kept(open_books(more)) for k, more in OPEN.items()}, "list": next(
        c["body"] for c in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "imap_answers.json"), encoding="utf-8")).values()
        if c["request"].split("?")[0] == "/api/insurers" and c["status"] == 200 and c["body"]["ready"])}
    (folder / "answers.json").write_text(json.dumps(cases), encoding="utf-8")
    return cases


def test_the_page_in_a_browser(tmp_path):
    """The whole way of a person through the page, in Chromium (tests/center_view_check.js)."""
    node = shutil.which("node")
    if not node or subprocess.run([node, "-e", "require('playwright')"], capture_output=True).returncode:
        pytest.skip("needs node and Playwright for node")
    page_cases(tmp_path)
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([node, os.path.join(here, "center_view_check.js"), os.path.join(os.path.dirname(here), "remitwatch", "static"), str(tmp_path / "answers.json")],
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-3000:]
    out = json.loads(r.stdout)
    assert out["checks"] == 42 and out["wrong"] == {}


def test_the_pages_words_are_the_rules_own():
    """The numbers that the page's sentences name, held to the code's."""
    page = open(os.path.join(os.path.dirname(center.__file__), "static", "insurer_center.js"), encoding="utf-8").read()
    assert (im.FEW_LINES, im.PRICE_SHARE, im.MIN_PATIENTS, center.AGES) == (5, 0.6, 11, (90, 365))
    for words in ("at least 5 lines, and at least 60% of them", "fewer than 11 patients", "Up to 90 days old", "Up to a year", center.PRICE_FROM["beside"],
                  center.PRICE_FROM["mostly"]):
        assert words in page, words
    assert "reduced" not in page and "are paid at half" not in page, "nothing here shows that a payment was cut"
    assert "\u2014" not in page
