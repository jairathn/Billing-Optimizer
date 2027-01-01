"""A claim the practice cancelled (a void, frequency 8): whether anything took its place.

A cancelled claim used to count as finished: the practice withdrew it, so nothing is left to work. The read of 31 Dec 2026 found services
that nobody had paid behind such claims: the insurer had taken its payment back, the practice had cancelled the claim, and no other claim
for the service was ever sent. So a cancelled claim is finished only where

  - EMA charges the service no more (a person took the charge off, or moved it), or its reports cannot tell: they hold no line of it, or
    are older than the cancellation; or
  - another claim of the same person holds the same service: the same day, code and part (26 or TC; a whole service holds its parts, and
    either part holds a whole one that was split), its newest send no cancellation. That claim is paid, waits for its answer, or has a row
    of its own.

  unreplaced(conn, asked)     which of these cancelled services nothing took the place of
  of(f), words(f)             the cancellation an item carries (its step is answer_steps._cancelled: bill the service again, as a new claim)

Read only. Every table is optional: the serverless copy and a store with no claim files or EMA reports hold a few of them.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Hashable

from . import claim_numbers
from .codes import component_of

# a claim that takes a cancelled one's place usually went out already or follows within days: EMA's report must be this much newer than the
# cancellation before a charge it still holds says that nothing did
GRACE_DAYS = 14


def _has(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def _holds(part: str, other: str) -> bool:
    """A claim for `other` of a code ('' the whole service, '26' or 'TC') holds a cancelled claim's `part` of it: the same part, the whole
    service for a part, and either part for a whole service, which was then split."""
    return part == other or not part or not other


def _still_charged(conn: sqlite3.Connection, bill: str, code: str, dos: str, since: str) -> list[tuple]:
    """EMA's lines of a cancelled claim's service that still hold its charge, by a report at least GRACE_DAYS newer than the cancellation."""
    live = [r for r in _ema_lines(conn, bill, code, dos) if _stands(r)]
    newest = (date.fromisoformat(since[:10]) + timedelta(days=GRACE_DAYS)).isoformat() if since else ""
    return live if live and max(str(r[4] or "")[:10] for r in live) >= newest else []


def _ema_lines(conn: sqlite3.Connection, bill: str, code: str, dos: str) -> list[tuple]:
    """EMA's lines of a bill's service: (link, person, status, charges, as of)."""
    q = "SELECT link, person, status, charges, as_of FROM ema_lines WHERE svc = ? AND cpt = ? AND "
    rows = conn.execute(q + "bill = ?", (dos, code, bill)).fetchall()
    for link in [] if rows else sorted(claim_numbers.links_of(conn, bill)):
        rows += conn.execute(q + "link = ?", (dos, code, link)).fetchall()
    return rows


def _stands(row: tuple) -> bool:
    """An EMA line that still holds its charge: neither voided nor charged back to nothing."""
    from .ema_reports import status_class
    return status_class(row[2]) != "void" and (row[3] or 0) > 0


def _off_in_ema(conn: sqlite3.Connection, bill: str, code: str, dos: str) -> bool:
    """A person took this claim's charge for the service off in EMA (every line of it)."""
    rows = _ema_lines(conn, bill, code, dos)
    return bool(rows) and not any(_stands(r) for r in rows)


def _sends(conn: sqlite3.Connection, persons: list, code: str, dos: str) -> dict[tuple, list]:
    """{(bill, the payer's place, insurer): [(day, is a cancellation, part, charge)]}: every send of a person's service in the claim files."""
    from .codes import normalize_payer
    from .detect import bill_of
    out: dict[tuple, list] = defaultdict(list)
    for pk in persons:
        for pcn, on, freq, role, payer, mods, charge in conn.execute(
                """SELECT c.patient_control_number, c.bht_created, TRIM(COALESCE(c.frequency_code, '')), COALESCE(NULLIF(TRIM(c.payer_resp), ''), 'P'),
                          c.payer_name, l.modifiers, l.charge_cents
                   FROM claims_837 c JOIN lines_837 l ON l.patient_control_number = c.patient_control_number AND l.claim_837_key = c.claim_837_key
                   WHERE c.person_key = ? AND l.procedure_code = ? AND COALESCE(l.service_date, c.service_date) = ?""", (pk, code, dos)):
            if on and pcn:
                out[(bill_of(pcn), role, normalize_payer(payer)[0] if payer else "")].append((str(on)[:10], freq == "8", component_of(mods), charge or 0))
    return out


def unreplaced(conn: sqlite3.Connection, asked: dict[Hashable, tuple]) -> set:
    """Of the services of claims the practice cancelled, {key: (bill, code, date of service, part, the day it was cancelled or None)}, the keys of
    those EMA still charges while no other claim of the person holds them (the module's own words)."""
    if not asked or not _has(conn, "ema_lines") or not _has(conn, "claims_837") or not _has(conn, "lines_837"):
        return set()
    out = set()
    for key, (bill, code, dos, part, since) in asked.items():
        code, dos, part = str(code or ""), str(dos or "")[:10], part or ""
        mine = _still_charged(conn, bill, code, dos, str(since or "")) if bill and code and dos else []
        if not mine:
            continue
        persons = {r[1] for r in mine if r[1] is not None} | {r[0] for r in conn.execute(
            "SELECT DISTINCT person_key FROM claims_837 WHERE patient_control_number >= ? AND patient_control_number < ? AND person_key IS NOT NULL", (bill, bill + "~"))}
        sends = _sends(conn, sorted(persons, key=str), code, dos)
        if not any(k[0] == bill for k in sends):
            continue                    # (the claim files do not name this person, so they cannot show what else was sent for them)
        gone = {k for k, xs in sends.items() if max(xs, key=lambda x: (x[0], x[1]))[1]}           # (sent and cancelled the same day: cancelled)
        roles = {k[1] for k in gone if k[0] == bill} or {"P"}
        taken_off = {b for b in {k[0] for k in sends} - {bill} if _off_in_ema(conn, b, code, dos)}
        gone |= {k for k in sends if k[0] in taken_off}             # (cancelled in EMA with no cancellation sent: no claim of it goes on)
        if any(_holds(part, x[2]) for k, xs in sends.items() if k not in gone and k[1] in roles for x in xs if not x[1]):
            continue
        prices: dict[str, set] = defaultdict(set)
        for xs in sends.values():
            for x in xs:
                prices[x[2]].add(x[3])
        if _charged_beside(conn, mine, persons, code, dos, part, {k[0] for k in sends}, prices):
            continue
        out.add(key)
    return out


def _charged_beside(conn: sqlite3.Connection, mine: list, persons: set, code: str, dos: str, part: str, known: set, prices: dict[str, set]) -> bool:
    """EMA holds another charge of the person's service on a visit whose claim is in no claim file (`known`: the bills that are): that charge took the
    cancelled one's place. EMA's reports name no modifier, so for one part of a service the price tells (`prices`: what each part was billed at): its
    own price, or one above any part's, the whole service's. The other part's charge takes no place of it."""
    links = {r[0] for r in mine}
    a_parts = max((p for k, ps in prices.items() if k for p in ps), default=0)
    for person in persons:
        for row in conn.execute("SELECT link, bill, status, charges FROM ema_lines WHERE person = ? AND svc = ? AND cpt = ?", (person, dos, code)).fetchall():
            if row[0] in links or not _stands(row):
                continue
            number = row[1] or claim_numbers.bill_of(claim_numbers.by_link(conn, [row[0]]).get(row[0]))
            if number not in known and (not part or row[3] in prices.get(part, ()) or row[3] in prices.get("", ()) or row[3] > a_parts):
                return True
    return False


def bare(conn: sqlite3.Connection, bill: str, code: str, dos: str, part: str = "", since: str | None = None) -> bool:
    """unreplaced, for one service of one claim."""
    return bool(unreplaced(conn, {0: (bill, code, dos, part, since)}))


RECLASS = "cancelled_bare"
LABEL = "Cancelled, and nothing billed in its place"


def hint(on: str | None) -> str:
    """The sentence of detection's reading of such an item (archive_rule, beside its label): `on`, the day it was cancelled."""
    from .states import day
    return ("You cancelled this claim" + (f" on {day(on)}" if on else "") + ", but EMA still charges the service and no other claim for it is on file. Bill it "
            "again as a new claim, or let it go if it was cancelled on purpose.")


def title(codes: list[str]) -> str:
    return f"{', '.join(codes) or 'Claim'}: you cancelled this claim, and nothing was billed in its place"


def of(f: dict[str, Any]) -> dict | None:
    """{'on': the day the practice cancelled the item's claim, None where no file gives it} for an item whose claim nothing took the place of, else None."""
    from .states import _ev
    rule = _ev(f).get("archive_rule")
    if not isinstance(rule, dict) or rule.get("reclass") != RECLASS:
        return None
    return {"on": max((str(p["date"])[:10] for p in rule.get("proof") or [] if isinstance(p, dict) and p.get("date")), default=None)}


def words(f: dict[str, Any]) -> str | None:
    """'you cancelled this claim on Nov 5, 2026', for a sentence about such an item, else None."""
    from .states import day
    got = of(f)
    return None if got is None else "you cancelled this claim" + (f" on {day(got['on'])}" if got["on"] else "")
