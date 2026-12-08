"""The practice's collections: its money by the month EMA posted it and by payer, and EMA's A/R by age (the Results tab's
Collections panel, GET /api/collections, and Ask's collections tool, remitwatch/ask_collections.py).

From EMA's Production report, as the posting ledger sums it into the store (ema_ledger._months writes ema_months: money by
posted month and EMA payer), for each posted month and each payer group: charges (services, and products: codes that are
neither CPT nor HCPCS, such as items sold at the desk), what insurers paid, what patients paid, the two together
(collected), the contractual adjustments, and what was written off by the payer's reason, late filing apart. The
adjustments are split the way selfcheck's conservation check splits them (the owner's rule 1): a routine reason
(ema_ledger.ROUTINE_CLASSES: CO-45 and the other reasons detect.IGNORE_CARCS holds, group PR, EMA's own adjustments such as
Small Balance, or no reason at all) is contractual; every other reason is written off, by its class
(ema_ledger.reason_class). Each stored row lands in exactly one figure by its own rule, and the figures add up to what EMA
posted to the cent (reconciled: a row no rule places, or pieces that do not add up, is a gap with its amount, never a
silent drop). reconcile_ledger sums the same figures afresh from the posting ledger's own postings and compares them to the
cent, where the ledger is open (a server's cycle; the tests); the panel shows what the cycle's own money checks found
(meta selfcheck:money).

From EMA's A/R report (ema_ar: the current snapshot of each service year): the A/R by age, from each line's aging date to
the day its report was pulled (0 to 30, 31 to 60, 61 to 90, 91 to 120 and over 120 days), by party (insurance, patient) and
by payer group. A line holds what the A/R holds open on it: its open amount, or for a denied line EMA lists at $0, its
denial amount (exposure_cents, as the Data tab's "A/R accounted for" counts it). A credit and a line with no aging date are
counted apart, so the age bands, the lines with no aging date and the credits add up to the total to the cent.

With the reports' as-of dates and whether each is stale (ema_checks.freshness: Production older than 14 days, the A/R older
than 8). A figure that cannot be had is said in words, never shown as zero: a host that does not read EMA's Production
report (the serverless site reads only the A/R: ema_reports.switch), no report read yet, months outside what the reports
hold. Summaries by month, payer group, party and age band only: never a ledger line, a payment or an A/R row (they carry
claim ids, check numbers and keyed names). Patient payments by clinician cannot be had: EMA's postings carry no clinician.

Reads the store or the dashboard's copy of it (both hold ema_months, ema_ar, the reports' catalog and meta whole), so both
hosts show the same figures. Writes nothing.
"""
from __future__ import annotations

import calendar
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any, Callable

MONTH_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"          # the same as api.MONTH_PATTERN: plain digits only
_MONTH = re.compile(MONTH_PATTERN)
_MONTH_GLOB = "month GLOB '[0-9][0-9][0-9][0-9]-0[1-9]' OR month GLOB '[0-9][0-9][0-9][0-9]-1[0-2]'"   # MONTH_PATTERN in SQL
SPAN_MONTHS = 13            # the default: this month and the twelve before it, so a month stands beside the same month a year earlier
NO_PAYER = "No payer named"     # a posting with no payer (the conservation check's own words)
TIMELY = "timely"

# the figures of one month or payer, in cents, and the page's words for each
FIELDS = ("charges_cents", "products_cents", "ins_paid_cents", "pat_paid_cents", "collected_cents", "contractual_cents",
          "written_off_cents", "late_filing_cents", "adjustments_cents")
WORDS = {"charges": "Charges", "products": "Products", "insurance_paid": "Insurance paid", "patient_paid": "Patient paid",
         "collected": "Collected", "contractual": "Contractual", "written_off": "Written off", "late_filing": "Late filing"}

# the stored measures (ema_ledger._months) and the figure each lands in; the classed adjustments land by their class
SIMPLE = {"ins_paid": "ins_paid_cents", "pat_paid": "pat_paid_cents", "charges": "charges_cents", "product": "products_cents",
          "contractual_routine": "contractual_cents"}
CLASSED = ("contractual_denial", "noncontractual")      # detail: the reason class
CROSS_CHECK = ("timely",)                               # the stored late-filing total: compared with its pieces, never added
SAME_MONEY_AGAIN = ("denial_code", "no835")             # the denials again by code, the insurance payments again by cause

# the A/R's age bands, by days from the aging date to the day the report was pulled
BANDS = (("d0_30", "0 to 30 days", 30), ("d31_60", "31 to 60 days", 60), ("d61_90", "61 to 90 days", 90),
         ("d91_120", "91 to 120 days", 120), ("d121_plus", "Over 120 days", None))
APART = (("no_aging_date", "No aging date"), ("credits", "Credits (below zero)"))
BAND_LABELS = {k: label for k, label, _days in BANDS} | dict(APART)
PARTIES = {"insurance": "Insurance", "patient": "Patients"}

AR_WINDOW_WORDS = ("This A/R export lists only lines with activity in the last 30 days, denied lines and lines with no aging "
                   "date, so the older bands hold only denied lines. Ask EMA support for the A/R report with every aging "
                   "bucket (or a Total A/R column) and no 30-day limit.")
CLINICIAN_WORDS = ("Patient payments by clinician cannot be had: EMA's Production postings carry no clinician. What insurers "
                   "paid on each clinician's services is on the Providers tab.")
BASIS = ("From EMA's Production report: what EMA posted in each month, by payer as EMA posted it (patient payments under "
         "Patient). Charges include products (codes that are neither CPT nor HCPCS, such as items sold at the desk). "
         "Collected is insurance paid plus patient paid. Contractual is the payers' routine reductions (CO-45 and the like) "
         "and EMA's own adjustments such as Small Balance; written off is every adjustment for a payer's denial reason, late "
         "filing among them.")
AR_BASIS = ("From EMA's A/R report: each line's open amount, or for a denied line EMA lists at $0, its denial amount, as the "
            "Data tab's A/R accounted for counts it. A line's age runs from its aging date to the day the report was pulled.")


# ------------------------------------------------------------------------------------------------------------ helpers
def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _meta(conn: sqlite3.Connection, key: str) -> Any:
    """A value the run stored (JSON), or None; one that is not JSON is logged as a fault and read as none."""
    if not _table(conn, "meta"):
        return None
    r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if not r or r[0] is None:
        return None
    try:
        return json.loads(r[0])
    except ValueError as exc:
        from .runlog import caught
        caught(exc, "collections.meta", level="warning")
        return None


def _today(today: str | None = None) -> str:
    from . import runtime
    return str(today or runtime.practice_today())[:10]


def _shift(month: str, n: int) -> str:
    """The month n months after `month` (n may be negative)."""
    y, m = int(month[:4]), int(month[5:7])
    k = y * 12 + (m - 1) + n
    return f"{k // 12:04d}-{k % 12 + 1:02d}"


def _long(day: Any) -> str:
    """A day as the pages write it: Dec 5, 2026."""
    try:
        d = date.fromisoformat(str(day)[:10])
    except (TypeError, ValueError):
        return str(day or "")
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def _month_words(month: str) -> str:
    """A month as the pages write it: November 2026."""
    try:
        return date(int(month[:4]), int(month[5:7]), 1).strftime("%B %Y")
    except (TypeError, ValueError):
        return str(month)


def _days_between(a: Any, b: Any) -> int | None:
    try:
        return (date.fromisoformat(str(b)[:10]) - date.fromisoformat(str(a)[:10])).days
    except (TypeError, ValueError):
        return None


def _n(n: int, one: str, many: str | None = None) -> str:
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def class_words() -> dict:
    """The words for each reason class of a write-off: the ones EMA's denial items use (ema_checks._CLASS_WORDS)."""
    from .ema_checks import _CLASS_WORDS
    return dict(_CLASS_WORDS)


def routine_classes() -> tuple:
    from .ema_ledger import ROUTINE_CLASSES
    return tuple(ROUTINE_CLASSES)


def span(month_from: str | None = None, month_to: str | None = None, *, today: str | None = None) -> tuple[str, str]:
    """The months asked for (YYYY-MM): by default this month and the twelve before it; a span written backwards is turned
    round. ValueError for anything that is not a month."""
    for m in (month_from, month_to):
        if m is not None and m != "" and not _MONTH.fullmatch(str(m)):
            raise ValueError("Months are written YYYY-MM, e.g. 2026-01.")
    b = month_to or _today(today)[:7]
    # the default start: twelve months back, never before the first month there is (a span ending in the year 0000 starts
    # at 0000-01, never at a month written "-001-01")
    a = month_from or _shift(b, -min(SPAN_MONTHS - 1, int(b[:4]) * 12 + int(b[5:7]) - 1))
    return (a, b) if a <= b else (b, a)


def _grouper(conn: sqlite3.Connection) -> Callable[[Any], str]:
    """An EMA payer name's payer group, as every EMA page groups it (ema_reports.payer_group_of); no name is NO_PAYER."""
    from . import ema_reports as er
    cache: dict = {}

    def group(name: Any) -> str:
        if name not in cache:
            if not name:
                cache[name] = NO_PAYER
            else:
                try:
                    cache[name] = er.payer_group_of(conn, str(name))[0]
                except Exception as exc:        # noqa: BLE001  (an unreadable name is no group: logged, never shown as itself)
                    from .runlog import caught
                    caught(exc, "collections.payer_group", level="warning")
                    cache[name] = "Unknown"
        return cache[name]
    return group


# ------------------------------------------------------------------------------------------------------- the months
def _blank() -> dict:
    return {"charges_cents": 0, "products_cents": 0, "ins_paid_cents": 0, "pat_paid_cents": 0, "contractual_cents": 0,
            "late_filing_cents": 0, "written_off": Counter(), "source_adjustments_cents": 0, "stored_late_filing_cents": 0}


def _place(cell: dict, cls: Any, cents: int, routine: tuple) -> None:
    """An adjustment's money in the one figure its reason class decides (selfcheck._conservation's split)."""
    c = str(cls or "none")
    if c in routine:
        cell["contractual_cents"] += cents
    elif c == TIMELY:
        cell["late_filing_cents"] += cents
    else:
        cell["written_off"][c] += cents


def _cells(conn: sqlite3.Connection, a: str | None = None, b: str | None = None) -> tuple[dict, list[dict]]:
    """{(posted month, payer group): cell} from ema_months, and the stored rows no rule places (each a gap with its
    amount). Every row lands in one figure, by its measure (and a classed adjustment by its class)."""
    cells: dict = defaultdict(_blank)
    unplaced: list[dict] = []
    if not _table(conn, "ema_months"):
        return cells, unplaced
    group = _grouper(conn)
    routine = routine_classes()
    where = "measure NOT IN (" + ", ".join(f"'{m}'" for m in SAME_MONEY_AGAIN) + ")"
    args: tuple = ()
    if a and b:
        where, args = where + " AND month BETWEEN ? AND ?", (a, b)
    for month, payer, measure, detail, cents in conn.execute(
            f"SELECT month, payer, measure, detail, SUM(COALESCE(cents, 0)) FROM ema_months WHERE {where} GROUP BY 1, 2, 3, 4", args):
        cents = int(cents or 0)
        key = (str(month or ""), group(payer))
        if not _MONTH.fullmatch(key[0]):
            if cents:
                unplaced.append({"month": key[0][:10], "payer": key[1], "what": "stored under a month this page cannot read",
                                 "cents": cents})
            continue
        c = cells[key]
        if measure in SIMPLE:
            c[SIMPLE[measure]] += cents
            if measure == "contractual_routine":
                c["source_adjustments_cents"] += cents
        elif measure in CLASSED:
            _place(c, detail, cents, routine)
            c["source_adjustments_cents"] += cents
        elif measure in CROSS_CHECK:
            c["stored_late_filing_cents"] += cents
        elif cents:
            unplaced.append({"month": key[0], "payer": key[1], "what": f"stored as {str(measure)[:40]}", "cents": cents})
    return cells, unplaced


def _row(cell: dict) -> dict:
    """A cell as the page shows it: cents, the written-off part by reason (late filing apart), adding up."""
    wo = cell["written_off"]
    written = sum(wo.values()) + cell["late_filing_cents"]
    return {"charges_cents": cell["charges_cents"] + cell["products_cents"], "products_cents": cell["products_cents"],
            "ins_paid_cents": cell["ins_paid_cents"], "pat_paid_cents": cell["pat_paid_cents"],
            "collected_cents": cell["ins_paid_cents"] + cell["pat_paid_cents"], "contractual_cents": cell["contractual_cents"],
            "written_off_cents": written, "late_filing_cents": cell["late_filing_cents"],
            "adjustments_cents": cell["contractual_cents"] + written,
            "by_reason": sorted(({"reason": k, "cents": v} for k, v in wo.items() if v), key=lambda r: (-r["cents"], r["reason"]))}


def _merge(into: dict, cell: dict) -> None:
    for k, v in cell.items():
        if k == "written_off":
            into["written_off"].update(v)
        else:
            into[k] += v


def _gaps(cells: dict) -> list[dict]:
    """The cells whose figures do not add up to what was stored: the adjustments placed against the adjustments stored, and
    the late filing placed against the late-filing total the ledger summed on its own."""
    out = []
    for (month, payer), c in sorted(cells.items()):
        placed = c["contractual_cents"] + c["late_filing_cents"] + sum(c["written_off"].values())
        if placed != c["source_adjustments_cents"]:
            out.append({"month": month, "payer": payer, "what": "adjustments placed against stored",
                        "cents": c["source_adjustments_cents"] - placed})
        if c["late_filing_cents"] != c["stored_late_filing_cents"]:
            out.append({"month": month, "payer": payer, "what": "late filing against its stored total",
                        "cents": c["stored_late_filing_cents"] - c["late_filing_cents"]})
    return out


def _whole_months(lo: str, hi: str) -> list[str]:
    """The months that lie wholly between two days (YYYY-MM-DD), first to last."""
    try:
        a, b = date.fromisoformat(lo[:10]), date.fromisoformat(hi[:10])
    except ValueError:
        return []
    m = f"{a.year:04d}-{a.month:02d}" if a.day == 1 else _shift(f"{a.year:04d}-{a.month:02d}", 1)
    out = []
    while len(out) < 1200:
        y, mo = int(m[:4]), int(m[5:7])
        if date(y, mo, calendar.monthrange(y, mo)[1]) > b:
            break
        out.append(m)
        m = _shift(m, 1)
    return out


def _coverage(conn: sqlite3.Connection, as_of: str | None) -> dict:
    """What the Production reports on file hold, in words, by month (never a day of one claim): the first month of service
    their service-date exports cover (the ledger's retention counted), and the months a posted-date export holds whole."""
    from . import ema_ledger as el
    from . import ema_reports as er
    boxes = (er.coverage(conn).get("production") or []) if _table(conn, "ema_ar") and _table(conn, "ema_report_files") else []
    svc = [str(b.get("svc_lo") or "")[:10] for b in boxes if b.get("scope") != "posted" and b.get("svc_lo")]
    first = min(svc) if svc else None
    if first and as_of:
        try:
            cut = (date.fromisoformat(str(as_of)[:10]) - timedelta(days=el.retain_days())).isoformat()
        except ValueError:
            cut = None
        if cut and cut > first:
            first = cut         # the ledger keeps this many days of service before its newest posting (ema_ledger.retain)
    whole: set = set()
    for b in boxes:
        if b.get("scope") == "posted" and b.get("posted_lo") and b.get("posted_hi"):
            whole.update(_whole_months(str(b["posted_lo"]), str(b["posted_hi"])))
    parts = []
    month = first[:7] if first and _MONTH.fullmatch(first[:7]) else None
    if month:
        parts.append(f"They hold the postings for services from {_month_words(month)} on: a month's postings for older "
                     "services are not in EMA's reports here, so the first months hold less than EMA posted in them.")
    runs: list[list[str]] = []
    for m in sorted(whole):                 # the months held whole, in unbroken runs (two exports may leave a gap)
        if runs and _shift(runs[-1][-1], 1) == m:
            runs[-1].append(m)
        else:
            runs.append([m])
    if runs:
        said = [_month_words(r[0]) if len(r) == 1 else f"{_month_words(r[0])} to {_month_words(r[-1])}" for r in runs]
        parts.append(f"In {', '.join(said[:-1]) + ' and ' + said[-1] if len(said) > 1 else said[0]}, every posting is in, "
                     "whatever its service date.")
    return {"services_from": month, "words": " ".join(parts)}


def _production(conn: sqlite3.Connection, fr: dict, a: str, b: str) -> dict:
    """Whether the months can be had on this host, the Production report's as-of date and age, and what the months hold."""
    from . import ema_reports as er
    as_of, days = fr.get("production_as_of"), fr.get("production_days")
    out: dict = {"available": False, "as_of": as_of, "days": days, "stale": False, "stale_words": "", "why": "",
                 "first_month": None, "last_month": None, "services_from": None, "coverage_words": "", "outside_words": ""}
    have = _table(conn, "ema_months") and conn.execute(
        "SELECT 1 FROM ema_months WHERE measure NOT IN ('denial_code', 'no835') LIMIT 1").fetchone() is not None
    if not have:
        if not er.reads("production"):
            out["why"] = ("This site reads EMA's A/R report only, not its Production report, so it cannot show the practice's "
                          "money by month. The practice's server reads the Production report and shows these figures.")
        elif as_of:
            out["why"] = "EMA's Production report is on file: the next analysis run sums it up for these figures."
        else:
            out["why"] = ("No Production report from EMA has been read yet. Put EMA's Production report in the folder (the "
                          "Upload page says how), then run the analysis.")
        return out
    lo, hi = conn.execute(f"""SELECT MIN(month), MAX(month) FROM ema_months WHERE measure NOT IN ('denial_code', 'no835')
                              AND ({_MONTH_GLOB})""").fetchone()
    if not lo:
        out["why"] = "EMA's Production report on file holds no posting with a month this page can read."
        return out
    cov = _coverage(conn, as_of)
    out.update(available=True, first_month=lo, last_month=hi, services_from=cov["services_from"], coverage_words=cov["words"])
    if days is not None and not fr.get("production_fresh"):
        out.update(stale=True, stale_words=(f"EMA's Production report is {_n(days, 'day')} old (its newest posting is from "
                                            f"{_long(as_of)}): money posted since then is not in these figures."))
    if a < lo or b > hi:
        out["outside_words"] = (f"EMA's reports here hold the months from {_month_words(lo)} to {_month_words(hi)}: the months "
                                "asked for outside them are not shown.")
    return out


def _partial(month: str, as_of: str | None) -> bool:
    """Whether the report's newest posting falls inside the month before its last day: the month is still filling."""
    if not as_of or str(as_of)[:7] != month:
        return False
    try:
        d = date.fromisoformat(str(as_of)[:10])
    except ValueError:
        return False
    return d.day < calendar.monthrange(d.year, d.month)[1]


def _months_part(conn: sqlite3.Connection, a: str, b: str, prod: dict) -> dict:
    """The months of the span the reports hold (newest first: a month with nothing posted in it shows its zeros), the
    payers over them and their totals; none when no month of the span is in the reports (said in outside_words)."""
    lo, hi = max(a, prod["first_month"]), min(b, prod["last_month"])
    if lo > hi:
        return {"months": [], "payers": [], "totals": None, "gaps": []}
    cells, unplaced = _cells(conn, lo, hi)
    by_month: dict = defaultdict(_blank)
    by_payer: dict = defaultdict(_blank)
    total = _blank()
    for (month, payer), c in cells.items():
        _merge(by_month[month], c)
        _merge(by_payer[payer], c)
        _merge(total, c)
    months = []
    m = hi
    while lo <= m and len(months) < 1200:
        row = dict(_row(by_month.get(m) or _blank()), month=m, partial=_partial(m, prod["as_of"]))
        months.append(row)
        m = _shift(m, -1)
    payers = [dict(_row(c), payer=p) for p, c in by_payer.items()]
    payers.sort(key=lambda r: (-r["collected_cents"], -r["charges_cents"], r["payer"]))
    gaps = unplaced + _gaps(cells)
    return {"months": months, "payers": payers, "totals": _row(total), "gaps": gaps}


# ------------------------------------------------------------------------------------------------------------ the A/R
_AGE = "julianday(substr(as_of, 1, 10)) - julianday(substr(aging_date, 1, 10))"
# a day SQLite would quietly move (julianday reads Feb 30 as Mar 2) is no day: the day its julian day names must be the day
# as written (date(julianday(...)) on every SQLite; date() alone hands Feb 30 back unchanged on 3.40, Vercel's)
_NO_DAY = "({0} IS NULL OR date(julianday(substr({0}, 1, 10))) IS NOT substr({0}, 1, 10))"
_BAND_SQL = ("CASE WHEN COALESCE(exposure_cents, 0) < 0 THEN 'credits' "
             f"WHEN {_NO_DAY.format('aging_date')} OR {_NO_DAY.format('as_of')} THEN 'no_aging_date' "
             + " ".join(f"WHEN {_AGE} <= {days} THEN '{k}'" for k, _label, days in BANDS if days is not None)
             + f" ELSE '{BANDS[-1][0]}' END")
_PARTY_SQL = "CASE WHEN lower(COALESCE(party, '')) LIKE 'insur%' THEN 'insurance' ELSE 'patient' END"


def _ar_blank() -> dict:
    return {"total_cents": 0, "lines": 0, "denied_cents": 0, "bands": {k: 0 for k in BAND_LABELS},
            "band_lines": {k: 0 for k in BAND_LABELS}}


def _ar(conn: sqlite3.Connection, fr: dict) -> dict:
    """EMA's A/R by party and payer group, in age bands that add up to the total to the cent."""
    from . import ema_reports as er
    out: dict = {"available": False, "as_of": fr.get("ar_as_of"), "days": fr.get("ar_days"), "stale": False,
                 "stale_words": "", "why": "", "window_30": False, "window_words": "", "snapshots": [],
                 "bands": [{"key": k, "label": v} for k, v in BAND_LABELS.items()], "by_party": [], "by_payer": [],
                 "adds_up": True, "data_tab": None, "basis": AR_BASIS}
    if not _table(conn, "ema_ar") or conn.execute("SELECT 1 FROM ema_ar LIMIT 1").fetchone() is None:
        out["why"] = ("This site does not read EMA's A/R report." if not er.reads("ar_report") else
                      "No A/R report from EMA has been read yet. Put EMA's A/R report in the folder (the Upload page says how).")
        return out
    out["available"] = True
    party: dict = defaultdict(_ar_blank)
    payer: dict = defaultdict(_ar_blank)
    for who, grp, band, denied, n, cents in conn.execute(
            f"""SELECT {_PARTY_SQL}, COALESCE(NULLIF(payer_group, ''), 'Unknown'), {_BAND_SQL},
                       COALESCE(status_class, '') = 'denied', COUNT(*), SUM(COALESCE(exposure_cents, 0))
                FROM ema_ar WHERE COALESCE(exposure_cents, 0) <> 0 GROUP BY 1, 2, 3, 4"""):
        for cell in (party[who], payer[(who, grp)]):
            cell["total_cents"] += int(cents or 0)
            cell["lines"] += int(n or 0)
            cell["bands"][band] += int(cents or 0)
            cell["band_lines"][band] += int(n or 0)
            if denied:
                cell["denied_cents"] += int(cents or 0)
    out["by_party"] = [dict(party[k], party=k, label=PARTIES[k]) for k in PARTIES if k in party]
    out["by_payer"] = sorted((dict(c, party=k[0], payer=k[1]) for k, c in payer.items()),
                             key=lambda r: (r["party"] != "insurance", -r["total_cents"], r["payer"]))
    out["adds_up"] = all(sum(r["bands"].values()) == r["total_cents"] for r in out["by_party"] + out["by_payer"])
    years = (er.coverage(conn).get("ar") or {}) if _table(conn, "ema_report_files") else {}
    out["snapshots"] = [{"year": y, "as_of": v.get("as_of"), "lines": v.get("rows")} for y, v in sorted(years.items(), reverse=True)]
    if any((v or {}).get("aging_window") == 30 for v in years.values()):
        out.update(window_30=True, window_words=AR_WINDOW_WORDS)
    said = []
    if out["days"] is not None and not fr.get("ar_fresh"):
        said.append(f"EMA's A/R report is {_n(out['days'], 'day')} old (pulled {_long(out['as_of'])}): balances paid or worked "
                    "since then still show here.")
    # each service year is the snapshot of the newest A/R that held it (ema_reports.apply_ar_snapshot): a year no newer pull
    # held is as old as its own pull, whatever the newest says
    from .ema_checks import AR_FRESH_DAYS
    t = fr.get("today") or _today()
    for y, v in sorted(years.items(), reverse=True):
        when = str((v or {}).get("as_of") or "")[:10]
        age = _days_between(when, t)
        if when and when != str(out["as_of"] or "")[:10] and age is not None and age > AR_FRESH_DAYS:
            said.append(f"The A/R for service year {y} was pulled {_long(when)}, {_n(age, 'day')} ago: its balances are as they "
                        "were then.")
    if said:
        out.update(stale=True, stale_words=" ".join(said))
    # the Data tab's "A/R accounted for" (ema_checks.ar_accounted, meta ema:ar_accounted) counts the same insurance lines
    w4 = _meta(conn, "ema:ar_accounted")
    if isinstance(w4, dict) and isinstance(w4.get("total"), dict) and w4.get("as_of") == out["as_of"]:
        mine = party["insurance"]["total_cents"] if "insurance" in party else 0
        out["data_tab"] = {"total_cents": int(w4["total"].get("cents") or 0),
                           "matches": int(w4["total"].get("cents") or 0) == mine}
    return out


# ------------------------------------------------------------------------------------------------------- the checks
def _checks(conn: sqlite3.Connection) -> list[dict]:
    """What the cycle's own money checks found with the posting ledger open (meta selfcheck:money): the store's EMA money
    against the ledger's (ledger_store: these months' charges and payments), and each service month's money adding up to
    its charges (money_conservation, the owner's rule 1). Their own words; none on a host that has not run them."""
    money = _meta(conn, "selfcheck:money")
    if not isinstance(money, dict):
        return []
    out = []
    for c in money.get("checks") or []:
        if isinstance(c, dict) and c.get("id") in ("ledger_store", "money_conservation"):
            out.append({"id": c["id"], "status": c.get("status"), "text": str(c.get("text") or "")[:300],
                        "at": money.get("at")})
    return out


# ---------------------------------------------------------------------------------------------------------- the page
def figures(conn: sqlite3.Connection, month_from: str | None = None, month_to: str | None = None, *,
            today: str | None = None) -> dict:
    """Everything the Collections panel shows (GET /api/collections), in cents: the months asked for (by default this month
    and the twelve before it) newest first, the payers over them, their totals, the A/R by age, the reports' as-of dates,
    whether each is stale, what cannot be had and why, and whether every figure adds up. ValueError for a bad month."""
    a, b = span(month_from, month_to, today=today)
    t = _today(today)
    fr: dict = {}
    if _table(conn, "ema_report_files") and _table(conn, "ema_ar"):
        from . import ema_checks as ec
        fr = ec.freshness(conn, t)
    prod = _production(conn, fr, a, b)
    out: dict = {"from": a, "to": b, "today": t, "basis": BASIS, "words": WORDS, "reasons": class_words(),
                 "production": prod, "months": [], "payers": [], "totals": None,
                 "reconciled": {"adds_up": True, "gaps": [], "words": ""}, "checks": _checks(conn),
                 "ar": _ar(conn, fr), "clinicians": CLINICIAN_WORDS}
    if prod["available"]:
        part = _months_part(conn, a, b, prod)
        gaps = part.pop("gaps")
        out.update(part)
        out["reconciled"] = {"adds_up": not gaps, "gaps": gaps[:50],
                             "words": ("Every dollar EMA posted in these months is in exactly one figure, and the figures add "
                                       "up to what was posted to the cent." if not gaps else
                                       f"{_n(len(gaps), 'figure')} {'does' if len(gaps) == 1 else 'do'} not add up to what "
                                       f"EMA posted: ${sum(abs(g['cents']) for g in gaps) / 100:,.2f} in all.")}
    return out


# ------------------------------------------------------------------------------------------- against the ledger itself
def ledger_cells(conn: sqlite3.Connection, lc: sqlite3.Connection) -> dict:
    """The same cells summed afresh from the posting ledger's own postings (every posting, by its posted month and its
    payer's group), each adjustment placed by its reason class as ema_ledger.reason_class reads it: what the store's
    figures must equal to the cent."""
    from .ema_ledger import reason_class
    group = _grouper(conn)
    routine = routine_classes()
    names = {i: n for i, n in lc.execute("SELECT id, name FROM names")}
    cells: dict = defaultdict(_blank)
    for month, payer, grp, code, kind, product, ins, pat, chg, con, non in lc.execute(
            """SELECT substr(posted, 1, 7), payer, grp, code, kind, (COALESCE(flags, 0) & 1) <> 0, SUM(COALESCE(ins_paid, 0)),
                      SUM(COALESCE(pat_paid, 0)), SUM(COALESCE(charges, 0)), SUM(COALESCE(contractual, 0)),
                      SUM(COALESCE(noncontractual, 0))
               FROM postings GROUP BY 1, 2, 3, 4, 5, 6"""):
        c = cells[(str(month or ""), group(names.get(payer) or ""))]
        c["ins_paid_cents"] += int(ins or 0)
        c["pat_paid_cents"] += int(pat or 0)
        c["products_cents" if product else "charges_cents"] += int(chg or 0)
        _place(c, reason_class(grp, code, names.get(kind)), int(con or 0) + int(non or 0), routine)
    return cells


def reconcile_ledger(conn: sqlite3.Connection, lc: sqlite3.Connection) -> dict:
    """The store's figures (every month) against a fresh sum of the posting ledger, figure by figure and reason by reason,
    to the cent: {'cells', 'off': [{month, payer, what, store_cents, ledger_cents}], 'cents', 'adds_up'}. A difference
    means the store's summaries are not the ledger's (a refresh that has not run since the ledger changed, or a rule that
    places money differently)."""
    store, unplaced = _cells(conn)
    led = ledger_cells(conn, lc)
    off = [{"month": u["month"], "payer": u["payer"], "what": u["what"], "store_cents": u["cents"], "ledger_cents": 0}
           for u in unplaced]
    for key in sorted(set(store) | set(led)):
        s, g = _row(store.get(key) or _blank()), _row(led.get(key) or _blank())
        for f in FIELDS:
            if s[f] != g[f]:
                off.append({"month": key[0], "payer": key[1], "what": f, "store_cents": s[f], "ledger_cents": g[f]})
        sr = {r["reason"]: r["cents"] for r in s["by_reason"]}
        gr = {r["reason"]: r["cents"] for r in g["by_reason"]}
        for r in sorted(set(sr) | set(gr)):
            if sr.get(r, 0) != gr.get(r, 0):
                off.append({"month": key[0], "payer": key[1], "what": f"written off: {r}", "store_cents": sr.get(r, 0),
                            "ledger_cents": gr.get(r, 0)})
    return {"cells": len(set(store) | set(led)), "off": off, "cents": sum(abs(o["store_cents"] - o["ledger_cents"]) for o in off),
            "adds_up": not off}
