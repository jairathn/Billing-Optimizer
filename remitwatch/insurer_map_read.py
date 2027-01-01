"""What the insurer map says: every figure of the Insurers page, its meeting sheet and Ask, worked out from the imap_ tables.

One function for each request that insurer_map.py lists above its shapes (list, plan, code, who, lines, sheet). Each is given a
connection and what was asked, and answers with exactly the fields of the request's shape.

Nothing here writes, and nothing decides a price: the prices, Medicare's fees and the year's money are the tables' own. What is
worked out is what a price is held to (Medicare's fee, the practice's other insurers, one plan), what that makes in percent and
dollars, and the sums. The short payments are read from findings as they stand now, by the rule every list reads them by.

A build replaces all the tables at once. A caller that wants one map behind a whole answer holds a read transaction around the call
(api_insurers does).
"""
from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter, defaultdict
from datetime import date
from functools import cached_property, wraps

from . import actions, activity, appeals, detect, insurer_map as im, insurer_moves, insurer_names, mistakes, mpfs, runlog, runtime, states, usual_limit

# a comparison: its kind, the percent of Medicare's fee, the plan compared with
MEDICARE, OTHERS = ("medicare", 100, None), ("others", 100, None)
NOBODY, NOBODY_NAME = "unattributed", "No clinician named"      # the Providers tab's id for a line that names no clinician
STILL_RUNNING = "that run is not finished yet"      # beside insurer_map's BEHIND_STOPPED and BEHIND_PUT_OFF: the map is a run's last step
OPEN = ("work_now", "waiting")


class NotOnFile(LookupError):
    """The plan or insurer asked for is not in the newest figures. It is raised bare: what was asked may not reach a log."""


class NoChoice(ValueError):
    """The clinician or office asked for is none the practice has. Raised bare too."""


def _rows(conn: sqlite3.Connection, sql: str, params=()) -> list[dict]:
    """The rows as dicts, however the connection makes its own."""
    cur = conn.execute(sql, params)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur]


def _marks(values) -> str:
    return ", ".join("?" * len(values))


def _has(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)).fetchone() is not None


def _share(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def _shaped(shape: str, rows: list[dict]) -> list[dict]:
    """Each row with the shape's fields and no other."""
    return [{k: r[k] for k in im.SHAPES[shape]} for r in rows]


# ------------------------------------------------------------------------------------------------------- what every answer carries
def head(conn: sqlite3.Connection | None) -> dict:
    """The fields of Answer: whether there is a map to read, when it was made and of which months, and whether it is behind. The
    serverless site has none, whatever the connection."""
    out = {**dict.fromkeys(im.SHAPES["Answer"]), "ready": False}
    if runtime.serverless():
        site = (os.environ.get("REMITWATCH_SERVER_SITE") or "").strip()
        return out | {"message": im.ON_SERVER.format(site=f" ({site})" if site else "")}
    made, failed = im.info(conn), im.last_error(conn)
    stopped = im.BEHIND_STOPPED.format(type=failed.get("type"))
    newest = _rows(conn, "SELECT run_id, started_at, finished_at FROM detection_runs ORDER BY finished_at DESC, rowid DESC LIMIT 1") \
        if made or failed else []       # (a store before its first analysis has no table of them)
    running = bool(newest) and _cycle_of(conn, newest[0]["started_at"])
    at_work = running and failed.get("type") == im.CUT_OFF      # (the note of a build that works is that of one that was killed)
    if not made:        # (that the next analysis makes it is not the whole truth where the last one tried and stopped)
        return out | {"message": im.MAKING if at_work
                      else im.NOT_BUILT + (f" {stopped[0].upper()}{stopped[1:]}." if failed.get("version") == im.VERSION else "")}
    out |= {"ready": True, **{k: made[k] for k in ("built_at", "months", "price_year")}}
    if newest and newest[0]["run_id"] != made["run_id"]:
        run = newest[0]
        why = stopped if (failed.get("at") or "") >= run["finished_at"] and not at_work else STILL_RUNNING if running else im.BEHIND_PUT_OFF
        out |= {"behind": {"map_run": made["run_id"], "newest_run": run["run_id"]},
                "message": im.BEHIND.format(built=_day(made["built_at"]), newest=_day(run["finished_at"]), why=why)}
    return out


def _cycle_of(conn: sqlite3.Connection, started: str) -> bool:
    """Whether the cycle that made this analysis still runs: it holds the cycle's lock, which it took before the analysis began."""
    from .pipeline import LOCK_KEY
    lock = conn.execute("SELECT value FROM meta WHERE key = ?", (LOCK_KEY,)).fetchone()
    try:
        return bool(lock) and json.loads(lock[0])["started"] <= started
    except (ValueError, KeyError, TypeError) as exc:        # a lock nobody can read says nothing of this run
        runlog.caught(exc, "insurer_map.lock", level="warning")
        return False


def _day(stamp: str) -> str:
    """'Dec 11': the practice's day of a moment."""
    d = date.fromisoformat(runtime.practice_date(stamp))
    return f"{d:%b} {d.day}"


def _answer(read):
    """A request's answer: what every answer carries, then what `read` works out; the first alone where there is no map to read."""
    @wraps(read)
    def answer(conn: sqlite3.Connection, *asked, **choices) -> dict:
        first = head(conn)
        return {**first, **read(conn, *asked, **choices)} if first["ready"] else first
    return answer


# --------------------------------------------------------------------------------- the short payments, as the Worklist has them now
def _items(conn: sqlite3.Connection, today: str) -> list[dict]:
    """The map's items as findings holds them now, in the order the page lists them; one the rules no longer find is left out, as the
    lists leave it out. Its state is every list's (api._state_expr): the one the newest run stored, unless a person has set the
    item's status since that run started: then their report's, or what the status says."""
    out = _rows(conn, f"""SELECT i.plan_id, i.list_id, f.finding_id, f.title, f.procedure_code AS code,
                                 COALESCE(f.shortfall_cents, 0) AS cents, f.status, f.work_state, f.state_basis,
                                 f.appeal_deadline, f.legal_deadline, f.closes_on, f.late_until, f.late_kind,
                                 COALESCE(f.status_changed_at, '') > (SELECT MAX(started_at) FROM detection_runs) AS pressed,
                                 r.state AS said, r.follow_up_on, r.basis
                          FROM imap_items i JOIN findings f ON f.finding_id = i.finding_id
                          LEFT JOIN item_reports r ON r.finding_id = f.finding_id AND {mistakes.in_force_sql('r.', 'f.')}
                          WHERE COALESCE(f.stale, 0) = 0 GROUP BY i.finding_id""")
    for f in out:
        by_status = {"resolved": "done", "lost": "accepted", "dismissed": "accepted", "appealed": "waiting"}.get(f["status"], "work_now")
        if not f["pressed"]:
            f["state"] = f["work_state"] or by_status
        else:       # (what the run said of it no longer holds)
            f["state"], f["state_basis"] = f["said"] or by_status, f["basis"]
            if f["said"] == "waiting" and f["follow_up_on"] and f["follow_up_on"] <= today:
                f["state"] = "work_now"
        # (open only past a limit nobody confirmed: no day is known, so none is named, as on the Worklist)
        f["past_usual"] = f["state"] == "work_now" and usual_limit.taken(f)
        f["due"] = None if f["past_usual"] else states.last_day(f["appeal_deadline"], f["legal_deadline"], today, f["closes_on"])
        f["days_left"] = (date.fromisoformat(f["due"]) - date.fromisoformat(today)).days if f["due"] else None
    return sorted(out, key=lambda f: (f["state"] != "work_now", -f["cents"], "0" if f["past_usual"] else f["due"] or "9", f["finding_id"]))


def _item_rows(items: list[dict]) -> list[dict]:
    return _shaped("ItemRow", [f for f in items if f["state"] in OPEN])


# ----------------------------------------------------------------------------------------------- the plans, by the names they have here
def _plans(conn: sqlite3.Connection, where: str = "1", params=()) -> list[dict]:
    """The rows of imap_plans (p) with their price list's name and payer. `name` is what every page of the map shows: the practice's own
    name for the plan first, where a person gave it one (own_name). `app_name` is the app's own words for it all the same."""
    own = insurer_names.given(conn)
    rows = _rows(conn, f"""SELECT p.*, l.name AS list_name, l.base FROM imap_plans p LEFT JOIN imap_lists l ON l.list_id = p.list_id
                           WHERE {where}""", params)
    for p in rows:
        p["app_name"], p["own_name"] = p["name"], own.get(p["plan_key"])
        if p["own_name"]:
            p["name"] = insurer_names.shown(p["own_name"], p["short_name"])
    return rows


# ----------------------------------------------------------------------------------------- the prices, and what they are held to
def _told(c: dict) -> bool:
    """Whether a code row's payments tell its price. Few of them do too where most agree: a payer pays one fee for a code, to the cent."""
    return c["price_from"] in im.COMPARED_FROM or c["price_from"] == "few" and c["price_share"] >= im.PRICE_SHARE


def _priced(c: dict) -> bool:
    """A price that can stand beside another: told by its payments, and not another thing than Medicare's fee for the code
    (MEDICARE_BAND). So neither a facility's own fee nor a count of units is ever in the middle of the other insurers."""
    low, high = im.MEDICARE_BAND
    price, fee = c["price_cents"], c["medicare_cents"]
    return _told(c) and (not fee or low * fee <= price <= high * fee)


def _today(c: dict) -> int:
    """What the year's services on a code row are allowed at its price now: money allowed at last year's price, or at one before it moved
    inside a year, is turned into the price now, as far as the one before is known. Else a price cut would show as a gain that is partly the
    cut itself."""
    now, last, older = c["price_cents"], c["last_cents"], c["year_older_cents"]
    return c["year_allowed_cents"] + (c["year_moved_cents"] or 0) + (im.rounded(older * now, last) - older if older and last and now else 0)


def _way(c: dict) -> tuple[str, str, str, str]:
    """The service of a code row: what two plans' rows must share to be compared."""
    return c["code"], c["part"], c["place"], c["clinician"]


def _service(code: str, part: str, place: str, clinician: str) -> dict:
    return {"code": code, "family": _family(code), "part": part, "place": place, "clinician": clinician}


def _family(code: str) -> str:
    return activity.FAMILY_LABEL[activity.service_family(code)]


def _change(price: int | None, last: int | None) -> float | None:
    return round(price / last - 1, 4) if price and last else None


def _total(rows: list[dict], *fields: str) -> dict:
    """Each field added up, null where no row has one."""
    return {f: sum(r[f] or 0 for r in rows) if any(r[f] is not None for r in rows) else None for f in fields}


class _Map:
    """The plans with the code rows one answer needs (`where`, on imap_cells), and the figures that take more than one row."""

    def __init__(self, conn: sqlite3.Connection, where: str = "1", params=()):
        self.conn, self.today, self.never = conn, runtime.practice_today(), actions.owner_codes(conn)
        self.plans = {p["plan_id"]: p for p in _plans(conn)}
        self.cells: dict[str, list[dict]] = defaultdict(list)       # {plan: its code rows, the most allowed first}
        self._price: dict[tuple, int] = {}                          # {(plan, service): price}
        self._best: dict[tuple, dict] = defaultdict(dict)           # {(kind, service): {insurer: (allowed, price)}}
        self._middle: dict[tuple, tuple[int | None, int]] = {}
        for c in _rows(conn, f"SELECT * FROM imap_cells WHERE {where} ORDER BY year_allowed_cents DESC, cell_id", params):
            p = self.plans[c["plan_id"]]
            self.cells[c["plan_id"]].append(c)
            if _priced(c):
                self._price[c["plan_id"], _way(c)] = c["price_cents"]
                if p["kind"]:       # (a fold of several kinds is of none, so it is nobody's other insurer)
                    best = self._best[p["kind"], _way(c)]
                    best[p["insurer_id"]] = max(best.get(p["insurer_id"], (-1, 0)), (c["year_allowed_cents"], c["price_cents"]))

    def plan(self, plan_id: str) -> dict:
        if plan_id not in self.plans:
            raise NotOnFile
        return self.plans[plan_id]

    def services(self, plan_id: str) -> list[dict]:
        return [c for c in self.cells[plan_id] if c["group_name"] == "services"]

    @cached_property
    def uses(self) -> dict[str, dict[str, dict]]:
        out: dict[str, dict] = defaultdict(dict)
        for u in _rows(self.conn, "SELECT * FROM imap_uses"):
            out[u["plan_id"]][u["use"]] = u
        return out

    def year(self, plan_id: str, field: str) -> int:
        """The plan's year: the lines whose money makes it (YEAR_USES)."""
        return sum(u[field] for use, u in self.uses[plan_id].items() if use in im.YEAR_USES)

    @cached_property
    def all_allowed(self) -> int:
        return sum(self.year(plan_id, "year_allowed_cents") for plan_id in list(self.uses))

    @cached_property
    def all_paid(self) -> int:
        return sum(self.year(plan_id, "year_paid_cents") for plan_id in list(self.uses))

    @cached_property
    def items(self) -> list[dict]:
        return _items(self.conn, self.today)

    @cached_property
    def book(self):
        """The practice's contracts beside these plans, and what the check of their payments says."""
        from . import contracts     # (which reads this file)
        return contracts.Book(self.conn, self.plans.values())

    @cached_property
    def open_items(self) -> dict[str, list[dict]]:
        """{plan: its short payments in Work now or waiting}; a contract question is on no plan."""
        out: dict[str, list[dict]] = defaultdict(list)
        for f in self.items:
            if f["plan_id"] and f["state"] in OPEN:
                out[f["plan_id"]].append(f)
        return out

    def others(self, c: dict) -> tuple[int | None, int]:
        """(The middle price of the other insurers of its kind, how many have one): each insurer once, at the plan it allowed the most
        on for this service; of an even number the lower of the two; no middle of fewer than OTHERS_MIN."""
        p = self.plans[c["plan_id"]]
        key = (p["kind"], _way(c), p["insurer_id"])
        if key not in self._middle:
            prices = sorted(price for i, (_allowed, price) in self._best.get(key[:2], {}).items() if i != p["insurer_id"])
            self._middle[key] = (prices[(len(prices) - 1) // 2] if len(prices) >= im.OTHERS_MIN else None), len(prices)
        return self._middle[key]

    def compared(self, c: dict) -> bool:
        """Whether a code row is compared at all: a service, at a price that can be, and no code the owner never pursues."""
        return c["group_name"] == "services" and _priced(c) and c["code"] not in self.never

    def held_to(self, c: dict, base: tuple) -> tuple[int | None, bool]:
        """The price a code row is compared with, and whether that is the practice's own average charge a unit: a payer pays the lower
        of the two, so no price above it can bring more. An average under what the plan already pays is of bills sent before the
        practice raised its fees: the plan's own price stands in its place."""
        kind, pct, other = base
        q = self.book.fee_held(c) if kind == "contract" else None
        if kind != "contract" and self.compared(c):
            q = self.others(c)[0] if kind == "others" else self._price.get((other, _way(c))) if kind == "plan" \
                else im.rounded(c["medicare_cents"] * pct, 100) if c["medicare_cents"] else None
        if not q or c["year_units"] <= 0 or c["year_charge_cents"] <= 0:
            return q, False
        charge = max(c["price_cents"] or 0, im.rounded(c["year_charge_cents"], c["year_units"]))
        return min(q, charge), charge < q

    def gain(self, c: dict, base: tuple) -> int | None:
        """What the year's services on the row would allow at the comparison price, less what they do at today's. Against a contract: what
        its payments were short of it (contracts.py)."""
        if base[0] == "contract":
            return checked.short_cents if (checked := self.book.row(c)) else None
        q = self.held_to(c, base)[0]
        return im.rounded(_today(c) * (q - c["price_cents"]), c["price_cents"]) if q else None

    def _measured(self, cells: list[dict], base: tuple) -> tuple[int, int, float | None, list[int], list[dict]]:
        """Of the rows that could be compared: what they allowed, what of it the insurer paid, the percent of the comparison their
        prices come to, each one's gain, and the rows."""
        if base[0] == "contract":       # (its own sums: what was allowed of what was agreed, payment by payment)
            checked = [(c, t) for c in cells if (t := self.book.row(c))]
            return *(sum(c[k] for c, _t in checked) for k in ("year_allowed_cents", "year_paid_cents")), \
                _share(sum(t.allowed for _c, t in checked), sum(t.expected for _c, t in checked)), [t.short_cents for _c, t in checked], [c for c, _t in checked]
        got = [(c, g) for c in cells if (g := self.gain(c, base)) is not None]
        allowed, paid, today, gains = *(sum(c[k] for c, _g in got) for k in ("year_allowed_cents", "year_paid_cents")), \
            sum(_today(c) for c, _g in got), [g for _c, g in got]
        return allowed, paid, _share(today, today + sum(gains)), gains, [c for c, _g in got]

    def _rests_on(self, cells: list[dict] | None, base: tuple) -> dict:
        """What a percent is of: how many codes its rows are, the code where that is one, and the months' payments on them (against a
        contract: the payments checked). A plan paid for one code alone can read 98% as well as one paid for a hundred."""
        of = {c["code"] for c in cells or ()}
        return {"compared_codes": len(of), "compared_code": next(iter(of)) if len(of) == 1 else None,
                "compared_lines": sum(self.book.row(c).lines if base[0] == "contract" else c["year_lines"] for c in cells or ())}

    @staticmethod
    def _moved(cells: list[dict]) -> dict:
        """Since last year: what the rows with a price in both years allowed, over what they would have at last year's; and what
        Medicare's fee did on those same rows. As the percent, only where they make HALF of the services' money: one small code's
        cut is not its plan's. A price read another way last year is not on file as last year's (last_cents)."""
        def change(rows: list[dict], last: str, now: str) -> float | None:
            before = sum(im.rounded(c["year_allowed_cents"] * c[last], c[now]) for c in rows)
            return round(_share(sum(c["year_allowed_cents"] for c in rows), before) - 1, 4) if before else None
        both = [c for c in cells if (c["price_from"] in im.COMPARED_FROM or c["moved_month"]) and c["last_cents"] and c["year_allowed_cents"]]
        if sum(c["year_allowed_cents"] for c in both) < im.HALF * sum(c["year_allowed_cents"] for c in cells):
            both = []
        with_fees = [c for c in both if c["medicare_cents"] and c["medicare_last_cents"]]
        return {"change": change(both, "last_cents", "price_cents"),
                "medicare_change": change(with_fees, "medicare_last_cents", "medicare_cents")}

    # -------------------------------------------------------------------------------------------- the rows of the first two pages
    def plan_row(self, p: dict, base: tuple) -> dict:
        allowed, paid = self.year(p["plan_id"], "year_allowed_cents"), self.year(p["plan_id"], "year_paid_cents")
        no_allowed = self.uses[p["plan_id"]].get("no_allowed", {}).get("year_paid_cents", 0)
        cells, check = self.services(p["plan_id"]), base[0] == "contract"
        services = sum(c["year_allowed_cents"] for c in cells)
        those = self.cells[p["plan_id"]] if check else cells            # (a contract has fees for drugs too)
        compared, its_part, pct, gains, on = self._measured(those, base)
        by_others, _, others_pct, *_ = self._measured(cells, OTHERS)
        # a percent needs half of its services' money, and a gain needs a price the practice can ask for
        enough, enough_others = (bool(services) and got >= im.HALF * services for got in (compared, by_others))
        to_ask = enough and p["negotiable"] == "yes"
        few = sum(c["year_allowed_cents"] for c in cells if c["price_from"] in ("few", "none") and not _told(c))
        note = "no_allowed" if no_allowed and not allowed else None if not services \
            else {"no": "government", "rarely": "rarely"}.get(p["negotiable"]) if enough \
            else "few" if few >= im.HALF * (services - compared) else "half"
        whole = compared
        if check:       # a check of what was paid: it needs no half, and what is short is owed whatever the practice can ask for
            enough = to_ask = bool(on)
            note = None if on else "no_allowed" if note == "no_allowed" else "no_payment" if self.book.of.get(p["plan_id"]) else "no_contract"
            if compared <= 0:           # (all of them older than the months: the insurer's part is by the plan's year, else by every plan's)
                its_part, whole = (paid, allowed) if allowed > 0 else (self.all_paid, self.all_allowed or 1)
        now, waiting = ([f for f in self.open_items[p["plan_id"]] if f["state"] == s] for s in OPEN)
        return {
            **{k: p[k] for k in ("plan_id", "insurer_id", "name", "own_name", "app_name", "insurer", "lob", "kind", "negotiable", "ptype", "list_id", "list_name",
                                 "fold", "folded", "patients")},
            "year_allowed_cents": allowed, "year_paid_cents": paid, "no_allowed_cents": no_allowed,
            "share": _share(allowed, self.all_allowed) or 0.0,
            "compared_cents": compared, "compared_share": _share(compared, sum(c["year_allowed_cents"] for c in those)),
            **self._rests_on(on if enough else None, base),
            "pct": pct if enough else None, "others_pct": others_pct if enough_others else None,
            "others_n": max(self.others(c)[1] for c in cells if self.held_to(c, OTHERS)[0]) if enough_others else None,
            **self._moved(cells),
            "gain_cents": sum(gains) if to_ask else None, "below_cents": sum(g for g in gains if g > 0) if to_ask else None,
            "above_cents": (-sum(self.book.row(c).over_cents for c in on) if check else sum(g for g in gains if g < 0)) if to_ask else None,
            "insurer_part_cents": im.rounded(sum(gains) * its_part, whole) if to_ask else None,
            "at_charge_n": sum(1 for c in (on if check else cells) if self.held_to(c, base)[1]) if enough else 0,
            "open_n": len(now), "open_cents": sum(f["cents"] for f in now), "waiting_n": len(waiting),
            "note": im.NOTES[note] if note else None}

    def insurer_row(self, plans: list[dict], base: tuple) -> dict:
        """An insurer: its plans shown, added up. Its percents are of the plans that have one."""
        def cells(rows: list[dict], whole: bool = False) -> list[dict]:
            return [c for r in rows for c in (self.cells[r["plan_id"]] if whole else self.services(r["plan_id"]))]
        check = base[0] == "contract"
        services, allowed = sum(c["year_allowed_cents"] for c in cells(plans)), sum(r["year_allowed_cents"] for r in plans)
        some, by_others = ([r for r in plans if r[k] is not None] for k in ("pct", "others_pct"))
        compared, _, pct, _, on = self._measured(cells(some, check), base)
        o_compared, _, others_pct, *_ = self._measured(cells(by_others), OTHERS)
        enough, enough_others = (bool(services) and got >= im.HALF * services for got in (compared, o_compared))
        enough = bool(on) if check else enough
        notes = {r["note"] for r in plans if _paid(r)}
        return {"insurer_id": plans[0]["insurer_id"], "name": plans[0]["insurer"], "plans": plans, "year_allowed_cents": allowed,
                **_total(plans, "year_paid_cents", "no_allowed_cents"), "share": _share(allowed, self.all_allowed) or 0.0,
                "compared_cents": compared, "compared_share": _share(compared, sum(c["year_allowed_cents"] for c in cells(plans, check))),
                **self._rests_on(on if enough else None, base),
                "pct": pct if enough else None, "others_pct": others_pct if enough_others else None,
                "others_n": max(r["others_n"] for r in by_others) if enough_others else None, **self._moved(cells(plans)),
                **_total(plans, "gain_cents", "below_cents", "above_cents", "insurer_part_cents"),
                **_total(plans, "at_charge_n", "open_n", "open_cents", "waiting_n"),
                "note": notes.pop() if len(notes) == 1 else None}

    def code_row(self, c: dict, base: tuple) -> dict:
        (q, at_charge), (others, others_n), service = self.held_to(c, base), self.others(c), c["group_name"] == "services"
        note = "charge" if at_charge else "band" if service and _told(c) and not _priced(c) \
            else "never" if service and c["code"] in self.never else "asked" if self.asked(c) else None
        check, paid = base[0] == "contract", self.book.row(c)
        note = note if not check or note in ("charge", "asked") else None       # ("Not compared" is not so of a contract)
        fee, until = self.book.fee_now(c)
        return {**_service(*_way(c)), "group": c["group_name"], "units": c["year_units"], "allowed_cents": c["year_allowed_cents"],
                "most_money": False,
                **{k: c[k] for k in ("price_cents", "price_from", "price_year", "price_lines", "price_share", "list_cents", "last_cents",
                                     "moved_month", "moved_from_cents")},
                "change": _change(c["price_cents"], c["last_cents"]),
                **{k: c[k] for k in ("medicare_cents", "medicare_next_cents", "medicare_from")},
                "against_cents": q, "pct": (_share(paid.allowed, paid.expected) if paid else None) if check else _share(c["price_cents"], q) if q else None,
                "others_cents": others, "others_n": others_n,
                "gain_cents": self.gain(c, base) if check or self.plans[c["plan_id"]]["negotiable"] == "yes" else None, "at_charge": at_charge,
                "few_patients": bool(c["few_patients"]), "amounts": self.amounts(c), "note": im.NOTES[note] if note else None,
                "contract_cents": fee, "contract_until": until, "contract_held_cents": paid.fee if paid and paid.fee != fee else None,
                "contract_lines": paid.lines if paid else 0,
                "contract_under_n": paid.under_n if paid else 0, "contract_short_cents": paid.short_cents if paid else 0}

    def asked(self, c: dict) -> bool:
        """Whether the worklist asks for the difference on a payment of a code row since its price went down inside the year."""
        ids = [f["finding_id"] for f in self.open_items.get(c["plan_id"], ()) if f["code"] == c["code"]] \
            if c["moved_month"] and c["price_cents"] and c["price_cents"] < c["moved_from_cents"] else []
        keys = {k for f in _rows(self.conn, f"SELECT finding_id, line_key, evidence FROM findings WHERE finding_id IN ({_marks(ids)})", ids)
                for k in detect._rate_line_keys(f)} if ids else set()
        return any(l["line_key"] in keys for l in _rows(self.conn, "SELECT line_key FROM imap_lines WHERE cell_id = ? AND substr(day, 1, 7) >= ?",
                                                        (c["cell_id"], c["moved_month"]))) if keys else False

    def amounts(self, c: dict) -> dict | None:
        """What a row with no one price was paid, and the middle half of the lines that say so: its own and, for the physicians',
        those of no known clinician, which count toward that price wherever they are listed (insurer_map._Build._rows_of)."""
        if c["price_from"] != "differ":
            return None
        ids = [c["cell_id"], *(u["cell_id"] for u in self.cells[c["plan_id"]] if c["clinician"] == "physician"
                               and u["clinician"] == "unnamed" and _way(u)[:3] == _way(c)[:3])]
        rows = _amount_rows(self.conn, ids, c["price_year"])
        per = sorted(r["per_cents"] for r in rows for _line in range(r["lines"]))
        if not per:
            return None
        return {"n": len(rows), "middle_from_cents": per[len(per) // 4], "middle_to_cents": per[-1 - len(per) // 4],
                "rows": rows[:im.AMOUNTS_MAX]}

    # ------------------------------------------------------------------------------------------- the plans paid one price, as one row
    def at_one_price(self, cells: list[dict]) -> list[tuple[bool, list[dict]]]:
        """Code rows (the most allowed first), those paid their price list's price for a service together. A plan whose own payments
        say another price, or no one price, is alone (True), and so is a fold across price lists: it has none to go with. Few payments
        go with their list where the list has no price either, but not where its price moved: each plan's payments since are its own."""
        out: dict[tuple, tuple[bool, list[dict]]] = {}
        for c in cells:
            listed, price_list = c["list_cents"], self.plans[c["plan_id"]]["list_id"]
            says_other = c["price_from"] == "differ" or (c["price_from"] == "plan" or c["price_from"] == "few" and bool(listed)) \
                and not (listed and abs(c["price_cents"] - listed) <= im.SAME_PRICE * listed) or bool(c["moved_month"]) and not listed
            own = says_other or not price_list
            out.setdefault((c["cell_id"],) if own else (price_list, c["price_year"], _way(c)), (own, []))[1].append(c)
        return list(out.values())

    @cached_property
    def _with_list(self) -> dict[int, str | None]:
        """{a code row whose price moved inside a year: the month its price list's own price moved so, where the row's last change is that one}."""
        return {m["cell_id"]: m["list_month"] for m in _rows(self.conn, "SELECT cell_id, list_month FROM imap_moves WHERE inside = 1 ORDER BY day")}

    def _paid_since(self, cells: list[dict]) -> tuple[str | None, int | None]:
        """Since when plans at one price are paid it, and what they were paid before: as most of their money saw it. Those that went with their
        price list moved in the list's month, whenever each was paid next; any other when its own payments say, or not at all."""
        if len(cells) == 1:
            return cells[0]["moved_month"], cells[0]["moved_from_cents"]
        saw: dict[tuple, list] = {}         # a change -> [money of the plans that saw it, the month, the price before]
        for c in cells:
            listed = self._with_list.get(c["cell_id"]) if c["moved_month"] else None
            of = saw.setdefault((listed,) if listed else (c["moved_month"], c["moved_from_cents"]), [0, listed or c["moved_month"], c["moved_from_cents"]])
            of[0] += c["year_allowed_cents"]
        _money, month, before = max(saw.values(), key=lambda x: x[0])
        return month, before

    def one_row(self, cells: list[dict]) -> dict:
        """The row of the plans at one price: a plan alone as its own page has it; several with their units and money added up, their
        list's own price, and Medicare's fee by their units."""
        first, units = cells[0], sum(c["year_units"] for c in cells)
        row = {k: first[k] for k in ("price_cents", "price_from", "price_year", "price_lines", "price_share", "last_cents", "medicare_cents",
                                     "medicare_next_cents", "medicare_from")}
        row["moved_month"], row["moved_from_cents"] = self._paid_since(cells)
        if len(cells) > 1 and first["price_from"] == "none":
            row["price_lines"] = sum(c["price_lines"] for c in cells)
        elif len(cells) > 1:
            code, part, place, clinician = _way(first)
            listed = _rows(self.conn, "SELECT * FROM imap_list_prices WHERE list_id = ? AND year = ? AND code = ? AND part = ? AND place = ?",
                           (self.plans[first["plan_id"]]["list_id"], first["price_year"], code, part, place))
            # (the list's record is the physicians' price, with the PAs' beside it)
            of_the_year = listed[0]["pa_np_cents" if clinician == "pa_np" else "price_cents"] if listed else None
            price = first["list_cents"] or of_the_year
            if listed and price:
                row |= {"price_cents": price, "price_from": "list" if first["list_cents"] else "few", "price_lines": listed[0]["lines"],
                        "price_share": listed[0]["share"], "last_cents": first["last_list_cents"]}
                # (that record is of the whole year. Since the price moved: the lines of a row that has it from the list, or its plans' own)
                if row["moved_month"] or not (of_the_year and im._same_price(price, of_the_year)):
                    since = [c for c in cells if c["price_from"] == "list"][:1] or [c for c in cells if c["price_cents"]]
                    n = sum(c["price_lines"] for c in since)
                    row |= {"price_lines": n, "price_share": round(sum(c["price_share"] * c["price_lines"] for c in since) / n, 4)} if n else {}
            row |= {k: im.rounded(sum(c[k] * c["year_units"] for c in cells), units) for k in ("medicare_cents", "medicare_next_cents")
                    if units > 0 and all(c[k] for c in cells)}
        return {**row, "units": units, "allowed_cents": sum(c["year_allowed_cents"] for c in cells),
                "change": _change(row["price_cents"], row["last_cents"]),
                "pct": _share(row["price_cents"], row["medicare_cents"]) if row["medicare_cents"] and self.compared(first | row) else None,
                "few_patients": all(c["few_patients"] for c in cells)}       # (enough behind one of them are enough behind them all)


def _amount_rows(conn: sqlite3.Connection, cell_ids: list[int], year: str) -> list[dict]:
    """What the full-price lines of these code rows were allowed for one unit in a year of service, the most lines first, then the
    higher amount; with the months of service (the whole year, where the archive has moved every line of an amount out)."""
    rows = _rows(conn, f"""SELECT i.per_cents, COUNT(*) AS lines, MIN(substr(l.service_date, 1, 7)) AS "from",
                                  MAX(substr(l.service_date, 1, 7)) AS "to"
                           FROM imap_lines i LEFT JOIN lines l ON l.line_key = i.line_key
                           WHERE i.cell_id IN ({_marks(cell_ids)}) AND i.year = ? AND i.priced = 1
                           GROUP BY i.per_cents ORDER BY lines DESC, i.per_cents DESC""", (*cell_ids, year))
    return [r | {"from": r["from"] or f"{year}-01", "to": r["to"] or f"{year}-12"} for r in rows]


def _against(m: _Map, base: tuple) -> dict:
    kind, pct, other = base
    words = {"medicare": "Medicare's fee" if pct == 100 else f"{pct}% of Medicare's fee", "others": "your other insurers",
             "contract": "your contract"}
    return {"kind": kind, "pct": pct / 100 if kind == "medicare" else None, "plan_id": other if kind == "plan" else None,
            "words": m.plan(other)["name"] if kind == "plan" else words[kind]}


# ----------------------------------------------------------------------------------------------------------------- the six answers
@_answer
def list_answer(conn, against: str = "medicare", pct: int = 100, other: str | None = None, show: str = "negotiable") -> dict:
    """Every insurer with its plans, where to start, and what became of every line on file. `other`: the plan compared with."""
    m, base = _Map(conn), (against, pct, other)
    compared_with = _against(m, base)
    if against == "contract":
        m.book.work()       # (every plan at once)
    rows = sorted((m.plan_row(p, base) for p in m.plans.values()),
                  key=lambda r: (-r["year_allowed_cents"], -r["no_allowed_cents"], r["name"], r["plan_id"]))
    # (one with a short payment open too, whatever it paid: all plans together are the Worklist's count, and the quiet ones have none; and
    # against a contract one whose older payments could be checked: what they are short is owed)
    listed = [r for r in rows if _paid(r) or r["open_n"] or r["waiting_n"] or against == "contract" and r["pct"] is not None]
    shown: dict[str | None, list[dict]] = {}
    for r in listed:
        if show == "all" or (r["negotiable"] == "yes") == (show == "negotiable"):
            shown.setdefault(r["insurer_id"], []).append(r)
    insurers = sorted((m.insurer_row(plans, base) for plans in shown.values()),
                      key=lambda r: (-r["year_allowed_cents"], -r["no_allowed_cents"], r["name"]))
    second = sorted(({**{k: r[k] for k in ("plan_id", "name")}, **{k: u[k] for k in ("year_lines", "year_paid_cents")}}
                     for r in rows if (u := m.uses[r["plan_id"]].get("second")) and u["year_paid_cents"]),
                    key=lambda r: (-r["year_paid_cents"], r["name"]))
    elsewhere = {r["plan_id"] for r in (*listed, *second)}
    quiet = sorted(({k: p[k] for k in im.SHAPES["QuietRow"]} for p in m.plans.values() if p["plan_id"] not in elsewhere),
                   key=lambda r: r["name"])
    together = ("year_allowed_cents", "at_charge_n", "open_n", "open_cents", "waiting_n")
    return {
        "against": compared_with, "show": show, "lead": _lead(m, listed, base), "insurers": insurers,
        "together": {**{k: sum(r[k] for r in insurers) for k in together}, **_total(insurers, "gain_cents", "insurer_part_cents"),
                     "share": _share(sum(r["year_allowed_cents"] for r in insurers), m.all_allowed) or 0.0},
        "quiet": sorted(quiet, key=lambda r: r["last_month"] or "9", reverse=True), "second": second, "accounting": _accounting(conn, m)}


def _paid(row: dict) -> bool:
    """Whether a plan was allowed or paid anything in the months."""
    return bool(row["year_allowed_cents"] or row["no_allowed_cents"])


def _lead(m: _Map, rows: list[dict], base: tuple) -> dict | None:
    """Where to start. A contract is with an insurer, so its commercial plans together, or its Medicare Advantage ones (as `levers`
    adds them up); each of its plans alone where they have no percent together. The largest gain; where no insurer's plans together
    pay under the comparison, a plan alone that does, since better plans can hide it; where none does either, the insurer that pays
    the least of it. With the plan of it to open first."""
    of: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        if r["negotiable"] == "yes" and r["kind"] in LEVER_KINDS:
            of[r["insurer_id"], r["kind"]].append(r)
        elif base[0] == "contract" and r["pct"] is not None:        # (short of its contract is owed, of whatever kind it is: each such plan alone)
            of[r["plan_id"], r["kind"]].append(r)
    can: list[tuple[dict, list[dict]]] = []
    under: list[dict] = []
    unread = 0
    for plans in of.values():
        together, alone = m.insurer_row(plans, base), [r for r in plans if r["pct"] is not None]
        can += [(together, plans)] if together["pct"] is not None else [(r, [r]) for r in alone]
        under += [r for r in alone if r["gain_cents"] > 0]
        unread += together["pct"] is None and any(_paid(r) for r in plans)
    if not can:
        return None
    best, plans = max(can, key=lambda c: c[0]["gain_cents"])
    if best["gain_cents"] <= 0 and under:
        best = max(under, key=lambda r: (not r["fold"], r["gain_cents"]))
        plans = [best]
    kind = "below" if best["gain_cents"] > 0 else "none"
    if kind == "none":
        best, plans = min(can, key=lambda c: c[0]["pct"])
    one = min((r for r in plans if r["pct"] is not None), key=lambda r: (bool(r["fold"]), -r["gain_cents"] if kind == "below" else r["pct"]))
    return {"kind": kind, "insurer": one["insurer"], "payer_kind": one["kind"], "plans_n": sum(1 for r in plans if _paid(r)),
            **{k: best[k] for k in ("pct", "gain_cents", "insurer_part_cents", "at_charge_n")}, "unread_n": unread,
            "patient_part_cents": best["gain_cents"] - best["insurer_part_cents"],
            **{k: one[k] for k in ("insurer_id", "plan_id", "name")}, "plan_gain_cents": one["gain_cents"]}


def _accounting(conn, m: _Map) -> dict:
    made = im.info(conn)
    fields = ("lines", "paid_cents", "year_lines", "year_charge_cents", "year_allowed_cents", "year_paid_cents", "year_patient_cents")
    uses = [{"use": use, "words": words, "in_year": use in im.YEAR_USES,
             **{k: sum(of[use][k] for of in m.uses.values() if use in of) for k in fields}} for use, words in im.USES.items()]
    # (a line whose remittance is not on file is under no plan either, but it is in none too small to name)
    small = [u for use, u in m.uses[im.NO_PLAN].items() if use != "orphan"]
    return {"uses": uses, "lines": sum(u["lines"] for u in uses), "paid_cents": sum(u["paid_cents"] for u in uses),
            "small_lines": sum(u["lines"] for u in small), "small_paid_cents": sum(u["paid_cents"] for u in small),
            **{k: made[k] for k in ("copies_lines", "copies_paid_cents", "claims_beyond_n", "claims_beyond_cents")}}


def span(months: dict) -> str:
    """The months a map's figures are of, as the pages write them: 'Dec 2025 to Nov 2026', 'Jun to Nov 2026', 'Nov 2026'."""
    a, b = (date(int(m[:4]), int(m[5:7]), 1) for m in (months["from"], months["to"]))
    return f"{b:%b %Y}" if a == b else f"{a:%b} to {b:%b %Y}" if a.year == b.year else f"{a:%b %Y} to {b:%b %Y}"


LEVER_KINDS = ("commercial", "medicare_advantage")


def levers(conn: sqlite3.Connection) -> dict | None:
    """The list's figures against Medicare's fee for the pages that name insurers and no plans (Raise the rates, Contracts, Today and
    Ask: insights.contract_levers): an insurer's commercial plans, and its Medicare Advantage ones, added up as the list adds them.
    None where there is no map to read, or none of a full month of payments yet: those pages then work as they did before there was one."""
    if not conn.in_transaction:     # one state of the store for every read, whatever a build commits meanwhile (api_insurers._answer)
        conn.execute("BEGIN")
        try:
            return levers(conn)
        finally:
            conn.rollback()
    first = head(conn)
    if not first["ready"] or not first["months"]:
        return None
    m, of, payers = _Map(conn), defaultdict(list), []
    for p in m.plans.values():
        if p["negotiable"] == "yes" and p["kind"] in LEVER_KINDS:
            of[p["insurer_id"], p["kind"]].append(m.plan_row(p, MEDICARE))
    for (_insurer, kind), plans in of.items():
        row = m.insurer_row(plans, MEDICARE)
        if row["pct"] is None:
            continue
        visits = [c for r in plans if r["pct"] is not None for c in m.services(r["plan_id"]) if c["code"] in activity.EM_ALL]
        compared, _part_of, pct, *_ = m._measured(visits, MEDICARE)
        enough = compared and compared >= im.HALF * sum(c["year_allowed_cents"] for c in visits)
        payers.append({"payer_group": row["name"], "payer_kind": kind, "lines": sum(m.year(r["plan_id"], "year_lines") for r in plans),
                       "pct_of_medicare": row["pct"], "visit_pct_of_medicare": pct if enough else None,
                       "gap_cents": row["gain_cents"]})
    return {"months": first["months"], "when": span(first["months"]), "message": first["message"],
            "payers": sorted(payers, key=lambda p: (-p["gap_cents"], p["payer_group"], p["payer_kind"]))}


@_answer
def plan_answer(conn, plan: str, against: str = "medicare", pct: int = 100, other: str | None = None) -> dict:
    """One plan: its figures, every code row, what changed, and its short payments."""
    m, base = _Map(conn, "code IN (SELECT code FROM imap_cells WHERE plan_id = ?)", (plan,)), (against, pct, other)
    p, compared_with = m.plan(plan), _against(m, base)
    cells = m.services(plan)
    rows = [m.code_row(c, base) for c in cells]
    money, services = 0, sum(c["year_allowed_cents"] for c in cells)
    for r in rows:              # the most allowed first, until they make MOST_MONEY of it
        if money < im.MOST_MONEY * services and r["allowed_cents"]:
            r["most_money"] = True
            money += r["allowed_cents"]
    changes = [{**_service(*_way(c)), "allowed_cents": c["year_allowed_cents"], "price_year": c["price_year"],
                "last_cents": c["last_cents"], "price_cents": c["price_cents"],
                "change": _change(c["price_cents"], c["last_cents"]),
                "medicare_change": _change(c["medicare_cents"], c["medicare_last_cents"])}
               for c in cells if c["price_cents"] and c["last_cents"]
               and abs(c["price_cents"] - c["last_cents"]) >= im.CHANGE_MIN * c["last_cents"]]
    on_list = sorted((q for q in m.plans.values() if p["list_id"] and q["list_id"] == p["list_id"] and q is not p),
                     key=lambda q: (-m.year(q["plan_id"], "year_allowed_cents"), q["name"]))
    return {
        "against": compared_with, "plan": m.plan_row(p, base), "payer_names": json.loads(p["payer_names"]),
        "shares_with": [{"plan_id": q["plan_id"], "name": q["name"]} for q in on_list],
        "rows": sorted(rows, key=lambda r: (r["gain_cents"] is None, -(r["gain_cents"] or 0))),
        "apart": [m.code_row(c, base) for c in m.cells[plan] if c["group_name"] in im.APART], "changes": changes,
        "cut": _cut(conn, p["base"]), "spread": _spread(m, cells),
        "items": _item_rows([f for f in m.items if f["plan_id"] == plan]),
        "questions": _item_rows([f for f in m.items if not f["plan_id"] and p["list_id"] and f["list_id"] == p["list_id"]]),
        "contracts": m.book.plan(p)}


def _cut(conn, base: str | None) -> dict | None:
    """The open "rate cut" alert of the payer a price list is of: alerts are by payer, and know no plan."""
    got = _rows(conn, "SELECT alert_id, title FROM alerts WHERE kind = 'RATE_CUT' AND status IN ('new', 'acknowledged') AND payer_group = ? "
                      "ORDER BY last_seen DESC, alert_id LIMIT 1", (base,)) if base and _has(conn, "alerts") else []
    return got[0] if got else None


def _spread(m: _Map, cells: list[dict]) -> dict | None:
    """How the plan's prices lie as shares of Medicare's published fee, each code once, at its row with the most money."""
    at: dict[str, tuple[float, str]] = {}
    for c in cells:
        if m.compared(c) and c["medicare_from"] == "published":
            at.setdefault(c["code"], (c["price_cents"] / c["medicare_cents"], c["price_year"]))
    of, years = sorted(share for share, _year in at.values()), {year for _share_of, year in at.values()}
    if not of:
        return None
    n = len(of) - 1
    flat = len(of) >= im.FLAT_CODES and of[int(0.9 * n)] - of[int(0.1 * n)] <= im.FLAT_BAND
    return {"codes": len(of), "flat": round(of[n // 2], 4) if flat else None, "low": round(of[0], 4), "high": round(of[-1], 4),
            "year": years.pop() if len(years) == 1 else None}


@_answer
def code_answer(conn, code: str, part: str | None = None, place: str | None = None, clinician: str | None = None) -> dict:
    """One code at every insurer, the lowest price first, for one way it is billed."""
    m = _Map(conn, "code = ?", (code,))
    allowed: Counter = Counter()
    for of in m.cells.values():
        for c in of:
            allowed[_way(c)[1:]] += c["year_allowed_cents"]
    choices = sorted(allowed, key=lambda w: (-allowed[w], w))
    asked = (part, place, clinician)
    way = next((w for w in choices if all(a is None or a == b for a, b in zip(asked, w))), None) or (
        part or "", place or "office", clinician or ("physician" if detect.professional_service(code) else "any"))
    rows = []
    for own, cells in m.at_one_price(sorted((c for of in m.cells.values() for c in of if _way(c)[1:] == way),
                                            key=lambda c: (-c["year_allowed_cents"], c["cell_id"]))):
        p = m.plans[cells[0]["plan_id"]]
        rows.append({"list_id": p["list_id"], "name": p["name"] if own else p["list_name"], "insurer": p["insurer"],
                     "plans": [{"plan_id": c["plan_id"], "name": m.plans[c["plan_id"]]["name"]} for c in cells],
                     **m.one_row(cells), "amounts": m.amounts(cells[0])})
    rows.sort(key=lambda r: (not _told(r), r["price_cents"] if _told(r) else -r["allowed_cents"], r["name"]))
    return {"against": _against(m, MEDICARE), **_service(code, *way),
            "choices": [{**dict(zip(("part", "place", "clinician"), w)), "allowed_cents": allowed[w]} for w in choices],
            "medicare": _state_fees(conn, code, *way), "no_state": not _states(conn), "rows": _shaped("AtRow", rows)}


def _states(conn) -> list[str]:
    """The states the practice has an office in, as far as they are known."""
    return [state for (state,) in conn.execute("SELECT DISTINCT state FROM imap_offices WHERE state IS NOT NULL ORDER BY state")]


def _state_fees(conn, code: str, part: str, place: str, clinician: str) -> list[dict]:
    """Medicare's published fee in each state the practice has an office in. It publishes one here for the whole service, by a
    clinician, in an office or a facility: none for a part of it, nor for a surgery center's own claim."""
    if part or place not in ("office", "facility"):
        return []
    out, year = [], im.info(conn)["price_year"]
    for state in _states(conn):
        fee = mpfs.medicare_amount(year or "", state, code, facility=place == "facility")
        if fee:
            out.append({"state": state, "cents": im.rounded(fee * round(100 * im.PA_NP_SHARE), 100) if clinician == "pa_np" else fee})
    return out


# ------------------------------------------------------------------------------------------ the clinicians by offices, and the lines
def _people(conn) -> dict[str, dict]:
    """The clinicians as the Providers tab names them, and the type of clinician each is; none on a store without its tables."""
    rows = _rows(conn, "SELECT provider_id, name, tier FROM provider_roster") if _has(conn, "provider_roster") else []
    return {r["provider_id"]: {"name": r["name"], "clinician": {"physician": "physician", "nonphysician": "pa_np"}.get(r["tier"])} for r in rows}


def _name(people: dict, who: str) -> str:
    return NOBODY_NAME if who == NOBODY else people[who]["name"] if who in people else f"NPI {who}"


def _read_on(conn, plan: str, code: str, part: str, place: str, clinician: str | None, year: str | None) -> tuple[dict, list[dict], str, list[str]]:
    """The plan, its code rows of a service (every type of clinician, or one), the year of service, and the years that have lines."""
    plans = _plans(conn, "p.plan_id = ?", (plan,))
    if not plans:
        raise NotOnFile
    cells = [c for c in _rows(conn, "SELECT * FROM imap_cells WHERE plan_id = ? AND code = ? AND part = ? AND place = ? ORDER BY cell_id",
                              (plan, code, part, place)) if clinician in (None, c["clinician"])]
    years = [y for (y,) in conn.execute(f"SELECT DISTINCT year FROM imap_lines WHERE cell_id IN ({_marks(cells)}) AND priced = 1 ORDER BY year DESC",
                                        [c["cell_id"] for c in cells])]
    newest = max((c["price_year"] or "" for c in cells), default="") or (years or [im.info(conn).get("price_year")])[0]
    return plans[0], cells, year or newest or runtime.practice_today()[:4], years


def _offices(conn) -> dict[int | None, str]:
    """Each office's name, by the number a line has; '' for the office not known."""
    return {None: "", **{r["office_id"]: r["name"] for r in _rows(conn, "SELECT office_id, name FROM imap_offices")}}


@_answer
def who_answer(conn, plan: str, code: str, part: str = "", place: str = "office", year: str | None = None) -> dict:
    """What each clinician is paid for a code at each office, over the lines a price is read on."""
    p, cells, year, years = _read_on(conn, plan, code, part, place, None, year)
    ids, names, people = [c["cell_id"] for c in cells], _offices(conn), _people(conn)
    lines = _rows(conn, f"SELECT per_cents, line_key, npi, office_id, day, beside FROM imap_lines WHERE cell_id IN ({_marks(ids)}) AND year = ? AND priced = 1",
                  (*ids, year))
    # a price that moved inside the year: a clinician's lines are held to the price of their own days (_who_cell)
    moved: dict[str, list[dict]] = defaultdict(list)
    kind_of = {c["cell_id"]: c["clinician"] for c in cells}
    for m in _rows(conn, f"SELECT * FROM imap_moves WHERE cell_id IN ({_marks(ids)}) AND inside = 1 AND substr(month, 1, 4) = ? ORDER BY day", (*ids, year)):
        moved[kind_of[m["cell_id"]]].append(m)
    prices: dict[str, int | None] = dict.fromkeys(im.SHAPES["Prices"])
    for c in cells:
        if _told(c) and c["clinician"] in prices:
            # the price of the year asked for: this year's, or last year's where it was read the same way
            prices[c["clinician"]] = {c["price_year"]: c["price_cents"], str(int(c["price_year"]) - 1): c["last_cents"]}.get(year)
    there: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for l in lines:
        there[l["npi"] or NOBODY, names.get(l["office_id"], "")].append(l)
    count: Counter = Counter()
    for (_who, office), ls in there.items():
        count[office] += len(ls)
    offices = sorted(count, key=lambda o: (not o, -count[o], o))
    items = _with_lines(conn, plan)
    rows = []
    for who in {who for who, _office in there}:
        kind = people.get(who, {}).get("clinician")
        price, steps = prices["any"] or prices.get(kind), moved.get("any") or moved.get(kind) or []
        rows.append({"who": who, "name": _name(people, who), "clinician": kind,
                     "cells": [_who_cell(there[who, o], price, items, steps, detect.is_surgical(code)) if (who, o) in there else None for o in offices]})
    rank = {"physician": 0, "pa_np": 1, None: 2}
    return {
        "plan_id": plan, "name": p["name"], "code": code, "family": _family(code), "part": part, "place": place, "year": year, "years": years,
        "prices": prices, "moved_month": min((steps[-1]["month"] for steps in moved.values()), default=None), "offices": offices,
        "rows": sorted(rows, key=lambda r: (r["who"] == NOBODY, rank[r["clinician"]], r["name"], r["who"])),
        "amounts": _amount_rows(conn, ids, year)[:im.AMOUNTS_MAX]}


def _with_lines(conn, plan: str) -> list[tuple[dict, set[str]]]:
    """A plan's items, in the page's order, each with the lines it lists: its own, or those of a review of many claims."""
    of = {f["finding_id"]: detect._rate_line_keys(f) for f in _rows(conn, """SELECT finding_id, line_key, evidence FROM findings
                                WHERE finding_id IN (SELECT finding_id FROM imap_items WHERE plan_id = ?)""", (plan,))}
    return [(f, of[f["finding_id"]]) for f in _items(conn, runtime.practice_today()) if f["plan_id"] == plan]


def _who_cell(lines: list[dict], price: int | None, items: list[tuple[dict, set[str]]], moves: list[dict], halves: bool) -> dict:
    """What most of a clinician's payments at an office were allowed, and the price those are held to. `moves`: the rows of imap_moves of a price
    that moved inside the year, the oldest first. The payments since the last one are held to the price now; where there are none, those since
    the one before it to the price of that time, and so on back. `halves`: a code that is paid at about half as a second procedure of the day,
    which is not under the price (insurer_moves.halved): such payments are shown only where there are no others."""
    n, until = len(lines), None
    for later in reversed(moves):
        if since := [l for l in lines if (l["day"] or "") >= later["day"]]:
            lines = since
            break
        price, until = later["before_cents"], later["month"]
    seconds = insurer_moves.halved(((l["per_cents"], bool(l["beside"])) for l in lines), price or 0) if halves else ()
    whole = [l for l in lines if (l["per_cents"], bool(l["beside"])) not in seconds]
    per = Counter(l["per_cents"] for l in whole or lines)
    usual = max(per, key=lambda a: (per[a], a))
    under = (price or 0) - usual
    short = bool(whole) and detect.short_enough(under, price or 0)
    keys, usual_keys = {l["line_key"] for l in lines}, {l["line_key"] for l in lines if l["per_cents"] == usual}
    found = next((f["finding_id"] for f, of in items if f["state"] in OPEN and not keys.isdisjoint(of)), None)
    why = None
    if short and not found:         # detection's own words, where every one of these lines had an item and all were closed for one reason
        closed = [(f["state_basis"], of) for f, of in items if not usual_keys.isdisjoint(of)]
        words = {basis for basis, _of in closed}
        why = words.pop() if len(words) == 1 and usual_keys <= set().union(*(of for _basis, of in closed)) else None
    return {"per_cents": usual, "lines": per[usual], "all_lines": n, "under_cents": under if short else None, "finding_id": found,
            "why": why, "until": until, "price_cents": price}


@_answer
def lines_answer(conn, plan: str, code: str, part: str = "", place: str = "office", clinician: str | None = None,
                 year: str | None = None, amount: int | None = None, who: str | None = None, office: str | None = None, page: int = 1) -> dict:
    """The lines behind a price, a page of them, as the remittances have them."""
    p, cells, year, _years = _read_on(conn, plan, code, part, place, clinician, year)
    ids, names, people = [c["cell_id"] for c in cells], _offices(conn), _people(conn)
    rows = _rows(conn, f"""SELECT i.per_cents, i.npi, i.office_id, i.line_key, l.line_key AS here, l.patient_control_number,
                                  l.service_date, COALESCE(l.payment_date, t.payment_date) AS payment_date,
                                  l.paid_units, l.charge_cents, l.allowed_cents, l.paid_cents
                           FROM imap_lines i LEFT JOIN lines l ON l.line_key = i.line_key
                                             LEFT JOIN transactions t ON t.transaction_key = l.transaction_key
                           WHERE i.cell_id IN ({_marks(ids)}) AND i.year = ? AND i.priced = 1""", (*ids, year))
    if office not in (None, *names.values()) or not (who in (None, NOBODY) or who in people or any(r["npi"] == who for r in rows)):
        raise NoChoice
    rows = [r for r in rows if amount in (None, r["per_cents"]) and who in (None, r["npi"] or NOBODY)
            and office in (None, names.get(r["office_id"], ""))]
    listed = [r | {"bill": detect.bill_of(r["patient_control_number"])} for r in rows if r["here"]]
    listed.sort(key=lambda r: (r["bill"], r["line_key"]))
    listed.sort(key=lambda r: r["service_date"] or "", reverse=True)
    shown = listed[(page - 1) * im.LINES_PAGE:page * im.LINES_PAGE]
    taken: dict[str, Counter] = defaultdict(Counter)        # {line: what the remittance took off its charge, by group}
    for key, group, cents in conn.execute(f"SELECT line_key, group_code, amount_cents FROM adjustments WHERE line_key IN ({_marks(shown)})",
                                          [r["line_key"] for r in shown]):
        taken[key][group] += cents or 0
    return {
        "plan_id": plan, "name": p["name"], "code": code, "family": _family(code), "part": part, "place": place, "clinician": clinician,
        "year": year, "per_cents": amount, "who": who, "who_name": _name(people, who) if who else None, "office": office,
        "lines": len(rows), "archived": len(rows) - len(listed), "page": page, "pages": max(1, -(-len(listed) // im.LINES_PAGE)),
        "rows": [_line_row(r, taken[r["line_key"]], _name(people, r["npi"]) if r["npi"] else "", names.get(r["office_id"], "")) for r in shown]}


def _line_row(r: dict, taken: Counter, clinician: str, office: str) -> dict:
    allowed, per = r["allowed_cents"] or 0, r["per_cents"]
    units = int(abs(r["paid_units"] or 0)) or max(1, im.rounded(allowed, per))
    if 2 * abs(allowed - per * units) > units:          # (more than the half cent a price is rounded by, either way)
        # a payer that gives what it paid as allowed: detection read the price on the charge less the payer's own reductions (Detector.load)
        allowed = r["charge_cents"] - taken["CO"] - taken["OA"] - taken["PI"]
    return {"bill": r["bill"], "service_date": r["service_date"], "payment_date": r["payment_date"], "clinician": clinician, "office": office, "units": units,
            "charge_cents": r["charge_cents"], "allowed_cents": allowed, "paid_cents": r["paid_cents"], "patient_cents": taken["PR"],
            "per_cents": per}


# --------------------------------------------------------------------------------------------------------------- the meeting sheet
def _plain(name: str, instead: str) -> str:
    """A name as the sheet prints it: never the '#' label of a coded plan or an employer's group. (Given the app's own name of a plan, never
    the practice's: that one is not for an insurer to read.)"""
    return instead if "#" in name else name


@_answer
def sheet_answer(conn, plan: str | None = None, insurer: str | None = None) -> dict:
    """The meeting sheet of a plan, or of an insurer: for each price list the half to hand over, which names no other insurer and no
    clinician, and the half for the practice only."""
    ids = [p["plan_id"] for p in _rows(conn, "SELECT plan_id, insurer_id FROM imap_plans")
           if plan in (None, p["plan_id"]) and insurer in (None, p["insurer_id"])]
    if not ids:
        raise NotOnFile
    m = _Map(conn, f"code IN (SELECT code FROM imap_cells WHERE plan_id IN ({_marks(ids)}))", ids)
    by_list: dict[str, list[dict]] = defaultdict(list)
    for p in sorted((m.plans[i] for i in ids), key=lambda p: (-m.year(p["plan_id"], "year_allowed_cents"), p["name"], p["plan_id"])):
        by_list[p["list_id"] or p["plan_id"]].append(p)
    parts = [(on, part) for on in by_list.values() if (part := _part(m, on))]       # (a list with no price to print has no part)
    printed = [p for on, _part_of in parts for p in on]
    first, name = m.plans[ids[0]], appeals.PRACTICE["name"]
    return {
        "against": _against(m, MEDICARE), "title": first["short_name"] if plan else first["insurer"], "insurer": first["insurer"],
        "practice": None if name == "[practice name]" else name, "printed": m.today,
        # (of one plan alone: a person who changed plans is on two of an insurer's, and it knows its own members)
        "patients": printed[0]["patients"] if len(printed) == 1 else None,
        "parts": sorted((part for _on, part in parts), key=lambda part: -part["hand"]["allowed_cents"])}


def _part(m: _Map, on: list[dict]) -> dict | None:
    """The part of a price list, for the plans on it (the most allowed first)."""
    cells = sorted((c for p in on for c in m.services(p["plan_id"]) if c["price_from"] in im.COMPARED_FROM and not c["few_patients"]),
                   key=lambda c: (-c["year_allowed_cents"], c["cell_id"]))
    rows = []
    for own, of in m.at_one_price(cells):
        p, (others, others_n) = m.plans[of[0]["plan_id"]], m.others(of[0])
        rows.append({**_service(*_way(of[0])), "plan": _plain(p["app_name"], p["short_name"]) if own and len(on) > 1 else None,
                     **m.one_row(of), "today_cents": sum(map(_today, of)), "others_cents": others, "others_n": others_n,
                     "gain_cents": sum(m.gain(c, MEDICARE) or 0 for c in of if m.plans[c["plan_id"]]["negotiable"] == "yes")})
    if not rows:
        return None
    rows.sort(key=lambda r: -r["allowed_cents"])
    by_gain, with_fee = sorted(rows, key=lambda r: -r["gain_cents"]), [r for r in rows if r["pct"] is not None]
    plans, asked = [m.plan_row(p, MEDICARE) for p in on], [c for c in cells if m.plans[c["plan_id"]]["negotiable"] == "yes"]

    def at(pct: int) -> dict:
        """What a percent of Medicare's fee would bring on the codes listed, whether or not their plan has a percent of its own."""
        base = ("medicare", pct, None)
        gains = m._measured(asked, base)[3]
        return {"pct": pct / 100, "gain_cents": sum(gains) if gains else None, "at_charge_n": sum(1 for c in asked if m.held_to(c, base)[1])}
    return {
        "list_name": _plain(on[0]["list_name"], on[0]["base"]) if on[0]["list_name"] else on[0]["short_name"],
        "plans": [_plain(p["app_name"], p["short_name"]) for p in on],
        "hand": {"rows": _shaped("SheetRow", rows), "allowed_cents": sum(r["allowed_cents"] for r in rows),
                 "pct": _share(sum(r["today_cents"] for r in with_fee),
                               sum(im.rounded(r["today_cents"] * r["medicare_cents"], r["price_cents"]) for r in with_fee))},
        "own": {"top": _shaped("OwnRow", [r for r in by_gain if r["gain_cents"] > 0][:im.SHEET_TOP]),
                "at": [at(pct) for pct in im.SHEET_PCTS],
                "above": _shaped("OwnRow", [r for r in reversed(by_gain) if r["gain_cents"] < 0]),
                "open_n": sum(r["open_n"] for r in plans), "open_cents": sum(r["open_cents"] for r in plans)}}


# ------------------------------------------------------------------------------------------ prices that moved, and plans that are new
@_answer
def moves_answer(conn) -> dict:
    """The changes of a price in the map's 12 months (insurer_moves.told), and the plans that began to pay in the last three."""
    m, made = _Map(conn), im.info(conn)
    of: dict[tuple, dict[tuple, list[tuple[dict, dict]]]] = defaultdict(lambda: defaultdict(list))
    cells = {c["cell_id"]: c for rows in m.cells.values() for c in rows}
    for move in insurer_moves.told(conn):
        c = cells[move["cell_id"]]
        p = m.plans[c["plan_id"]]
        of[_move_kind(c, move), move["now_cents"] < move["before_cents"], p["list_id"] or p["plan_id"]][(*_way(c), move["month"], move["inside"], move["before_cents"], move["now_cents"])].append((c, move))
    out: dict[str, list[dict]] = {k: [] for k in ("down", "up", "medicare", "apart")}
    for (kind, _down, _list), rows in of.items():
        out[kind].append(_move_group(m, rows))
    new = [{"plan_id": n["plan_id"], **{k: m.plans[n["plan_id"]][k] for k in ("name", "insurer", "patients")}, "first_month": n["first_month"],
            "allowed_cents": m.year(n["plan_id"], "year_allowed_cents"), "was_patients": n["was_patients"], "insurer_new": bool(n["insurer_new"]),
            "was": {"plan_id": n["was_plan_id"], "name": m.plans[n["was_plan_id"]]["name"]} if n["was_plan_id"] else None}
           for n in _rows(conn, "SELECT * FROM imap_new_plans")]
    return {"failed": im.part_failed(made, "insurer_moves") or None, "since": (made["months"] or {}).get("from"),
            **{k: sorted(groups, key=lambda g: (-abs(g["year_cents"]), g["name"])) for k, groups in out.items()},
            "long_enough": (made["months"] or {}).get("n", 0) >= 12, "new_plans": sorted(new, key=lambda n: (-n["patients"], n["name"]))}


def _move_kind(c: dict, move: dict) -> str:
    """Under which heading of the page a change of a code row's price stands."""
    if c["group_name"] != "services":
        return "apart"
    return "medicare" if _as_medicare(move, *_fees(c, move["month"][:4])) else "down" if move["now_cents"] < move["before_cents"] else "up"


def _fees(c: dict, year: str) -> tuple[int | None, int | None]:
    """Medicare's fee for a code row's service in a year and in the year before: the published ones, else what it paid the practice."""
    fees = json.loads(c["medicare_years"])
    return (fees.get(year), fees.get(str(int(year) - 1))) if fees else (c["medicare_cents"], c["medicare_last_cents"]) if year == c["price_year"] else (None, None)


def _as_medicare(move: dict, fee: int | None, last: int | None) -> bool:
    """Whether a price moved as Medicare's fee did from the year before (`last`) to that of the change: the same way, and to the price before times
    what the fee did, within a cent or a quarter of the fee's own change. (Most of Medicare's changes are of a percent or two. A fixed band of one
    would call a price that moved twice as far the same.)"""
    if not fee or not last:
        return False
    before, now = move["before_cents"], move["now_cents"]
    return (now - before) * (fee - last) > 0 and 4 * abs(now * last - before * fee) <= max(4 * last, before * abs(fee - last))


def _move_group(m: _Map, moved: dict[tuple, list[tuple[dict, dict]]]) -> dict:
    """The changes at one price list, or at one plan that shares none: a price that moved alike at several of its plans in one row."""
    ids = sorted({c["plan_id"] for of in moved.values() for c, _move in of}, key=lambda i: (-m.year(i, "year_allowed_cents"), m.plans[i]["name"], i))
    named = {i: {"plan_id": i, "name": m.plans[i]["name"]} for i in ids}
    rows = []
    for (*way, month, inside, before, now), of in moved.items():
        at = {c["plan_id"] for c, _move in of}
        rows.append({**_service(*way), "plan": named[min(at)] if len(at) == 1 < len(ids) else None, "plans_n": len(at), "month": month, "inside": bool(inside),
                     "before_cents": before, "now_cents": now, "change": _change(now, before), "medicare_change": _change(*_fees(of[0][0], month[:4])),
                     **{k: sum(move[k] for _c, move in of) for k in ("lines_before", "lines_now", "year_cents")},
                     "few_patients": all(c["few_patients"] for c, _move in of),
                     "asked": any(c["moved_month"] == month and m.asked(c) for c, _move in of) if inside else False})
    rows.sort(key=lambda r: (-abs(r["year_cents"]), r["code"], r["part"], r["place"], r["clinician"], r["month"]))
    first = m.plans[ids[0]]
    return {"name": first["name"] if len(ids) == 1 else first["list_name"], "insurer": first["insurer"], "plans": list(named.values()),
            "negotiable": any(m.plans[i]["negotiable"] == "yes" for i in ids), "year_cents": sum(r["year_cents"] for r in rows),
            "codes": len({r["code"] for r in rows}), "rows": rows}
