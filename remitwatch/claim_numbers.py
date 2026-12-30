"""Every claim number RemitWatch holds, and the claim number of a row that names none.

"Find a claim" looked in the remittances and the weekly exports. A claim no insurer ever answered was "not found", though the
claim file (837) we sent it in names it, and so was one only EMA's A/R report holds: those are the claims a biller looks up
most (25 Dec 2026, when a week's list was handed out by claim number). And a denial EMA's postings show carries EMA's visit
number and no claim number, so its row had none to copy and its panel no claim to open.

  bill_of(claim_id)           the bill of a claim ID, the surgery center's own included
  typed(text)                 a claim ID as it was typed, a letter O or I read as the digit it stands for
  shaped(text)                whether a text is a whole bill or claim ID by its shape
  starting_with(conn, text)   the claim IDs that start with a text, from every table that holds one
  of_bill(conn, bill)         every claim ID (submission) on file of one bill
  sent(conn, bill)            the first send of a bill: to whom and when, from the claim files
  visit_no(value)             EMA's visit number as a number, None for anything else
  by_link(conn, links)        {EMA's visit number: claim ID}
  links_of(conn, bill)        EMA's visit numbers of one bill

A visit's claim ID is the one EMA's own reports give. Where they give none, the claim file does: the visit's patient (the
keyed name and birth date both hold), day, codes and charges are on one claim we sent, and that claim bills no code the visit
does not have. No number is said where two claims fit, where another visit with no claim of its own fits the claim as well,
or where EMA ties the claim to another visit; and the surgery center's claims (an F before the number) are for the center's
own visits alone. Tried on 30,000 visits whose claim is known: 29,397 right, 598 with no answer, and 5 wrong (visits billed
again on a new claim that is in no claim file: the number is the first claim's). What is shown never changes the store: an
item keeps the number, or none, that the analysis gave it.

Read only, and every table is optional: the serverless copy and an archived claim hold a few of them.
"""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from typing import Any, Iterable

from .ema_reports import bill_of_claim, is_facility_claim

# where a claim ID is held, each column with an index of its own (ema_claim_links keeps the ones that have left EMA's A/R)
HELD = (("claims", "patient_control_number"), ("claims_837", "patient_control_number"), ("ema_rows", "claim_id"),
        ("ema_ar", "claim_id"), ("ema_lines", "claim_id"), ("ema_claim_links", "claim_id"), ("findings", "patient_control_number"))
# where EMA itself says which visit (link) a claim is
SAID = ("ema_ar", "ema_lines", "ema_claim_links", "ema_link_map")
_PART = 400
_SHAPE = re.compile(r"F?[A-Z]{2}\d{2}[A-Z0-9]{5,6}(?:C\d{0,3})?")


def bill_of(claim_id: str | None) -> str:
    """The bill of a claim ID: the ID less its submission suffix. The surgery center's own claims (EMA puts an F before the
    usual number) are bills like any other here; the analysis's own (detect.bill_of) leaves each submission of theirs apart."""
    return bill_of_claim(claim_id) or ""


def typed(text: str) -> str:
    """A claim ID as it was typed, with the digits its number has where a letter O or I was typed for them, as a payer that misread it has it too
    (codes.own_claim_number): after its first letters no number of ours holds either."""
    return text[:2] + text[2:].translate(str.maketrans("OI", "01"))


def shaped(text: str | None) -> bool:
    """Whether a text is a whole bill or claim ID by its shape: a member number or a name typed in a box is not one."""
    return bool(_SHAPE.fullmatch(text or ""))


def _q(conn: sqlite3.Connection, sql: str, args: Iterable = ()) -> list[tuple]:
    cur = conn.cursor()
    cur.row_factory = None          # the pages' connections make their own kind of rows
    return cur.execute(sql, tuple(args)).fetchall()


def _has(conn: sqlite3.Connection, table: str, *cols: str) -> bool:
    return set(cols) <= {r[1] for r in _q(conn, f"PRAGMA table_info({table})")} if cols else bool(_q(conn, f"PRAGMA table_info({table})"))


def _in(vals: list) -> str:
    return ",".join("?" * len(vals))


def _parts(vals: Iterable) -> Iterable[list]:
    vals = sorted(vals)
    return (vals[i:i + _PART] for i in range(0, len(vals), _PART))


def visit_no(value: Any) -> int | None:
    """EMA's visit number (its claim link) as the number it is; None for a value that is none, so no page fails on one."""
    if isinstance(value, bool) or isinstance(value, float) and not value.is_integer():
        return None
    if isinstance(value, (int, float)):
        return int(value)
    return int(value) if isinstance(value, str) and re.fullmatch(r"\s*-?[0-9]{1,18}\s*", value) else None


def _numbers(links: Iterable) -> set[int]:
    return {n for n in map(visit_no, links) if n is not None}


def starting_with(conn: sqlite3.Connection, text: str, limit: int = 500) -> list[str]:
    """The claim IDs that start with `text`, in order, at most `limit` from each table."""
    found: set[str] = set()
    for table, col in HELD:
        if text and _has(conn, table, col):
            found |= {str(r[0]) for r in _q(conn, f"SELECT DISTINCT {col} FROM {table} WHERE {col} >= ? AND {col} < ? ORDER BY {col} LIMIT ?",
                                            (text, text + "\uffff", limit))}
    if text and _has(conn, "ema_link_map", "bill", "claim_id"):         # by its bill: the claim ID has no index there
        bill = bill_of(text)
        found |= {str(r[0]) for r in _q(conn, "SELECT DISTINCT claim_id FROM ema_link_map WHERE bill >= ? AND bill < ? AND claim_id IS NOT NULL "
                                              "ORDER BY bill LIMIT ?", (bill, bill + "\uffff", limit)) if str(r[0]).startswith(text)}
    return sorted(found)


def of_bill(conn: sqlite3.Connection, bill: str) -> list[str]:
    """Every claim ID (submission) on file of one bill, the first one first."""
    return [x for x in starting_with(conn, bill, -1) if bill_of(x) == bill]


def sent(conn: sqlite3.Connection, bill: str) -> dict | None:
    """{'claim_id', 'payer', 'on'} of the bill's first send in the claim files, or None."""
    if not bill or not _has(conn, "claims_837", "patient_control_number", "payer_name", "bht_created"):
        return None
    got = [r for r in _q(conn, "SELECT bht_created, patient_control_number, payer_name FROM claims_837 WHERE patient_control_number >= ? "
                               "AND patient_control_number < ? AND bht_created IS NOT NULL ORDER BY bht_created, patient_control_number",
                         (bill, bill + "\uffff")) if bill_of(r[1]) == bill]
    return {"claim_id": got[0][1], "payer": got[0][2] or "", "on": str(got[0][0])[:10]} if got else None


# ------------------------------------------------------------------------------------------- a visit EMA gives no claim ID
def _said(conn: sqlite3.Connection, links: set[int]) -> tuple[dict[int, set[str]], set[int]]:
    """What EMA's own reports say of these visits: ({visit: its claim IDs}, the visits its payments tie to several claims)."""
    said: dict[int, set[str]] = defaultdict(set)
    several: set[int] = set()
    for table in SAID:
        if not links or not _has(conn, table, "link", "claim_id"):
            continue
        clash = "COALESCE(conflict, 0)" if table == "ema_link_map" else "0"
        for part in _parts(links):
            for link, cid, two in _q(conn, f"SELECT DISTINCT link, claim_id, {clash} FROM {table} WHERE link IN ({_in(part)})", part):
                if two:
                    several.add(link)
                elif cid:
                    said[link].add(str(cid))
    return said, several


def _own(link: int, said: dict[int, set[str]], several: set[int]) -> set[str]:
    """The claim IDs EMA's reports give the visit where they are one claim's, else none."""
    ids = said.get(link) or set()
    return ids if link not in several and len({bill_of(x) for x in ids}) == 1 else set()


def by_link(conn: sqlite3.Connection, links: Iterable[Any]) -> dict[int, str]:
    """{EMA's visit number: its claim ID}, only where one claim is meant."""
    want = _numbers(links)
    said, several = _said(conn, want)
    out = {k: min(_own(k, said, several)) for k in said if _own(k, said, several)}
    out.update(_from_the_claim_files(conn, want - set(said) - several))
    return out


def _can_read_sends(conn: sqlite3.Connection) -> bool:
    return (_has(conn, "ema_lines", "link", "svc", "cpt", "person", "charges")
            and _has(conn, "claims_837", "claim_837_key", "patient_control_number", "person_key", "service_date")
            and _has(conn, "lines_837", "claim_837_key", "patient_control_number", "procedure_code", "charge_cents", "service_date"))


class _Patient:
    """One patient's visits in EMA and the claims we sent for them, each with its (day, code, charge) lines."""

    def __init__(self, conn: sqlite3.Connection, person: Any) -> None:
        center = "COALESCE(facility, 0)" if _has(conn, "ema_lines", "facility") else "0"
        self.visits: dict[int, set] = defaultdict(set)
        self.center: set[int] = set()                   # the surgery center's visits, whose claims carry an F
        for link, svc, cpt, charges, own in _q(conn, f"SELECT link, svc, cpt, charges, {center} FROM ema_lines WHERE person = ?", (person,)):
            if visit_no(link) is not None:
                self.visits[visit_no(link)].add((svc, cpt, charges))
                if own:
                    self.center.add(visit_no(link))
        self.sends: dict[str, set] = defaultdict(set)
        self.number: dict[str, str] = {}
        # by the claim ID as well as the key: lines_837 has an index on the ID only
        for key, cid, svc, cpt, cents in _q(conn, """SELECT k.claim_837_key, l.patient_control_number, COALESCE(l.service_date, k.service_date),
                                                            l.procedure_code, l.charge_cents
                                                     FROM claims_837 k JOIN lines_837 l
                                                       ON l.patient_control_number = k.patient_control_number AND l.claim_837_key = k.claim_837_key
                                                     WHERE k.person_key = ?""", (person,)):
            self.sends[key].add((svc, cpt, cents))
            self.number[key] = str(cid)

    def held(self, link: int, bill: str | None = None) -> dict[str, set]:
        """{bill: the visit's lines it holds}, of each send (of the one bill asked for) that bills no code the visit lacks."""
        mine = self.visits.get(link) or set()
        codes = {code for _day, code, _cents in mine}
        out: dict[str, set] = defaultdict(set)
        for key, lines in self.sends.items():
            of = bill_of(self.number[key])
            if (bill is None or of == bill) and mine & lines and {code for _day, code, _cents in lines} <= codes \
                    and is_facility_claim(self.number[key]) == (link in self.center):
                out[of] |= mine & lines
        return out

    def first(self, link: int, bill: str) -> str:
        """The bill's first submission among the sends that hold a line of the visit."""
        return min(cid for key, cid in self.number.items() if bill_of(cid) == bill and self.sends[key] & self.visits[link])


def _from_the_claim_files(conn: sqlite3.Connection, links: set[int]) -> dict[int, str]:
    """The claim we sent that holds the visit's patient, day, codes and charges: all of its lines, or some where no claim
    holds all. One such claim is the answer (its first submission), unless another visit fits it as well; two are none."""
    if not links or not _can_read_sends(conn):
        return {}
    person: dict[int, set] = defaultdict(set)
    for part in _parts(links):
        for link, who in _q(conn, f"SELECT DISTINCT link, person FROM ema_lines WHERE person IS NOT NULL AND link IN ({_in(part)})", part):
            person[link].add(who)
    known: dict[Any, _Patient] = {}
    out = {}
    for link, who in person.items():
        if len(who) != 1:
            continue
        [p] = who
        if p not in known:
            known[p] = _Patient(conn, p)
        mine = {b: x for b, x in known[p].held(link).items() if not _another_visits(conn, b, link)}
        whole = [b for b, x in mine.items() if len(x) == len(known[p].visits[link])]
        one = whole or list(mine)
        if len(one) == 1 and not _fits_another(conn, known[p], one[0], link, len(mine[one[0]])):
            out[link] = known[p].first(link, one[0])
    return out


def _fits_another(conn: sqlite3.Connection, patient: _Patient, bill: str, link: int, lines: int) -> bool:
    """Another visit of the patient, one EMA gives no single claim of its own, holds as many of the claim's lines."""
    others = {x for x in patient.visits if x != link and len(patient.held(x, bill).get(bill) or ()) >= lines}
    said, several = _said(conn, others)
    return any(not _own(x, said, several) for x in others)


def _another_visits(conn: sqlite3.Connection, bill: str, link: int) -> bool:
    """EMA ties the bill to another visit: a payment, its A/R report, now or once, or a line of its Production report."""
    if _has(conn, "ema_link_map", "bill", "link") \
            and _q(conn, "SELECT 1 FROM ema_link_map WHERE bill = ? AND link <> ? AND COALESCE(conflict, 0) = 0 LIMIT 1", (bill, link)):
        return True
    return any(bill_of(cid) == bill for table in ("ema_ar", "ema_lines", "ema_claim_links") if _has(conn, table, "claim_id", "link")
               for (cid,) in _q(conn, f"SELECT DISTINCT claim_id FROM {table} WHERE claim_id >= ? AND claim_id < ? AND link <> ?",
                                (bill, bill + "\uffff", link)))


def links_of(conn: sqlite3.Connection, bill: str) -> set[int]:
    """EMA's visit numbers of one bill: those EMA's reports tie to it and to no other claim, and those the claim file does
    (by_link)."""
    ids = of_bill(conn, bill)
    found: set[int] = set()
    if bill and _has(conn, "ema_link_map", "bill", "link"):
        found |= _numbers(r[0] for r in _q(conn, "SELECT link FROM ema_link_map WHERE bill = ?", (bill,)))
    for table in ("ema_ar", "ema_lines", "ema_claim_links"):
        if ids and _has(conn, table, "claim_id", "link"):
            found |= _numbers(r[0] for r in _q(conn, f"SELECT DISTINCT link FROM {table} WHERE claim_id IN ({_in(ids)})", ids))
    if ids and _can_read_sends(conn):
        found |= _numbers(r[0] for r in _q(conn, f"""SELECT DISTINCT e.link FROM claims_837 k
                                                     JOIN lines_837 l ON l.patient_control_number = k.patient_control_number AND l.claim_837_key = k.claim_837_key
                                                     JOIN ema_lines e ON e.person = k.person_key AND e.svc = COALESCE(l.service_date, k.service_date)
                                                       AND e.cpt = l.procedure_code AND e.charges = l.charge_cents
                                                     WHERE k.patient_control_number IN ({_in(ids)}) AND k.person_key IS NOT NULL""", ids))
    return {link for link, cid in by_link(conn, found).items() if bill_of(cid) == bill}
